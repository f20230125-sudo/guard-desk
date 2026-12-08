"""The desk's HTTP API. The site (same origin through a rewrite) reads everything here;
the owner, signed in with the passcode, starts goals, answers questions and approves.

Reads are public: anyone may watch the desk work. Anything that spends model quota or
could change a repository needs the owner's session.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import platform
import re
import secrets
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import case as sql_case
from sqlalchemy import func, insert, select, text, update

from .. import __version__, auto, cases, db, events, heartbeat, llm, memory, names, priority, recap, runner, talk
from ..agents.personas import ALL as PERSONAS
from ..config import ROOT, settings
from ..tools import github, http

app = FastAPI(title="Guard Desk API", version=__version__)
_STARTED = time.time()
COOKIE = "guard_owner"
AGENTS = ["warden", "scout", "vera", "mend", "iris"]


@app.on_event("startup")
def _startup() -> None:
    db.init_db()


def _iso(value: Any) -> str:
    """Datetimes as ISO 8601 in UTC (SQLite returns them without a zone; they are UTC)."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return str(value)


def _rows(q) -> list[dict]:
    with db.tx() as conn:
        return [json.loads(json.dumps(dict(r), default=_iso)) for r in conn.execute(q).mappings()]


# ---------- owner session ----------


def _sign(value: str) -> str:
    return hmac.new(settings().session_secret.encode(), value.encode(), hashlib.sha256).hexdigest()


SESSION_KEY = "session_version"
LOGIN_PER_IP = 10  # wrong passcodes an hour from one address
LOGIN_ALL = 30  # and from everywhere together
LOGIN_WINDOW = timedelta(hours=1)


def _session_version() -> int:
    with db.tx() as conn:
        row = conn.execute(select(db.kv.c.value).where(db.kv.c.key == SESSION_KEY)).first()
    return int((row[0] or {}).get("v", 0)) if row else 0


def is_owner(request: Request) -> bool:
    """The cookie is <issued>.v<session version>.<signature>; signing out raises the version, so every
    earlier cookie stops working. Cookies from before versions (<issued>.<signature>) count as version 0."""
    raw = request.cookies.get(COOKIE, "")
    if "." not in raw:
        return False
    signed, sig = raw.rsplit(".", 1)
    ts, ver = signed.rsplit(".v", 1) if ".v" in signed else (signed, "0")
    try:
        fresh = time.time() - float(ts) < 30 * 24 * 3600
        current = int(ver) == _session_version()
    except ValueError:
        return False
    return fresh and current and hmac.compare_digest(sig, _sign(signed))


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return (fwd or request.headers.get("x-real-ip", "") or (request.client.host if request.client else "?"))[:64]


def _too_many_wrong(ip: str) -> bool:
    since = db.now() - LOGIN_WINDOW
    with db.tx() as conn:
        mine = conn.execute(
            select(func.count())
            .select_from(db.login_attempts)
            .where(db.login_attempts.c.ip == ip, db.login_attempts.c.at >= since)
        ).scalar_one()
        everyone = conn.execute(
            select(func.count()).select_from(db.login_attempts).where(db.login_attempts.c.at >= since)
        ).scalar_one()
    return mine >= LOGIN_PER_IP or everyone >= LOGIN_ALL


def owner(request: Request) -> None:
    if not is_owner(request):
        raise HTTPException(401, "Sign in with the owner passcode to do this.")


class Login(BaseModel):
    passcode: str


@app.post("/api/login")
def login(body: Login, request: Request, response: Response) -> dict:
    ip = _client_ip(request)
    if _too_many_wrong(ip):  # checked before the passcode, so a locked caller learns nothing
        raise HTTPException(429, "Too many wrong passcodes. Sign-in is locked for an hour.")
    pc = settings().owner_passcode
    if not pc or not hmac.compare_digest(body.passcode, pc):
        with db.tx() as conn:
            conn.execute(insert(db.login_attempts).values(ip=ip, at=db.now()))
        time.sleep(1.0)
        raise HTTPException(401, "Wrong passcode.")
    signed = f"{int(time.time())}.v{_session_version()}"
    response.set_cookie(
        COOKIE,
        f"{signed}.{_sign(signed)}",
        httponly=True,
        secure=True,
        samesite="lax",
        max_age=30 * 24 * 3600,
        path="/",
    )
    return {"owner": True}


