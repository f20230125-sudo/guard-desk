"""The static knowledge base: built once from openly licensed sources, then shipped with
the code (guard/data/kb) so the hosted API can search it without network calls.

Sources (each chunk keeps its URL; the README lists the licences):
- MITRE CWE, Research Concepts view (CWE-1000), one chunk per weakness.
- OpenVEX specification (Apache-2.0): statuses and justifications.
- OWASP Cheat Sheet Series (CC BY-SA 4.0): Vulnerable Dependency Management, NPM
  Security, Software Supply Chain Security.
- Semantic Versioning 2.0.0 (CC BY 3.0).
- Our own note on how VEX-Bench's categories map to OpenVEX justifications.

    python -m guard.rag.kb build
    python -m guard.rag.kb search "vulnerable code not in execute path"
"""

from __future__ import annotations

import csv
import io
import re
import shutil
import sys
import zipfile
from pathlib import Path

from ..tools import http
from .store import Chunk, Index

KB_DIR = Path(__file__).resolve().parent.parent / "data" / "kb"

MARKDOWN_SOURCES = [
    (
        "openvex",
        "OpenVEX specification",
        "https://raw.githubusercontent.com/openvex/spec/main/OPENVEX-SPEC.md",
        "https://github.com/openvex/spec/blob/main/OPENVEX-SPEC.md",
    ),
    (
        "owasp-deps",
        "OWASP Vulnerable Dependency Management Cheat Sheet",
        "https://raw.githubusercontent.com/OWASP/CheatSheetSeries/master/cheatsheets/Vulnerable_Dependency_Management_Cheat_Sheet.md",
        "https://cheatsheetseries.owasp.org/cheatsheets/Vulnerable_Dependency_Management_Cheat_Sheet.html",
    ),
    (
        "owasp-npm",
        "OWASP NPM Security Cheat Sheet",
        "https://raw.githubusercontent.com/OWASP/CheatSheetSeries/master/cheatsheets/NPM_Security_Cheat_Sheet.md",
        "https://cheatsheetseries.owasp.org/cheatsheets/NPM_Security_Cheat_Sheet.html",
    ),
    (
        "owasp-supply",
        "OWASP Software Supply Chain Security Cheat Sheet",
        "https://raw.githubusercontent.com/OWASP/CheatSheetSeries/master/cheatsheets/Software_Supply_Chain_Security_Cheat_Sheet.md",
        "https://cheatsheetseries.owasp.org/cheatsheets/Software_Supply_Chain_Security_Cheat_Sheet.html",
    ),
    (
        "semver",
        "Semantic Versioning 2.0.0",
        "https://raw.githubusercontent.com/semver/semver/master/semver.md",
        "https://semver.org/",
    ),
]
CWE_ZIP = "https://cwe.mitre.org/data/csv/1000.csv.zip"

OWN_NOTE = """# How Guard Desk labels a case

A case is one advisory meeting one repository. Trace gives it a status and, when the
repository is not affected, one justification.

- **affected**: the vulnerable package is installed at a vulnerable version, the
  vulnerable code is reached from the project's own code, and nothing in the
  configuration or environment stops an attacker from triggering it.
- **code_not_present** (OpenVEX: component_not_present or vulnerable_code_not_present):
  the vulnerable package, module or function is not in the project at all, for example
  only a different sub-package is installed, or the vulnerable module was removed.
- **code_not_reachable** (OpenVEX: vulnerable_code_not_in_execute_path): the package
  is installed but the project never calls the vulnerable function or feature on any
  path from its own code. Importing the package is not enough to be affected.
- **requires_configuration**: the vulnerable path is reachable only with a non-default
  option, flag or setting that the project does not turn on.
- **requires_environment**: the trigger needs a runtime environment the project does
  not set up (a platform, a server mode, a deployment type).

VEX-Bench (arXiv 2609.08040) uses these four not-affected categories; they map to the
OpenVEX justifications as shown above. A case with a dev-only dependency that never
ships is usually code_not_reachable for production, and the report says so.
"""


def md_chunks(key: str, title: str, text: str, url: str, size: int = 1400) -> list[Chunk]:
    out: list[Chunk] = []
    parts = re.split(r"(?m)^(#{1,4} .*)$", text)
    heading = title
    buf = ""
    n = 0

    def flush() -> None:
        nonlocal buf, n
        body = buf.strip()
        if len(body) > 60:
            out.append(
                Chunk(
                    f"kb:{key}#{n}",
                    "kb",
                    f"{title}: {heading.lstrip('# ').strip()}",
                    body[: size + 400],
                    f"{url}#{_anchor(heading)}",
                )
            )
            n += 1
        buf = ""

    for part in parts:
        if re.match(r"^#{1,4} ", part):
            flush()
            heading = part
        else:
            for para in re.split(r"\n\s*\n", part):
                if len(buf) + len(para) > size:
                    flush()
                buf += para + "\n\n"
    flush()
    return out


