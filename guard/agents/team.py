"""Scout's triage, Mend's upgrade choice and Iris's review: the three agents between the
sweep and the pull request. Each is one agent loop with its own tools and its own typed
answer; the graph (guard.graph) decides when each runs."""

from __future__ import annotations

import json
import os
import re
from typing import Literal

from pydantic import BaseModel, Field

from .. import cases, events
from ..rag.cite import Evidence
from ..tools import changelog, http, registry, versions
from ..tools.advisories import Advisory
from .base import make_tool, run_agent
from .personas import IRIS, MEND, SCOUT

# ---------- Scout: which cases matter now ----------


class Deferral(BaseModel):
    case_id: str
    reason: str


class Triage(BaseModel):
    queue: list[str] = Field(description="Case ids to hand to Vera now, most urgent first.")
    defer: list[Deferral] = Field(
        default_factory=list, description="Case ids left for later, each with the order or fact that justifies it."
    )
    note: str = Field(description="One or two sentences for the Floor.")


TRIAGE_SHOWN = 25  # rows the model sees
QUEUE_MAX = 6  # cases Vera takes per run (free model quota); GUARD_QUEUE_MAX overrides it


def queue_max(override: int | None = None) -> int:
    return override or int(os.environ.get("GUARD_QUEUE_MAX") or QUEUE_MAX)


RANK = {"low": 1, "moderate": 2, "high": 3, "critical": 4}


def prefilter(rows: list[dict], orders: dict) -> tuple[list[dict], list[dict]]:
    """Rules first: drop what the orders exclude, rank the rest by severity and exploit probability."""
    floor = RANK.get(orders.get("severity_min", "high"), 3)
    keep, drop = [], []
    for r in rows:
        dev = (r.get("fix") or {}).get("dev")
        if RANK.get(r["severity"] or "", 0) < floor or (dev and not orders.get("include_dev", False)):
            drop.append(r)
        else:
            keep.append(r)
    keep.sort(key=lambda r: (-bool(r.get("kev")), -RANK.get(r["severity"] or "", 0), -(r.get("epss") or 0)))
    return keep, drop


def scout_triage(case_ids: list[str], orders: dict, limit: int | None = None) -> dict:
    allrows = [c for c in cases.listing() if c["id"] in set(case_ids)]
    keep, dropped = prefilter(allrows, orders)
    rows = keep[:TRIAGE_SHOWN]
    events.emit(
        "say",
        f"{len(allrows)} open cases: {len(dropped)} set aside by the standing orders (severity, dev-only), {len(keep)} ranked; showing the top {len(rows)}.",
        agent="scout",
    )
    table = [
        {
            "case_id": r["id"],
            "repo": r["repo"],
            "package": f"{r['ecosystem']}:{r['package']}@{r['version']}",
            "advisory": r["advisory"],
            "severity": r["severity"],
            "epss": r["epss"],
            "known_exploited": bool(r.get("kev")),
            "dev_only": (r.get("fix") or {}).get("dev"),
            "direct": (r.get("fix") or {}).get("direct"),
            "summary": (r["summary"] or "")[:140],
        }
        for r in rows
    ]

    def advisory_details(case_id: str) -> str:
        """Full advisory text for one case."""
        c = cases.get(case_id)
        if not c or not c.get("advisory_data"):
            return "unknown case"
        d = c["advisory_data"]["data"]
        return json.dumps(
            {k: d.get(k) for k in ("id", "aliases", "summary", "severity", "cvss", "cwes", "details")}, default=str
        )[:4000]

    task = (
        f"Standing orders: {json.dumps(orders)}\n\nOpen cases from the sweep:\n{json.dumps(table, indent=1, default=str)}\n\n"
        f"Queue at most {queue_max(limit)} cases Vera should analyse now (the most urgent and most likely to matter) and defer the rest, following the standing orders "
        "(severity threshold, whether dev-only dependencies count, scope). Several cases for the same package and version "
        "can be queued together; Vera looks at each advisory separately. A case marked known_exploited (on CISA's list "
        "of vulnerabilities exploited in the wild) goes first, whatever its severity."
    )
    out = run_agent(
        "scout",
        SCOUT,
        task,
        [make_tool(advisory_details)],
        Triage,
        max_steps=5,
        submit_description="Submit the triage.",
    )
    if not out.ok:
        # No model answered: fall back to the rule (orders' severity threshold).
        floor = {"low": 1, "moderate": 2, "high": 3, "critical": 4}.get(orders.get("severity_min", "moderate"), 2)
        rank = {"low": 1, "moderate": 2, "high": 3, "critical": 4}
        q = [
            r["case_id"]
            for r in table
            if rank.get(r["severity"] or "", 0) >= floor and (orders.get("include_dev", False) or not r["dev_only"])
        ][: queue_max(limit)]
        events.emit(
            "say", f"Triage by rule (no model answered): {len(q)} queued by the severity threshold.", agent="scout"
        )
        return {
            "queue": q,
            "defer": [
                {"case_id": r["case_id"], "reason": "below the severity threshold or dev-only"}
                for r in table
                if r["case_id"] not in q
            ],
            "note": "Triage by rule.",
        }
    ans = out.answer
    valid = {r["case_id"] for r in table}
    ans["queue"] = [c for c in ans["queue"] if c in valid][: queue_max(limit)]
    ans["defer"] = [d for d in ans["defer"] if d["case_id"] in valid]
    events.emit("say", ans["note"], agent="scout")
    return ans


