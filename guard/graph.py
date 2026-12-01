"""The orchestration graph: how the five agents' work is planned, executed, paused for a
person, and replanned.

    intake -> (clarify)* -> plan -> (review_plan) -> dispatch -> work* -> monitor
       monitor -> plan        when something unexpected happened (replan)
       monitor -> approve     when a pull request or VEX statement waits for a person
       monitor -> dispatch    when more tasks are ready
       monitor -> finalize    when the plan is finished
    approve -> write -> monitor

`clarify`, `review_plan`, `decide` and `approve` pause the run with `interrupt()`; the
run resumes when the person answers (another process, another day: the checkpoint is in
the database). `write` re-checks the approval record before it touches GitHub.
"""

from __future__ import annotations

import json
import operator
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt
from sqlalchemy import insert, select, update

from . import cases, db, events, llm, names
from .agents import team, vera, warden
from .ci import verify
from .config import settings
from .tools import advisories, github, http
from .tools.codesearch import Workspace

MAX_REPLANS = 3
MAX_FIX_ATTEMPTS = 2  # versions Mend may try before the case is held for the owner


def merge(a: dict, b: dict) -> dict:
    return {**(a or {}), **(b or {})}


def union(a: list[str], b: list[str]) -> list[str]:
    """Parallel triage tasks may each queue cases: keep them all, in order, once."""
    return list(dict.fromkeys([*(a or []), *(b or [])]))


class State(TypedDict, total=False):
    thread_id: str
    goal: str
    answers: Annotated[list[str], operator.add]
    intake: dict
    orders: dict
    plan: dict
    plan_versions: Annotated[list[dict], operator.add]
    results: Annotated[dict, merge]  # task key -> result
    queued: Annotated[list[str], union]
    triggers: Annotated[list[str], operator.add]
    handled_triggers: int
    replans: int
    approvals: Annotated[dict, merge]  # case id -> approval id
    review_plan: bool
    queue_max: int  # cases one goal may analyse (a visitor's one-click fix takes fewer)
    auto: bool  # auto mode: no questions, no plan review; writes still wait for the owner
    keep_orders: bool  # False for automatic and visitor runs: they use the standing orders, not set them
    final: str


def key(task: dict) -> str:
    # A retry (another upgrade after a failed CI run) is a new attempt with its own key, so the
    # first attempt's result does not make it look done already.
    n = int(task.get("attempt") or 1)
    return f"{task['action']}:{task['target']}" + (f"#{n}" if n > 1 else "")


# ---------- intake and clarification ----------


def node_intake(state: State) -> dict:
    current = _active_orders()
    ans = warden.intake(state["goal"], state.get("answers", []), current)
    if ans is None:
        events.emit("say", "No model answered; using the standing orders as they are.", agent="warden")
        return {
            "intake": {"questions": [], "orders": current or warden.Orders().model_dump()},
            "orders": current or warden.Orders().model_dump(),
        }
    asked = len(state.get("answers", []))
    if ans["questions"] and state.get("auto"):
        # Auto mode: nobody is there to answer, so Warden goes with the defaults and says so.
        events.emit(
            "say",
            "Auto mode: I would have asked " + " / ".join(ans["questions"]) + " I am going with the defaults instead.",
            agent="warden",
        )
        ans = {**ans, "questions": []}
    if ans["questions"] and asked < 2:
        return {"intake": ans}
    if state.get("keep_orders", True):
        _save_orders(state["goal"], ans["orders"])
    return {"intake": {**ans, "questions": []}, "orders": ans["orders"]}


def route_intake(state: State) -> str:
    return "clarify" if state.get("intake", {}).get("questions") else "plan"