@app.post("/api/logout")
def logout(request: Request, response: Response) -> dict:
    """Signing out ends every owner session (all devices). Only the owner can do that: a visitor's
    request just clears its own cookie."""
    if is_owner(request):
        nxt = {"v": _session_version() + 1}
        with db.tx() as conn:
            if conn.execute(select(db.kv.c.key).where(db.kv.c.key == SESSION_KEY)).first():
                conn.execute(update(db.kv).where(db.kv.c.key == SESSION_KEY).values(value=nxt, updated_at=db.now()))
            else:
                conn.execute(insert(db.kv).values(key=SESSION_KEY, value=nxt))
    response.delete_cookie(COOKIE, path="/")
    return {"owner": False}


@app.get("/api/me")
def me(request: Request) -> dict:
    return {"owner": is_owner(request), "config": settings().public_status()}


# ---------- reading the desk ----------


@app.get("/api/health")
def health() -> dict[str, object]:
    t0 = time.perf_counter()
    with db.tx() as conn:
        conn.execute(text("select 1"))
        kick = conn.execute(select(db.kv.c.value).where(db.kv.c.key == heartbeat.KEY)).first()
        last_sweep = conn.execute(
            select(func.max(db.runs.c.started_at)).where(db.runs.c.kind == "sweep")
        ).scalar_one_or_none()
    db_ms = round((time.perf_counter() - t0) * 1000, 1)
    budget = {k: v for k, v in llm.budget().items() if k in ("left", "reserve", "resets_at")}
    # degraded: the desk still answers, but something an owner should know about is off
    problems = []
    if last_sweep is None or db.now() - _aware(last_sweep) > timedelta(hours=6):
        problems.append("the scheduled check has not run for over 6 hours")
    if budget["left"] <= budget["reserve"]:
        problems.append("today's free model budget is down to the reserve")
    return {
        "ok": True,
        "degraded": bool(problems),
        "problems": problems,
        "version": __version__,
        "python": platform.python_version(),
        "db_ms": db_ms,
        "uptime_s": round(time.time() - _STARTED, 1),
        "last_check": _iso(last_sweep) if last_sweep else None,
        "watch_started_by_site": (kick[0] or {}).get("at") if kick else None,
        "budget": budget,
        "config": settings().public_status(),
    }


def _agent_status() -> dict[str, dict]:
    since = db.now() - timedelta(minutes=10)
    recent = _rows(
        select(db.events.c.agent, func.max(db.events.c.at).label("at"))
        .where(db.events.c.at >= since)
        .group_by(db.events.c.agent)
    )
    active = {r["agent"] for r in recent}
    # only whether something runs, waits or asks: the status column, not whole runs and approvals
    running = _rows(select(db.runs.c.status).where(db.runs.c.status.in_(["running", "waiting"])))
    waiting = any(r["status"] == "waiting" for r in running)
    pending = _rows(select(db.approvals.c.id).where(db.approvals.c.status == "pending").limit(1))
    out = {}
    for name in AGENTS:
        last = _rows(
            select(db.events.c.text, db.events.c.kind, db.events.c.at)
            .where(
                db.events.c.agent == name,
                db.events.c.kind.in_(["say", "verdict", "plan", "approval", "done", "submit"]),
            )
            .order_by(db.events.c.id.desc())
            .limit(1)
        )
        status = (
            "working"
            if name in active and running and not waiting
            else ("waiting" if name in ("warden", "iris") and pending else "idle")
        )
        out[name] = {
            "name": names.name(name),
            "role": PERSONAS[name].role,
            "status": status,
            "text": (last[0]["text"] if last else "Nothing yet."),
            "kind": last[0]["kind"] if last else None,
            "at": last[0]["at"] if last else None,
        }
    return out


def _model_health(minutes: int = 20) -> dict:
    """How the free models have been answering lately: when most recent calls failed (daily limits,
    overload), the site says so instead of leaving a visitor with an empty run."""
    since = db.now() - timedelta(minutes=minutes)
    E = db.llm_calls.c.error
    with db.tx() as conn:
        total, failed = conn.execute(
            select(func.count(), func.count(sql_case((func.coalesce(E, "") != "", 1)))).where(
                db.llm_calls.c.at >= since, db.llm_calls.c.cached.is_(False)
            )
        ).one()
    failed = failed or 0
    ok = (total or 0) - failed
    return {"ok": ok, "failed": failed, "busy": failed >= 5 and ok < failed * 0.5}


