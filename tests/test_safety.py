"""The properties that must hold whatever a model says: no write without approval, plans
are checked before they run, verdicts are checked before they are accepted, citations
must point at something actually read."""

import pytest

from guard import db
from guard.agents import vera, warden
from guard.config import reset_settings
from guard.rag.cite import Evidence, check, check_all
from guard.tools.codesearch import Workspace


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 't.sqlite').as_posix()}")
    monkeypatch.setenv("GUARD_DRY_RUN", "1")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GUARD_GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "")  # empty so .env cannot fill it in: tests never call OpenRouter
    reset_settings()
    db.reset_engine()
    db.init_db()
    yield
    db.reset_engine()
    reset_settings()


# ---------- the approval gate ----------


def _case():
    return {
        "id": "case-1",
        "repo": "me/site",
        "ecosystem": "npm",
        "package": "next",
        "version": "16.3.8",
        "advisory": "GHSA-x",
        "fix": {
            "choice": {"target_version": "16.4.5"},
            "ci": {"status": "passed", "files": {"web/package.json": "{}"}},
        },
        "verdict": {},
    }


def test_write_refuses_without_an_approval_record():
    from guard.graph import write

    out = write(_case(), {"action": "pull_request", "title": "t", "body": "b"}, "appr-missing")
    assert out == {"ok": False, "error": "no approval"}


def test_write_refuses_a_pending_or_rejected_approval():
    from sqlalchemy import insert

    from guard.graph import write

    for status in ("pending", "rejected"):
        with db.tx() as conn:
            conn.execute(
                insert(db.approvals).values(
                    id=f"a-{status}", thread_id="th", kind="pull_request", title="t", request={}, status=status
                )
            )
        assert write(_case(), {"action": "pull_request", "title": "t", "body": "b"}, f"a-{status}")["ok"] is False


def test_write_after_approval_is_a_rehearsal_in_dry_run(monkeypatch):
    from sqlalchemy import insert

    from guard import cases
    from guard.graph import write

    monkeypatch.setattr(cases, "set_fields", lambda *a, **k: None)
    with db.tx() as conn:
        conn.execute(
            insert(db.approvals).values(
                id="a-ok", thread_id="th", kind="pull_request", title="t", request={}, status="approved"
            )
        )
        conn.execute(insert(db.repos).values(id="me/site", default_branch="main", summary={}))
    out = write(_case(), {"action": "pull_request", "title": "t", "body": "b"}, "a-ok")
    assert out["ok"] and out["dry_run"] is True and out["html_url"] is None


# ---------- the plan validator ----------


def _plan(tasks):
    return {"tasks": tasks, "rationale": "r"}


def test_validator_accepts_a_good_plan(monkeypatch):
    monkeypatch.setattr(warden, "_analysed", lambda: set())
    p = _plan(
        [
            {"id": "t1", "agent": "vera", "action": "analyse", "target": "c1", "depends_on": [], "why": ""},
            {"id": "t2", "agent": "mend", "action": "fix", "target": "c1", "depends_on": ["t1"], "why": ""},
            {"id": "t3", "agent": "iris", "action": "review", "target": "c1", "depends_on": ["t2"], "why": ""},
        ]
    )
    assert warden.validate(p, {"c1"}, {"site"}) == []


def test_validator_catches_wrong_agent_unknown_case_fix_without_analysis_and_cycles(monkeypatch):
    monkeypatch.setattr(warden, "_analysed", lambda: set())
    p = _plan(
        [
            {"id": "t1", "agent": "mend", "action": "analyse", "target": "c1", "depends_on": ["t3"], "why": ""},
            {"id": "t2", "agent": "mend", "action": "fix", "target": "c9", "depends_on": [], "why": ""},
            {"id": "t3", "agent": "iris", "action": "review", "target": "c1", "depends_on": ["t1"], "why": ""},
        ]
    )
    problems = " | ".join(warden.validate(p, {"c1"}, {"site"}))
    assert "belongs to vera" in problems
    assert "c9 is not an open case" in problems
    assert "must depend on Vera's analysis" in problems
    assert "cycle" in problems


def test_rule_plan_is_valid(monkeypatch):
    monkeypatch.setattr(warden, "_analysed", lambda: set())
    p = warden.rule_plan({}, ["c1", "c2"], "start")
    assert warden.validate(p, {"c1", "c2"}, {"site"}) == []


# ---------- the critic (reflection) ----------


def _ctx(tmp_path, declared: bool):
    (tmp_path / "app.py").write_text("import requests\n")
    if declared:
        (tmp_path / "requirements.txt").write_text("requests==2.25.0\n")
    return vera.CaseContext("PyPI", "requests", "2.25.0", None, Workspace(tmp_path), "me/app")


def _verdict(status, just, conds):
    return {"status": status, "justification": just, "conditions": conds}


def test_critic_rejects_affected_on_version_alone(tmp_path):
    critic = vera.make_critic(_ctx(tmp_path, True))
    v = _verdict(
        "affected", "vulnerable", [{"condition": "version in range", "met": "yes", "citations": ["requirements.txt:1"]}]
    )
    assert "rests only on the version" in critic(v)
    ok = _verdict(
        "affected", "vulnerable", [{"condition": "calls the parser", "met": "yes", "citations": ["app.py:1"]}]
    )
    assert critic(ok) is None


ADV_WITH_WORKAROUND = (
    "## Impact\n\nA memory bug in an upstream library can lead to RCE.\n\n"
    "## Workaround\n\nEnsure the version of `sharp` used by Next.js is greater than or equal to `0.35.5`.\n\n"
    "## Credits\n\nSomeone."
)


def test_workaround_section_is_found():
    wa = vera.workaround(ADV_WITH_WORKAROUND)
    assert wa.startswith("Ensure the version of `sharp`") and "Credits" not in wa
    assert vera.workaround("## Impact\n\nNo workaround section here.") is None
    assert vera.workaround(None) is None