def node_clarify(state: State) -> dict:
    qs = state["intake"]["questions"]
    if _approval_row(
        state, "clarify", f"clarify-{len(state.get('answers', []))}", "Warden has a question", {"questions": qs}
    ):
        events.emit("approval", "Question for you: " + " / ".join(qs), agent="warden")
    answer = interrupt({"kind": "clarify", "questions": qs})
    text = answer.get("text", "") if isinstance(answer, dict) else str(answer)
    _close_approval(state, f"clarify-{len(state.get('answers', []))}", "answered", {"text": text})
    events.emit("say", f"Answer received: {text[:200]}", agent="warden")
    return {"answers": [f"Q: {' / '.join(qs)} A: {text}"]}


# ---------- planning ----------


def node_plan(state: State) -> dict:
    orders = state.get("orders") or warden.Orders().model_dump()
    triggers = state.get("triggers", [])[state.get("handled_triggers", 0) :]
    phase = "start" if not state.get("plan") else "replan"
    situation = "; ".join(triggers) if triggers else "a new goal"
    queued = state.get("queued", [])
    p = warden.plan(orders, situation, phase, queued, state.get("plan"))
    p = repair(p, state)
    done = state.get("results", {})
    for t in p["tasks"]:
        t["status"] = "done" if key(t) in done else "pending"
    version = len(state.get("plan_versions", [])) + 1
    replans = state.get("replans", 0) + (1 if phase == "replan" else 0)
    if phase == "replan":
        events.emit("plan", f"Replanned (version {version}) because: {situation}.", agent="warden")
    return {
        "plan": p,
        "plan_versions": [{"version": version, "why": situation, "plan": p}],
        "handled_triggers": len(state.get("triggers", [])),
        "replans": replans,
    }


def repair(p: dict, state: State) -> dict:
    """Deterministic safety net under Warden's plan: untriaged cases get one triage per goal,
    and every case Scout queued gets an analyse task."""
    results = state.get("results", {})
    triaged = any(k.startswith("triage:") for k in results)
    if triaged:
        repeat = {t["id"] for t in p["tasks"] if t["action"] == "triage" and key(t) not in results}
        if repeat:
            p["tasks"] = [t for t in p["tasks"] if t["id"] not in repeat]
            for t in p["tasks"]:
                t["depends_on"] = [d for d in t["depends_on"] if d not in repeat]
            events.emit(
                "plan",
                f"Plan check: Scout already triaged in this goal, so {len(repeat)} repeat triage tasks were dropped.",
                agent="warden",
            )
        planned = {t["target"] for t in p["tasks"] if t["action"] == "analyse"}
        planned |= {k.split(":", 1)[1] for k in results if k.startswith("analyse:")}
        missing = [c for c in state.get("queued", []) if c not in planned]
        room = max(0, team.queue_max(state.get("queue_max")) - len(planned))
        if len(missing) > room:
            # Parallel triages can queue more than one goal should take on: the rest wait for a later run.
            for cid in missing[room:]:
                cases.set_fields(cid, status="open")
            events.emit(
                "plan",
                f"Plan check: {len(missing) - room} queued cases are over this goal's limit of {team.queue_max(state.get('queue_max'))} and wait for a later run.",
                agent="warden",
            )
            missing = missing[:room]
        if missing:
            n = max([int(t["id"][1:]) for t in p["tasks"] if t["id"][1:].isdigit()] or [0])
            new_ids = []
            for i, cid in enumerate(missing, start=1):
                new_ids.append(f"t{n + i}")
                p["tasks"].append(
                    {
                        "id": f"t{n + i}",
                        "agent": "vera",
                        "action": "analyse",
                        "target": cid,
                        "depends_on": [],
                        "why": "Scout queued it (added by the plan check)",
                    }
                )
            for t in p["tasks"]:
                if t["action"] == "report":
                    t["depends_on"] = sorted(set(t["depends_on"]) | set(new_ids))
            events.emit(
                "plan",
                f"Plan check: {len(missing)} queued cases had no analyse task, so they were added.",
                agent="warden",
            )
    retry_after_ci(p, results)
    actions = {t["action"] for t in p["tasks"]}
    untriaged = cases.listing(status=["open"])
    if untriaged and not triaged and not actions & {"triage", "analyse"}:
        tid = f"t{len(p['tasks']) + 1}"
        deps = [t["id"] for t in p["tasks"] if t["action"] == "sweep"]
        p["tasks"].append(
            {
                "id": tid,
                "agent": "scout",
                "action": "triage",
                "target": "all",
                "depends_on": deps,
                "why": "open cases need triage (added by the plan check)",
            }
        )
        events.emit(
            "plan",
            f"Plan check: {len(untriaged)} untriaged cases and no triage task, so one was added.",
            agent="warden",
        )
    return p


