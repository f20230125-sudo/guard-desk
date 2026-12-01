"""One-time update of stored rows to the current agent ids and names.

Runs once per database (a kv flag records it) at the start of the scheduled watch, or by hand:
    python -m guard.migrate_ids
It rewrites the agent columns, the log text and JSON, and the open threads' checkpoints.
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import insert, select, text, update

from . import db

FLAG = "ids_v2"
IDS = {"trace": "vera", "herald": "iris"}
WORDS = {"Trace": "Vera", "Herald": "Iris"}
_WORD_RE = re.compile(r"\b(" + "|".join(WORDS) + r")\b")


# ids written into prose by the planner ("review tasks to herald", "analyse (trace, a case)")
_ID_PROSE = [
    (re.compile(r"\bherald\b"), "iris"),
    (re.compile(r"\b(to|for|by|from|and|with) trace\b"), r"\1 vera"),
    (re.compile(r"\btrace(?=['’]s\b|[,)/])"), "vera"),
    (re.compile(r"\(trace\b"), "(vera"),
]


def _words(s: str) -> str:
    s = _WORD_RE.sub(lambda m: WORDS[m.group(1)], s)
    for rx, new in _ID_PROSE:
        s = rx.sub(new, s)
    return s


def fix(value: Any, key: str | None = None) -> Any:
    """Ids where an agent id is stored, names in every sentence."""
    if isinstance(value, dict):
        return {k: fix(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [fix(v, key) for v in value]
    if isinstance(value, tuple):
        return tuple(fix(v, key) for v in value)
    if type(value).__name__ == "Send" and hasattr(value, "arg"):  # langgraph.types.Send in queued tasks
        from langgraph.types import Send

        return Send(value.node, fix(value.arg))
    if isinstance(value, str):
        if value in IDS and key in ("agent", "to", "owner", None):
            return IDS[value]
        return _words(value)
    return value


def _claim() -> bool:
    with db.tx() as conn:
        if conn.execute(select(db.kv.c.key).where(db.kv.c.key == FLAG)).first():
            return False
        conn.execute(insert(db.kv).values(key=FLAG, value={"state": "running"}))
    return True


def _rows() -> dict[str, int]:
    n: dict[str, int] = {}
    with db.tx() as conn:
        for table in (db.events, db.runs, db.llm_calls):
            for old, new in IDS.items():
                r = conn.execute(update(table).where(table.c.agent == old).values(agent=new))
                n[f"{table.name}.agent"] = n.get(f"{table.name}.agent", 0) + (r.rowcount or 0)
    # text and JSON columns, row by row (only rows that mention an old id or name)
    targets = [
        (db.events, ["text", "data"]),
        (db.runs, ["title"]),
        (db.approvals, ["title", "request", "decision"]),
        (db.cases, ["verdict", "fix"]),
    ]
    needles = list(WORDS) + [f'"{k}"' for k in IDS]
    for table, cols in targets:
        key = table.c.id
        with db.tx() as conn:
            rows = conn.execute(select(key, *[table.c[c] for c in cols])).all()
        changed = 0
        for row in rows:
            values = {}
            for c, v in zip(cols, row[1:], strict=True):
                if v is None:
                    continue
                blob = v if isinstance(v, str) else json.dumps(v)
                if not any(x in blob for x in needles):
                    continue
                values[c] = _words(v) if isinstance(v, str) else fix(v)
            if values:
                with db.tx() as conn:
                    conn.execute(update(table).where(key == row[0]).values(**values))
                changed += 1
        n[table.name] = changed
    return n


def _checkpoints() -> int:
    """Open threads keep their plan (tasks with agent ids) in LangGraph's checkpoint tables:
    in the same Postgres database in production, in .local/graph.sqlite on a laptop."""
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    from sqlalchemy import create_engine, inspect

    from .config import LOCAL

    serde = JsonPlusSerializer()
    pg = db.engine().dialect.name == "postgresql"
    if pg:
        eng = db.engine()
        typed = [("checkpoint_blobs", "blob"), ("checkpoint_writes", "blob")]
        rid = "ctid"
    else:
        path = LOCAL / "graph.sqlite"
        if not path.exists():
            return 0
        eng = create_engine(f"sqlite:///{path.as_posix()}")
        typed = [("checkpoints", "checkpoint"), ("writes", "value")]
        rid = "rowid"
    tables = set(inspect(eng).get_table_names())
    n = 0
    for table, col in typed:
        if table not in tables:
            continue
        with eng.begin() as conn:
            rows = conn.execute(text(f"SELECT {rid} AS rid, type, {col} AS b FROM {table}")).all()
            for r, typ, blob in rows:
                if blob is None or typ in (None, "empty"):
                    continue
                raw = bytes(blob)
                if not any(x in raw for x in (b"trace", b"herald", b"Trace", b"Herald")):
                    continue
                try:
                    new_type, new_blob = serde.dumps_typed(fix(serde.loads_typed((typ, raw))))
                except Exception:
                    continue
                conn.execute(
                    text(f"UPDATE {table} SET type = :t, {col} = :b WHERE {rid} = :r"),
                    {"t": new_type, "b": new_blob, "r": r},
                )
                n += 1
    if pg and "checkpoints" in tables:  # Postgres keeps small channel values inline as JSON
        with eng.begin() as conn:
            for r, doc in conn.execute(text("SELECT ctid, checkpoint FROM checkpoints")).all():
                if any(x in json.dumps(doc) for x in ('"trace"', '"herald"', "Trace", "Herald")):
                    conn.execute(
                        text("UPDATE checkpoints SET checkpoint = CAST(:d AS jsonb) WHERE ctid = :r"),
                        {"d": json.dumps(fix(doc)), "r": r},
                    )
                    n += 1
    return n


_AUTOMATIC = re.compile(r"^(The scheduled check found|No new matches, but|Auto mode: fix |Fix \S+: find the critical)")


def _restore_orders() -> str | None:
    """Automatic and visitor runs used to save their goal as the standing orders; make the last
    orders the owner set active again."""
    with db.tx() as conn:
        rows = conn.execute(select(db.orders).order_by(db.orders.c.id.desc())).mappings().all()
        if not rows or not _AUTOMATIC.match(rows[0]["text"] or ""):
            return None
        owner = next((r for r in rows if not _AUTOMATIC.match(r["text"] or "")), None)
        if owner is None:
            return None
        conn.execute(update(db.orders).values(active=False))
        conn.execute(update(db.orders).where(db.orders.c.id == owner["id"]).values(active=True))
    return (owner["text"] or "")[:80]


def run() -> dict | None:
    db.init_db()
    if not _claim():
        return None
    out: dict[str, Any] = _rows()
    out["orders"] = _restore_orders()
    try:
        out["checkpoints"] = _checkpoints()
    except Exception as exc:  # the log rows matter most; record what happened
        out["checkpoints_error"] = str(exc)[:300]
    with db.tx() as conn:
        conn.execute(
            update(db.kv).where(db.kv.c.key == FLAG).values(value={"state": "done", **out}, updated_at=db.now())
        )
    return out


if __name__ == "__main__":
    print(run())