def test_critic_makes_affected_address_the_advisory_workaround(tmp_path):
    from types import SimpleNamespace

    ctx = _ctx(tmp_path, True)
    ctx.advisory = SimpleNamespace(details=ADV_WITH_WORKAROUND)
    critic = vera.make_critic(ctx)
    calls = {"condition": "serves images through the optimizer", "met": "yes", "citations": ["app.py:1"]}
    assert "names a workaround" in critic(_verdict("affected", "vulnerable", [calls]))
    checked = {"condition": "sharp is older than 0.35.5", "met": "yes", "citations": ["package-lock.json:7253"]}
    assert critic(_verdict("affected", "vulnerable", [calls, checked])) is None


def test_critic_wants_a_citation_for_every_met_condition(tmp_path):
    critic = vera.make_critic(_ctx(tmp_path, True))
    v = _verdict(
        "affected",
        "vulnerable",
        [
            {"condition": "calls the parser", "met": "yes", "citations": ["app.py:1"]},
            {"condition": "runs on Linux", "met": "yes", "citations": []},
        ],
    )
    assert "needs a citation" in critic(v)


def test_critic_rejects_not_present_when_declared(tmp_path):
    critic = vera.make_critic(_ctx(tmp_path, True))
    v = _verdict("not_affected", "code_not_present", [{"condition": "x", "met": "no", "citations": []}])
    assert "code_not_reachable" in critic(v)


def test_critic_accepts_not_present_when_absent(tmp_path):
    critic = vera.make_critic(_ctx(tmp_path, False))
    v = _verdict("not_affected", "code_not_present", [{"condition": "x", "met": "no", "citations": []}])
    assert critic(v) is None


def test_critic_asks_a_library_who_its_callers_are_once(tmp_path):
    ctx = _ctx(tmp_path, True)
    ctx.searched.append("reachability")  # it did look; the question is who calls the library
    critic = vera.make_critic(ctx)
    v = _verdict(
        "not_affected", "code_not_reachable", [{"condition": "input reaches it", "met": "no", "citations": []}]
    )
    v["how_used"] = "The framework does not pass attacker-controlled input to the logger within its own codebase."
    assert vera._own_code_argument(v)
    first = critic(v)
    assert first and "every application built on it" in first and "affected (vulnerable)" in first
    # asked once: kept with its reason, the verdict is accepted (or moves on to the other checks)
    assert "delivers" not in (critic(v) or "")
    plain = _verdict("not_affected", "code_not_reachable", [{"condition": "x", "met": "no", "citations": []}])
    plain["how_used"] = "Nothing imports the parser."
    assert not vera._own_code_argument(plain)


# ---------- citations ----------


def test_citations_must_have_been_read():
    ev = Evidence()
    ev.add_read_output(
        "web/next.config.ts",
        "web/next.config.ts (lines 1-3 of 3)\n    1  export default {\n    2    images: { unoptimized: true },\n    3  }",
    )
    assert check("web/next.config.ts:2", ev).ok
    assert check("web/next.config.ts:2", ev, quote="unoptimized: true").ok
    assert not check("web/next.config.ts:2", ev, quote="dangerouslyAllowSVG").ok
    assert not check("web/next.config.ts:9", ev).ok
    assert not check("src/made_up.ts:1", ev).ok
    claims, rate = check_all(
        [{"text": "a", "citations": ["web/next.config.ts:2"]}, {"text": "b", "citations": ["nope.py:1"]}], ev
    )
    assert claims[0]["supported"] and not claims[1]["supported"] and rate == 0.5


def test_vex_statement_shape():
    from guard.vex import purl, statement

    doc = statement(
        {
            "id": "c",
            "repo": "me/site",
            "ecosystem": "npm",
            "package": "@img/sharp",
            "version": "0.34.1",
            "advisory": "GHSA-x",
            "verdict": {"justification": "code_not_reachable", "summary": "s"},
        },
        {"body": "why"},
    )
    s = doc["statements"][0]
    assert s["status"] == "not_affected" and s["justification"] == "vulnerable_code_not_in_execute_path"
    assert purl("npm", "@img/sharp", "0.34.1") == "pkg:npm/%40img/sharp@0.34.1"


# ---------- owner session ----------


