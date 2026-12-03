"""The model layer: which model each agent uses, falling back across free models when one
is out of quota or busy, a response cache (so a recorded run can be replayed without
spending quota), and a log line plus a usage row for every call.

Free limits on this project (AI Studio, read 30 Nov 2026), per model:
- gemini-3.5-flash-lite, gemini-3.1-flash-lite: 15 requests a minute, 500 a day
- gemini-3.8-flash, 3.7, 3.6, 3.5, 4-hydrogen ...: 5 a minute, 20 a day each
- gemma-4-31b-it, gemma-4-26b-a4b-it: 30 a minute, 14,400 a day (16K input tokens a minute)
- Groq (gpt-oss-120b, qwen3.8-27b): 30 a minute, 1,000 a day, 8K tokens a minute
A model that answers 429 or 503 is benched for a while and the next one is tried.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from sqlalchemy import insert

from . import db, events
from .config import LOCAL, settings

# Ordered by preference within each tier. "smart" goes first to a strong model with a
# small daily allowance, then to the high-volume ones.
TIERS: dict[str, list[tuple[str, str]]] = {
    "smart": [
        ("gemini", "gemini-3.8-flash"),
        ("gemini", "gemini-3.7-flash"),
        ("gemini", "gemini-3.6-flash"),
        ("gemini", "gemini-3-flash-preview"),
        ("gemini", "gemini-3.5-flash-lite"),
        ("groq", "openai/gpt-oss-120b"),
        ("gemini", "gemini-3.1-flash-lite"),
        ("gemini", "gemma-4-31b-it"),
    ],
    "fast": [
        ("gemini", "gemini-3.5-flash-lite"),
        ("gemini", "gemini-3.1-flash-lite"),
        # each free-tier model has its own daily limit, so this adds capacity when the first two are spent
        ("gemini", "gemini-3-flash-preview"),
        ("groq", "openai/gpt-oss-120b"),
        ("gemini", "gemma-4-31b-it"),
        ("groq", "qwen/qwen3.8-27b"),
        ("gemini", "gemma-4-26b-a4b-it"),
    ],
    "bulk": [
        ("gemini", "gemma-4-31b-it"),
        ("gemini", "gemma-4-26b-a4b-it"),
        ("gemini", "gemini-3.1-flash-lite"),
        ("gemini", "gemini-3.5-flash-lite"),
        ("groq", "openai/gpt-oss-120b"),
    ],
}
AGENT_TIER = {
    "warden": "smart",
    "vera": "fast",
    "scout": "fast",
    "mend": "fast",
    "iris": "fast",
    "judge": "fast",
    "user": "fast",
}

_benched: dict[str, float] = {}  # "provider:model" -> time it may be tried again
CACHE_DB = LOCAL / "cache" / "llm.sqlite"


def _available(provider: str) -> bool:
    s = settings()
    return {
        "gemini": bool(s.google_api_key),
        "groq": bool(s.groq_api_key),
        "openrouter": bool(s.openrouter_api_key),
    }.get(provider, False)


def _only() -> tuple[str, str] | None:
    """GUARD_ONLY_MODEL=provider:model pins every call to one model (a benchmark compares versions of
    the agent, so it must not compare models by accident); no fallback, it waits or stops instead."""
    v = os.environ.get("GUARD_ONLY_MODEL", "").strip()
    if ":" not in v:
        return None
    p, m = v.split(":", 1)
    return p, m


def candidates(tier: str) -> list[tuple[str, str]]:
    s = settings()
    only = _only()
    chain = [only] if only else list(TIERS.get(tier, TIERS["fast"]))
    if s.openrouter_api_key and not only:
        chain.append(("openrouter", s.openrouter_model))
    now = time.time()
    return [(p, m) for p, m in chain if _available(p) and _benched.get(f"{p}:{m}", 0) <= now]


def soonest_free(tier: str) -> float:
    """When the first benched model of the tier may be tried again (0 if none is benched)."""
    only = _only()
    chain = [(p, m) for p, m in ([only] if only else TIERS.get(tier, TIERS["fast"])) if _available(p)]
    times = [_benched.get(f"{p}:{m}", 0) for p, m in chain]
    return min(times) if times else 0


def make(provider: str, model: str, *, temperature: float = 0.0, max_tokens: int = 4096) -> BaseChatModel:
    s = settings()
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        kwargs: dict[str, Any] = {
            "model": model,
            "google_api_key": s.google_api_key,
            "max_retries": 0,
            "timeout": 120,
            "max_output_tokens": max_tokens,
        }
        if model.startswith("gemini-3") or model.startswith("gemini-4"):
            kwargs["reasoning_effort"] = "low"  # default thinking made a 3-call loop take 337 s
        else:
            kwargs["temperature"] = temperature
        return ChatGoogleGenerativeAI(**kwargs)
    if provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(
            model=model,
            api_key=s.groq_api_key,
            temperature=temperature,
            max_retries=0,
            timeout=90,
            max_tokens=max_tokens,
        )
    if provider == "openrouter":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=model,
            api_key=s.openrouter_api_key,
            base_url="https://openrouter.ai/api/v1",
            temperature=temperature,
            max_retries=0,
            timeout=90,
            max_tokens=max_tokens,
        )
    raise ValueError(provider)


def daily_spent(tier: str = "fast", now: float | None = None) -> bool:
    """True when the tier's main Gemini models (the ones a run leans on) have all hit their daily
    limit since the last reset (08:00 UTC). A new process (a GitHub job) cannot see the in-memory
    bench, so this reads the recorded calls instead. Used to hold unattended runs until the reset
    rather than start one that can only fail."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    main = [m for p, m in TIERS.get(tier, TIERS["fast"]) if p == "gemini" and "gemma" not in m][:3]
    if not main or not _available("gemini"):
        return False
    t = datetime.fromtimestamp(now if now is not None else time.time(), UTC)
    reset = t.replace(hour=8, minute=0, second=0, microsecond=0)
    if t < reset:
        reset -= timedelta(days=1)
    with db.tx() as conn:
        rows = conn.execute(
            select(db.llm_calls.c.model, db.llm_calls.c.error, db.llm_calls.c.at).where(
                db.llm_calls.c.at >= reset, db.llm_calls.c.model.in_(main), db.llm_calls.c.cached.is_(False)
            )
        ).all()
    last_ok: dict[str, datetime] = {}
    last_daily: dict[str, datetime] = {}
    for model, error, at in rows:
        at = at if at.tzinfo else at.replace(tzinfo=UTC)
        daily = bool(error) and ("PerDay" in error or "per day" in error.lower())
        book = last_daily if daily else last_ok if not error else None
        if book is not None and (model not in book or at > book[model]):
            book[model] = at
    return all(m in last_daily and last_daily[m] >= last_ok.get(m, last_daily[m]) for m in main)


