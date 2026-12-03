"""A judge on a different model family: checks Vera's verdict from a compact case file.

Why (SCARVA, arXiv 2611.26131): an agent that grades its own work tends to confirm it, and judges from
another model family, who see the analysis and a record of what was actually done (not the source),
gave the largest gains. Here the judge runs on Groq's GPT-OSS while Vera runs on Gemini, so their blind
spots differ. It reads:
  - the advisory's facts and the installed version,
  - the verdict, its conditions, and each claim WITH the exact lines it cites,
  - govulncheck's answer (Go), and the log of what this investigation actually searched.
It scores five dimensions (0-2), says whether the verdict holds, and lists concrete problems. It never
changes the verdict itself: its problems go back to Vera, who checks each with her tools and decides
(guard/agents/vera.py: revise). A judge's mistake therefore costs a second look, not a wrong answer.
"""

from __future__ import annotations

import json
import os
import re
import time

from pydantic import BaseModel, Field, ValidationError

from .. import events, llm

JUDGE_MODEL = os.environ.get("GUARD_JUDGE_MODEL", "groq:openai/gpt-oss-120b")
MAX_CHARS = 14000  # about 3,500 tokens: inside Groq's free per-minute token limit
# The judge model reasons before it answers; at 900 the reasoning used up the budget and 13 of 33 replies on the
# dev run were cut off (6 of 20 cases went unjudged). 2,500 plus the case file stays under 8,000 tokens a minute.
JUDGE_MAX_TOKENS = 2500


class JudgeReport(BaseModel):
    version: int = Field(ge=0, le=2, description="Is the installed version, and whether it is affected, established?")
    reachability: int = Field(
        ge=0, le=2, description="Is reaching (or not reaching) the vulnerable code shown by searches?"
    )
    conditions: int = Field(ge=0, le=2, description="Are the advisory's trigger conditions each checked with evidence?")
    evidence: int = Field(ge=0, le=2, description="Do the cited lines actually say what the claims say?")
    reason_fit: int = Field(ge=0, le=2, description="Does the chosen category fit its definition?")
    holds: bool = Field(description="Does the verdict hold on this record?")
    problems: list[str] = Field(default_factory=list, max_length=4, description="Concrete, checkable problems.")


DEFINITIONS = """Categories:
- vulnerable: the vulnerable code is reached and triggerable in this repository.
- code_not_present: the vulnerable code is not in what the project installs (absent, or the installed version is fixed).
- code_not_reachable: a vulnerable version is installed, but nothing in the project reaches the vulnerable code.
- requires_configuration: reachable only with an option the project or its users can turn on, which is off here.
- requires_environment: needs a runtime, platform or deployment the project does not have."""

PROMPT = """You are an independent judge of a security analysis. You cannot see the repository: judge only from
the record below. An analyst concluded whether a repository is affected by a vulnerability in one of its
dependencies. Check the record the way a careful senior reviewer would:
- Does every claim rest on cited lines that really say it? Quoted lines are what the analyst actually read.
- If the verdict says the code is not reached, does the search log show searches that could have found it?
  Not finding something that was never searched for is not evidence.
- Is the installed version shown to be inside (or outside) the affected range?
- Does the chosen category match its definition below?
Set holds to false only when a problem could change the answer: the status (affected or not) or the category.
A record that is thin but points the right way holds; say what would strengthen it only if the answer could change.
A govulncheck result is evidence gathered by the system: weigh it like a cited line.

{definitions}

{record}

Answer with ONE JSON object and nothing else, with these keys:
version, reachability, conditions, evidence, reason_fit (each 0, 1 or 2), holds (true or false),
problems (at most 4 short strings, each a concrete thing the analyst should check; empty if it holds)."""


def _cited(ev, cite: str) -> str:
    """The text a citation points to, as the analyst saw it."""
    m = re.match(r"^(.+):(\d+)(?:-(\d+))?$", cite.strip())
    if m and m.group(1) in ev.lines:
        a = int(m.group(2))
        b = int(m.group(3) or a)
        rows = [ev.lines[m.group(1)].get(i) for i in range(a, min(b, a + 3) + 1)]
        text = " | ".join(r.strip() for r in rows if r)
        return text[:220] if text else "(line not in what the analyst read)"
    if cite in ev.chunks:
        return ev.chunks[cite][:220].replace("\n", " ")
    return "(not found in what the analyst read)"


