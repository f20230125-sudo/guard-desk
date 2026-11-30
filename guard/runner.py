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
    out = graph.invoke(payload, _config(thread_id), version="v2")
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


def start_goal(goal: str, *, review_plan: bool = True, thread_id: str | None = None) -> dict:
    db.init_db()
    thread_id = thread_id or f"th-{uuid.uuid4().hex[:10]}"
    _attach_run(thread_id, goal[:120], "goal")
    with checkpointer() as saver:
        graph = build(saver, stop_before_work=where() == "vercel")
        return _drive(graph, {"thread_id": thread_id, "goal": goal, "review_plan": review_plan}, thread_id)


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
        if r.new_cases:
            names = sorted({c.split(":")[0] for c in r.new_cases})
            goal = f"The scheduled check found {len(r.new_cases)} new advisory matches. Triage them under the standing orders and analyse what matters."
            print(json.dumps(start_goal(goal, review_plan=False), default=str)[:2000], names)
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
