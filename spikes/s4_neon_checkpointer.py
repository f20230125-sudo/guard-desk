"""Spike 4: LangGraph's Postgres checkpointer on Neon, paused in one process and resumed
in another (as two web requests would), plus the desk's own tables over the pooled URL.

    python spikes/s4_neon_checkpointer.py start
    python spikes/s4_neon_checkpointer.py approve
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import Connection
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ENV = Path(__file__).resolve().parent.parent / ".local" / "prod.env"
for line in ENV.read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        os.environ.setdefault(k, v.strip().strip('"'))

from spikes.s3_interrupt_resume import CONFIG, build  # noqa: E402
from langgraph.types import Command  # noqa: E402


def main() -> None:
    t0 = time.time()
    with Connection.connect(os.environ["DATABASE_URL_UNPOOLED"], autocommit=True, prepare_threshold=0, row_factory=dict_row) as conn:
        saver = PostgresSaver(conn)
        saver.setup()
        graph = build(saver)
        cfg = {"configurable": {"thread_id": "neon-spike-1"}}
        if sys.argv[1] == "start":
            out = graph.invoke({}, cfg, version="v2")
            print("paused:", [i.value["ask"] for i in out.interrupts], f"{time.time() - t0:.1f} s")
        else:
            out = graph.invoke(Command(resume={"type": sys.argv[1]}), cfg, version="v2")
            print("resumed:", out.value if hasattr(out, "value") else out, f"{time.time() - t0:.1f} s")
    if sys.argv[1] == "start":
        from guard import db
        from guard.config import reset_settings

        reset_settings()
        t1 = time.time()
        db.init_db()
        print("desk tables created on Neon", f"{time.time() - t1:.1f} s")


if __name__ == "__main__":
    _ = CONFIG
    main()