def _posture() -> dict:
    """Confirmed exposures count fully; unchecked version matches count a little (capped), so a flood of
    unchecked alerts reads as work to do, not as an emergency."""
    # the mood only needs how many cases there are of each status, severity and verdict: count them in
    # the database (a few rows) instead of reading every case on every poll
    v = db.cases.c.verdict["status"].as_string().label("v")
    with db.tx() as conn:
        groups = conn.execute(
            select(db.cases.c.status, db.cases.c.severity, v, func.count().label("n")).group_by(
                db.cases.c.status, db.cases.c.severity, v
            )
        ).all()
    every = [
        {"status": s, "severity": sev, "verdict": {"status": vs} if vs else None}
        for s, sev, vs, n in groups
        for _ in range(n)
    ]
    OPEN = {"open", "queued", "analysing", "analysed", "fixing", "fixed_pending_review", "awaiting_approval", "blocked"}
    open_ = [c for c in every if c["status"] in OPEN]
    confirmed = [c for c in open_ if (c.get("verdict") or {}).get("status") == "affected"]
    unchecked = [c for c in open_ if not c.get("verdict")]
    w = {"critical": 25, "high": 10, "moderate": 3, "low": 1}
    load = sum(w.get(c["severity"] or "", 1) for c in confirmed)
    load += min(40, sum(1 for c in unchecked if c["severity"] in ("critical", "high")))
    score = max(0, 100 - load)
    mood = "happy" if score >= 80 else "sad" if score < 60 else "normal"
    sev = Counter(c["severity"] for c in open_ if (c.get("verdict") or {}).get("status") != "not_affected")
    return {
        "score": score,
        "mood": mood,
        "open": len(open_),
        "confirmed": len(confirmed),
        "unchecked": len(unchecked),
        "not_affected": sum(1 for c in every if (c.get("verdict") or {}).get("status") == "not_affected"),
        "by_severity": dict(sev),
    }


ANNOYED_AFTER_DAYS = 10


def _activity() -> dict:
    """When the owner last pushed code themselves (bots excluded), cached for an hour.
    Scout is annoyed when it has been more than ten days: nothing new to watch."""
    from sqlalchemy import insert as sql_insert
    from sqlalchemy import update as sql_update

    with db.tx() as conn:
        row = conn.execute(select(db.kv).where(db.kv.c.key == "activity")).mappings().first()
    cached = row["value"] if row else None
    if cached and time.time() - cached.get("fetched", 0) < 3600:
        return cached
    owner_login = settings().github_owner
    out = {"fetched": time.time(), "last_push_at": None, "repo": None, "days": None}
    try:
        evs = http.get_json(
            "github",
            f"https://api.github.com/users/{owner_login}/events/public",
            params={"per_page": 100},
            headers={"Accept": "application/vnd.github+json"},
            log=False,
        )
        pushes = [
            e
            for e in evs
            if e.get("type") == "PushEvent" and (e.get("actor") or {}).get("login", "").lower() == owner_login.lower()
        ]
        if pushes:
            last = pushes[0]
            at = datetime.fromisoformat(last["created_at"].replace("Z", "+00:00"))
            out |= {
                "last_push_at": last["created_at"],
                "repo": (last.get("repo") or {}).get("name"),
                "days": (datetime.now(UTC) - at).days,
            }
    except http.ToolUnavailable:
        if cached:
            return cached
    with db.tx() as conn:
        if row:
            conn.execute(sql_update(db.kv).where(db.kv.c.key == "activity").values(value=out, updated_at=db.now()))
        else:
            conn.execute(sql_insert(db.kv).values(key="activity", value=out))
    return out


_FLOOR: dict = {"at": 0.0, "body": None}
FLOOR_TTL = 15.0  # seconds: open tabs poll every few seconds; they share one read of the database


@app.middleware("http")
async def _fresh_floor_after_writes(request: Request, call_next):
    """An approval, goal or check changes what the floor shows: the next poll reads it again."""
    response = await call_next(request)
    if request.method in ("POST", "DELETE"):
        _FLOOR["at"] = 0.0
    return response


