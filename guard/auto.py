"""Auto mode: the team picks the next repository and works on it without asking first.

When the owner turns it on, the scheduled watch (and the switch itself) starts a run on the
repository with the most unchecked critical and high alerts that the team has not worked on in
the last day. Warden answers its own questions with the defaults instead of asking, and there is
no plan review. What does not change: anything that would reach GitHub waits for the owner's
approval, and the desk says so plainly.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import insert, select, update

from . import cases, db

KEY = "auto_mode"
PREFIX = "Auto mode: fix "
COOLDOWN_H = 24  # a repository the team worked on in auto mode is left alone this long


def state() -> dict:
    with db.tx() as conn:
        row = conn.execute(select(db.kv).where(db.kv.c.key == KEY)).mappings().first()
    value = dict(row["value"]) if row and row["value"] else {}
    return {"on": bool(value.get("on")), "since": value.get("since")}


def set_on(on: bool) -> dict:
    value = {"on": on, "since": datetime.now(UTC).isoformat()}
    with db.tx() as conn:
        exists = conn.execute(select(db.kv.c.key).where(db.kv.c.key == KEY)).first()
        if exists:
            conn.execute(update(db.kv).where(db.kv.c.key == KEY).values(value=value, updated_at=db.now()))
        else:
            conn.execute(insert(db.kv).values(key=KEY, value=value))
    return state()


def _aware(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def recent_repos(hours: int = COOLDOWN_H) -> set[str]:
    since = datetime.now(UTC) - timedelta(hours=hours)
    with db.tx() as conn:
        rows = conn.execute(
            select(db.runs.c.title, db.runs.c.started_at).where(
                db.runs.c.kind == "goal", db.runs.c.title.like(PREFIX + "%")
            )
        ).all()
    return {t[len(PREFIX) :].split(":")[0].strip().lower() for t, at in rows if at and _aware(at) >= since}


def pick() -> str | None:
    """The repository with the most unchecked critical and high alerts (production dependencies),
    leaving out the ones auto mode worked on recently."""
    skip = recent_repos()
    score: dict[str, int] = {}
    for c in cases.listing(status=["open"]):
        if c.get("verdict") or (c.get("fix") or {}).get("dev"):
            continue
        w = {"critical": 10, "high": 1}.get(c["severity"] or "", 0)
        if w:
            score[c["repo"]] = score.get(c["repo"], 0) + w
    ranked = sorted(score, key=lambda r: -score[r])
    return next((r for r in ranked if r.split("/")[-1].lower() not in skip), None)


def goal(repo: str) -> str:
    return (
        f"{PREFIX}{repo.split('/')[-1]}: find the critical and high advisories that really affect it and prepare the fixes. "
        "No major upgrades; dev dependencies do not count."
    )
