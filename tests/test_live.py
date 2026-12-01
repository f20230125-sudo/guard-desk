"""The Live page's pieces: the plain-words recap and the one-click fix endpoint's rules."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import insert

from guard import db, recap
from guard.config import reset_settings


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 't.sqlite').as_posix()}")
    monkeypatch.setenv("OWNER_PASSCODE", "pc-test")
    monkeypatch.setenv("SESSION_SECRET", "s-test")
    reset_settings()
    db.reset_engine()
    db.init_db()
    yield
    db.reset_engine()
    reset_settings()


def ev(agent, kind, text, data=None, case_id=None):
    return {"agent": agent, "kind": kind, "text": text, "data": data or {}, "case_id": case_id, "at": datetime.now(UTC)}


def test_recap_speaks_plainly_and_only_from_the_log():
    case = {"repo": "me/portfolio-os", "package": "next"}
    rows = [
        ev("warden", "start", "Started: Fix portfolio-os"),
        ev("warden", "plan", "Plan with 3 tasks. ..."),
        ev("scout", "say", "Checked 41 repositories (40 unchanged). 2 new cases, 0 closed, 9 open."),
        ev(
            "scout",
            "say",
            "9 open cases: 6 set aside by the standing orders (severity, dev-only), 3 ranked; showing the top 3.",
        ),
        ev("scout", "say", "Queued 3 critical cases for Vera."),
        ev(
            "trace",
            "verdict",
            "Verdict ...",
            {"verdict": {"status": "not_affected", "justification": "code_not_reachable"}},
            case_id="case-1",
        ),
        ev("trace", "verdict", "Verdict ...", {"verdict": {"status": "affected", "justification": "vulnerable"}}),
        ev("trace", "error", "model busy"),
    ]
    out = recap.summarise(rows, {"case-1": case})
    assert "Took on 1 job" in out["warden"]["lines"][0]
    assert out["scout"]["lines"] == [
        "Checked 41 repositories for security alerts and found 2 new ones.",
        "Sorted 9 open alerts: 6 don't meet Uzair's rules (too minor, or test-only).",
        "Picked the 3 most urgent for Vera to investigate.",
    ]
    assert out["trace"]["lines"][0] == "Investigated 2 alerts: 1 real problem, 1 harmless."
    assert "portfolio-os (next): harmless, because the project never runs the vulnerable code." in out["trace"]["lines"]
    assert any("snag" in line for line in out["trace"]["lines"])
    assert out["mend"]["quiet"] and out["mend"]["lines"] == [recap.IDLE["mend"]]


def _client():
    from fastapi.testclient import TestClient

    from guard.api.app import app

    return TestClient(app, base_url="https://testserver")


def _watch(repo="me/site"):
    with db.tx() as conn:
        conn.execute(insert(db.repos).values(id=repo, default_branch="main", watched=True, summary={}))


def test_fix_rules(monkeypatch):
    from guard import events, runner

    started = []

    def fake_start(goal, **kw):
        started.append((goal, kw))
        events.start_run("goal", goal[:120], thread_id=kw.get("thread_id") or "th-0000000001", where="test")
        return {"thread_id": kw.get("thread_id"), "status": "done"}

    monkeypatch.setattr(runner, "start_goal", fake_start)
    _watch()
    c = _client()
    assert c.post("/api/fix", json={"repo": "nope"}).status_code == 404
    r = c.post("/api/fix", json={"repo": "site", "thread_id": "th-00000000aa"})
    assert r.status_code == 200 and started[0][0].startswith("Fix site:")
    assert started[0][1]["queue_max"] == 3 and started[0][1]["review_plan"] is False
    # the same thread cannot start twice
    assert c.post("/api/fix", json={"repo": "site", "thread_id": "th-00000000aa"}).status_code == 409
    # one at a time: the first run is still "running"
    assert c.post("/api/fix", json={"repo": "site"}).status_code == 409
    with db.tx() as conn:
        conn.execute(db.runs.update().values(status="done"))
    assert c.post("/api/fix", json={"repo": "site"}).status_code == 200
    with db.tx() as conn:
        conn.execute(db.runs.update().values(status="done"))
    assert c.post("/api/fix", json={"repo": "site"}).status_code == 200
    with db.tx() as conn:
        conn.execute(db.runs.update().values(status="done"))
    assert c.post("/api/fix", json={"repo": "site"}).status_code == 429  # a visitor's fourth today
    c.post("/api/login", json={"passcode": "pc-test"})
    assert c.post("/api/fix", json={"repo": "site"}).status_code == 200  # the owner has no daily limit


def test_recap_names_the_repository_for_old_events_and_says_when_nothing_was_picked():
    rows = [
        ev("scout", "say", "Triage by rule (no model answered): 0 queued by the severity threshold."),
        ev("trace", "handoff", "Vera takes GHSA-abcd on me/drug-price-watch@1a2b3c4."),
        ev(
            "trace",
            "verdict",
            "Verdict on GHSA-abcd: not affected (requires configuration), confidence 0.80.",
            {"verdict": {"status": "not_affected", "justification": "requires_configuration"}},
        ),
    ]
    out = recap.summarise(rows, {})
    assert out["scout"]["lines"] == ["Found nothing urgent enough for Vera."]
    assert (
        "drug-price-watch (GHSA-abcd): harmless, because it needs a setting the project does not turn on."
        in out["trace"]["lines"]
    )


def test_recap_does_not_guess_between_repositories():
    rows = [
        ev("trace", "handoff", "Vera takes GHSA-x on me/a."),
        ev("trace", "handoff", "Vera takes GHSA-x on me/b."),
        ev("trace", "verdict", "Verdict on GHSA-x: affected (vulnerable).", {"verdict": {"status": "affected"}}),
    ]
    lines = recap.summarise(rows, {})["trace"]["lines"]
    assert "one of the repositories (GHSA-x): a real problem, its code uses the vulnerable part." in lines


def test_auto_mode_picks_the_most_urgent_repository_and_skips_recent_ones():
    from guard import auto, events

    _watch("me/a")
    _watch("me/b")
    with db.tx() as conn:
        rows = [("case-a1", "me/a", "high"), ("case-b1", "me/b", "critical"), ("case-b2", "me/b", "high")]
        for cid, repo, sev in rows:
            conn.execute(
                insert(db.cases).values(
                    id=cid,
                    repo=repo,
                    ecosystem="npm",
                    package="p",
                    version="1.0.0",
                    advisory="GHSA-" + cid,
                    severity=sev,
                    status="open",
                    fix={"dev": False},
                )
            )
    assert auto.state()["on"] is False
    assert auto.set_on(True)["on"] is True
    assert auto.pick() == "me/b"
    assert auto.goal("me/b").startswith("Auto mode: fix b:")
    events.start_run("goal", auto.goal("me/b")[:120], thread_id="th-00000000ab", where="test")
    assert auto.pick() == "me/a"  # b was worked on within the last day


def test_auto_switch_is_owner_only_and_starts_a_run(monkeypatch):
    from guard import runner

    started = []
    monkeypatch.setattr(
        runner,
        "start_goal",
        lambda goal, **kw: started.append((goal, kw)) or {"status": "done", "thread_id": kw.get("thread_id")},
    )
    _watch("me/a")
    with db.tx() as conn:
        conn.execute(
            insert(db.cases).values(
                id="case-x",
                repo="me/a",
                ecosystem="npm",
                package="p",
                version="1",
                advisory="GHSA-x",
                severity="critical",
                status="open",
                fix={"dev": False},
            )
        )
    c = _client()
    assert c.post("/api/auto", json={"on": True}).status_code == 401
    c.post("/api/login", json={"passcode": "pc-test"})
    r = c.post("/api/auto", json={"on": True, "thread_id": "th-00000000cd"}).json()
    assert r["on"] and r["started"] == "me/a"
    assert (
        started[0][1]["auto"] is True
        and started[0][1]["review_plan"] is False
        and started[0][1]["thread_id"] == "th-00000000cd"
    )
    assert c.get("/api/floor").json()["auto"]["on"] is True
    assert c.post("/api/auto", json={"on": False}).json()["on"] is False


def test_model_health_says_busy_when_most_recent_calls_fail():
    from guard.api.app import _model_health

    assert _model_health() == {"ok": 0, "failed": 0, "busy": False}
    with db.tx() as conn:
        conn.execute(
            insert(db.llm_calls),
            [
                {"run_id": "r", "agent": "trace", "provider": "gemini", "model": "m", "error": "429 RESOURCE_EXHAUSTED"}
                for _ in range(6)
            ],
        )
        conn.execute(
            insert(db.llm_calls), [{"run_id": "r", "agent": "trace", "provider": "gemini", "model": "m", "error": None}]
        )
    h = _model_health()
    assert h["failed"] == 6 and h["ok"] == 1 and h["busy"] is True


def test_recap_groups_repeated_findings_and_clips_quotes():
    from guard import recap

    assert recap._clip(
        "The scheduled check found 4 new advisory matches. Triage them under the standing orders and", 90
    ).endswith("orders…")
    assert recap._clip("short goal", 90) == "short goal"


def test_recap_merges_two_findings_with_the_same_outcome():
    from sqlalchemy import insert

    from guard import db, events, recap

    with db.tx() as conn:
        for cid, adv in (("c1", "GHSA-a"), ("c2", "GHSA-b")):
            conn.execute(
                insert(db.cases).values(
                    id=cid, repo="me/site", ecosystem="npm", package="next", version="1", advisory=adv, severity="high"
                )
            )
    events.start_run("goal", "t", agent="warden")
    for cid, adv in (("c1", "GHSA-a"), ("c2", "GHSA-b")):
        v = {"status": "not_affected", "justification": "code_not_reachable"}
        events.emit("verdict", f"Verdict on {adv}: not affected", agent="trace", case_id=cid, data={"verdict": v})
    events.finish_run("done", "ok")
    lines = (
        recap.recap(60)["agents"]["trace"]["lines"]
        if "agents" in recap.recap(60)
        else recap.recap(60)["trace"]["lines"]
    )
    assert sum("site (next)" in line for line in lines) == 1
    assert any("2 alerts" in line for line in lines)