@app.get("/api/floor")
def floor(request: Request) -> dict:
    if _FLOOR["body"] is None or time.time() - _FLOOR["at"] > FLOOR_TTL:
        _FLOOR["body"] = _floor_body()
        _FLOOR["at"] = time.time()
    return {**_FLOOR["body"], "auto": auto.state(), "owner": is_owner(request)}


def _floor_body() -> dict:
    today = db.now().replace(hour=0, minute=0, second=0, microsecond=0)
    runs_today = _rows(select(db.runs.c.counts).where(db.runs.c.started_at >= today))
    counts: Counter = Counter()
    for r in runs_today:
        counts.update({k: v for k, v in (r["counts"] or {}).items() if isinstance(v, int)})
    last_sweep = _rows(select(db.runs).where(db.runs.c.kind == "sweep").order_by(db.runs.c.started_at.desc()).limit(1))
    # GitHub's schedule is best effort: if the scheduled check is overdue, start it from here
    heartbeat.maybe_kick(last_sweep[0]["started_at"] if last_sweep else None, github.dispatch_workflow)
    return {
        "agents": _agent_status(),
        "posture": _posture(),
        "today": {
            "runs": len(runs_today),
            "model_calls": counts.get("model_calls", 0),
            "cached_calls": counts.get("model_calls_cached", 0),
            "tool_calls": counts.get("tool_calls", 0),
            "github_requests": counts.get("github_requests", 0)
            + counts.get("raw_requests", 0)
            + counts.get("codeload_requests", 0),
            "advisory_lookups": counts.get("osv_requests", 0),
            "tokens_in": counts.get("tokens_in", 0),
            "tokens_out": counts.get("tokens_out", 0),
        },
        "approvals": _rows(
            select(db.approvals).where(db.approvals.c.status == "pending").order_by(db.approvals.c.created_at.desc())
        ),
        "last_sweep": last_sweep[0] if last_sweep else None,
        "kev": priority.kev_status(),
        "budget": {k: v for k, v in llm.budget().items() if k in ("left", "reserve", "resets_at")},
        "models": _model_health(),
        "activity": {
            **(act := _activity()),
            "mood": "annoyed" if (act.get("days") or 0) > ANNOYED_AFTER_DAYS else "happy",
            "annoyed_after_days": ANNOYED_AFTER_DAYS,
        },
        "config": settings().public_status(),
    }


@app.get("/api/events")
def list_events(
    after: int = 0, thread: str | None = None, run: str | None = None, case: str | None = None, limit: int = 200
) -> list[dict]:
    q = select(db.events).where(db.events.c.id > after)
    if thread:
        q = q.where(db.events.c.thread_id == thread)
    if run:
        q = q.where(db.events.c.run_id == run)
    if case:
        q = q.where(db.events.c.case_id == case)
    if after:
        rows = _rows(q.order_by(db.events.c.id).limit(min(limit, 500)))
    else:
        rows = list(reversed(_rows(q.order_by(db.events.c.id.desc()).limit(min(limit, 500)))))
    return _with_run_titles(rows)


def _with_run_titles(rows: list[dict]) -> list[dict]:
    """Each event carries its run's title, so a run whose first events are out of the window still has a name."""
    ids = {r["run_id"] for r in rows if r.get("run_id")}
    if ids:
        with db.tx() as conn:
            titles = dict(conn.execute(select(db.runs.c.id, db.runs.c.title).where(db.runs.c.id.in_(ids))).all())
        for r in rows:
            r["run_title"] = titles.get(r.get("run_id"))
    return rows


@app.get("/api/runs")
def list_runs(limit: int = 30) -> list[dict]:
    return _rows(select(db.runs).order_by(db.runs.c.started_at.desc()).limit(min(limit, 200)))


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict:
    r = _rows(select(db.runs).where(db.runs.c.id == run_id))
    if not r:
        raise HTTPException(404, "No such run.")
    return {
        "run": r[0],
        "events": _rows(select(db.events).where(db.events.c.run_id == run_id).order_by(db.events.c.id)),
        "model_calls": _rows(select(db.llm_calls).where(db.llm_calls.c.run_id == run_id).order_by(db.llm_calls.c.id)),
    }


