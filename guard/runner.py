"""Starting, resuming and inspecting graph threads, wherever the code runs.

Locally the checkpoints live in SQLite; hosted, in Postgres (Neon). On Vercel the graph
stops before heavy work (a task) and hands the thread to the GitHub Actions worker,
because a Vercel function may run for 300 seconds and an analysis can take longer.

    python -m guard.runner goal "make footnote safe, nothing major"
    python -m guard.runner resume THREAD '{"type": "approve"}'
    python -m guard.runner continue THREAD          # the worker: run until the next pause
    python -m guard.runner sweep                    # the scheduled job
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from collections import Counter
from contextlib import contextmanager
from typing import Any

from langgraph.types import Command

from . import db, events
from .config import LOCAL, settings
from .graph import build


@contextmanager
def checkpointer():
    url = settings().database_url
    if url.startswith("postgresql"):
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg import Connection
        from psycopg.rows import dict_row

        raw = (
            os.environ.get("DATABASE_URL_UNPOOLED")
            or os.environ.get("POSTGRES_URL_NON_POOLING")
            or url.replace("postgresql+psycopg://", "postgresql://")
        )
        with Connection.connect(raw, autocommit=True, prepare_threshold=0, row_factory=dict_row) as conn:
            saver = PostgresSaver(conn)
            saver.setup()
            yield saver
    else:
        import sqlite3

        from langgraph.checkpoint.sqlite import SqliteSaver

        LOCAL.mkdir(exist_ok=True)
        conn = sqlite3.connect(LOCAL / "graph.sqlite", check_same_thread=False)
        try:
            yield SqliteSaver(conn)
        finally:
            conn.close()


def where() -> str:
    if os.environ.get("VERCEL"):
        return "vercel"
    if os.environ.get("GITHUB_ACTIONS"):
        return "actions"
    return "local"


def _config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": 200}


def _attach_run(thread_id: str, title: str, kind: str) -> None:
    """Continue the thread's run if it has one, so the Floor shows one log per thread."""
    from sqlalchemy import select

    with db.tx() as conn:
        row = (
            conn.execute(select(db.runs).where(db.runs.c.thread_id == thread_id).order_by(db.runs.c.started_at.desc()))
            .mappings()
            .first()
        )
    if row and row["status"] in ("running", "waiting"):
        events.attach(events.RunCtx(row["id"], thread_id, counts=Counter(row["counts"] or {})))
        with db.tx() as conn:
            conn.execute(db.runs.update().where(db.runs.c.id == row["id"]).values(status="running"))
    else:
        events.start_run(kind, title, thread_id=thread_id, where=where())


def _drive(graph, payload: Any, thread_id: str) -> dict:
    try:
        out = graph.invoke(payload, _config(thread_id), version="v2")
    except Exception as exc:
        # The checkpoint keeps the last good step, so the thread can be continued later;
        # the run is marked failed so the Floor does not show it running forever.
        events.emit(
            "error", f"The run stopped on an internal error: {type(exc).__name__}: {str(exc)[:200]}", agent="warden"
        )
        events.finish_run(
            "failed", f"Stopped on {type(exc).__name__}; continue the thread to retry from the last step."
        )
        raise
    state = graph.get_state(_config(thread_id))
    pending = [i.value for i in getattr(out, "interrupts", []) or []]
    if pending:
        events.flush_counts()
        with db.tx() as conn:
            conn.execute(
                db.runs.update()
                .where(db.runs.c.id == events.current().run_id)
                .values(status="waiting", counts=dict(events.current().counts))
            )
        return {"thread_id": thread_id, "status": "waiting", "interrupts": pending}
    if state.next:  # stopped before heavy work (Vercel): hand over to the worker
        events.flush_counts()
        return {"thread_id": thread_id, "status": "handed_over", "next": list(state.next)}
    events.finish_run("done", None)
    return {"thread_id": thread_id, "status": "done", "final": (state.values or {}).get("final")}


def start_goal(
    goal: str,
    *,
    review_plan: bool = True,
    thread_id: str | None = None,
    queue_max: int | None = None,
    auto: bool = False,
    keep_orders: bool = True,
) -> dict:
    db.init_db()
    thread_id = thread_id or f"th-{uuid.uuid4().hex[:10]}"
    _attach_run(thread_id, goal[:120], "goal")
    with checkpointer() as saver:
        graph = build(saver, stop_before_work=where() == "vercel")
        start = {"thread_id": thread_id, "goal": goal, "review_plan": review_plan}
        if queue_max:
            start["queue_max"] = queue_max
        if auto:
            start["auto"] = True
        if not keep_orders:
            start["keep_orders"] = False  # an automatic or visitor run uses the orders, it does not set them
        return _drive(graph, start, thread_id)


