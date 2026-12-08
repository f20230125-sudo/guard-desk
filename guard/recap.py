"""What each agent did lately, in plain words (the site's Live page).

Rules only, no model: the sentences are built from the event log, so they cost nothing and
can never claim something the log does not show. Each agent gets a few short lines a
first-time visitor can read without knowing the vocabulary.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import case as sql_case
from sqlalchemy import select

from . import db

AGENTS = ["warden", "scout", "vera", "mend", "iris"]

PLAIN_REASON = {
    "code_not_present": "the vulnerable code is not in the project",
    "code_not_reachable": "the project never runs the vulnerable code",
    "requires_configuration": "it needs a setting the project does not turn on",
    "requires_environment": "it needs a setup the project does not have",
}

NOT_AFFECTED = "“not affected” statement"

IDLE = {
    "warden": "Quiet hour: no new goals, nothing to plan.",
    "scout": "Quiet hour: no check was due.",
    "vera": "Quiet hour: no alerts to investigate.",
    "mend": "Quiet hour: nothing needed fixing.",
    "iris": "Quiet hour: nothing to write up.",
}


def _aware(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _num(pattern: str, text: str) -> int | None:
    m = re.search(pattern, text)
    return int(m.group(1)) if m else None


def _clip(text: str, limit: int) -> str:
    """Cut at a word boundary, with an ellipsis."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:.") + "…"


def _plural(n: int, word: str, many: str | None = None) -> str:
    return f"{n} {word if n == 1 else (many or word + 's')}"