@app.get("/api/cases")
def list_cases(status: str | None = None, repo: str | None = None, limit: int | None = None) -> list[dict]:
    """The pages' list: light rows (no fix, the verdict's status and justification only), most urgent
    first; limit keeps the first few (the Floor shows eight)."""
    rows = cases.listing(status=status.split(",") if status else None, repos=[repo] if repo else None, light=True)
    if limit is not None:
        rows = rows[: max(0, limit)]
    return json.loads(json.dumps(rows, default=_iso))


@app.get("/api/cases/{case_id}")
def get_case(case_id: str) -> dict:
    c = cases.get(case_id)
    if not c:
        raise HTTPException(404, "No such case.")
    out = json.loads(json.dumps(c, default=_iso))
    out["events"] = _rows(select(db.events).where(db.events.c.case_id == case_id).order_by(db.events.c.id))
    out["approvals"] = _rows(select(db.approvals).where(db.approvals.c.case_id == case_id))
    return out


@app.get("/api/vex")
def vex(repo: str, download: bool = False) -> Response:
    """One repository's exposure as an OpenVEX document."""
    from .. import vex_export

    with db.tx() as conn:
        known = conn.execute(select(db.repos.c.id).where(db.repos.c.id == repo)).first()
    if not known:
        raise HTTPException(404, "unknown repository")
    body = json.dumps(vex_export.document(repo), indent=2, default=str)
    headers = {"Cache-Control": "no-store"}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{repo.split("/")[-1]}.openvex.json"'
    return Response(body, media_type="application/json", headers=headers)


@app.get("/api/repos")
def list_repos() -> list[dict]:
    repos = _rows(select(db.repos))
    # counts per repository, status, severity and verdict: a few rows, not every case
    v = db.cases.c.verdict["status"].as_string().label("v")
    C = db.cases.c
    with db.tx() as conn:
        groups = conn.execute(
            select(C.repo, C.status, C.severity, v, func.count()).group_by(C.repo, C.status, C.severity, v)
        ).all()
    for r in repos:
        mine = [(s, sev, vs, n) for repo, s, sev, vs, n in groups if repo == r["id"]]
        open_ = [g for g in mine if g[0] not in ("gone", "fixed", "not_affected", "pr_open")]
        sev_count: Counter = Counter()
        for _s, sev, vs, n in open_:
            if vs != "not_affected":
                sev_count[sev] += n
        r["open_by_severity"] = dict(sev_count)
        r["not_affected"] = sum(n for _s, _sev, vs, n in mine if vs == "not_affected")
        r["cases"] = sum(n for *_x, n in mine)
    return repos


@app.get("/api/approvals")
def list_approvals(status: str = "pending") -> list[dict]:
    return _rows(select(db.approvals).where(db.approvals.c.status == status).order_by(db.approvals.c.created_at.desc()))


@app.get("/api/threads/{thread_id}")
def get_thread(thread_id: str) -> dict:
    try:
        return runner.state(thread_id)
    except Exception as exc:  # an unknown thread has no checkpoint
        raise HTTPException(404, f"No such thread ({type(exc).__name__}).") from exc


@app.get("/api/threads")
def list_threads(limit: int = 20) -> list[dict]:
    return _rows(
        select(db.runs).where(db.runs.c.thread_id.is_not(None)).order_by(db.runs.c.started_at.desc()).limit(limit)
    )


@app.get("/api/orders")
def get_orders() -> list[dict]:
    return _rows(select(db.orders).order_by(db.orders.c.id.desc()).limit(20))


@app.get("/api/agents/{name}")
def get_agent(name: str) -> dict:
    p = PERSONAS.get(name.lower())
    if not p:
        raise HTTPException(404, "No such agent.")
    calls = _rows(
        select(
            db.llm_calls.c.model,
            func.count().label("n"),
            func.sum(db.llm_calls.c.tokens_in).label("tin"),
            func.sum(db.llm_calls.c.tokens_out).label("tout"),
        )
        .where(db.llm_calls.c.agent == name.lower())
        .group_by(db.llm_calls.c.model)
    )
    recent = _rows(select(db.events).where(db.events.c.agent == name.lower()).order_by(db.events.c.id.desc()).limit(40))
    return {
        "name": names.name(name.lower()),
        "role": p.role,
        "voice": p.voice,
        "duty": p.duty,
        "models": calls,
        "recent": recent,
    }


