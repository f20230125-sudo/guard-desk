"""The desk's tables. SQLite on a laptop and in tests, Postgres (Neon) when hosted.

Everything the Floor shows is a row here: repositories and their dependencies,
advisories, cases (one advisory meeting one repository), runs and their events,
approvals waiting for a person, standing orders, and every model call.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Engine,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    event,
)
from sqlalchemy.engine import Connection

from .config import settings

metadata = MetaData()


def now() -> datetime:
    return datetime.now(UTC)


repos = Table(
    "repos",
    metadata,
    Column("id", String(200), primary_key=True),  # owner/name
    Column("default_branch", String(100)),
    Column("private", Boolean, default=False),
    Column("language", String(60)),
    Column("pushed_at", DateTime(timezone=True)),
    Column("checked_at", DateTime(timezone=True)),
    Column("etag", String(200)),
    Column("watched", Boolean, default=True),
    Column("summary", JSON, default=dict),  # counts by severity, verdicts, posture score
)

deps = Table(
    "deps",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("repo", String(200), index=True),
    Column("ecosystem", String(20)),  # npm | PyPI
    Column("name", String(200)),
    Column("version", String(100)),
    Column("manifest", String(300)),  # path of the manifest or lockfile it came from
    Column("direct", Boolean, default=True),
    Column("dev", Boolean, default=False),
    Column("seen_at", DateTime(timezone=True), default=now),
)

advisories = Table(
    "advisories",
    metadata,
    Column("id", String(80), primary_key=True),  # GHSA-... or PYSEC-... or OSV id
    Column("aliases", JSON, default=list),
    Column("summary", Text),
    Column("severity", String(20)),  # critical | high | moderate | low | unknown
    Column("cvss", Float),
    Column("epss", Float),
    Column("published", DateTime(timezone=True)),
    Column("modified", DateTime(timezone=True)),
    Column("data", JSON, default=dict),
)

cases = Table(
    "cases",
    metadata,
    Column("id", String(120), primary_key=True),
    Column("repo", String(200), index=True),
    Column("ecosystem", String(20)),
    Column("package", String(200)),
    Column("version", String(100)),
    Column("advisory", String(80)),
    Column("severity", String(20)),
    Column("status", String(40), default="open"),
    Column("verdict", JSON),  # Vera's verdict with citations
    Column("fix", JSON),  # Mend's chosen upgrade and its verification
    Column("pr_url", String(300)),
    Column("thread_id", String(120)),
    Column("created_at", DateTime(timezone=True), default=now),
    Column("updated_at", DateTime(timezone=True), default=now),
)

runs = Table(
    "runs",
    metadata,
    Column("id", String(80), primary_key=True),
    Column("thread_id", String(120), index=True),
    Column("kind", String(40)),  # sweep | goal | case | bench | scenario
    Column("title", String(300)),
    Column("agent", String(40)),
    Column("status", String(20), default="running"),  # running | waiting | done | failed
    Column("started_at", DateTime(timezone=True), default=now),
    Column("finished_at", DateTime(timezone=True)),
    Column("counts", JSON, default=dict),
    Column("where", String(20), default="local"),  # local | vercel | actions
)

events = Table(
    "events",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", String(80), index=True),
    Column("thread_id", String(120), index=True),
    Column("case_id", String(120)),
    Column("at", DateTime(timezone=True), default=now, index=True),
    Column("agent", String(40)),
    Column("kind", String(40)),  # say | tool | model | plan | handoff | approval | error | done
    Column("text", Text),
    Column("data", JSON, default=dict),
)

approvals = Table(
    "approvals",
    metadata,
    Column("id", String(80), primary_key=True),
    Column("thread_id", String(120), index=True),
    Column("case_id", String(120)),
    Column("kind", String(40)),  # clarify | plan | decision | pull_request | vex
    Column("title", String(300)),
    Column("request", JSON, default=dict),
    Column("status", String(20), default="pending"),  # pending | approved | edited | rejected | answered
    Column("decision", JSON),
    Column("created_at", DateTime(timezone=True), default=now),
    Column("decided_at", DateTime(timezone=True)),
)

orders = Table(
    "orders",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("text", Text),  # what the person said
    Column("rule", JSON),  # what Warden understood
    Column("active", Boolean, default=True),
    Column("created_at", DateTime(timezone=True), default=now),
)

llm_calls = Table(
    "llm_calls",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", String(80), index=True),
    Column("agent", String(40)),
    Column("provider", String(20)),
    Column("model", String(80)),
    Column("tokens_in", Integer, default=0),
    Column("tokens_out", Integer, default=0),
    Column("ms", Integer, default=0),
    Column("cached", Boolean, default=False),
    Column("error", Text),
    Column("at", DateTime(timezone=True), default=now),
)

# what the team remembers from the owner: preferences and rules he told them, used in later work
# wrong owner passcodes, to lock sign-in after too many (guard/api/app.py login)
login_attempts = Table(
    "login_attempts",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ip", String(64), index=True),
    Column("at", DateTime(timezone=True), default=now, index=True),
)

memories = Table(
    "memories",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("text", Text),
    Column("source", String(200)),
    Column("active", Boolean, default=True),
    Column("created_at", DateTime(timezone=True), default=now),
)

# verdicts Uzair approved: past checked cases Vera learns from (guard/lessons.py)
lessons = Table(
    "lessons",
    metadata,
    Column("id", String(160), primary_key=True),
    Column("data", JSON),
    Column("created_at", DateTime(timezone=True), default=now),
)

# the team room: what each visitor (or the owner) said to the team, and the answers
talk = Table(
    "talk",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("session", String(64), index=True),  # "owner", or a visitor's own random id
    Column("owner", Boolean, default=False),
    Column("role", String(10)),  # user | agent
    Column("agent", String(20)),
    Column("text", Text),
    Column("data", JSON, default=dict),
    Column("at", DateTime(timezone=True), default=now),
)

kv = Table(
    "kv",
    metadata,
    Column("key", String(120), primary_key=True),
    Column("value", JSON),
    Column("updated_at", DateTime(timezone=True), default=now),
)


@lru_cache(maxsize=1)
def engine() -> Engine:
    url = settings().database_url
    if url.startswith("sqlite"):
        eng = create_engine(url, connect_args={"check_same_thread": False}, json_serializer=_dumps)

        @event.listens_for(eng, "connect")
        def _pragmas(dbapi_conn, _record):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        return eng
    # Neon closes idle connections; pre_ping drops a dead one before use.
    return create_engine(url, pool_pre_ping=True, pool_size=2, max_overflow=2, json_serializer=_dumps)


def _dumps(value: Any) -> str:
    return json.dumps(value, default=str)


def init_db() -> None:
    metadata.create_all(engine())


@contextmanager
def tx() -> Iterator[Connection]:
    with engine().begin() as conn:
        yield conn


def reset_engine() -> None:
    engine.cache_clear()
