"""Warden: understands the goal, asks what is missing, plans, and replans.

The plan is data (a list of tasks with dependencies) that Warden writes and a
deterministic validator checks before anything runs. The graph executes ready tasks,
and comes back to Warden when something happens that the plan did not expect.
"""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field

from .. import cases, events
from ..tools import github, http
from .base import make_tool, run_agent
from .personas import WARDEN

Severity = Literal["low", "moderate", "high", "critical"]


class Freeze(BaseModel):
    package: str
    until: str | None = None
    reason: str | None = None


class Orders(BaseModel):
    repos: list[str] = Field(
        default_factory=list, description="Repository names in scope; empty means every watched repository."
    )
    severity_min: Severity = "moderate"
    include_dev: bool = Field(default=False, description="Whether dev-only dependencies count.")
    allow_major: bool = Field(default=False, description="Whether major-version upgrades are allowed.")
    freeze: list[Freeze] = Field(default_factory=list, description="Packages that must not be changed.")
    deadline: str | None = None
    open_prs: bool = Field(
        default=True, description="Whether to prepare pull requests (always after approval) or only report."
    )
    notes: str = ""


class Intake(BaseModel):
    understood: str = Field(description="One sentence: what you understood the developer wants.")
    orders: Orders
    questions: list[str] = Field(
        default_factory=list,
        description="Questions to ask before planning. Only for information that is missing or ambiguous AND changes the plan. At most 3.",
    )
    assumptions: list[str] = Field(default_factory=list, description="Defaults you chose without asking.")


Agent = Literal["scout", "trace", "mend", "herald", "warden"]
Action = Literal["sweep", "triage", "analyse", "fix", "review", "report"]
ACTION_AGENT = {
    "sweep": "scout",
    "triage": "scout",
    "analyse": "trace",
    "fix": "mend",
    "review": "herald",
    "report": "warden",
}


class Task(BaseModel):
    id: str = Field(description="Short unique id, e.g. t1, t2.")
    agent: Agent
    action: Action
    target: str = Field(description="'all', a repository name, or a case id.")
    depends_on: list[str] = Field(default_factory=list)
    why: str


class Plan(BaseModel):
    tasks: list[Task]
    rationale: str


def watched_repos() -> list[dict]:
    from ..config import settings

    try:
        rows = github.list_repos(settings().github_owner)
    except http.ToolUnavailable:
        return []
    return [
        {"name": r.full_name.split("/")[1], "full_name": r.full_name, "language": r.language, "pushed_at": r.pushed_at}
        for r in rows
        if not r.archived and not r.fork
    ]


def guessed_repos(goal: str, chosen: list[str]) -> list[str]:
    """Repositories in the orders that the goal never names (by name, or the name with spaces)."""
    text = goal.lower()
    return [n for n in chosen if n.lower() not in text and n.lower().replace("-", " ") not in text]


def intake(goal: str, answers: list[str], current: dict | None) -> dict | None:
    repos = watched_repos()

    def list_repositories() -> str:
        """The developer's repositories the desk can watch (name, main language, last push)."""
        return json.dumps(repos, indent=1)

    def standing_orders() -> str:
        """The orders already in force from earlier conversations."""
        return json.dumps(current or {}, indent=1)

    qa = "\n".join(f"- {a}" for a in answers) or "(none yet)"
    task = (
        f"The developer said: {goal!r}\nAnswers to your earlier questions:\n{qa}\n\n"
        "Turn this into standing orders. Match repository names to list_repositories (a nickname like 'the site' or 'footnote' "
        "should map to a real name; if two repositories could match, ask). Ask a question only when the answer changes what the "
        "agents do (scope, severity, major upgrades, a freeze, whether to open pull requests). Otherwise pick a sensible default "
        "and list it under assumptions."
    )
    out = run_agent(
        "warden",
        WARDEN,
        task,
        [make_tool(list_repositories), make_tool(standing_orders)],
        Intake,
        max_steps=5,
        submit_description="Submit what you understood.",
    )
    if not out.ok:
        return None
    ans = out.answer
    known = {r["name"].lower(): r["name"] for r in repos} | {r["full_name"].lower(): r["name"] for r in repos}
    ans["orders"]["repos"] = [known.get(n.lower().split("/")[-1], n) for n in ans["orders"]["repos"]]
    unknown = [n for n in ans["orders"]["repos"] if n.lower() not in known]
    guessed = guessed_repos(goal, ans["orders"]["repos"]) if not answers else []
    if guessed and not ans["questions"]:
        # Warden may not guess a repository the developer never named: a wrong guess sends the
        # whole team to the wrong place. It asks instead.
        ans["questions"] = [
            f"Which repository do you mean? I would have guessed {', '.join(guessed)}, but you did not name it."
        ]
    if unknown and repos:
        ans["questions"] = [
            *ans["questions"],
            f"I can't find {', '.join(unknown)} among your repositories. Which one did you mean?",
        ][:3]
    events.emit(
        "say", ans["understood"], agent="warden", data={"orders": ans["orders"], "assumptions": ans["assumptions"]}
    )
    return ans