@app.get("/api/bench")
def bench() -> dict:
    out: dict[str, Any] = {}
    for f in sorted((ROOT / "results").glob("*.json")):
        out[f.stem] = json.loads(f.read_text(encoding="utf-8"))
    return out


# ---------- acting (owner only) ----------


class Goal(BaseModel):
    text: str
    review_plan: bool = True


class Answer(BaseModel):
    answer: dict[str, Any]


def _handoff(result: dict) -> dict:
    """On Vercel the graph stops before heavy work; the GitHub Actions worker continues it."""
    if result.get("status") != "handed_over":
        return result
    if settings().github_token:
        try:
            github.dispatch_workflow("worker.yml", "main", {"thread": result["thread_id"]})
            events.emit(
                "handoff",
                "The work continues in the GitHub Actions worker (it starts within a minute).",
                agent="warden",
            )
            result["worker"] = "dispatched"
            return result
        except http.ToolUnavailable as exc:
            result["worker"] = f"could not start: {exc.detail}"
    # No token: continue here, within this function's time.
    return runner.advance(result["thread_id"])


@app.post("/api/goal", dependencies=[Depends(owner)])
def post_goal(body: Goal) -> dict:
    if not body.text.strip():
        raise HTTPException(400, "Say what you want the desk to do.")
    return _handoff(runner.start_goal(body.text.strip()[:2000], review_plan=body.review_plan))


@app.get("/api/recap")
def get_recap(minutes: int = 60, thread: str | None = None) -> dict:
    """What each agent did in the last `minutes` (or in one thread), in plain words."""
    return json.loads(json.dumps(recap.recap(max(5, min(minutes, 1440)), thread), default=_iso))


FIX_VISITOR_DAILY = 3  # one-click fixes a visitor may start per day (each costs free model quota)
FIX_QUEUE = 3  # advisories a one-click fix analyses


class Fix(BaseModel):
    repo: str
    thread_id: str | None = None


SIMULATED = "Auto mode (simulated): fix "


def _visitor_gate(request: Request, thread_id: str | None) -> str | None:
    """One-click runs (a fix, or a simulated auto-mode run) share the limits: one at a time, and
    visitors get FIX_VISITOR_DAILY a day (free model quota). Returns the thread id to use."""
    with db.tx() as conn:
        fixes = conn.execute(
            select(db.runs.c.thread_id, db.runs.c.status, db.runs.c.started_at).where(
                db.runs.c.kind == "goal",
                db.runs.c.title.like("Fix %") | db.runs.c.title.like(SIMULATED + "%"),
            )
        ).all()
    now = db.now()
    if not is_owner(request) and not llm.visitor_budget_ok():
        raise HTTPException(
            429,
            "Today's free model budget is nearly used; what is left is kept for the scheduled checks. "
            "Try again after 12:00 Dubai time (08:00 UTC), or watch a past run on the Floor.",
        )
    busy = [f for f in fixes if f[1] == "running" and now - _aware(f[2]) < timedelta(minutes=20)]
    if busy:
        raise HTTPException(409, json.dumps({"message": "A fix is already running.", "thread_id": busy[0][0]}))
    if not is_owner(request):
        today = [f for f in fixes if _aware(f[2]) >= now.replace(hour=0, minute=0, second=0, microsecond=0)]
        if len(today) >= FIX_VISITOR_DAILY:
            raise HTTPException(
                429,
                f"Visitors can start {FIX_VISITOR_DAILY} runs a day (free model quota). Watch a past one on the Floor.",
            )
    thread = thread_id if thread_id and re.fullmatch(r"th-[0-9a-f]{10}", thread_id) else None
    if thread:
        with db.tx() as conn:
            if conn.execute(select(db.runs.c.id).where(db.runs.c.thread_id == thread)).first():
                raise HTTPException(409, json.dumps({"message": "That run has already started.", "thread_id": thread}))
    return thread


