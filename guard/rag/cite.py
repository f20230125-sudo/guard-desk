"""Checking the citations an agent gives.

A claim may cite a retrieved chunk id (`adv:...`, `fix:...`, `code:...`, `cfg:...`,
`log:...`, `kb:...`) or a `path:line` it read with the code tools. A citation is valid
when it was actually seen during this case, and when any quoted text in it really
appears there. Anything else is marked unsupported, so a made-up file or line never
reaches a pull request or a VEX statement.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

PATH_LINE = re.compile(r"^([\w./@+-]+):(\d+)(?:-(\d+))?$")


@dataclass
class Evidence:
    """Everything the agents saw for one case: chunk texts by id, and file lines read."""

    chunks: dict[str, str] = field(default_factory=dict)
    lines: dict[str, dict[int, str]] = field(default_factory=dict)  # path -> {line: text}

    def add_chunk(self, cid: str, text: str) -> None:
        self.chunks[cid] = text

    def add_lines(self, path: str, numbered: dict[int, str]) -> None:
        self.lines.setdefault(path, {}).update(numbered)

    def add_read_output(self, path: str, text: str) -> None:
        """Parse the numbered output of `Workspace.read` back into lines."""
        nums = {}
        for row in text.splitlines()[1:]:
            m = re.match(r"^\s*(\d+)  (.*)$", row)
            if m:
                nums[int(m.group(1))] = m.group(2)
        self.add_lines(path, nums)


@dataclass
class Check:
    citation: str
    ok: bool
    why: str


def check(citation: str, evidence: Evidence, quote: str | None = None) -> Check:
    c = citation.strip().strip("`[]() ")
    if c not in evidence.chunks and c.startswith(("code:", "cfg:")):
        # Models often write a chunk prefix in front of a file reference (code:src/app.py:12):
        # that is still a claim about a file line, so check it as one.
        c = c.split(":", 1)[1]
        if not PATH_LINE.match(c):  # cfg:<path> with no line: the whole retrieved config chunk
            cid = f"cfg:{c}"
            if cid in evidence.chunks:
                return Check(cid, True, "retrieved")
    if c in evidence.chunks:
        if quote and _norm(quote) not in _norm(evidence.chunks[c]):
            return Check(c, False, "the quoted text is not in that source")
        return Check(c, True, "retrieved")
    m = PATH_LINE.match(c)
    if m:
        path, a = m.group(1), int(m.group(2))
        b = int(m.group(3) or a)
        seen = evidence.lines.get(path, {})
        if not seen:
            # A path:line inside a retrieved code chunk counts as seen.
            for cid, text in evidence.chunks.items():
                if cid.startswith(("code:", "cfg:")) and path in cid:
                    for row in text.splitlines()[1:]:
                        mm = re.match(r"^\s*(\d+)  (.*)$", row)
                        if mm:
                            evidence.lines.setdefault(path, {})[int(mm.group(1))] = mm.group(2)
            seen = evidence.lines.get(path, {})
        if not any(n in seen for n in range(a, b + 1)):
            return Check(c, False, "that file and line were never read in this case")
        if quote:
            span = " ".join(seen.get(n, "") for n in range(a, b + 1))
            if _norm(quote) not in _norm(span):
                return Check(c, False, "the quoted text is not on those lines")
        return Check(c, True, "read")
    if c.startswith("http"):
        known = any(c in t or c.split("#")[0] in t for t in evidence.chunks.values())
        return Check(
            c, known, "linked from a retrieved source" if known else "a link that no retrieved source contains"
        )
    return Check(c, False, "not a citation form the desk recognises")


def check_all(claims: list[dict], evidence: Evidence) -> tuple[list[dict], float]:
    """Mark each claim's citations; return the claims and the share of valid citations."""
    total, good = 0, 0
    for claim in claims:
        results = []
        for cit in claim.get("citations", []) or []:
            r = check(
                cit if isinstance(cit, str) else cit.get("id", ""),
                evidence,
                None if isinstance(cit, str) else cit.get("quote"),
            )
            results.append({"citation": r.citation, "ok": r.ok, "why": r.why})
            total += 1
            good += r.ok
        claim["checked"] = results
        claim["supported"] = bool(results) and all(r["ok"] for r in results)
    return claims, (good / total if total else 0.0)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()
