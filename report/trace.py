"""Export a real run's log for the report's execution-trace section.

    python report/trace.py [thread_id] [out_name]   (reads the local database unless DATABASE_URL is set)
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from guard import db  # noqa: E402

KEEP = {"start", "say", "plan", "handoff", "verdict", "reflect", "approval", "error", "done"}


def main() -> None:
    thread = sys.argv[1] if len(sys.argv) > 1 else None
    with db.tx() as conn:
        if not thread:
            row = conn.execute(select(db.runs.c.thread_id).where(db.runs.c.kind == "goal", db.runs.c.thread_id.is_not(None)).order_by(db.runs.c.started_at)).first()
            thread = row[0]
        rows = conn.execute(select(db.events).where(db.events.c.thread_id == thread).order_by(db.events.c.id)).mappings().all()
    t0 = rows[0]["at"]
    lines = []
    for r in rows:
        if r["kind"] not in KEEP and not (r["kind"] == "tool" and any(w in r["text"] for w in ("fault", "Built the evidence", "CI for"))):
            continue
        dt = (r["at"] - t0).total_seconds()
        text = r["text"].replace("\n", " ")
        lines.append(f"+{dt:7.1f}s  {r['agent']:<7} {r['kind']:<8} {text[:150]}")
    out = Path(__file__).resolve().parent / "traces" / (sys.argv[2] if len(sys.argv) > 2 else "trace.txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines[:70]), encoding="utf-8")
    print(f"{len(lines)} lines from {thread} -> {out}")


if __name__ == "__main__":
    main()