# ---------- Mend: which version, and is it safe ----------


class FixChoice(BaseModel):
    target_version: str | None = Field(
        description="The version to upgrade to, or null if no acceptable version exists."
    )
    bump: Literal["patch", "minor", "major", "none"]
    rationale: str
    breaking_risks: list[str] = Field(
        default_factory=list,
        description="Anything in the release notes or peer requirements that could break the build, with citations like log:pkg@version.",
    )
    citations: list[str] = Field(default_factory=list)
    blocked_reason: str | None = Field(
        default=None, description="When target_version is null: why, and what the developer could decide."
    )


def mend_choose(case: dict, advisory: Advisory, orders: dict, tried: list[str]) -> tuple[dict | None, Evidence]:
    eco, pkg, ver = case["ecosystem"], case["package"], case["version"]
    ev = Evidence()
    allow_major = bool(orders.get("allow_major", False))
    frozen = [f for f in orders.get("freeze", []) if (f.get("package") or "").lower() == pkg.lower()]

    def upgrade_candidates() -> str:
        """The smallest safe version under the standing orders, plus the alternatives."""
        info = registry.info(eco, pkg)
        avail = registry.released_versions(info)
        affected = advisory.affected_for(eco, pkg)
        strict = versions.choose_upgrade(eco, ver, avail, affected, allow_major=allow_major, exclude=set(tried))
        loose = versions.choose_upgrade(eco, ver, avail, affected, allow_major=True, exclude=set(tried))
        later = [
            v
            for v in avail
            if versions.safe_parse(eco, v) and versions.safe_parse(eco, v) > versions.safe_parse(eco, ver)
        ][-5:]
        return json.dumps(
            {
                "current": ver,
                "choice_under_orders": strict.__dict__,
                "choice_if_major_allowed": loose.__dict__,
                "latest_releases": later,
                "already_tried_and_failed": tried,
                "fixed_in_per_advisory": advisory.fixed_in(eco, pkg),
                "source_repo": info.source_repo,
                "frozen_by_orders": frozen,
                # how settled each choice is: its age and how many people already run it
                "adoption": {
                    v: registry.adoption(info, v) for v in dict.fromkeys([strict.version, loose.version]) if v
                },
            }
        )

    def release_notes(target: str) -> str:
        """Release notes between the installed version and `target` (cite as log:package@version)."""
        info = registry.info(eco, pkg)
        notes = changelog.notes_between(info.source_repo, eco, ver, target)
        for n in notes:
            ev.add_chunk(f"log:{pkg}@{n.version}", n.body)
        if not notes:
            return "No release notes found between these versions."
        return json.dumps(
            [
                {
                    "cite": f"log:{pkg}@{n.version}",
                    "title": n.title,
                    "breaking_hint": n.breaking_hint,
                    "text": n.body[:1500],
                }
                for n in notes[:12]
            ],
            indent=1,
        )

    def peer_requirements(target: str) -> str:
        """npm only: the required (non-optional) peer dependencies of the target version, each against the
        version the repository has installed, and whether it satisfies the range."""
        if eco != "npm":
            return "Not an npm package; no peer requirements."
        info = registry.info(eco, pkg)
        installed = cases.installed(case["repo"], eco)
        rows = []
        for peer, spec in info.peers.get(target, {}).items():
            have = installed.get(peer.lower())
            rows.append(
                {
                    "peer": peer,
                    "needs": spec,
                    "installed": have or "not installed",
                    "satisfied": versions.npm_satisfies(have, spec) if have else False,
                }
            )
        return json.dumps(
            {"target": target, "required_peers": rows, "note": "optional peers are left out; they are not needed"}
        )

    task = (
        f"Case: {case['repo']} has {eco}:{pkg}@{ver}, affected by {advisory.id} ({advisory.severity}). Standing orders: {json.dumps(orders)}.\n"
        "Pick the version to upgrade to. Respect the orders (major upgrades only if allowed; frozen packages are not touched). "
        "Read the release notes for breaking changes and cite them. Weigh how settled each choice is (upgrade_candidates gives its age "
        "and, for npm, its share of last week's downloads): a release out for days that almost nobody runs is a risk worth naming. "
        "If no acceptable version exists, set target_version to null and explain the decision the developer must make."
    )
    out = run_agent(
        "mend",
        MEND,
        task,
        [make_tool(upgrade_candidates), make_tool(release_notes), make_tool(peer_requirements)],
        FixChoice,
        evidence=ev,
        max_steps=7,
        submit_description="Submit the upgrade choice.",
    )
    if not out.ok:
        return None, ev
    ans = out.answer
    if frozen and ans.get("target_version"):
        ans["target_version"], ans["bump"] = None, "none"
        ans["blocked_reason"] = f"{pkg} is frozen by a standing order ({frozen[0].get('until') or 'no end date'})."
    if ans.get("target_version"):
        # The model may only pick a version the deterministic check accepts.
        try:
            info = registry.info(eco, pkg)
            ok = ans["target_version"] in info.versions and not any(
                versions.in_osv_range(eco, ans["target_version"], a) for a in advisory.affected_for(eco, pkg)
            )
        except http.ToolUnavailable:
            ok = True
        if not ok:
            events.emit(
                "error",
                f"Mend proposed {ans['target_version']}, which is not a released version outside the affected ranges. Rejected.",
                agent="mend",
            )
            ans["target_version"], ans["bump"] = None, "none"
            ans["blocked_reason"] = "the proposed version failed the version check"
        else:
            ans["bump"] = versions.bump_kind(eco, ver, ans["target_version"])
            try:  # recorded with the choice, so the case page can show how settled the release is
                ans["adoption"] = registry.adoption(registry.info(eco, pkg), ans["target_version"])
            except http.ToolUnavailable:
                pass
    return ans, ev