@app.post("/api/fix")
def post_fix(body: Fix, request: Request) -> dict:
    """One click: the whole team works on one repository. Open to visitors (dry-run, and every
    write still waits for the owner's approval), with a daily limit and one fix at a time."""
    with db.tx() as conn:
        known = [r[0] for r in conn.execute(select(db.repos.c.id).where(db.repos.c.watched.is_(True))).all()]
    match = next((r for r in known if body.repo.lower() in (r.lower(), r.split("/")[-1].lower())), None)
    if not match:
        raise HTTPException(404, "That repository is not one the desk watches.")
    thread = _visitor_gate(request, body.thread_id)
    short = match.split("/")[-1]
    goal = (
        f"Fix {short}: find the critical and high advisories that really affect it and prepare the fixes. "
        "No major upgrades; dev dependencies do not count."
    )
    return _handoff(
        runner.start_goal(goal, review_plan=False, thread_id=thread, queue_max=FIX_QUEUE, keep_orders=False)
    )


def _aware(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)


class TryAuto(BaseModel):
    thread_id: str | None = None


@app.post("/api/auto/try")
def try_auto(body: TryAuto, request: Request) -> dict:
    """Auto mode, for anyone to watch: the team picks the repository itself and works on it with no
    questions and no plan review, exactly as auto mode would. It does not switch auto mode on, runs
    in dry-run, and every write still waits for the owner. Shares the one-click limits."""
    repo = auto.pick()
    if not repo:
        raise HTTPException(409, "Nothing for auto mode to pick: no repository has unchecked critical or high alerts.")
    thread = _visitor_gate(request, body.thread_id)
    goal = auto.goal(repo).replace(auto.PREFIX, SIMULATED, 1)
    return _handoff(
        runner.start_goal(goal, review_plan=False, thread_id=thread, queue_max=FIX_QUEUE, auto=True, keep_orders=False)
    )


@app.get("/api/auto")
def get_auto() -> dict:
    """Whether auto mode is on, and which repository the team would pick next."""
    return {**auto.state(), "next": auto.pick()}


class AutoSwitch(BaseModel):
    on: bool
    thread_id: str | None = None


@app.post("/api/auto", dependencies=[Depends(owner)])
def post_auto(body: AutoSwitch) -> dict:
    """Turn auto mode on or off. Turning it on starts the first run straight away (under the
    given thread id, so the site can open the run's page at once)."""
    st = auto.set_on(body.on)
    events.start_run("note", f"Auto mode turned {'on' if body.on else 'off'}", agent="warden", where=runner.where())
    events.emit(
        "say",
        "Auto mode is on: I pick the next repository myself, without asking first. Anything that would reach GitHub still waits for your yes."
        if body.on
        else "Auto mode is off: I wait for your goals again.",
        agent="warden",
    )
    events.finish_run("done", None)
    if not body.on:
        return st
    repo = auto.pick()
    if not repo:
        return {**st, "started": None, "note": "Nothing to pick: no unchecked critical or high alerts."}
    thread = body.thread_id if body.thread_id and re.fullmatch(r"th-[0-9a-f]{10}", body.thread_id) else None
    out = _handoff(
        runner.start_goal(
            auto.goal(repo), review_plan=False, thread_id=thread, queue_max=FIX_QUEUE, auto=True, keep_orders=False
        )
    )
    return {**st, "started": repo, "run": out}


# ---------- the team room ----------

TALK_COOKIE = "gd_talk"


def _talk_session(request: Request, response: Response) -> tuple[str, bool]:
    """The owner's conversation is one, on any device; each visitor gets a private one of their own."""
    if is_owner(request):
        return "owner", True
    sid = request.cookies.get(TALK_COOKIE, "")
    if not re.fullmatch(r"[0-9a-f]{24}", sid):
        sid = secrets.token_hex(12)
        response.set_cookie(TALK_COOKIE, sid, max_age=30 * 24 * 3600, httponly=True, samesite="lax", secure=True)
    return sid, False


@app.get("/api/talk")
def get_talk(request: Request, response: Response) -> dict:
    sid, owner_ = _talk_session(request, response)
    waiting = [
        {
            **{k: a.get(k) for k in ("id", "kind", "title", "case_id", "thread_id")},
            "created_at": _iso(a.get("created_at")),
            "body": ((a.get("request") or {}).get("review") or {}).get("body"),
            "discussion": talk.discussion(a, generate=False),
        }
        for a in talk._pending()
    ]
    messages = [
        {"role": m["role"], "agent": m["agent"], "text": m["text"], "at": _iso(m["at"])} for m in talk.history(sid)
    ]
    return {"owner": owner_, "waiting": waiting, "messages": messages}