def summarise(rows: list[dict], cases_by_id: dict[str, dict]) -> dict[str, dict]:
    """Per agent: plain lines, how busy it was, and when it last did something."""
    by_agent: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_agent[r["agent"]].append(r)
    out: dict[str, dict] = {}
    for agent in AGENTS:
        ev = by_agent.get(agent, [])
        says = [e["text"] for e in ev if e["kind"] in ("say", "plan", "approval", "done", "start", "tool")]
        lines: list[str] = []
        if agent == "warden":
            goals = [e["text"].removeprefix("Started: ") for e in ev if e["kind"] == "start"]
            if goals:
                lines.append(f"Took on {_plural(len(goals), 'job')}, the latest: “{_clip(goals[-1], 90)}”")
            plans = sum(1 for e in ev if e["kind"] == "plan" and e["text"].startswith("Plan with"))
            replans = sum(1 for t in says if t.startswith("Replanned"))
            if plans:
                lines.append(f"Wrote {_plural(plans, 'plan')} and split the work between the team.")
            if replans:
                lines.append(f"Changed the plan {_plural(replans, 'time')} when something new came up.")
            checks = sum(1 for t in says if t.startswith("Plan check"))
            if checks:
                lines.append(f"Caught {_plural(checks, 'gap')} in a plan and fixed it before it ran.")
        elif agent == "scout":
            sweeps = [t for t in says if t.startswith("Checked ")]
            if sweeps:
                n = _num(r"Checked (\d+) repositor", sweeps[-1]) or 0
                new = sum(_num(r"(\d+) new case", t) or 0 for t in sweeps)
                lines.append(
                    f"Checked {_plural(n, 'repository', 'repositories')} for security alerts"
                    + (f" and found {_plural(new, 'new one')}." if new else "; nothing new turned up.")
                )
            sorted_ = [t for t in says if "set aside" in t]
            if sorted_:
                total = _num(r"(\d+) open cases", sorted_[-1]) or 0
                aside = _num(r"(\d+) set aside", sorted_[-1]) or 0
                lines.append(f"Sorted {total} open alerts: {aside} don't meet Uzair's rules (too minor, or test-only).")
            picked = [_num(r"(\d+)", t) or 0 for t in says if t.startswith(("Queued", "Triage by rule"))]
            if picked:
                lines.append(
                    f"Picked the {picked[-1]} most urgent for Vera to investigate."
                    if picked[-1]
                    else "Found nothing urgent enough for Vera."
                )
        elif agent == "vera":
            verdicts = [e for e in ev if e["kind"] == "verdict" and (e.get("data") or {}).get("verdict")]
            if verdicts:
                real = [e for e in verdicts if e["data"]["verdict"]["status"] == "affected"]
                lines.append(
                    f"Investigated {_plural(len(verdicts), 'alert')}: "
                    f"{_plural(len(real), 'real problem')}, {len(verdicts) - len(real)} harmless."
                )
                # Older events carry no case id; Vera's own "takes X on repo" line still names the repository.
                # Only when the advisory was taken on a single repository: parallel cases of one
                # advisory cannot be told apart from the text, and a wrong name is worse than none.
                took: dict[str, set[str]] = defaultdict(set)
                for e in ev:
                    m = re.match(r"Vera takes (\S+) on ([^@\s]+)", e["text"]) if e["kind"] == "handoff" else None
                    if m:
                        took[m.group(1)].add(m.group(2).split("/")[-1].rstrip("."))
                # one line per repository and finding (two advisories with the same outcome read as one)
                found: dict[str, int] = {}
                for e in verdicts:
                    v = e["data"]["verdict"]
                    c = cases_by_id.get(e.get("case_id") or "") or {}
                    adv = (re.match(r"Verdict on (\S+?):", e["text"]) or [None, None])[1]
                    if c:
                        where = f"{c['repo'].split('/')[-1]} ({c['package']})"
                    else:
                        repos = took.get(adv or "", set())
                        name = next(iter(repos)) if len(repos) == 1 else "one of the repositories"
                        where = name + (f" ({adv})" if adv else "")
                    if v["status"] == "affected":
                        line = f"{where}: a real problem, its code uses the vulnerable part."
                    else:
                        why = PLAIN_REASON.get(v.get("justification", ""), "the risky part is never used")
                        line = f"{where}: harmless, because {why}."
                    n = found.pop(line, 0)  # re-insert, so the order follows the latest verdict
                    found[line] = n + 1
                for line, n in list(found.items())[-3:]:
                    lines.append(line if n == 1 else line.replace(": ", f": {n} alerts, ", 1))
        elif agent == "mend":
            skipped = sum(1 for t in says if "nothing to upgrade" in t)
            ci = [t for t in says if t.startswith(("Started CI", "CI "))]
            if ci:
                lines.append(
                    f"Tested {_plural(len([t for t in ci if t.startswith('Started')]) or 1, 'upgrade')} on GitHub."
                )
            if skipped:
                lines.append(f"Skipped {_plural(skipped, 'upgrade')} Vera showed were not needed.")
        elif agent == "iris":
            waiting = sum(1 for e in ev if e["kind"] == "approval" and e["text"].startswith("Waiting for you"))
            filed = sum(1 for t in says if t.startswith("Recorded the VEX"))
            prs = sum(1 for t in says if t.startswith("Pull request"))
            if waiting:
                lines.append(f"Wrote up {_plural(waiting, 'finding')} and asked Uzair to approve.")
            if filed:
                lines.append(f"Filed {_plural(filed, NOT_AFFECTED)} after Uzair said yes.")
            if prs:
                lines.append(f"Prepared {_plural(prs, 'pull request')}.")
        errors = sum(1 for e in ev if e["kind"] == "error")
        if errors and lines:
            lines.append(f"Hit {_plural(errors, 'snag')} (busy models, limits) and worked around them.")
        last = max((_aware(e["at"]) for e in ev), default=None)
        kinds = Counter(e["kind"] for e in ev)
        out[agent] = {
            "lines": lines or [IDLE[agent]],
            "quiet": not lines,
            "steps": len(ev),
            "model_calls": kinds.get("model", 0),
            "tool_calls": kinds.get("tool", 0),
            "last_at": last.isoformat() if last else None,
        }
    return out


def recap(minutes: int = 60, thread: str | None = None) -> dict:
    since = datetime.now(UTC) - timedelta(minutes=minutes)
    E = db.events.c
    # the summary reads an event's data only for verdicts: the rest come without it (less to transfer)
    cols = [c for c in db.events.columns if c.name != "data"]
    cols.append(sql_case((E.kind == "verdict", E.data), else_=None).label("data"))
    q = select(*cols).where(E.at >= since)
    if thread:
        q = select(*cols).where(E.thread_id == thread)
    with db.tx() as conn:
        rows = [dict(r) for r in conn.execute(q.order_by(db.events.c.id)).mappings()]
        ids = {r["case_id"] for r in rows if r.get("case_id")}
        cases_by_id = (
            {
                r["id"]: dict(r)
                for r in conn.execute(
                    # the recap names a case by repository and package: nothing else is read
                    select(db.cases.c.id, db.cases.c.repo, db.cases.c.package).where(db.cases.c.id.in_(ids))
                ).mappings()
            }
            if ids
            else {}
        )
    return {
        "since": since.isoformat(),
        "minutes": minutes,
        "events": len(rows),
        "agents": summarise(rows, cases_by_id),
    }
