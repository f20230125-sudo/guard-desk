"""Runs and their steps: the stamped log the Floor shows.

A run is one piece of work (a sweep, a goal, a case). Every agent message, tool call,
model call, plan change, handoff and approval inside it is an event with a time.
Tools and the model layer find the current run through a context variable, so they
can log themselves without the run being passed down every call.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import insert, update

from . import db


@dataclass
class RunCtx:
    run_id: str
    thread_id: str | None
    counts: Counter = field(default_factory=Counter)
    agent: str = "warden"
    case_id: str | None = None


_current: ContextVar[RunCtx | None] = ContextVar("guard_run", default=None)
# The case a task is working on. Parallel tasks share the run but each has its own case,
# so this lives in its own context variable (each task's thread gets a copy).
_case: ContextVar[str | None] = ContextVar("guard_case", default=None)


@contextmanager
def case_scope(case_id: str | None) -> Iterator[None]:
    token = _case.set(case_id)
    try:
        yield
    finally:
        _case.reset(token)


def current() -> RunCtx | None:
    return _current.get()


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def start_run(
    kind: str, title: str, agent: str = "warden", thread_id: str | None = None, where: str = "local"
) -> RunCtx:
    run_id = new_id("run")
    with db.tx() as conn:
        conn.execute(
            insert(db.runs).values(
                id=run_id,
                thread_id=thread_id,
                kind=kind,
                title=title,
                agent=agent,
                status="running",
                where=where,
                counts={},
            )
        )
    ctx = RunCtx(run_id=run_id, thread_id=thread_id, agent=agent)
    _current.set(ctx)
    emit("start", f"Started: {title}", agent=agent)
    return ctx


def attach(ctx: RunCtx | None) -> None:
    """Make an existing run current (a resumed graph continues the same run)."""
    _current.set(ctx)


def emit(
    kind: str, text: str, *, agent: str | None = None, data: dict[str, Any] | None = None, case_id: str | None = None
) -> None:
    ctx = current()
    if ctx is None:
        return
    with db.tx() as conn:
        conn.execute(
            insert(db.events).values(
                run_id=ctx.run_id,
                thread_id=ctx.thread_id,
                case_id=case_id or _case.get() or ctx.case_id,
                agent=agent or ctx.agent,
                kind=kind,
                text=text,
                data=data or {},
            )
        )


def count(name: str, n: int = 1) -> None:
    ctx = current()
    if ctx is not None:
        ctx.counts[name] += n


def flush_counts() -> None:
    ctx = current()
    if ctx is None:
        return
    with db.tx() as conn:
        conn.execute(update(db.runs).where(db.runs.c.id == ctx.run_id).values(counts=dict(ctx.counts)))


def finish_run(status: str = "done", text: str | None = None) -> None:
    ctx = current()
    if ctx is None:
        return
    if text:
        emit("done" if status == "done" else status, text)
    with db.tx() as conn:
        conn.execute(
            update(db.runs)
            .where(db.runs.c.id == ctx.run_id)
            .values(status=status, finished_at=db.now(), counts=dict(ctx.counts))
        )