# ---------- the plan ----------


def validate(plan: dict, known_cases: set[str], repos: set[str]) -> list[str]:
    """Problems with a plan; an empty list means it may run."""
    problems = []
    ids = [t["id"] for t in plan["tasks"]]
    if len(ids) != len(set(ids)):
        problems.append("task ids are not unique")
    if not plan["tasks"]:
        problems.append("the plan is empty")
    if len(plan["tasks"]) > 40:
        problems.append("more than 40 tasks; group the work")
    byid = {t["id"]: t for t in plan["tasks"]}
    for t in plan["tasks"]:
        if ACTION_AGENT[t["action"]] != t["agent"]:
            problems.append(f"{t['id']}: {t['action']} belongs to {ACTION_AGENT[t['action']]}, not {t['agent']}")
        for d in t["depends_on"]:
            if d not in byid:
                problems.append(f"{t['id']} depends on unknown task {d}")
        if t["action"] in ("analyse", "fix", "review") and t["target"] not in known_cases:
            problems.append(f"{t['id']}: {t['target']} is not an open case")
        if t["action"] == "sweep" and t["target"] != "all" and t["target"].lower() not in repos:
            problems.append(f"{t['id']}: {t['target']} is not a watched repository")
        if (
            t["action"] == "fix"
            and not any(
                byid.get(d, {}).get("action") == "analyse" and byid[d]["target"] == t["target"] for d in t["depends_on"]
            )
            and t["target"] not in _analysed()
        ):
            problems.append(f"{t['id']}: fix for {t['target']} must depend on Trace's analysis of the same case")
        if t["action"] == "review" and not t["depends_on"] and t["target"] not in _analysed():
            problems.append(f"{t['id']}: a review needs the analysis (and the fix) to come first")
    # Cycles.
    state: dict[str, int] = {}

    def visit(n: str) -> bool:
        if state.get(n) == 1:
            return True
        if state.get(n) == 2:
            return False
        state[n] = 1
        cyc = any(visit(d) for d in byid.get(n, {}).get("depends_on", []) if d in byid)
        state[n] = 2
        return cyc

    if any(visit(i) for i in ids):
        problems.append("the dependencies contain a cycle")
    return problems


def _analysed() -> set[str]:
    return {c["id"] for c in cases.listing() if c.get("verdict")}


def rule_plan(orders: dict, queued: list[str], phase: str) -> dict:
    """The plan Warden falls back to when no model answers: sweep, triage, then per case analyse -> fix -> review."""
    tasks = []
    if phase == "start":
        tasks.append(
            {
                "id": "t1",
                "agent": "scout",
                "action": "sweep",
                "target": "all",
                "depends_on": [],
                "why": "find advisories",
            }
        )
        tasks.append(
            {
                "id": "t2",
                "agent": "scout",
                "action": "triage",
                "target": "all",
                "depends_on": ["t1"],
                "why": "rank by the orders",
            }
        )
    n = len(tasks)
    for cid in queued:
        a, f, r = f"t{n + 1}", f"t{n + 2}", f"t{n + 3}"
        tasks += [
            {
                "id": a,
                "agent": "trace",
                "action": "analyse",
                "target": cid,
                "depends_on": [],
                "why": "is it really affected",
            },
            {
                "id": f,
                "agent": "mend",
                "action": "fix",
                "target": cid,
                "depends_on": [a],
                "why": "pick and verify the upgrade",
            },
            {
                "id": r,
                "agent": "herald",
                "action": "review",
                "target": cid,
                "depends_on": [f],
                "why": "pull request or VEX, after approval",
            },
        ]
        n += 3
    tasks.append(
        {
            "id": f"t{n + 1}",
            "agent": "warden",
            "action": "report",
            "target": "all",
            "depends_on": [t["id"] for t in tasks],
            "why": "summarise",
        }
    )
    return {"tasks": tasks, "rationale": "Rule-based plan (no model answered)."}