def test_owner_cookie_round_trip_and_tamper(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("OWNER_PASSCODE", "pc-test")
    monkeypatch.setenv("SESSION_SECRET", "s-test")
    reset_settings()
    from guard.api.app import COOKIE, app

    c = TestClient(app, base_url="https://testserver")
    assert c.get("/api/me").json()["owner"] is False
    assert c.post("/api/login", json={"passcode": "wrong"}).status_code == 401
    assert c.post("/api/login", json={"passcode": "pc-test"}).json() == {"owner": True}
    assert c.get("/api/me").json()["owner"] is True
    # A float timestamp (cookies issued before the fix) still validates; a changed signature does not.
    import time as _t

    from guard.api.app import _sign

    ts = str(_t.time())
    c.cookies.clear()
    c.cookies.set(COOKIE, f"{ts}.{_sign(ts)}")
    assert c.get("/api/me").json()["owner"] is True
    c.cookies.clear()
    c.cookies.set(COOKIE, f"{ts}.{'0' * 64}")
    assert c.get("/api/me").json()["owner"] is False


# ---------- budgets and the scheduled watch ----------


def test_spent_budget_ends_the_run_instead_of_failing_every_task(monkeypatch):
    from guard import events, graph, llm

    monkeypatch.setenv("GUARD_MAX_LLM_CALLS", "3")
    reset_settings()
    events.start_run("goal", "budget test", agent="warden", where="test")
    state = {
        "thread_id": "th-test",
        "plan": {"tasks": [{"id": "t1", "agent": "vera", "action": "analyse", "target": "case-x", "depends_on": []}]},
        "results": {},
    }
    assert llm.budget_left()
    assert graph.route_dispatch(state) != "finalize"
    events.count("model_calls", 3)
    assert not llm.budget_left()
    assert graph.route_dispatch(state) == "finalize"
    state["results"] = {"analyse:case-x": {"ok": False, "error": "budget"}}
    assert graph.node_monitor(state)["triggers"] == []


def test_watch_takes_on_the_backlog_once_a_day():
    from sqlalchemy import insert

    from guard import cases, events, runner

    r = cases.SweepResult()
    assert runner.watch_goal(r) is None  # nothing open
    with db.tx() as conn:
        conn.execute(
            insert(db.cases).values(
                id="case-b",
                repo="me/x",
                ecosystem="npm",
                package="p",
                version="1.0.0",
                advisory="GHSA-b",
                severity="critical",
                status="open",
                fix={"dev": False},
            )
        )
    assert "unchecked" in runner.watch_goal(r)
    events.start_run("goal", "a goal just ran", agent="warden", where="test")
    events.finish_run("done", "ok")
    assert runner.watch_goal(r) is None  # one backlog run a day
    r.new_cases = ["case-new"]
    assert "new advisory" in runner.watch_goal(r)


def test_plan_check_triages_once_and_analyses_the_queue():
    from guard import graph

    p = {
        "tasks": [
            {"id": "t1", "agent": "scout", "action": "triage", "target": "me/site", "depends_on": []},
            {"id": "t2", "agent": "vera", "action": "analyse", "target": "case-a", "depends_on": ["t1"]},
            {"id": "t3", "agent": "warden", "action": "report", "target": "all", "depends_on": ["t1", "t2"]},
        ]
    }
    state = {"results": {"triage:all": {"ok": True}}, "queued": ["case-a", "case-b"]}
    out = graph.repair(p, state)
    actions = [(t["action"], t["target"]) for t in out["tasks"]]
    assert ("triage", "me/site") not in actions
    assert ("analyse", "case-a") in actions and ("analyse", "case-b") in actions
    report = next(t for t in out["tasks"] if t["action"] == "report")
    added = next(t for t in out["tasks"] if t["target"] == "case-b")
    assert added["id"] in report["depends_on"] and "t1" not in report["depends_on"]
    assert graph.repair(out, state)["tasks"] == out["tasks"]  # nothing more to add


def test_parallel_triages_can_both_queue_cases():
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Send

    from guard import graph

    g = StateGraph(graph.State)
    g.add_node("fan", lambda s: {})
    g.add_node("tri", lambda payload: {"queued": payload["q"]})
    g.add_edge(START, "fan")
    g.add_conditional_edges("fan", lambda s: [Send("tri", {"q": ["a", "b"]}), Send("tri", {"q": ["b", "c"]})])
    g.add_edge("tri", END)
    out = g.compile().invoke({"queued": []})
    assert sorted(out["queued"]) == ["a", "b", "c"]


def test_plan_check_keeps_one_goal_within_the_queue_limit(monkeypatch):
    from guard import graph

    monkeypatch.setenv("GUARD_QUEUE_MAX", "2")
    p = {"tasks": [{"id": "t1", "agent": "warden", "action": "report", "target": "all", "depends_on": []}]}
    state = {"results": {"triage:me/a": {"ok": True}, "triage:me/b": {"ok": True}}, "queued": ["c1", "c2", "c3"]}
    out = graph.repair(p, state)
    assert [t["target"] for t in out["tasks"] if t["action"] == "analyse"] == ["c1", "c2"]


def test_ready_work_runs_before_approvals_are_asked_for():
    from guard import graph

    analyse = {"id": "t1", "agent": "vera", "action": "analyse", "target": "case-b", "depends_on": []}
    report = {"id": "t2", "agent": "warden", "action": "report", "target": "all", "depends_on": ["t1"]}
    state = {"plan": {"tasks": [analyse, report]}, "results": {}, "approvals": {"case-a": "appr-1"}}
    assert graph.route_monitor(state) == "dispatch"
    state["results"] = {"analyse:case-b": {"ok": True}}
    assert graph.route_monitor(state) == "approve"  # only the report is left: ask now, report after


def test_warden_may_not_guess_a_repository():
    assert warden.guessed_repos("Make my site safe.", ["site-health-monitor"]) == ["site-health-monitor"]
    assert warden.guessed_repos("Check footnote before Friday", ["footnote"]) == []
    assert warden.guessed_repos("look at the drug price watch repo", ["drug-price-watch"]) == []


def test_router_waits_once_for_a_per_minute_limit(monkeypatch):
    from langchain_core.messages import AIMessage, HumanMessage

    from guard import llm

    class Clock:
        t = 1_000_000.0

        def time(self):
            return self.t

        def perf_counter(self):
            return self.t

        def sleep(self, s):
            self.t += s

    clock = Clock()
    calls = []

    def fake_call(provider, model, messages, tools):
        calls.append(clock.t)
        if len(calls) == 1:
            raise RuntimeError("429 RESOURCE_EXHAUSTED: per-minute rate limit")
        return AIMessage("ok")

    monkeypatch.setattr(llm, "time", clock)
    monkeypatch.setattr(llm, "_available", lambda p: True)
    monkeypatch.setattr(llm, "_call", fake_call)
    monkeypatch.setitem(llm.TIERS, "fast", [("gemini", "only-model")])
    llm._benched.clear()
    reply = llm.invoke("scout", [HumanMessage("hi")], use_cache=False)
    assert reply.model == "only-model" and len(calls) == 2 and calls[1] - calls[0] >= 65
    llm._benched.clear()


def test_herald_may_only_cite_what_trace_established():
    from guard.agents import team

    verdict = {
        "claims": [
            {"text": "CI runs on Linux", "citations": [".github/workflows/ci.yml:10"], "supported": True},
            {"text": "needs Windows", "citations": ["adv:GHSA-p293-qw3h-jr36#0"], "supported": True},
        ]
    }
    critic = team.herald_critic(verdict)
    ok = {
        "action": "vex_not_affected",
        "body": "Needs Windows (adv:GHSA-p293-qw3h-jr36#0); CI is Linux (.github/workflows/ci.yml:10).",
    }
    assert critic(ok) is None
    made_up = {"action": "vex_not_affected", "body": "Deployed on Linux (vercel.json:3)."}
    assert "not in Vera's checked evidence" in critic(made_up)
    bare = {"action": "vex_not_affected", "body": "Not affected."}
    assert "must cite" in critic(bare)
    # Mend's release notes count as evidence too.
    fix = {"citations": ["log:next@16.4.1"], "breaking_risks": ["Drops Node 18 (log:next@16.4.0)"]}
    pr = {"action": "pull_request", "body": "Upgrade (log:next@16.4.1); note log:next@16.4.0."}
    assert team.herald_critic(verdict, fix)(pr) is None


def test_failed_ci_gets_one_more_attempt_with_its_own_key():
    from guard import graph

    p = {
        "tasks": [
            {"id": "t1", "agent": "mend", "action": "fix", "target": "case-a", "depends_on": []},
            {"id": "t2", "agent": "iris", "action": "review", "target": "case-a", "depends_on": ["t1"]},
            {"id": "t3", "agent": "warden", "action": "report", "target": "all", "depends_on": ["t2"]},
        ]
    }
    results = {"fix:case-a": {"ok": False, "ci_failed": "16.4.1"}}
    graph.retry_after_ci(p, results)
    fixes = [t for t in p["tasks"] if t["action"] == "fix"]
    assert [graph.key(t) for t in fixes] == ["fix:case-a", "fix:case-a#2"]
    review = next(t for t in p["tasks"] if t["action"] == "review")
    assert graph.key(review) == "review:case-a#2" and review["depends_on"] == [fixes[1]["id"]]
    report = next(t for t in p["tasks"] if t["action"] == "report")
    assert "t2" not in report["depends_on"] and fixes[1]["id"] in report["depends_on"]
    # The second attempt failing too: no third attempt (the review holds it for the owner).
    results["fix:case-a#2"] = {"ok": False, "ci_failed": "16.4.2"}
    before = len(p["tasks"])
    graph.retry_after_ci(p, results)
    assert len(p["tasks"]) == before


def test_out_of_steps_after_a_critique_keeps_the_answer_flagged(monkeypatch):
    from langchain_core.messages import AIMessage
    from pydantic import BaseModel

    from guard import llm
    from guard.agents import base
    from guard.agents.personas import VERA

    class Answer(BaseModel):
        status: str

    def fake_invoke(agent, messages, tools=None, tier=None, use_cache=True):
        msg = AIMessage(
            content="", tool_calls=[{"name": "submit", "args": {"status": "affected"}, "id": f"c{len(messages)}"}]
        )
        return llm.Reply(msg, "fake", "fake-model", False)

    monkeypatch.setattr(llm, "invoke", fake_invoke)
    out = base.run_agent(
        "vera", VERA, "task", [], Answer, max_steps=3, critic=lambda a: "cite the code", max_critiques=9
    )
    assert out.ok and out.answer["status"] == "affected"
    assert out.answer["_unresolved"] == "cite the code"


def test_no_fix_without_a_verdict(monkeypatch):
    from sqlalchemy import insert

    from guard import graph
    from guard.agents import team

    with db.tx() as conn:
        conn.execute(
            insert(db.cases).values(
                id="case-nv",
                repo="me/x",
                ecosystem="npm",
                package="next",
                version="16.3.8",
                advisory="GHSA-x",
                severity="critical",
                status="queued",
                fix={},
            )
        )
    monkeypatch.setattr(team, "mend_choose", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Mend must not run")))
    r = graph.run_task({"id": "t1", "agent": "mend", "action": "fix", "target": "case-nv", "depends_on": []}, {}, [])
    assert r["ok"] and r["skipped"] == "no verdict yet"


def test_critic_wants_repository_evidence_for_a_met_condition(tmp_path):
    critic = vera.make_critic(_ctx(tmp_path, True))
    v = _verdict(
        "affected",
        "vulnerable",
        [
            {"condition": "calls the parser", "met": "yes", "citations": ["app.py:1"]},
            {"condition": "reads data from untrusted sources", "met": "yes", "citations": ["adv:GHSA-x#0"]},
        ],
    )
    assert "cite only the advisory" in critic(v)
    v["conditions"][1]["citations"] = ["adv:GHSA-x#0", "app.py:1"]
    assert critic(v) is None


def test_critic_asks_the_weakness_question_before_affected(tmp_path):
    from types import SimpleNamespace

    ctx = _ctx(tmp_path, True)
    ctx.advisory = SimpleNamespace(details="", cwes=["CWE-444"])
    critic = vera.make_critic(ctx)
    served = {"condition": "gunicorn serves the requests", "met": "yes", "citations": ["app.py:1"]}
    assert "front-end proxy" in critic(_verdict("affected", "vulnerable", [served]))
    proxy = {
        "condition": "a reverse proxy in front parses requests differently",
        "met": "yes",
        "citations": ["app.py:1"],
    }
    assert critic(_verdict("affected", "vulnerable", [served, proxy])) is None
    assert vera.checklist(["CWE-502", "CWE-79"])[0].startswith("Deserialization")


def test_heartbeat_kicks_only_when_overdue():
    from datetime import UTC, datetime, timedelta

    from guard import heartbeat

    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    assert not heartbeat.due(now - timedelta(hours=1), None, now)  # the schedule is on time
    assert heartbeat.due(now - timedelta(hours=4), None, now)  # overdue, never kicked
    assert heartbeat.due(None, None, now)  # never swept at all
    assert not heartbeat.due(now - timedelta(hours=4), now - timedelta(minutes=10), now)  # kicked recently
    assert heartbeat.due(now - timedelta(hours=4), now - timedelta(minutes=45), now)  # kick again after the cooldown


def test_heartbeat_never_breaks_the_page(monkeypatch):
    from guard import heartbeat

    monkeypatch.setattr(heartbeat, "_kick", lambda *a: 1 / 0)
    assert heartbeat.maybe_kick("2026-12-01T00:00:00Z", lambda *a: None) is False
    assert heartbeat._parse("2026-12-01T00:00:00+00:00") is not None
    assert heartbeat._parse("not a date") is None


def test_daily_spent_reads_recorded_limits(monkeypatch):
    from datetime import UTC, datetime

    from sqlalchemy import insert

    from guard import db, llm

    monkeypatch.setattr(llm, "_available", lambda provider: True)
    main = [m for p, m in llm.TIERS["fast"] if p == "gemini" and "gemma" not in m][:3]
    noon = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    day = "429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel-FreeTier"
    with db.tx() as conn:
        for m in main[:2]:
            conn.execute(insert(db.llm_calls).values(model=m, error=day, at=noon, cached=False))
    assert not llm.daily_spent(now=noon.timestamp() + 60)  # one main model still has quota
    with db.tx() as conn:
        conn.execute(insert(db.llm_calls).values(model=main[2], error=day, at=noon, cached=False))
    assert llm.daily_spent(now=noon.timestamp() + 60)  # all spent since the reset
    with db.tx() as conn:  # a later success means that model still answers
        conn.execute(insert(db.llm_calls).values(model=main[0], error=None, at=noon.replace(minute=30), cached=False))
    assert not llm.daily_spent(now=noon.timestamp() + 3600)
    assert not llm.daily_spent(now=datetime(2026, 12, 2, 9, 0, tzinfo=UTC).timestamp())  # a new day


def test_agent_names():
    from guard import names

    assert names.name("vera") == "Vera" and names.name("iris") == "Iris" and names.name("mend") == "Mend"


def test_check_now_ignores_a_second_press():
    from datetime import timedelta

    from guard import heartbeat

    assert heartbeat.claim("check_now", timedelta(minutes=2))
    assert not heartbeat.claim("check_now", timedelta(minutes=2))
    assert heartbeat.claim("check_now", timedelta(seconds=0))


def test_critic_wants_a_call_to_the_named_vulnerable_function(tmp_path):
    from types import SimpleNamespace

    ctx = _ctx(tmp_path, True)
    ctx.advisory = SimpleNamespace(details="", cwes=[], vulnerable_functions=["MapClaims.VerifyAudience"])
    critic = vera.make_critic(ctx)
    uses = {"condition": "the middleware parses tokens with the package", "met": "yes", "citations": ["app.py:1"]}
    assert "VerifyAudience" in critic(_verdict("affected", "vulnerable", [uses]))
    calls = {"condition": "app.py calls VerifyAudience on the token claims", "met": "yes", "citations": ["app.py:1"]}
    assert critic(_verdict("affected", "vulnerable", [uses, calls])) is None


def test_a_benchmark_can_pin_one_model(monkeypatch):
    from guard import llm

    monkeypatch.setattr(llm, "_available", lambda p: True)
    llm._benched.clear()
    monkeypatch.setenv("GUARD_ONLY_MODEL", "gemini:gemini-3.5-flash-lite")
    assert llm.candidates("fast") == [("gemini", "gemini-3.5-flash-lite")]
    monkeypatch.delenv("GUARD_ONLY_MODEL")
    assert len(llm.candidates("fast")) > 1


def test_a_benchmark_stops_instead_of_recording_a_quota_failure(tmp_path, monkeypatch):
    from guard.bench import vex

    monkeypatch.setattr(vex, "OUT", tmp_path)
    tasks = [
        {
            "task_id": "t1",
            "metadata": {"language": "go"},
            "ground_truth": "exploitable",
            "ground_truth_category": "vulnerable",
        },
        {
            "task_id": "t2",
            "metadata": {"language": "go"},
            "ground_truth": "exploitable",
            "ground_truth_category": "vulnerable",
        },
    ]
    monkeypatch.setattr(vex, "tasks", lambda lang=None: tasks)
    monkeypatch.setattr(
        vex,
        "run_one",
        lambda t: {
            "task_id": t["task_id"],
            "gold_status": "affected",
            "gold_category": "vulnerable",
            "pred_status": None,
            "pred_category": None,
            "error": "all 3 model attempts failed (3 out of quota)",
        },
    )
    path = vex.run(None, None, "q")
    assert not path.exists() or path.read_text(encoding="utf-8").strip() == ""


def test_many_requests_at_once_start_the_watch_only_once(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta

    from guard import heartbeat

    with ThreadPoolExecutor(8) as pool:
        wins = list(pool.map(lambda _: heartbeat.claim("race-test", timedelta(minutes=30)), range(16)))
    assert wins.count(True) == 1
    assert heartbeat.claim("race-test", timedelta(minutes=30)) is False
    assert heartbeat.claim("race-test", timedelta(seconds=0)) is True  # after the cooldown it may go again

    monkeypatch.setenv("GITHUB_TOKEN", "tok-test")
    from guard.config import reset_settings

    reset_settings()
    sent = []
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: heartbeat.maybe_kick(None, lambda *a: sent.append(a)), range(12)))
    assert len(sent) == 1
    reset_settings()


def test_a_pinned_run_ignores_cached_answers_from_other_models(monkeypatch, tmp_path):
    from langchain_core.messages import AIMessage, HumanMessage

    from guard import llm

    monkeypatch.setattr(llm, "_available", lambda p: True)
    monkeypatch.setattr(llm, "cache_get", lambda key: (AIMessage("old"), "gemini-3.1-flash-lite"))
    monkeypatch.setattr(llm, "_call", lambda *a: AIMessage("fresh"))
    monkeypatch.setattr(llm, "cache_put", lambda *a: None)
    llm._benched.clear()
    monkeypatch.setenv("GUARD_ONLY_MODEL", "gemini:gemini-3.5-flash-lite")
    r = llm.invoke("vera", [HumanMessage("hi")])
    assert r.model == "gemini-3.5-flash-lite" and r.message.content == "fresh"
    monkeypatch.delenv("GUARD_ONLY_MODEL")
    assert llm.invoke("vera", [HumanMessage("hi")]).message.content == "old"


def test_without_an_advisory_list_the_fix_functions_are_asked_about_once(tmp_path):
    from types import SimpleNamespace

    ctx = _ctx(tmp_path, True)
    ctx.advisory = SimpleNamespace(details="", cwes=[], vulnerable_functions=[])
    ctx.symbols = {"src/lib/jwt.py": ["verify_audience", "parse", "_decode_segment"]}
    assert vera.vulnerable_names(ctx) == (["verify_audience", "_decode_segment"], "fix")
    critic = vera.make_critic(ctx)
    uses = {"condition": "the app decodes tokens with the package", "met": "yes", "citations": ["app.py:1"]}
    first = critic(_verdict("affected", "vulnerable", [uses]))
    assert first and "verify_audience" in first
    assert critic(_verdict("affected", "vulnerable", [uses])) is None  # a nudge, not a wall


def test_a_critique_buys_more_steps(monkeypatch):
    from langchain_core.messages import AIMessage
    from pydantic import BaseModel

    from guard import llm
    from guard.agents import base
    from guard.agents.personas import VERA

    class Ans(BaseModel):
        x: int

    steps = {"n": 0}

    def fake(agent, messages, tools=None, tier=None, use_cache=True):
        steps["n"] += 1
        # submit at step 2 (critic says no), then wander, then submit a good answer at step 16
        if steps["n"] == 2:
            call = {"name": "submit", "args": {"x": 0}, "id": "a"}
        elif steps["n"] == 16:
            call = {"name": "submit", "args": {"x": 1}, "id": "b"}
        else:
            call = {"name": "nothing", "args": {}, "id": f"t{steps['n']}"}
        return llm.Reply(AIMessage("", tool_calls=[call]), "fake", "fake", False)

    monkeypatch.setattr(llm, "invoke", fake)
    out = base.run_agent(
        "vera", VERA, "task", [], Ans, max_steps=14, critic=lambda a: None if a["x"] == 1 else "not yet"
    )
    assert out.ok and out.answer["x"] == 1 and out.steps == 16


def test_sign_in_locks_after_ten_wrong_passcodes_and_sign_out_revokes(monkeypatch):
    from fastapi.testclient import TestClient

    from guard.api import app as api

    monkeypatch.setenv("OWNER_PASSCODE", "pc-test")
    monkeypatch.setenv("SESSION_SECRET", "s-test")
    monkeypatch.setattr(api.time, "sleep", lambda s: None)
    reset_settings()
    c = TestClient(api.app, base_url="https://testserver")
    assert c.post("/api/login", json={"passcode": "pc-test"}).json() == {"owner": True}
    old_cookie = c.cookies.get(api.COOKIE)
    assert ".v0." in old_cookie
    # a visitor's sign-out does not end the owner's session
    visitor = TestClient(api.app, base_url="https://testserver")
    visitor.post("/api/logout")
    assert c.get("/api/me").json()["owner"] is True
    # the owner's sign-out ends every session, this cookie included
    c.post("/api/logout")
    c.cookies.set(api.COOKIE, old_cookie)
    assert c.get("/api/me").json()["owner"] is False
    # ten wrong passcodes from one address lock sign-in, even for the right one
    for _ in range(10):
        assert c.post("/api/login", json={"passcode": "nope"}).status_code == 401
    assert c.post("/api/login", json={"passcode": "pc-test"}).status_code == 429
    reset_settings()


def test_critic_puts_govulncheck_to_vera(tmp_path):
    from types import SimpleNamespace

    ctx = _ctx(tmp_path, True)
    ctx.advisory = SimpleNamespace(details="", cwes=[], vulnerable_functions=[])
    ctx.govuln = {
        "available": True,
        "level": "imported",
        "meaning": "A vulnerable package is imported, but no call path.",
    }
    critic = vera.make_critic(ctx)
    calls = {"condition": "the middleware parses tokens", "met": "yes", "citations": ["app.py:1"]}
    assert "govulncheck" in critic(_verdict("affected", "vulnerable", [calls]))
    assert critic(_verdict("affected", "vulnerable", [calls])) is None  # asked once; a person sees the disagreement

    ctx.govuln = {
        "available": True,
        "level": "called",
        "call_paths": [{"vulnerable_symbol": "x/net/http2.Error", "called_from": [{"cite": "app.py:1"}]}],
    }
    critic = vera.make_critic(ctx)
    no = {"condition": "the server never parses frames", "met": "no", "citations": ["app.py:1"]}
    assert "call path" in critic(_verdict("not_affected", "code_not_reachable", [no]))


def _review_ctx(tmp_path):
    ctx = _ctx(tmp_path, True)
    return ctx


def _fake_run(answer):
    from guard.agents.base import Outcome

    return lambda *a, **k: Outcome(True, answer, 3, [], None, ["fake"], 0.1)


def test_peer_review_only_overturns_with_stronger_evidence(tmp_path, monkeypatch):
    first = {
        "status": "affected",
        "justification": "vulnerable",
        "confidence": 0.5,
        "how_used": "uses it",
        "claims": [{"text": "a", "supported": True}],
    }
    assert vera.needs_review(first) and not vera.needs_review({**first, "confidence": 0.9})
    review = {
        "agrees": False,
        "status": "not_affected",
        "justification": "code_not_reachable",
        "reason": "nothing calls it",
        "claims": [{"text": "x", "citations": ["app.py:1"]}, {"text": "y", "citations": ["app.py:1"]}],
    }
    monkeypatch.setattr(vera, "run_agent", _fake_run(review))
    # stronger evidence (2 supported claims against 1, all citations valid): overturned
    monkeypatch.setattr(vera, "check_all", lambda claims, ev: ([{**c, "supported": True} for c in claims], 1.0))
    out = vera.peer_review(_review_ctx(tmp_path), "GHSA-x", dict(first))
    assert out["status"] == "not_affected" and out["review"]["outcome"] == "overturned" and out["confidence"] == 0.6
    # weaker evidence: the verdict stands, flagged for a person
    monkeypatch.setattr(vera, "check_all", lambda claims, ev: ([{**c, "supported": False} for c in claims], 0.0))
    out = vera.peer_review(_review_ctx(tmp_path), "GHSA-x", dict(first))
    assert out["status"] == "affected" and out["review"]["outcome"] == "kept, disputed" and out["confidence"] <= 0.5
    # agreement changes nothing
    monkeypatch.setattr(
        vera, "run_agent", _fake_run({**review, "agrees": True, "status": "affected", "justification": "vulnerable"})
    )
    out = vera.peer_review(_review_ctx(tmp_path), "GHSA-x", dict(first))
    assert out["status"] == "affected" and out["review"]["outcome"] == "kept"


def test_the_referee_changes_only_the_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(
        vera, "run_agent", _fake_run({"justification": "requires_configuration", "why": "SNI is opt-in"})
    )
    v = {"status": "not_affected", "justification": "code_not_reachable", "conditions": [], "how_used": ""}
    out = vera.refine_justification(_review_ctx(tmp_path), dict(v), [])
    assert out["status"] == "not_affected" and out["justification"] == "requires_configuration"
    assert out["referee"] == {"from": "code_not_reachable", "to": "requires_configuration", "why": "SNI is opt-in"}


def test_the_jury_settles_by_agreement_or_by_evidence(tmp_path, monkeypatch):
    first = {
        "status": "affected",
        "justification": "vulnerable",
        "confidence": 0.5,
        "citation_validity": 1.0,
        "claims": [{"text": "a", "supported": True}],
    }
    strong_no = {
        "status": "not_affected",
        "justification": "code_not_reachable",
        "citation_validity": 1.0,
        "claims": [{"text": str(i), "supported": True} for i in range(4)],
    }
    ctx = _review_ctx(tmp_path)
    # agreement raises the confidence
    monkeypatch.setattr(vera, "independent_analysis", lambda *a, **k: {**first, "claims": list(first["claims"])})
    out = vera.jury(ctx, "GHSA-x", dict(first))
    assert out["status"] == "affected" and out["confidence"] == 0.7 and out["jury"]["outcome"] == "agreed"
    # a disagreement with clearly stronger evidence wins
    monkeypatch.setattr(vera, "independent_analysis", lambda *a, **k: dict(strong_no))
    out = vera.jury(ctx, "GHSA-x", dict(first))
    assert out["status"] == "not_affected" and out["jury"]["outcome"] == "second won on evidence"
    # equal evidence: the review decides
    monkeypatch.setattr(
        vera, "independent_analysis", lambda *a, **k: {**strong_no, "claims": [{"text": "z", "supported": True}]}
    )
    monkeypatch.setattr(vera, "peer_review", lambda ctx, adv, v, tier=None: {**v, "reviewed": True})
    out = vera.jury(ctx, "GHSA-x", dict(first))
    assert out.get("reviewed") and out["jury"]["outcome"] == "tie, reviewed"


def test_not_reachable_needs_a_search_behind_it(tmp_path):
    from types import SimpleNamespace

    ctx = _ctx(tmp_path, True)
    ctx.advisory = SimpleNamespace(details="", cwes=[], vulnerable_functions=["urllib3.PoolManager.urlopen"])
    critic = vera.make_critic(ctx)
    no = {"condition": "the app never calls urlopen", "met": "no", "citations": ["app.py:1"]}
    v = _verdict("not_affected", "code_not_reachable", [no])
    assert "not evidence" in critic(v)  # nothing was searched yet
    ctx.searched.append("grep:urlopen(")
    assert vera.make_critic(ctx)(v) is None  # a search for the named function was run


def test_the_judge_sees_cited_lines_and_searches_and_never_decides_alone(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from langchain_core.messages import AIMessage

    from guard import llm
    from guard.agents import judge

    ctx = _ctx(tmp_path, True)
    ctx.advisory = SimpleNamespace(
        id="GHSA-x", summary="parser bug", vulnerable_functions=["urlopen"], details="", cwes=[]
    )
    ctx.evidence.add_lines("app.py", {1: "import requests"})
    ctx.searched = ["grep:urlopen"]
    verdict = {
        "status": "not_affected",
        "justification": "code_not_reachable",
        "confidence": 0.8,
        "how_used": "imports but never calls it",
        "conditions": [{"condition": "calls urlopen", "met": "no", "citations": ["app.py:1"]}],
        "claims": [{"text": "only imported", "citations": ["app.py:1", "app.py:99"]}],
    }
    text = judge.case_file(ctx, "GHSA-x", verdict)
    assert "app.py:1: import requests" in text and "grep:urlopen" in text
    assert "app.py:99: (line not in what the analyst read)" in text

    reply = '{"version":2,"reachability":1,"conditions":2,"evidence":2,"reason_fit":2,"holds":false,"problems":["grep for urlopen( calls in src/"]}'

    class Fake:
        def invoke(self, messages):
            return AIMessage(reply)

    monkeypatch.setattr(llm, "make", lambda *a, **k: Fake())
    monkeypatch.setattr(llm, "record", lambda *a, **k: None)
    report = judge.judge(ctx, "GHSA-x", verdict)
    assert report["holds"] is False and report["score"] == 9 and report["problems"]
    # the judge's problems go back to Vera; her checked answer is what counts
    monkeypatch.setattr(vera, "revise", lambda ctx, adv, v, rep, tier=None: {**v, "confidence": 0.9})
    out = vera.judged(ctx, "GHSA-x", dict(verdict))
    assert out["status"] == "not_affected" and out["judge"]["outcome"] == "kept after checking"
    monkeypatch.setattr(
        vera, "revise", lambda ctx, adv, v, rep, tier=None: {**v, "status": "affected", "justification": "vulnerable"}
    )
    # a status flip prompted by the judge alone is not taken: kept, flagged, and left for the jury
    out = vera.judged(ctx, "GHSA-x", dict(verdict))
    assert out["status"] == "not_affected" and out["judge"]["outcome"] == "kept, judge disagreed"
    assert out["confidence"] <= 0.5 and vera.needs_review(out) and "affected (vulnerable)" in out["open_questions"][-1]
    monkeypatch.setattr(vera, "JUDGE_MAY_FLIP", True)
    out = vera.judged(ctx, "GHSA-x", dict(verdict))
    assert out["status"] == "affected" and out["judge"]["outcome"] == "revised"
    monkeypatch.setattr(vera, "JUDGE_MAY_FLIP", False)
    # the reason may still be sharpened within the same status
    monkeypatch.setattr(vera, "revise", lambda ctx, adv, v, rep, tier=None: {**v, "justification": "code_not_present"})
    out = vera.judged(ctx, "GHSA-x", dict(verdict))
    assert out["justification"] == "code_not_present" and out["judge"]["outcome"] == "revised"
    # the judge's model unavailable: the verdict goes on unchanged
    monkeypatch.setattr(llm, "make", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("413 too large")))
    assert vera.judged(ctx, "GHSA-x", dict(verdict))["status"] == "not_affected"


def test_the_budget_keeps_a_reserve_for_the_watch(monkeypatch):
    from datetime import UTC, datetime

    from fastapi.testclient import TestClient
    from sqlalchemy import insert

    from guard import db, llm
    from guard.api import app as api

    monkeypatch.setattr(llm, "_available", lambda p: True)
    now = datetime.now(UTC)
    b = llm.budget()
    assert b["left"] >= llm.RESERVE + 60 and llm.visitor_budget_ok()
    # the main model said "daily limit" after its last success: it counts as spent
    main = list(b["models"])
    with db.tx() as conn:
        for m in main:
            conn.execute(
                insert(db.llm_calls).values(agent="vera", provider="gemini", model=m, ms=1, at=now, cached=False)
            )
            conn.execute(
                insert(db.llm_calls).values(
                    agent="vera",
                    provider="gemini",
                    model=m,
                    ms=1,
                    at=now,
                    cached=False,
                    error="429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel",
                )
            )
    b = llm.budget()
    assert all(v["spent"] for v in b["models"].values()) and b["left"] == 0
    assert not llm.visitor_budget_ok()
    with db.tx() as conn:
        conn.execute(insert(db.repos).values(id="f20230125-sudo/flowboard", watched=True))
    c = TestClient(api.app, base_url="https://testserver")
    r = c.post("/api/fix", json={"repo": "f20230125-sudo/flowboard"})
    assert r.status_code == 429 and "budget" in r.text
    assert c.get("/api/floor").json()["budget"]["left"] == 0


def test_retention_removes_old_detail_and_keeps_runs():
    from datetime import timedelta

    from sqlalchemy import func, insert, select

    from guard import db, retention

    old, new = db.now() - timedelta(days=40), db.now()
    with db.tx() as conn:
        conn.execute(insert(db.runs).values(id="run-old", kind="goal", title="old run", status="done", started_at=old))
        for at in (old, new):
            conn.execute(insert(db.events).values(run_id="run-old", agent="vera", kind="say", text="x", at=at))
            conn.execute(
                insert(db.llm_calls).values(agent="vera", provider="gemini", model="m", ms=1, at=at, cached=False)
            )
            conn.execute(insert(db.login_attempts).values(ip="1.2.3.4", at=at))
    out = retention.prune()
    assert out == {"events": 1, "llm_calls": 1, "login_attempts": 1}
    with db.tx() as conn:
        assert conn.execute(select(func.count()).select_from(db.runs)).scalar_one() == 1  # the run's summary stays
        assert conn.execute(select(func.count()).select_from(db.events)).scalar_one() == 1


def test_health_says_when_the_desk_is_degraded():
    from fastapi.testclient import TestClient
    from sqlalchemy import insert

    from guard import db
    from guard.api import app as api

    c = TestClient(api.app, base_url="https://testserver")
    h = c.get("/api/health").json()
    assert h["ok"] and h["degraded"] and "scheduled check" in h["problems"][0] and h["last_check"] is None
    with db.tx() as conn:
        conn.execute(
            insert(db.runs).values(
                id="run-s", kind="sweep", title="Scheduled check", status="done", started_at=db.now()
            )
        )
    h = c.get("/api/health").json()
    assert h["last_check"] and not any("scheduled" in p for p in h["problems"])
    assert h["budget"]["reserve"] == 80


def test_the_judge_forgives_small_slips_in_its_reply():
    from guard.agents import judge

    raw = {
        "version": 3,
        "reachability": -1,
        "conditions": 2,
        "evidence": 1,
        "reason_fit": 2,
        "holds": False,
        "problems": ["a", "b", "c", "d", "e", " "],
    }
    r = judge.JudgeReport.model_validate(judge._tidy(raw))
    assert r.version == 2 and r.reachability == 0 and r.problems == ["a", "b", "c", "d"]
    one = judge._tidy({"problems": "check the pom"})
    assert one["problems"] == ["check the pom"]
    assert judge.JUDGE_MAX_TOKENS >= 2000