def retry_after_ci(p: dict, results: dict) -> None:
    """When CI failed on Mend's choice, the plan gets another attempt: Mend picks again (the failed
    version is excluded) and Iris reviews that attempt. After MAX_FIX_ATTEMPTS, Iris's review
    of the last attempt holds the case for the owner."""
    latest: dict[str, tuple[int, dict]] = {}
    for k, r in results.items():
        if not k.startswith("fix:"):
            continue
        base, _, n = k.partition("#")
        cid = base.split(":", 1)[1]
        attempt = int(n or 1)
        if attempt >= latest.get(cid, (0, {}))[0]:
            latest[cid] = (attempt, r)
    added = []
    for cid, (attempt, r) in latest.items():
        nxt = attempt + 1
        if not r.get("ci_failed") or nxt > MAX_FIX_ATTEMPTS:
            continue
        if any(t["action"] == "fix" and t["target"] == cid and int(t.get("attempt") or 1) >= nxt for t in p["tasks"]):
            continue
        # Pending tasks for this case from the failed attempt are replaced by the new attempt.
        stale = {t["id"] for t in p["tasks"] if t["target"] == cid and key(t) not in results}
        p["tasks"] = [t for t in p["tasks"] if t["id"] not in stale]
        n = max([int(t["id"][1:]) for t in p["tasks"] if t["id"][1:].isdigit()] or [0])
        fid, rid = f"t{n + 1}", f"t{n + 2}"
        why = f"CI failed on {r['ci_failed']}; Mend tries another version (added by the plan check)"
        p["tasks"] += [
            {"id": fid, "agent": "mend", "action": "fix", "target": cid, "attempt": nxt, "depends_on": [], "why": why},
            {
                "id": rid,
                "agent": "iris",
                "action": "review",
                "target": cid,
                "attempt": nxt,
                "depends_on": [fid],
                "why": "review the new attempt",
            },
        ]
        for t in p["tasks"]:
            t["depends_on"] = [d for d in t["depends_on"] if d not in stale]
            if t["action"] == "report":
                t["depends_on"] = sorted(set(t["depends_on"]) | {fid, rid})
        added.append(cid)
    if added:
        events.emit(
            "plan",
            f"Plan check: CI failed for {len(added)} case(s); Mend gets another attempt with a different version.",
            agent="warden",
        )


def route_plan(state: State) -> str:
    return "review_plan" if state.get("review_plan") and len(state.get("plan_versions", [])) == 1 else "dispatch"


def node_review_plan(state: State) -> dict:
    p = state["plan"]
    _approval_row(state, "plan", "plan-1", "Approve the plan", {"plan": p})
    decision = interrupt({"kind": "plan", "plan": p})
    kind = (decision or {}).get("type", "approve")
    _close_approval(state, "plan-1", "approved" if kind == "approve" else kind, decision)
    if kind == "edit":
        remove = set(decision.get("remove", []))
        keep = [t for t in p["tasks"] if t["id"] not in remove]
        ids = {t["id"] for t in keep}
        for t in keep:
            t["depends_on"] = [d for d in t["depends_on"] if d in ids]
        events.emit("plan", f"You removed {len(remove)} tasks from the plan.", agent="warden")
        return {"plan": {**p, "tasks": keep}}
    if kind == "reject":
        fb = decision.get("feedback", "rejected without a reason")
        return {"triggers": [f"the developer rejected the plan: {fb}"]}
    return {}