DAILY_LIMIT = int(os.environ.get("GUARD_DAILY_LIMIT", "500"))  # free tier: requests a day per Gemini model
RESERVE = int(os.environ.get("GUARD_RESERVE", "80"))  # calls kept for the scheduled watch


def budget(tier: str = "fast", now: float | None = None) -> dict:
    """Today's free model budget (since the 08:00 UTC reset), from the recorded calls: per main Gemini
    model, calls used and left; a model that answered "daily limit" after its last success counts as
    spent (other users of the same key, like a local benchmark, are not in this database)."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    main = [m for p, m in TIERS.get(tier, TIERS["fast"]) if p == "gemini" and "gemma" not in m][:3]
    t = datetime.fromtimestamp(now if now is not None else time.time(), UTC)
    reset = t.replace(hour=8, minute=0, second=0, microsecond=0)
    if t < reset:
        reset -= timedelta(days=1)
    with db.tx() as conn:
        rows = conn.execute(
            select(db.llm_calls.c.model, db.llm_calls.c.error, db.llm_calls.c.at).where(
                db.llm_calls.c.at >= reset, db.llm_calls.c.model.in_(main), db.llm_calls.c.cached.is_(False)
            )
        ).all()
    models: dict[str, dict] = {m: {"used": 0, "spent": False, "_ok": None, "_daily": None} for m in main}
    for model, error, at in rows:
        at = at if at.tzinfo else at.replace(tzinfo=UTC)
        m = models[model]
        daily = bool(error) and ("PerDay" in error or "per day" in error.lower())
        if daily:
            m["_daily"] = max(m["_daily"] or at, at)
        elif not error or "429" not in error:
            m["used"] += 1
            if not error:
                m["_ok"] = max(m["_ok"] or at, at)
    left_total = 0
    for m in models.values():
        m["spent"] = bool(m["_daily"]) and (m["_ok"] is None or m["_daily"] >= m["_ok"])
        m["limit"] = DAILY_LIMIT
        m["left"] = 0 if m["spent"] else max(0, DAILY_LIMIT - m["used"])
        left_total += m["left"]
        del m["_ok"], m["_daily"]
    next_reset = reset + timedelta(days=1)
    return {"models": models, "left": left_total, "reserve": RESERVE, "resets_at": next_reset.isoformat()}


def visitor_budget_ok(cost: int = 60) -> bool:
    """A run a visitor starts may spend only what is beyond the watch's reserve."""
    return budget()["left"] >= RESERVE + cost


def bench(provider: str, model: str, seconds: float) -> None:
    _benched[f"{provider}:{model}"] = time.time() + seconds