@app.get("/api/memory")
def get_memory() -> list[dict]:
    """What the team remembers from Uzair (anyone can read it; only he can change it)."""
    return [
        {"id": m["id"], "text": m["text"], "source": m["source"], "at": _iso(m["created_at"])} for m in memory.listing()
    ]


@app.delete("/api/memory/{memory_id}", dependencies=[Depends(owner)])
def delete_memory(memory_id: int) -> dict:
    if not memory.forget(memory_id):
        raise HTTPException(404, "No such memory.")
    return {"forgotten": memory_id}


@app.post("/api/talk/discuss/{approval_id}")
def post_discuss(approval_id: str) -> dict:
    a = next((x for x in talk._pending() if x["id"] == approval_id), None)
    if not a:
        raise HTTPException(404, "Nothing like that is waiting.")
    return talk.discussion(a) or {}


class Say(BaseModel):
    message: str


@app.post("/api/talk")
def post_talk(body: Say, request: Request, response: Response) -> dict:
    sid, owner_ = _talk_session(request, response)
    msg = body.message.strip()[:1500]
    if not msg:
        raise HTTPException(400, "Say something first.")
    if not owner_ and (limit := talk.over_limit(sid)):
        raise HTTPException(429, limit)
    talk.save(sid, owner_, "user", None, msg)
    ans = talk.reply(sid, owner_, msg)
    done = _talk_act(ans) if owner_ and ans.get("action") not in (None, "none") else None
    text = ans["text"] + (f"\n\n{done}" if done else "")
    talk.save(sid, owner_, "agent", "warden", text, {"action": ans.get("action")})
    return {"text": text, "action": ans.get("action"), "done": done}


def _talk_act(ans: dict) -> str | None:
    """Carry out what the owner asked for in the team room (only ever called for the owner)."""
    act = ans.get("action")
    if act in ("approve", "reject"):
        a = next((x for x in talk._pending() if x["id"] == ans.get("approval_id")), None)
        if not a:
            return "I couldn't find that one waiting any more; it may already be answered."
        answer = (
            {"type": "approve"}
            if act == "approve"
            else {
                "type": "reject",
                "feedback": ans.get("reason") or "no reason given",
                "remember": bool(ans.get("remember")),
            }
        )
        _handoff(runner.resume(a["thread_id"], answer))
        if act == "approve":
            return "Done: Iris is carrying it out. You can follow it on the Floor."
        return "Done: Iris has set it aside" + (", and the team will remember why." if ans.get("remember") else ".")
    if act in ("auto_on", "auto_off"):
        auto.set_on(act == "auto_on")
        return f"Auto mode is now {'on' if act == 'auto_on' else 'off'}."
    if act == "remember" and ans.get("memory"):
        m = memory.add(ans["memory"], f"Talk, {db.now().date().isoformat()}")
        return "Saved to what the team remembers." if m["new"] else "The team already remembers that."
    if act == "forget" and ans.get("memory_id"):
        return "Forgotten." if memory.forget(int(ans["memory_id"])) else "I couldn't find that memory."
    if act == "goal" and ans.get("goal"):
        _handoff(runner.start_goal(ans["goal"][:2000]))
        return "Warden has taken it on; follow it on the Floor."
    return None


@app.post("/api/threads/{thread_id}/resume", dependencies=[Depends(owner)])
def post_resume(thread_id: str, body: Answer) -> dict:
    return _handoff(runner.resume(thread_id, body.answer))


@app.post("/api/check", dependencies=[Depends(owner)])
def post_check() -> dict:
    if settings().github_token:
        # a second press within two minutes does not start a second check
        if not heartbeat.claim("check_now", timedelta(minutes=2)):
            return {"status": "already started"}
        github.dispatch_workflow("watch.yml", "main", {})
        return {"status": "dispatched"}
    events.start_run("sweep", "Check now", agent="scout", where=runner.where())
    r = cases.sweep()
    events.finish_run(
        "done",
        f"Checked {r.checked} repositories ({r.unchanged} unchanged): {len(r.new_cases)} new cases, {r.open_cases} open.",
    )
    return {"status": "done", "checked": r.checked, "new_cases": len(r.new_cases)}
