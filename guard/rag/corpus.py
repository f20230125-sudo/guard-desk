"""The evidence for one case, as chunks ready to index.

- the advisory itself (summary, details, references),
- the diff of the commit or pull request that fixed it (which functions changed tells
  Trace what "the vulnerable code" actually is),
- release notes between the current and the candidate version (for Mend),
- the repository's own code: where the package is imported, configuration files, and
  files that mention the words the advisory is about.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from ..tools import http
from ..tools.advisories import Advisory
from ..tools.changelog import Note
from ..tools.codesearch import Workspace
from .store import Chunk

HUNK = re.compile(r"^@@ [^@]+ @@ ?(.*)$", re.M)
DEF = re.compile(
    r"(?:def|func|function|class|async def|public|private|protected|static)\s+(?:\([^)]*\)\s*)?([A-Za-z_][A-Za-z0-9_]*)"
)
STOP = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "when",
    "from",
    "into",
    "via",
    "are",
    "can",
    "may",
    "allows",
    "attacker",
    "remote",
    "vulnerability",
    "version",
    "versions",
    "before",
    "after",
    "could",
    "which",
    "been",
    "has",
    "not",
    "user",
    "users",
    "package",
    "issue",
    "fixed",
    "affected",
    "prior",
}


def advisory_chunks(adv: Advisory) -> list[Chunk]:
    head = f"{adv.id} ({', '.join(adv.aliases)})\nSeverity: {adv.severity}; CVSS: {adv.cvss}; CWE: {', '.join(adv.cwes) or 'none listed'}\n{adv.summary}"
    out = [Chunk(f"adv:{adv.id}#0", "advisory", adv.summary or adv.id, head, f"https://osv.dev/vulnerability/{adv.id}")]
    paras = [p.strip() for p in re.split(r"\n\s*\n", adv.details or "") if p.strip()]
    buf, n = "", 1
    for p in paras:
        if len(buf) + len(p) > 1600 and buf:
            out.append(
                Chunk(
                    f"adv:{adv.id}#{n}", "advisory", f"{adv.id} details", buf, f"https://osv.dev/vulnerability/{adv.id}"
                )
            )
            buf, n = "", n + 1
        buf += p + "\n\n"
    if buf:
        out.append(
            Chunk(f"adv:{adv.id}#{n}", "advisory", f"{adv.id} details", buf, f"https://osv.dev/vulnerability/{adv.id}")
        )
    if adv.vulnerable_functions:
        out.append(
            Chunk(
                f"adv:{adv.id}#functions",
                "advisory",
                f"{adv.id} vulnerable functions",
                "Vulnerable functions named by the advisory: " + ", ".join(adv.vulnerable_functions),
                f"https://github.com/advisories/{adv.ghsa or adv.id}",
            )
        )
    return out


def fetch_diff(url: str, max_bytes: int = 400_000) -> str | None:
    m = re.match(r"https://github\.com/([^/]+/[^/]+)/(commit|pull)/([0-9a-f]{7,40}|\d+)", url)
    if not m:
        return None
    try:
        text = http.request(
            "github_web", "GET", f"https://github.com/{m.group(1)}/{m.group(2)}/{m.group(3)}.diff", retries=1
        ).text
    except http.ToolUnavailable:
        return None
    return text[:max_bytes]


def changed_symbols(diff: str) -> dict[str, list[str]]:
    """Per changed file: the functions or classes the fix touched (from hunk headers and
    from removed or added definition lines)."""
    out: dict[str, list[str]] = {}
    current = None
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
            out.setdefault(current, [])
            continue
        if current is None:
            continue
        h = HUNK.match(line)
        text = h.group(1) if h else (line[1:] if line[:1] in "+-" and not line.startswith(("+++", "---")) else None)
        if text:
            for name in DEF.findall(text):
                if name not in out[current] and len(name) > 2:
                    out[current].append(name)
    return {
        f: s
        for f, s in out.items()
        if s and not re.search(r"(^|/)(tests?|__tests__|spec)/|_test\.|\.test\.|\.spec\.", f)
    }


def diff_chunks(adv: Advisory, limit: int = 3) -> tuple[list[Chunk], dict[str, list[str]]]:
    chunks: list[Chunk] = []
    symbols: dict[str, list[str]] = {}
    for url in adv.fix_commits()[:limit]:
        diff = fetch_diff(url)
        if not diff:
            continue
        syms = changed_symbols(diff)
        for f, s in syms.items():
            symbols.setdefault(f, [])
            symbols[f] += [x for x in s if x not in symbols[f]]
        files = re.split(r"(?m)^diff --git ", diff)
        for i, part in enumerate(files[1:], 1):
            name = part.split("\n", 1)[0].split(" b/")[-1]
            if re.search(r"(^|/)(tests?|__tests__)/|\.lock$|package-lock\.json$|CHANGELOG", name):
                continue
            chunks.append(
                Chunk(
                    f"fix:{adv.id}:{i}",
                    "fix_diff",
                    f"Fix for {adv.id}: {name}",
                    part[:3500],
                    url,
                    {"file": name, "symbols": syms.get(name, [])},
                )
            )
    if symbols:
        lines = [f"{f}: {', '.join(s)}" for f, s in symbols.items()]
        chunks.insert(
            0,
            Chunk(
                f"fix:{adv.id}:symbols",
                "fix_diff",
                f"Functions changed by the fix for {adv.id}",
                "\n".join(lines),
                adv.fix_commits()[0],
            ),
        )
    return chunks, symbols


def changelog_chunks(package: str, notes: list[Note]) -> list[Chunk]:
    return [
        Chunk(
            f"log:{package}@{n.version}",
            "changelog",
            f"{package} {n.version}: {n.title}",
            n.body[:2500],
            n.url,
            {"version": n.version, "breaking_hint": n.breaking_hint},
        )
        for n in notes
    ]


def keywords(adv: Advisory, symbols: dict[str, list[str]]) -> list[str]:
    words = [s for syms in symbols.values() for s in syms]
    words += [f.split(".")[-1] for f in adv.vulnerable_functions]
    text = f"{adv.summary} {adv.details[:1500]}"
    words += [w for w in re.findall(r"`([A-Za-z_][\w.]{2,40})`", text)]
    words += [w for w in re.findall(r"\b([a-z]+[A-Z][A-Za-z]+|[a-z]+_[a-z_]+)\b", text)]
    seen, out = set(), []
    for w in words:
        k = w.lower()
        if k not in seen and k not in STOP and len(w) > 3:
            seen.add(k)
            out.append(w)
    return out[:25]


def _window(ws: Workspace, path: str, line: int, radius: int = 18) -> Chunk:
    start = max(1, line - radius)
    text = ws.read(path, start, line + radius, max_lines=2 * radius + 1)
    end = start + text.count("\n") - 1
    return Chunk(
        f"code:{path}:{start}",
        "code",
        f"{path} around line {line}",
        text,
        f"{path}:{start}-{end}",
        {"path": path, "line": line},
    )


def code_chunks(ws: Workspace, ecosystem: str, package: str, words: list[str], max_chunks: int = 40) -> list[Chunk]:
    out: dict[str, Chunk] = {}
    for hit in ws.imports_of(ecosystem, package, max_hits=25):
        c = _window(ws, hit.path, hit.line)
        out.setdefault(c.id, c)
    for path in ws.config_files()[:12]:
        try:
            text = ws.read(path, 1, 80, max_lines=80)
        except (OSError, FileNotFoundError):
            continue
        out.setdefault(
            f"cfg:{path}", Chunk(f"cfg:{path}", "config", f"config {path}", text, f"{path}:1-80", {"path": path})
        )
    for w in words[:12]:
        for hit in ws.grep(w, max_hits=4):
            if PurePosixPath(hit.path).suffix in (".md", ".lock", ".json") and "config" not in hit.path:
                continue
            c = _window(ws, hit.path, hit.line, radius=12)
            out.setdefault(c.id, c)
        if len(out) >= max_chunks:
            break
    return list(out.values())[:max_chunks]