def is_quota_error(exc: Exception) -> tuple[bool, float]:
    """(should fall back, how long to bench the model)."""
    text = f"{type(exc).__name__} {exc}"
    if "429" in text or "RESOURCE_EXHAUSTED" in text or "rate limit" in text.lower() or "quota" in text.lower():
        daily = "PerDay" in text or "per day" in text.lower() or "requests_per_day" in text
        return True, 6 * 3600 if daily else 65
    if "503" in text or "UNAVAILABLE" in text or "overloaded" in text.lower() or "high demand" in text.lower():
        return True, 120
    if (
        "500" in text
        or "INTERNAL" in text
        or "Timeout" in text
        or "timed out" in text.lower()
        or "ConnectError" in text
    ):
        return True, 30
    if "thought_signature" in text or "thought signature" in text.lower():
        return True, 600
    if "tool_use_failed" in text or "Failed to call a function" in text:  # Groq's own tool-format error
        return True, 15
    if any(
        s in text
        for s in (
            "504",
            "DEADLINE_EXCEEDED",
            "502",
            "Bad Gateway",
            "APIConnectionError",
            "RemoteProtocolError",
            "ReadTimeout",
        )
    ):
        return True, 45
    # Any other error raised by a provider's client: try the next model rather than end the run.
    if any(
        s in type(exc).__module__
        for s in ("google", "groq", "openai", "httpx", "langchain_google_genai", "langchain_groq", "langchain_openai")
    ):
        return True, 30
    return False, 0


def text_of(msg: BaseMessage) -> str:
    """Plain text of a model reply. Gemini 3 returns content as a list of parts with signatures."""
    c = msg.content
    if isinstance(c, str):
        return c
    out = []
    for part in c or []:
        if isinstance(part, str):
            out.append(part)
        elif isinstance(part, dict) and part.get("type") == "text":
            out.append(part.get("text", ""))
    return "".join(out)


def usage_of(msg: BaseMessage) -> tuple[int, int]:
    u = getattr(msg, "usage_metadata", None) or {}
    return int(u.get("input_tokens", 0) or 0), int(u.get("output_tokens", 0) or 0)


def record(
    agent: str,
    provider: str,
    model: str,
    ms: int,
    tokens: tuple[int, int],
    *,
    cached: bool = False,
    error: str | None = None,
) -> None:
    ctx = events.current()
    with db.tx() as conn:
        conn.execute(
            insert(db.llm_calls).values(
                run_id=ctx.run_id if ctx else None,
                agent=agent,
                provider=provider,
                model=model,
                tokens_in=tokens[0],
                tokens_out=tokens[1],
                ms=ms,
                cached=cached,
                error=error,
            )
        )
    events.count("model_calls" if not cached else "model_calls_cached")
    events.count("tokens_in", tokens[0])
    events.count("tokens_out", tokens[1])


# ---------- a cache keyed by the exact request ----------


def _cache_conn():
    import sqlite3

    CACHE_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CACHE_DB)
    conn.execute("create table if not exists calls (key text primary key, reply text, model text, at real)")
    return conn


def cache_key(agent: str, messages: list[BaseMessage], tools: list[dict] | None, schema: str | None) -> str:
    body = json.dumps(
        [
            agent,
            [m.model_dump(include={"type", "content", "tool_calls", "tool_call_id"}) for m in messages],
            tools,
            schema,
        ],
        default=str,
        sort_keys=True,
    )
    return hashlib.sha256(body.encode()).hexdigest()


def cache_get(key: str) -> tuple[AIMessage, str] | None:
    try:
        with _cache_conn() as conn:
            row = conn.execute("select reply, model from calls where key=?", (key,)).fetchone()
    except Exception:
        return None
    if not row:
        return None
    data = json.loads(row[0])
    return AIMessage(content=data.get("content", ""), tool_calls=data.get("tool_calls", []), usage_metadata=None), row[
        1
    ]


def cache_put(key: str, msg: AIMessage, model: str) -> None:
    try:
        with _cache_conn() as conn:
            conn.execute(
                "insert or replace into calls values (?,?,?,?)",
                (
                    key,
                    json.dumps(
                        {"content": text_of(msg), "tool_calls": [dict(tc) for tc in (msg.tool_calls or [])]},
                        default=str,
                    ),
                    model,
                    time.time(),
                ),
            )
    except Exception:
        pass


@dataclass
class Reply:
    message: AIMessage
    provider: str
    model: str
    cached: bool


class NoModelAvailable(RuntimeError):
    pass


def plain_reason(error: str) -> str:
    """A model failure in a few words for the log; the raw error stays in llm_calls."""
    e = error.lower()
    if "503" in e or "unavailable" in e or "high demand" in e or "overloaded" in e:
        return "busy at the provider"
    if "413" in e or "too large" in e or "request_too_large" in e:
        return "the request was too large for it"
    if "per minute" in e or "perminute" in e or "rate_limit" in e or "tpm" in e or "rpm" in e:
        return "at its per-minute limit"
    if "429" in e or "resource_exhausted" in e or "quota" in e:
        return "out of today's quota"
    if "timeout" in e or "timed out" in e:
        return "timed out"
    return "returned an error"


