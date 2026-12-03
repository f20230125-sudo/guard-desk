"""Old detail out of the database, so it stays small (Neon's free storage and transfer).

Kept for good: runs (each one's title, status, counts and summary), cases, advisories, approvals, memories,
lessons. Removed after a while: the step-by-step events and model-call records of old runs (30 days), and
wrong-passcode records (2 days; the lockout only looks at the last hour). Runs at the end of each scheduled check.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete

from . import db

DETAIL_DAYS = 30
LOGIN_DAYS = 2


def prune(detail_days: int = DETAIL_DAYS, login_days: int = LOGIN_DAYS) -> dict[str, int]:
    """Delete old detail rows; returns how many went from each table."""
    now = db.now()
    out = {}
    with db.tx() as conn:
        out["events"] = conn.execute(
            delete(db.events).where(db.events.c.at < now - timedelta(days=detail_days))
        ).rowcount
        out["llm_calls"] = conn.execute(
            delete(db.llm_calls).where(db.llm_calls.c.at < now - timedelta(days=detail_days))
        ).rowcount
        out["login_attempts"] = conn.execute(
            delete(db.login_attempts).where(db.login_attempts.c.at < now - timedelta(days=login_days))
        ).rowcount
    return out
