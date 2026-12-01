"""One HTTP client for every tool: timeouts, a couple of polite retries, conditional
requests, a log line per call, and switches that make a named service fail on purpose
(used by the evaluation to show how the agents cope with a tool going down)."""

from __future__ import annotations

import time
from typing import Any

import httpx

from .. import events
from ..config import settings

USER_AGENT = "guard-desk/0.1 (+https://github.com/f20230125-sudo/guard-desk)"
_client: httpx.Client | None = None


class ToolUnavailable(RuntimeError):
    """A service did not answer usefully. The message is safe to show to an agent."""

    def __init__(self, service: str, detail: str):
        super().__init__(f"{service} unavailable: {detail}")
        self.service = service
        self.detail = detail


def client() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(
            timeout=httpx.Timeout(20.0, connect=10.0),
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )
    return _client


def set_client(c: httpx.Client | None) -> None:
    """Tests swap in a client with a mock transport."""
    global _client
    _client = c


def request(
    service: str,
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    json: Any = None,
    headers: dict[str, str] | None = None,
    etag: str | None = None,
    retries: int = 2,
    ok: tuple[int, ...] = (200,),
    log: bool = True,
) -> httpx.Response:
    """Send a request; return the response when its status is in `ok` (or 304 when an
    ETag was given). Anything else after the retries becomes `ToolUnavailable`."""
    if f"{service}_down" in settings().faults:
        events.count(f"{service}_requests")
        if log:
            events.emit(
                "tool",
                f"{service}: {method} {short(url)} failed (fault injected)",
                data={"service": service, "fault": True},
            )
        raise ToolUnavailable(service, "fault injected for testing")
    hdrs = dict(headers or {})
    # GitHub's REST API allows 60 requests an hour without a token and 5,000 with one. Every call to
    # api.github.com carries the token (and only those calls: it is never sent to another host).
    if url.startswith("https://api.github.com/") and "Authorization" not in hdrs and settings().github_token:
        hdrs["Authorization"] = f"Bearer {settings().github_token}"
    if etag:
        hdrs["If-None-Match"] = etag
    last_error = ""
    for attempt in range(retries + 1):
        t0 = time.perf_counter()
        try:
            resp = client().request(method, url, params=params, json=json, headers=hdrs)
        except httpx.HTTPError as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            resp = None
        ms = round((time.perf_counter() - t0) * 1000)
        events.count(f"{service}_requests")
        if resp is not None:
            if log:
                events.emit(
                    "tool",
                    f"{service}: {method} {short(url)} {resp.status_code}",
                    data={"service": service, "status": resp.status_code, "ms": ms},
                )
            if resp.status_code in ok or (etag and resp.status_code == 304):
                return resp
            last_error = f"HTTP {resp.status_code}"
            if resp.status_code not in (429, 500, 502, 503, 504):
                break
            wait = float(resp.headers.get("Retry-After", "0") or 0)
            if wait > 20:  # a long wait is a real limit, not a blip
                break
        if attempt < retries:
            time.sleep(min(2.0 * (attempt + 1), 6.0))
    raise ToolUnavailable(service, last_error or "no response")


def get_json(service: str, url: str, **kw: Any) -> Any:
    return request(service, "GET", url, **kw).json()


def short(url: str) -> str:
    """URL without the scheme and query, trimmed, for log lines."""
    s = url.split("://", 1)[-1].split("?", 1)[0]
    return s if len(s) <= 90 else s[:87] + "..."