def plan(orders: dict, situation: str, phase: str, queued: list[str], previous: dict | None = None) -> dict:
    """Ask Warden for a plan; validate it; one repair round; rules as the last resort."""
    known = {
        c["id"]
        for c in cases.listing(status=["open", "queued", "analysing", "analysed", "fixing", "awaiting_approval"])
    }
    repos = {r["name"].lower() for r in watched_repos()} | {r["full_name"].lower() for r in watched_repos()}
    table = [
        {
            "case_id": c["id"],
            "repo": c["repo"],
            "package": f"{c['package']}@{c['version']}",
            "advisory": c["advisory"],
            "severity": c["severity"],
            "status": c["status"],
            "verdict": (c.get("verdict") or {}).get("status"),
        }
        for c in cases.listing()
        if c["id"] in set(queued) or c["status"] in ("analysed", "fixing", "awaiting_approval")
    ]

    untriaged = [c for c in cases.listing(status=["open"])]
    summary: dict[str, dict[str, int]] = {}
    for c in untriaged:
        summary.setdefault(c["repo"].split("/")[-1], {}).setdefault(c["severity"] or "unknown", 0)
        summary[c["repo"].split("/")[-1]][c["severity"] or "unknown"] += 1

    def open_cases() -> str:
        """Cases in progress (queued, analysed, fixing, awaiting approval) with their verdicts, and a count of the
        cases nobody has triaged yet, by repository and severity. Untriaged cases need a triage task first."""
        return json.dumps(
            {"in_progress": table, "untriaged_by_repository": summary, "untriaged_total": len(untriaged)}, indent=1
        )

    task = (
        f"Standing orders: {json.dumps(orders)}\nWhat just happened: {situation}\nPhase: {phase}\n"
        f"Queued cases: {queued}\nPrevious plan (may be null): {json.dumps(previous)[:3000] if previous else 'null'}\n\n"
        "If Scout has not triaged in this goal yet (no queued cases), untriaged cases need a triage task first. "
        "Once Scout has queued cases, triage is done for this goal: give each queued case an analyse task; "
        "the cases Scout deferred wait for a later run. "
        "Write the plan as tasks with dependencies. Actions: sweep (scout, target all or a repository), triage (scout), "
        "analyse (trace, a case), fix (mend, a case, after its analyse), review (herald, a case, after fix, or after analyse when "
        "the case may be not affected), report (warden, last). Independent cases can run in parallel. Keep finished work; "
        "drop tasks the new situation makes pointless, and say why in the rationale."
    )
    for _attempt in range(2):
        out = run_agent(
            "warden", WARDEN, task, [make_tool(open_cases)], Plan, max_steps=4, submit_description="Submit the plan."
        )
        if not out.ok:
            break
        candidate = out.answer
        problems = validate(candidate, known, repos)
        if not problems:
            events.emit(
                "plan",
                f"Plan with {len(candidate['tasks'])} tasks. {candidate['rationale']}",
                agent="warden",
                data={"plan": candidate},
            )
            return candidate
        events.emit(
            "plan",
            f"Plan rejected by the validator: {'; '.join(problems[:4])}",
            agent="warden",
            data={"problems": problems},
        )
        task += f"\n\nYour last plan failed these checks; fix them: {problems[:6]}"
    fallback = rule_plan(orders, queued, phase)
    events.emit(
        "plan", f"Using the rule-based plan ({len(fallback['tasks'])} tasks).", agent="warden", data={"plan": fallback}
    )
    return fallback
