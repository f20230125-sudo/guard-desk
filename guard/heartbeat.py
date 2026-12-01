"""A backup for GitHub's scheduler.

The watch workflow runs on a cron schedule, but GitHub only promises "best effort" for
schedules, and on this repository the schedule did not fire at all for its first day. So
whenever the site is open and the last scheduled check is older than the schedule allows, the
API starts the watch workflow itself, at most once per half hour. Starting it is free (Actions
minutes on a public repository) and writes nothing to the owner's repositories; the watch
itself is the same rules-first sweep the schedule runs.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import insert, select, update

from . import db
from .config import settings

KEY = "watch_kick"
STALE = timedelta(hours=3, minutes=15)  # the schedule is every 3 hours
COOLDOWN = timedelta(minutes=30)


def _aware(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _parse(at: str | None) -> datetime | None:
    try:
        return _aware(datetime.fromisoformat(at)) if at else None
    except ValueError:
        return None


def due(last_sweep: datetime | None, last_kick: datetime | None, now: datetime) -> bool:
    """True when the scheduled check is overdue and no backup kick went out recently."""
    if last_sweep is not None and now - _aware(last_sweep) < STALE:
        return False
    return last_kick is None or now - _aware(last_kick) >= COOLDOWN


def maybe_kick(last_sweep: datetime | str | None, dispatch) -> bool:
    """Start the watch workflow if it is overdue. `dispatch` starts it (github.dispatch_workflow).
    Never raises: the pages that call it must not fail because of it."""
    try:
        return _kick(_parse(last_sweep) if isinstance(last_sweep, str) else last_sweep, dispatch)
    except Exception:
        return False


def _kick(last_sweep: datetime | None, dispatch) -> bool:
    if not settings().github_token:
        return False
    now = datetime.now(UTC)
    with db.tx() as conn:
        row = conn.execute(select(db.kv).where(db.kv.c.key == KEY)).mappings().first()
        last_kick = _parse((row["value"] or {}).get("at")) if row else None
        if not due(last_sweep, last_kick, now):
            return False
        value = {"at": now.isoformat()}
        if row:
            conn.execute(update(db.kv).where(db.kv.c.key == KEY).values(value=value, updated_at=db.now()))
        else:
            conn.execute(insert(db.kv).values(key=KEY, value=value))
    try:
        dispatch("watch.yml", "main", {})
    except Exception:  # a failed kick is retried after the cooldown; the page must not fail
        return False
    return True


def claim(key: str, every: timedelta) -> bool:
    """True (and recorded) unless the same action was claimed less than `every` ago."""
    now = datetime.now(UTC)
    with db.tx() as conn:
        row = conn.execute(select(db.kv).where(db.kv.c.key == key)).mappings().first()
        last = _parse((row["value"] or {}).get("at")) if row else None
        if last is not None and now - last < every:
            return False
        value = {"at": now.isoformat()}
        if row:
            conn.execute(update(db.kv).where(db.kv.c.key == key).values(value=value, updated_at=db.now()))
        else:
            conn.execute(insert(db.kv).values(key=key, value=value))
    return True