def _summary(reasons: list[str]) -> str:
    counts: dict[str, int] = {}
    for r in reasons:
        counts[r] = counts.get(r, 0) + 1
    parts = [f"{n} {r}" for r, n in sorted(counts.items(), key=lambda kv: -kv[1])]
    return f"all {len(reasons)} model attempts failed ({', '.join(parts)})" if reasons else "no model was free"


def _call(provider: str, model: str, messages: list, tools: list | None):
    """One request. Groq rejects a reply that names a tool not in the request (open models do this
    now and then); that is a sampling slip, not an outage, so it gets one more try, a little warmer."""
    for attempt in range(2):
        llm = make(provider, model, temperature=0.0 if attempt == 0 else 0.4)
        bound = llm.bind_tools(tools) if tools else llm
        try:
            return bound.invoke(messages)
        except Exception as exc:
            if attempt == 0 and "tool call validation failed" in str(exc).lower():
                continue
            raise
    raise AssertionError("unreachable")


def budget_left() -> bool:
    """Whether this run may still call a model (the per-run budget in settings)."""
    ctx = events.current()
    return not (ctx and ctx.counts.get("model_calls", 0) >= settings().max_llm_calls)


def invoke(
    agent: str,
    messages: list[BaseMessage],
    *,
    tools: list | None = None,
    tier: str | None = None,
    use_cache: bool = True,
) -> Reply:
    """One model turn for `agent`, falling back across the tier until one answers."""
    from langchain_core.utils.function_calling import convert_to_openai_tool

    tool_specs = [convert_to_openai_tool(t) for t in tools] if tools else None
    key = cache_key(agent, messages, tool_specs, None)
    if use_cache:
        hit = cache_get(key)
        only = _only()
        if hit and only and hit[1] != only[1]:
            hit = None  # a pinned run reuses only answers its own model gave
        if hit:
            record(agent, "cache", hit[1], 0, (0, 0), cached=True)
            return Reply(hit[0], "cache", hit[1], True)
    if settings().replay_only:
        raise NoModelAvailable("replay-only mode and this step was never recorded")
    if not budget_left():
        raise NoModelAvailable(f"this run reached its budget of {settings().max_llm_calls} model calls")
    tier = tier or AGENT_TIER.get(agent, "fast")
    errors = []
    waits = 0
    # How long one call may wait for busy models: short when someone is watching, longer for the
    # benchmark and the worker (GUARD_PATIENCE seconds per wait, up to three waits).
    patience = float(os.environ.get("GUARD_PATIENCE") or 75)
    while True:
        for provider, model in candidates(tier):
            if f"{provider}_429" in settings().faults:
                # Skipped, not benched: an injected fault must not outlive the run that asked for it.
                errors.append(f"{model}: fault injected (429)")
                events.emit(
                    "model",
                    f"{model} refused (fault injected: quota). Trying the next model.",
                    agent=agent,
                    data={"fault": True},
                )
                continue
            t0 = time.perf_counter()
            try:
                msg = _call(provider, model, messages, tools)
            except Exception as exc:  # decide whether to fall back
                fall, wait = is_quota_error(exc)
                ms = round((time.perf_counter() - t0) * 1000)
                record(agent, provider, model, ms, (0, 0), error=str(exc)[:500])
                if not fall:
                    raise
                bench(provider, model, wait)
                errors.append(plain_reason(str(exc)))
                events.emit(
                    "model",
                    f"{model} is {plain_reason(str(exc))}. Trying the next model.",
                    agent=agent,
                    data={"model": model, "error": True, "detail": str(exc)[:200]},
                )
                continue
            ms = round((time.perf_counter() - t0) * 1000)
            tokens = usage_of(msg)
            record(agent, provider, model, ms, tokens)
            events.emit(
                "model",
                f"{model}: {tokens[0]} tokens in, {tokens[1]} out, {ms / 1000:.1f} s",
                agent=agent,
                data={"model": model, "provider": provider, "ms": ms, "tokens": tokens},
            )
            if use_cache:
                cache_put(key, msg, model)
            return Reply(msg, provider, model, False)
        # Every model refused. If they are only resting for a per-minute limit, wait once.
        wait = soonest_free(tier) - time.time()
        if waits >= (3 if patience > 75 else 1) or not (0 < wait <= patience) or not budget_left():
            break
        waits += 1
        events.emit("model", f"Every model is at its per-minute limit; waiting {wait:.0f} s.", agent=agent)
        time.sleep(wait + 1)
    raise NoModelAvailable(_summary(errors))