def route_review_plan(state: State) -> str:
    pending = state.get("triggers", [])[state.get("handled_triggers", 0) :]
    return "plan" if pending else "dispatch"


# ---------- execution ----------


def ready(state: State) -> list[dict]:
    p = state.get("plan") or {"tasks": []}
    done = state.get("results", {})
    status = {t["id"]: ("done" if key(t) in done else t.get("status", "pending")) for t in p["tasks"]}
    out = []
    for t in p["tasks"]:
        if status[t["id"]] == "done":
            continue
        if all(status.get(d) == "done" for d in t["depends_on"]):
            out.append(t)
    return out


def node_dispatch(state: State) -> dict:
    return {}


def route_dispatch(state: State):
    tasks = ready(state)
    if not tasks:
        return "finalize"
    if not llm.budget_left() and any(t["action"] != "report" for t in tasks):
        left = sum(1 for t in (state.get("plan") or {"tasks": []})["tasks"] if key(t) not in state.get("results", {}))
        events.emit(
            "plan",
            f"This run used its budget of {settings().max_llm_calls} model calls; {left} tasks wait for the next run "
            "(the scheduled watch picks them up).",
            agent="warden",
        )
        return "finalize"
    # The report waits until it is the only thing left.
    non_report = [t for t in tasks if t["action"] != "report"]
    tasks = non_report or tasks
    return [
        Send(
            "work",
            {
                "task": t,
                "orders": state.get("orders", {}),
                "thread_id": state["thread_id"],
                "queued": state.get("queued", []),
                "queue_max": state.get("queue_max"),
            },
        )
        for t in tasks
    ]


def node_work(payload: dict) -> dict:
    t = payload["task"]
    orders = payload.get("orders") or {}
    events.emit(
        "handoff",
        f"Warden hands {t['action']} of {t['target']} to {names.name(t['agent'])}.",
        agent="warden",
        data={"task": t},
    )
    try:
        with events.case_scope(t["target"] if t["target"].startswith("case-") else None):
            result = run_task(t, orders, payload.get("queued", []), payload.get("queue_max"))
    except http.ToolUnavailable as exc:
        result = {"ok": False, "error": str(exc)}
    except Exception as exc:  # a crashed task is a result too: the monitor replans around it
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        events.emit("error", f"{names.name(t['agent'])} failed on {t['target']}: {result['error']}", agent=t["agent"])
    out: dict[str, Any] = {"results": {key(t): result}}
    if t["action"] == "triage" and result.get("ok"):
        out["queued"] = result.get("queue", [])
    return out


def _workspace_for(case: dict) -> Workspace:
    with db.tx() as conn:
        repo = conn.execute(select(db.repos).where(db.repos.c.id == case["repo"])).mappings().first()
    branch = (repo or {}).get("default_branch") or "main"
    sha, _, _ = github.head_sha(case["repo"], branch)
    return Workspace(github.workspace(case["repo"], sha), label=f"{case['repo']}@{sha[:7]}")