def _anchor(heading: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", heading.lstrip("# ").lower()).strip("-")


def cwe_chunks() -> list[Chunk]:
    data = http.request("cwe", "GET", CWE_ZIP).content
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        name = next(n for n in zf.namelist() if n.endswith(".csv"))
        rows = list(csv.DictReader(io.StringIO(zf.read(name).decode("utf-8", errors="replace"))))
    out = []
    for r in rows:
        cid = r.get("CWE-ID") or r.get("﻿CWE-ID")
        if not cid:
            continue
        text = f"CWE-{cid}: {r.get('Name')}\n{r.get('Description', '')}\n{r.get('Extended Description', '')}".strip()
        out.append(
            Chunk(
                f"kb:cwe-{cid}",
                "kb",
                f"CWE-{cid}: {r.get('Name')}",
                text[:1800],
                f"https://cwe.mitre.org/data/definitions/{cid}.html",
                {"cwe": f"CWE-{cid}"},
            )
        )
    return out


def build(target: Path = KB_DIR) -> int:
    """Two indexes: the documents (dense + keyword) and the CWE catalogue (keyword only,
    because exact weakness names match well by keyword and it saves ~950 embeddings)."""
    docs = [
        *md_chunks(
            "guard-labels",
            "How Guard Desk labels a case",
            OWN_NOTE,
            "https://github.com/f20230125-sudo/guard-desk/blob/main/guard/rag/kb.py",
        )
    ]
    for key, title, raw, page in MARKDOWN_SOURCES:
        text = http.request("kb", "GET", raw).text
        docs += md_chunks(key, title, text, page)
    cwes = cwe_chunks()
    tmp = target.with_suffix(".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    d = Index("kb_docs", tmp / "docs", embed_model="gemini-embedding-001", dense=True)
    d.add(docs)
    c = Index("kb_cwe", tmp / "cwe", dense=False)
    for start in range(0, len(cwes), 300):
        c.add(cwes[start : start + 300])
    dense_ok = d.dense
    d.client.close()
    c.client.close()
    if target.exists():
        shutil.rmtree(target)
    tmp.rename(target)
    print(f"documents: {len(docs)} (dense vectors: {dense_ok}), CWE entries: {len(cwes)}")
    return len(docs) + len(cwes)


class KB:
    """Searches both knowledge-base indexes and merges the two rankings."""

    def __init__(self, root: Path):
        self.docs = Index("kb_docs", root / "docs", embed_model="gemini-embedding-001")
        self.cwe = Index("kb_cwe", root / "cwe", dense=False)
        self.chunks = {**self.docs.chunks, **self.cwe.chunks}

    def search(self, query: str, k: int = 6, kinds: list[str] | None = None) -> list[tuple[float, Chunk]]:
        a = self.docs.search(query, k=k)
        b = self.cwe.search(query, k=k)
        merged: dict[str, tuple[float, Chunk]] = {}
        for rank_list in (a, b):
            for rank, (_, chunk) in enumerate(rank_list):
                score = 1.0 / (rank + 2)
                prev = merged.get(chunk.id)
                merged[chunk.id] = (score + (prev[0] if prev else 0.0), chunk)
        return sorted(merged.values(), key=lambda x: -x[0])[:k]


_KB: KB | None = None


def kb() -> KB | None:
    """The shipped knowledge base, opened once per process."""
    global _KB
    if _KB is None and (KB_DIR / "docs").exists():
        # Qdrant's local mode locks its folder; copy it so several processes can read it.
        import tempfile

        tmp = Path(tempfile.mkdtemp(prefix="guard-kb-")) / "kb"
        shutil.copytree(KB_DIR, tmp)
        _KB = KB(tmp)
    return _KB


if __name__ == "__main__":
    if sys.argv[1:2] == ["build"]:
        print("chunks:", build())
    elif sys.argv[1:2] == ["search"]:
        for score, c in kb().search(" ".join(sys.argv[2:]), k=5) if kb() else []:
            print(f"{score:.3f} {c.id} {c.title[:80]}")