# ---------- Iris: review, then a pull request or a VEX statement ----------


class Review(BaseModel):
    action: Literal["pull_request", "vex_not_affected", "send_back", "hold"]
    title: str = Field(description="Pull request title or VEX statement headline.")
    body: str = Field(
        description="Markdown: what changes, why (with citations), how it was checked, what to watch for."
    )
    concerns: list[str] = Field(default_factory=list)
    reason: str = Field(description="Why this action.")


def herald_review(case: dict, verdict: dict | None, fix: dict | None, ci: dict | None) -> dict | None:
    def case_file() -> str:
        """Everything known about the case: advisory, Vera's verdict with citations, Mend's choice, the CI result."""
        return json.dumps(
            {
                "case": {
                    k: case.get(k) for k in ("id", "repo", "ecosystem", "package", "version", "advisory", "severity")
                },
                "verdict": verdict,
                "fix": fix,
                "ci": ci,
            },
            default=str,
            indent=1,
        )[:9000]

    task = (
        "Review this case and choose the action. pull_request: affected, a fix exists and CI passed (or could not run, which you must say plainly). "
        "vex_not_affected: Vera showed the repository is not affected; write the statement with its citations. "
        "send_back: the fix or verdict has a gap Mend or Vera must close (say what). hold: the developer must decide something first. "
        "Write the body for a maintainer with two minutes; keep every citation from the verdict."
    )
    out = run_agent(
        "iris",
        IRIS,
        task,
        [make_tool(case_file)],
        Review,
        max_steps=5,
        submit_description="Submit the review.",
        critic=herald_critic(verdict, fix),
    )
    return out.answer if out.ok else None


CITE = re.compile(r"(?:adv|fix|kb|log):[\w./@:#-]+|[\w./-]+\.\w+:\d+")


def herald_critic(verdict: dict | None, fix: dict | None = None):
    """Iris may only repeat what the team established: every citation in the write-up must be one
    of Vera's checked citations or a release note Mend cited, and a not-affected statement must
    cite at least one."""
    supported = {
        c
        for claim in (verdict or {}).get("claims", [])
        if claim.get("supported", True)
        for c in claim.get("citations", [])
    }
    mend = fix or {}
    supported |= set(mend.get("citations") or [])
    supported |= {c.rstrip(".,;:)") for risk in mend.get("breaking_risks") or [] for c in CITE.findall(risk)}

    def critic(review: dict) -> str | None:
        cited = {c.rstrip(".,;:)") for c in CITE.findall(review.get("body", ""))}
        unknown = sorted(c for c in cited if c not in supported)
        if unknown:
            return (
                f"These citations are not in Vera's checked evidence: {unknown[:5]}. Use only the verdict's "
                "citations, and drop any claim they do not support (for example where the project is deployed)."
            )
        if review["action"] == "vex_not_affected" and supported and not cited:
            return "A not-affected statement must cite the evidence for it: copy the verdict's citations."
        return None

    return critic