def run_task(t: dict, orders: dict, queued: list[str], limit: int | None = None) -> dict:
    action, target = t["action"], t["target"]
    if action == "sweep":
        names = orders.get("repos") or None
        if target != "all":
            names = [target]
        r = cases.sweep(names)
        events.emit(
            "say",
            f"Checked {r.checked} repositories ({r.unchanged} unchanged). {len(r.new_cases)} new cases, {len(r.closed_cases)} closed, {r.open_cases} open.",
            agent="scout",
        )
        return {"ok": True, "new_cases": r.new_cases, "closed": r.closed_cases, "failed": r.failed}
    if action == "triage":
        scope = orders.get("repos") or []
        rows = cases.listing(status=["open", "queued"])
        rows = [c for c in rows if not scope or c["repo"].split("/")[1] in scope or c["repo"] in scope]
        if target != "all":  # a triage aimed at one repository looks only at that repository
            rows = [c for c in rows if target.lower() in (c["repo"].lower(), c["repo"].split("/")[1].lower())]
        if not rows:
            return {"ok": True, "queue": [], "defer": []}
        tri = team.scout_triage([c["id"] for c in rows], orders, limit)
        for cid in tri["queue"]:
            cases.set_fields(cid, status="queued")
        return {"ok": True, **tri}
    if action == "report":  # the summary is written by finalize; the task marks where it belongs in the plan
        return {"ok": True}
    case = cases.get(target)
    if case is None:
        return {"ok": False, "error": f"unknown case {target}"}
    if action == "analyse":
        cases.set_fields(target, status="analysing")
        ws = _workspace_for(case)
        ctx = vera.build_context(
            ws, case["ecosystem"], case["package"], case["version"], case["advisory"], case["repo"]
        )
        ctx.evidence  # noqa: B018 - kept on the context for the citation check
        out, verdict = vera.analyse(ctx, case["advisory"])
        if not verdict:
            cases.set_fields(target, status="open")
            return {"ok": False, "error": out.error}
        cases.set_fields(target, status="analysed", verdict=verdict)
        return {"ok": True, "status": verdict["status"], "justification": verdict["justification"]}
    if action == "fix":
        verdict = case.get("verdict") or {}
        if verdict.get("status") == "not_affected":
            events.emit(
                "say",
                f"{case['package']}: Vera found the repository not affected, so there is nothing to upgrade.",
                agent="mend",
            )
            return {"ok": True, "skipped": "not affected"}
        if verdict.get("status") != "affected":
            # No upgrade without Vera's verdict: a case whose analysis failed is not fixed blind.
            events.emit(
                "say",
                f"{case['package']}: Vera has not judged this case yet, so there is nothing to upgrade until she does.",
                agent="mend",
            )
            return {"ok": True, "skipped": "no verdict yet"}
        adv = advisories.load(case["advisory"])
        tried = [x for x in ((case.get("fix") or {}).get("tried") or [])]
        choice, _ev = team.mend_choose(case, adv, orders, tried)
        if not choice:
            return {"ok": False, "error": "Mend could not choose a version"}
        fix = {**(case.get("fix") or {}), "choice": choice}
        if not choice.get("target_version"):
            cases.set_fields(target, fix=fix, status="blocked")
            return {"ok": False, "blocked": choice.get("blocked_reason")}
        cases.set_fields(target, status="fixing", fix=fix)
        ci = verify(case, choice["target_version"])
        fix["ci"] = ci
        if ci.get("status") == "failed":
            fix["tried"] = [*tried, choice["target_version"]]
            cases.set_fields(target, fix=fix, status="analysed")
            return {"ok": False, "ci_failed": choice["target_version"], "ci": ci}
        cases.set_fields(target, fix=fix, status="fixed_pending_review")
        return {"ok": True, "target": choice["target_version"], "ci": ci.get("status")}
    if action == "review":
        case = cases.get(target)
        rev = team.herald_review(
            case, case.get("verdict"), (case.get("fix") or {}).get("choice"), (case.get("fix") or {}).get("ci")
        )
        if not rev:
            return {"ok": False, "error": "Iris could not finish the review"}
        if rev["action"] in ("pull_request", "vex_not_affected"):
            if rev["action"] == "pull_request" and not orders.get("open_prs", True):
                return {"ok": True, "review": rev, "note": "orders say report only; no pull request requested"}
            cases.set_fields(target, status="awaiting_approval", fix={**(case.get("fix") or {}), "review": rev})
            return {"ok": True, "review": rev, "needs_approval": True}
        return {"ok": rev["action"] == "hold", "review": rev, "send_back": rev["action"] == "send_back"}
    return {"ok": False, "error": f"unknown action {action}"}


