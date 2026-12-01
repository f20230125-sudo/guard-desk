"""What the team remembers from Uzair.

When the owner tells the team something worth keeping (a preference, a rule, a fact about his
repositories), Warden saves it here; so does the reason he gives when he says no and asks the team
to remember it. Warden, Mend and Iris read these before they plan, choose an upgrade or write
anything up. Vera does not: her verdicts rest on evidence in the code, not on what she was told.
Only the owner can add or remove a memory.
"""

from __future__ import annotations

from sqlalchemy import insert, select, update

from . import db

READERS = {"warden", "mend", "iris"}
MAX = 40


def add(text: str, source: str) -> dict:
    text = " ".join(text.split())[:400]
    with db.tx() as conn:
        same = conn.execute(
            select(db.memories.c.id).where(db.memories.c.text == text, db.memories.c.active.is_(True))
        ).first()
        if same:
            return {"id": same[0], "text": text, "new": False}
        r = conn.execute(insert(db.memories).values(text=text, source=source[:200], active=True))
        return {"id": r.inserted_primary_key[0], "text": text, "new": True}


def forget(memory_id: int) -> bool:
    with db.tx() as conn:
        r = conn.execute(update(db.memories).where(db.memories.c.id == memory_id).values(active=False))
    return bool(r.rowcount)


def listing() -> list[dict]:
    with db.tx() as conn:
        rows = conn.execute(
            select(db.memories).where(db.memories.c.active.is_(True)).order_by(db.memories.c.id.desc()).limit(MAX)
        ).mappings()
        return [dict(r) for r in rows]


def as_prompt() -> str:
    """The memories as a short block for an agent's instructions ("" when there are none)."""
    try:
        rows = listing()
    except Exception:  # the table may not exist yet on an old database; memories are a help, not a need
        return ""
    if not rows:
        return ""
    lines = "\n".join(f"- {r['text']}" for r in reversed(rows))
    return (
        "\n\nWhat Uzair has told the team to remember (follow these unless the standing orders or the "
        f"evidence say otherwise, and say so when one shapes your answer):\n{lines}"
    )
