"""The desk's HTTP API. The site calls it; GitHub Actions calls it to report CI results."""

from __future__ import annotations

import platform
import time

from fastapi import FastAPI
from sqlalchemy import text

from .. import __version__, db
from ..config import settings

app = FastAPI(title="Guard Desk API", version=__version__)
_STARTED = time.time()


@app.on_event("startup")
def _startup() -> None:
    db.init_db()


@app.get("/api/health")
def health() -> dict[str, object]:
    t0 = time.perf_counter()
    with db.tx() as conn:
        conn.execute(text("select 1"))
    return {
        "ok": True,
        "version": __version__,
        "python": platform.python_version(),
        "db_ms": round((time.perf_counter() - t0) * 1000, 1),
        "uptime_s": round(time.time() - _STARTED, 1),
        "config": settings().public_status(),
    }