# ---------- monitoring and replanning ----------


def node_monitor(state: State) -> dict:
    p = state.get("plan") or {"tasks": []}
    results = state.get("results", {})
    triggers: list[str] = []
    approvals: dict[str, str] = {}
    seen = set(state.get("approvals", {}))
    for t in p["tasks"]:
        r = results.get(key(t))
        if r is None:
            continue
        if t["action"] == "sweep" and r.get("ok") and not any(x["action"] in ("triage", "analyse") for x in p["tasks"]):
            n_open = len(cases.listing(status=["open", "queued"]))
            if n_open and "sweep-found" not in str(state.get("triggers")):
                triggers.append(
                    f"sweep-found: Scout's sweep left {n_open} open cases ({len(r.get('new_cases', []))} new); they need triage"
                )
        if t["action"] == "triage" and r.get("queue") and not any(x["action"] == "analyse" for x in p["tasks"]):
            triggers.append(f"Scout queued {len(r['queue'])} cases for analysis")
        if t["action"] == "fix" and r.get("ci_failed") and f"ci:{t['target']}" not in str(state.get("triggers")):
            triggers.append(f"ci:{t['target']} failed with {r['ci_failed']}; try another version or ask")
        if (
            t["action"] == "review"
            and r.get("send_back")
            and f"sendback:{t['target']}" not in str(state.get("triggers"))
        ):
            triggers.append(f"sendback:{t['target']} Iris sent the case back: {r['review']['reason']}")
        if t["action"] == "review" and r.get("needs_approval") and t["target"] not in seen:
            approvals[t["target"]] = f"appr-{state['thread_id'][-8:]}-{t['target']}"
        if not r.get("ok") and r.get("error") and f"failed:{key(t)}" not in str(state.get("triggers")):
            triggers.append(f"failed:{key(t)} {r['error'][:120]}")
    if triggers and not llm.budget_left():
        # Replanning needs a model and the work it would add does too: stop here instead.
        triggers = []
    if triggers and state.get("replans", 0) >= MAX_REPLANS:
        events.emit("plan", f"Replan budget used ({MAX_REPLANS}); carrying on with the current plan.", agent="warden")
        triggers = []
    # A failed task does not block its dependents forever: mark it done-with-failure.
    return {"triggers": triggers, "approvals": approvals}


def route_monitor(state: State) -> str:
    pending = state.get("triggers", [])[state.get("handled_triggers", 0) :]
    if pending:
        return "plan"
    # Work that can run goes first; approvals are asked for when nothing else can move,
    # so one waiting decision does not hold up independent cases.
    work = [t for t in ready(state) if t["action"] != "report"]
    if _open_approvals(state) and not (work and llm.budget_left()):
        return "approve"
    return "dispatch"


def _open_approvals(state: State) -> list[tuple[str, str]]:
    out = []
    for cid, aid in state.get("approvals", {}).items():
        if f"write:{cid}" not in state.get("results", {}):
            out.append((cid, aid))
    return out