def resume(thread_id: str, answer: Any) -> dict:
    db.init_db()
    _attach_run(thread_id, "resume", "goal")
    with checkpointer() as saver:
        graph = build(saver, stop_before_work=where() == "vercel")
        return _drive(graph, Command(resume=answer), thread_id)


def advance(thread_id: str) -> dict:
    """Continue a thread that stopped before heavy work (the worker's entry point)."""
    db.init_db()
    _attach_run(thread_id, "continue", "goal")
    with checkpointer() as saver:
        graph = build(saver, stop_before_work=False)
        return _drive(graph, None, thread_id)


def state(thread_id: str) -> dict:
    with checkpointer() as saver:
        graph = build(saver)
        snap = graph.get_state(_config(thread_id))
        values = dict(snap.values or {})
        values["next"] = list(snap.next)
        values["interrupts"] = [i.value for t in snap.tasks for i in (t.interrupts or [])]
        return json.loads(json.dumps(values, default=str))


BACKLOG_EVERY_H = 20  # the free model quota allows about one backlog run a day


def watch_goal(r) -> str | None:
    """What the scheduled watch asks the team to do: new matches always; otherwise the
    backlog of unchecked cases the standing orders care about, at most once a day."""
    from datetime import timedelta

    from sqlalchemy import select

    from . import cases
    from .agents import team
    from .graph import _active_orders

    if r.new_cases:
        return (
            f"The scheduled check found {len(r.new_cases)} new advisory matches. "
            "Triage them under the standing orders and analyse what matters."
        )
    keep, _ = team.prefilter(cases.listing(status=["open", "queued"]), _active_orders() or {})
    if not keep:
        return None
    with db.tx() as conn:
        last = conn.execute(
            select(db.runs.c.started_at).where(db.runs.c.kind == "goal").order_by(db.runs.c.started_at.desc())
        ).first()
    if last and last[0] and db.now() - _aware(last[0]) < timedelta(hours=BACKLOG_EVERY_H):
        return None
    return (
        f"No new matches, but {len(keep)} unchecked cases meet the standing orders. "
        "Triage them and analyse the most urgent ones."
    )


def _aware(t):
    from datetime import UTC

    return t if t.tzinfo else t.replace(tzinfo=UTC)


def main() -> None:
    cmd = sys.argv[1]
    if cmd == "goal":
        print(json.dumps(start_goal(" ".join(sys.argv[2:])), indent=1, default=str))
    elif cmd == "resume":
        print(json.dumps(resume(sys.argv[2], json.loads(sys.argv[3])), indent=1, default=str))
    elif cmd == "continue":
        print(json.dumps(advance(sys.argv[2]), indent=1, default=str))
    elif cmd == "state":
        print(json.dumps(state(sys.argv[2]), indent=1, default=str)[:20000])
    elif cmd == "watch":
        # The scheduled job: a rules-only sweep; when it finds new cases, the team takes
        # them on under the standing orders (no plan review; approvals still apply).
        from . import cases

        db.init_db()
        events.start_run("sweep", "Scheduled check", agent="scout", where=where())
        r = cases.sweep()
        events.finish_run(
            "done",
            f"Checked {r.checked} repositories ({r.unchanged} unchanged): {len(r.new_cases)} new cases, {r.open_cases} open.",
        )
        print(r)
        from . import auto, llm, retention

        try:  # old step-by-step detail out of the database; the runs' summaries stay
            print("pruned:", retention.prune())
        except Exception as exc:  # cleaning up must never stop the check
            print("prune failed:", exc)
        if llm.daily_spent():
            # the sweep above needs no model; the team's work does, and the free daily limits are
            # spent, so it waits for the reset instead of starting a run that can only fail
            events.start_run("sweep", "Holding the team's work", agent="warden", where=where())
            events.finish_run(
                "done", "The free models' daily limits are spent; the team starts again after the reset at 08:00 UTC."
            )
        elif auto.state()["on"] and (repo := auto.pick()):
            # Auto mode: the team picks the next repository itself.
            print(
                json.dumps(
                    start_goal(auto.goal(repo), review_plan=False, queue_max=3, auto=True, keep_orders=False),
                    default=str,
                )[:2000]
            )
        elif goal := watch_goal(r):
            print(json.dumps(start_goal(goal, review_plan=False, queue_max=3, keep_orders=False), default=str)[:2000])
    elif cmd == "sweep":
        from . import cases

        db.init_db()
        events.start_run("sweep", "Scheduled check", agent="scout", where=where())
        r = cases.sweep()
        events.finish_run(
            "done",
            f"Checked {r.checked} repositories ({r.unchanged} unchanged): {len(r.new_cases)} new cases, {r.open_cases} open.",
        )
        print(r)


if __name__ == "__main__":
    main()