def case_file(ctx, advisory_id: str, verdict: dict) -> str:
    a = ctx.advisory
    parts = [
        f"Advisory: {advisory_id}" + (f" ({a.id})" if a and a.id != advisory_id else ""),
        f"Summary: {(a.summary if a else '')[:300]}",
        f"Package: {ctx.package} ({ctx.ecosystem}), installed version: {ctx.version or 'unknown'}",
    ]
    if a and a.vulnerable_functions:
        parts.append("Functions the advisory names: " + ", ".join(a.vulnerable_functions[:8]))
    g = getattr(ctx, "govuln", None) or {}
    if g.get("available"):
        parts.append(f"govulncheck (the Go team's call graph, run by the system, not the analyst): {g.get('meaning')}")
        for chain in (g.get("call_paths") or [])[:2]:
            frames = " <- ".join(f"{f['function']} ({f['cite']})" for f in chain.get("called_from", [])[:3])
            parts.append(f"    {chain.get('vulnerable_symbol')} <- {frames}")
    parts.append(f"Searches this investigation ran: {', '.join(getattr(ctx, 'searched', [])[:30]) or 'none'}")
    parts.append(
        f"\nVERDICT: {verdict['status']} ({verdict['justification']}), confidence {float(verdict.get('confidence') or 0):.2f}"
    )
    parts.append(f"Account: {(verdict.get('how_used') or '')[:500]}")
    parts.append("Conditions checked:")
    for c in (verdict.get("conditions") or [])[:8]:
        parts.append(f"- {c.get('condition', '')[:200]} -> met: {c.get('met')}")
        for cite in (c.get("citations") or [])[:2]:
            parts.append(f"    {cite}: {_cited(ctx.evidence, cite)}")
    parts.append("Claims:")
    for c in (verdict.get("claims") or [])[:8]:
        parts.append(f"- {c.get('text', '')[:220]}")
        for cite in (c.get("citations") or [])[:2]:
            parts.append(f"    {cite}: {_cited(ctx.evidence, cite)}")
    text = "\n".join(parts)
    return text[:MAX_CHARS]


def _json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON object in the reply")
    return json.loads(m.group(0))


def _tidy(raw: dict) -> dict:
    """Small slips a careful reader would forgive: more than four problems (keep the first four), a score
    outside 0-2 (clamp it), problems given as one string."""
    if isinstance(raw.get("problems"), str):
        raw["problems"] = [raw["problems"]] if raw["problems"].strip() else []
    if isinstance(raw.get("problems"), list):
        raw["problems"] = [str(x) for x in raw["problems"] if str(x).strip()][:4]
    for k in ("version", "reachability", "conditions", "evidence", "reason_fit"):
        if isinstance(raw.get(k), (int, float)):
            raw[k] = max(0, min(2, int(raw[k])))
    return raw


def _ask(provider: str, model: str, messages: list):
    """One request; a per-minute rate limit is waited out (up to twice), a daily one is not."""
    for _wait in range(3):
        try:
            return llm.make(provider, model, max_tokens=JUDGE_MAX_TOKENS).invoke(messages)
        except Exception as exc:
            text = str(exc)
            per_minute = "429" in text and (
                "per minute" in text.lower() or "tokens per minute" in text.lower() or "TPM" in text
            )
            if not per_minute or _wait == 2:
                raise
            m = re.search(r"try again in ([\d.]+)s", text)
            time.sleep(min(65.0, float(m.group(1)) + 1 if m else 30.0))
    raise RuntimeError("unreachable")


def judge(ctx, advisory_id: str, verdict: dict) -> dict | None:
    """The judge's report, or None when its model is unavailable (out of quota, too large, not configured)."""
    from langchain_core.messages import HumanMessage

    if os.environ.get("GUARD_JUDGE", "1") == "0" or ":" not in JUDGE_MODEL:
        return None
    provider, model = JUDGE_MODEL.split(":", 1)
    prompt = PROMPT.format(definitions=DEFINITIONS, record=case_file(ctx, advisory_id, verdict))
    messages = [HumanMessage(prompt)]
    for _attempt in range(2):
        t0 = time.perf_counter()
        try:
            msg = _ask(provider, model, messages)
        except Exception as exc:  # out of quota, too large, network: the verdict goes on without a judge
            llm.record("judge", provider, model, round((time.perf_counter() - t0) * 1000), (0, 0), error=str(exc)[:500])
            events.emit("model", f"The judge could not answer: {llm.plain_reason(str(exc))}.", agent="vera")
            return None
        llm.record("judge", provider, model, round((time.perf_counter() - t0) * 1000), llm.usage_of(msg))
        try:
            report = JudgeReport.model_validate(_tidy(_json(llm.text_of(msg)))).model_dump()
            report["model"] = model
            report["score"] = sum(
                report[k] for k in ("version", "reachability", "conditions", "evidence", "reason_fit")
            )
            return report
        except (ValueError, ValidationError) as exc:
            messages += [msg, HumanMessage(f"That was not valid ({str(exc)[:200]}). Reply with the JSON object only.")]
    return None