def node_approve(state: State) -> dict:
    cid, aid = _open_approvals(state)[0]
    case = cases.get(cid)
    rev = (case.get("fix") or {}).get("review") or {}
    kind = "pull_request" if rev.get("action") == "pull_request" else "vex"
    if _approval_row(
        state,
        kind,
        aid,
        rev.get("title", cid),
        {"case": cid, "review": rev, "ci": (case.get("fix") or {}).get("ci")},
        case_id=cid,
    ):
        events.emit("approval", f"Waiting for you: {rev.get('title', cid)}", agent="iris", case_id=cid)
        if state.get("auto"):
            what = "push this change to your GitHub" if kind == "pull_request" else "record this statement"
            events.emit(
                "say",
                f"Auto mode: we want to {what} ({case['repo'].split('/')[-1]}, {case['package']}). It waits for your yes on the Floor.",
                agent="iris",
                case_id=cid,
            )
    decision = interrupt(
        {"kind": kind, "case": cid, "approval": aid, "title": rev.get("title"), "body": rev.get("body")}
    )
    kind_d = (decision or {}).get("type", "reject")
    _close_approval(state, aid, {"approve": "approved", "edit": "edited"}.get(kind_d, "rejected"), decision)
    if kind_d in ("approve", "edit"):
        if kind_d == "edit":
            rev = {
                **rev,
                "title": decision.get("title", rev.get("title")),
                "body": decision.get("body", rev.get("body")),
            }
        return {"results": {f"write:{cid}": write(case, rev, aid)}}
    fb = (decision or {}).get("feedback") or "no reason given"
    events.emit("approval", f"You rejected it: {fb}", agent="iris", case_id=cid)
    if (decision or {}).get("remember"):
        _save_orders(
            f"feedback on {cid}: {fb}",
            {
                **(state.get("orders") or {}),
                "notes": ((state.get("orders") or {}).get("notes", "") + f" | {fb}").strip(" |"),
            },
        )
        from . import memory

        memory.add(fb, f"Uzair's answer on {case['package']} in {case['repo'].split('/')[-1]}")
    cases.set_fields(cid, status="analysed")
    return {"results": {f"write:{cid}": {"ok": False, "rejected": fb}}, "triggers": [f"rejected:{cid} {fb}"]}


def write(case: dict, review: dict, approval_id: str) -> dict:
    """The only place the desk changes anything outside itself. It re-reads the approval."""
    with db.tx() as conn:
        row = conn.execute(select(db.approvals).where(db.approvals.c.id == approval_id)).mappings().first()
    if not row or row["status"] not in ("approved", "edited"):
        events.emit("error", "Write refused: no approval record.", agent="iris")
        return {"ok": False, "error": "no approval"}
    if review.get("action") == "vex_not_affected":
        from .vex import statement

        doc = statement(case, review)
        cases.set_fields(case["id"], status="not_affected", fix={**(case.get("fix") or {}), "vex": doc})
        try:  # Uzair checked this verdict: Vera learns from it
            from . import lessons

            lessons.remember_approved(case)
        except Exception as exc:  # learning must never block the write
            events.emit("error", f"Could not keep the approved verdict as a lesson: {exc}", agent="vera")
        events.emit(
            "approval",
            f"Recorded the VEX statement for {case['advisory']} on {case['repo']}.",
            agent="iris",
            case_id=case["id"],
        )
        return {"ok": True, "vex": True}
    files = ((case.get("fix") or {}).get("ci") or {}).get("files") or {}
    target = ((case.get("fix") or {}).get("choice") or {}).get("target_version")
    branch = f"guard/{case['package'].replace('/', '-').replace('@', '')}-{target}"
    if not files:
        events.emit(
            "approval",
            "No verified file changes are available (CI did not run), so no pull request was opened. Approval recorded.",
            agent="iris",
            case_id=case["id"],
        )
        cases.set_fields(case["id"], status="approved_unverified")
        return {"ok": True, "pr": None, "reason": "no verified changes"}
    try:
        with db.tx() as conn:
            repo = conn.execute(select(db.repos).where(db.repos.c.id == case["repo"])).mappings().first()
        pr = github.open_pull_request(
            case["repo"],
            (repo or {}).get("default_branch") or "main",
            branch,
            review["title"],
            review["body"],
            files,
            f"Upgrade {case['package']} to {target} ({case['advisory']})",
        )
    except http.ToolUnavailable as exc:
        events.emit("error", f"Opening the pull request failed: {exc}", agent="iris", case_id=case["id"])
        return {"ok": False, "error": str(exc)}
    cases.set_fields(
        case["id"], status="pr_open" if pr.get("html_url") else "approved_dry_run", pr_url=pr.get("html_url")
    )
    events.emit(
        "approval",
        f"Pull request {'opened: ' + pr['html_url'] if pr.get('html_url') else 'rehearsed (dry-run)'}.",
        agent="iris",
        case_id=case["id"],
        data=pr,
    )
    return {"ok": True, **pr}


def node_finalize(state: State) -> dict:
    results = state.get("results", {})
    verdicts = [r for k, r in results.items() if k.startswith("analyse:") and r.get("ok")]
    affected = sum(1 for r in verdicts if r.get("status") == "affected")
    writes = [r for k, r in results.items() if k.startswith("write:")]
    text = (
        f"Done. {len(verdicts)} cases analysed: {affected} affected, {len(verdicts) - affected} not affected. "
        f"{sum(1 for w in writes if w.get('ok'))} approved actions carried out, {sum(1 for w in writes if w.get('rejected'))} rejected. "
        f"{state.get('replans', 0)} replans."
    )
    events.emit("done", text, agent="warden")
    return {"final": text}


# ---------- approval rows (what the site's inbox lists) ----------


def _approval_row(state: State, kind: str, aid: str, title: str, request: dict, case_id: str | None = None) -> bool:
    """Create the inbox row once; True when it is new. (A node that pauses is run again from the
    top when it resumes, so anything it logs before `interrupt()` must be guarded like this.)"""
    with db.tx() as conn:
        exists = conn.execute(select(db.approvals.c.id).where(db.approvals.c.id == aid)).first()
        if exists:
            return False
        conn.execute(
            insert(db.approvals).values(
                id=aid,
                thread_id=state["thread_id"],
                case_id=case_id,
                kind=kind,
                title=title,
                request=json.loads(json.dumps(request, default=str)),
                status="pending",
            )
        )
    return True


def _close_approval(state: State, aid: str, status: str, decision: Any) -> None:
    with db.tx() as conn:
        conn.execute(
            update(db.approvals)
            .where(db.approvals.c.id == aid)
            .values(status=status, decision=json.loads(json.dumps(decision or {}, default=str)), decided_at=db.now())
        )


def _active_orders() -> dict | None:
    with db.tx() as conn:
        row = (
            conn.execute(select(db.orders).where(db.orders.c.active.is_(True)).order_by(db.orders.c.id.desc()))
            .mappings()
            .first()
        )
    return dict(row["rule"]) if row else None


def _save_orders(text: str, rule: dict) -> None:
    with db.tx() as conn:
        conn.execute(update(db.orders).values(active=False))
        conn.execute(insert(db.orders).values(text=text, rule=rule, active=True))


# ---------- the graph ----------


def build(checkpointer, *, stop_before_work: bool = False):
    g = StateGraph(State)
    g.add_node("intake", node_intake)
    g.add_node("clarify", node_clarify)
    g.add_node("plan", node_plan)
    g.add_node("review_plan", node_review_plan)
    g.add_node("dispatch", node_dispatch)
    g.add_node("work", node_work)
    g.add_node("monitor", node_monitor)
    g.add_node("approve", node_approve)
    g.add_node("finalize", node_finalize)
    g.add_edge(START, "intake")
    g.add_conditional_edges("intake", route_intake, ["clarify", "plan"])
    g.add_edge("clarify", "intake")
    g.add_conditional_edges("plan", route_plan, ["review_plan", "dispatch"])
    g.add_conditional_edges("review_plan", route_review_plan, ["plan", "dispatch"])
    g.add_conditional_edges("dispatch", route_dispatch, ["work", "finalize"])
    g.add_edge("work", "monitor")
    g.add_conditional_edges("monitor", route_monitor, ["plan", "approve", "dispatch"])
    g.add_edge("approve", "monitor")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer, interrupt_before=["work"] if stop_before_work else None)


__all__ = ["build", "State", "Command", "settings"]
