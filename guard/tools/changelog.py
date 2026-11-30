"""Release notes between two versions of a package, so Mend can see what an upgrade
changes (and what it breaks) before it tries one.

First choice: the GitHub releases of the package's source repository. Fallback: a
CHANGELOG file in that repository, cut into one section per version heading.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import http
from .versions import safe_parse

BREAKING = re.compile(r"breaking|removed|no longer|drop(ped)? support|deprecat|incompatib|migrat", re.I)


@dataclass
class Note:
    version: str
    title: str
    body: str
    url: str
    breaking_hint: bool


def _tag_version(tag: str) -> str:
    m = re.search(r"(\d+\.\d+(?:\.\d+)?(?:[-.]?(?:a|b|rc|alpha|beta|canary|pre)[\w.]*)?)", tag)
    return m.group(1) if m else tag


def _between(ecosystem: str, version: str, lo: str, hi: str) -> bool:
    v, a, b = safe_parse(ecosystem, version), safe_parse(ecosystem, lo), safe_parse(ecosystem, hi)
    return v is not None and a is not None and b is not None and a < v <= b


def from_releases(repo: str, ecosystem: str, current: str, target: str, limit: int = 30) -> list[Note]:
    rows = http.get_json(
        "github",
        f"https://api.github.com/repos/{repo}/releases",
        params={"per_page": 100},
        headers={"Accept": "application/vnd.github+json"},
    )
    notes = []
    for r in rows:
        ver = _tag_version(r.get("tag_name") or "")
        if r.get("draft") or not _between(ecosystem, ver, current, target):
            continue
        body = (r.get("body") or "").strip()
        notes.append(
            Note(
                ver,
                r.get("name") or r.get("tag_name") or ver,
                body[:6000],
                r.get("html_url") or "",
                bool(BREAKING.search(body)),
            )
        )
    notes.sort(key=lambda n: safe_parse(ecosystem, n.version))
    return notes[:limit]


def from_changelog_file(repo: str, ecosystem: str, current: str, target: str) -> list[Note]:
    for name in ("CHANGELOG.md", "CHANGES.md", "CHANGES.rst", "HISTORY.md", "docs/changelog.md", "NEWS.md"):
        for branch in ("main", "master"):
            try:
                text = http.request(
                    "raw", "GET", f"https://raw.githubusercontent.com/{repo}/{branch}/{name}", retries=0
                ).text
            except http.ToolUnavailable:
                continue
            notes = []
            sections = re.split(r"(?m)^(?:#{1,3}\s+|v?(?=\d+\.\d+))(.*)$", text)
            # re.split with a group returns [pre, head1, body1, head2, body2, ...]
            for head, body in zip(sections[1::2], sections[2::2], strict=False):
                ver = _tag_version(head)
                if _between(ecosystem, ver, current, target):
                    notes.append(
                        Note(
                            ver,
                            head.strip()[:120],
                            body.strip()[:6000],
                            f"https://github.com/{repo}/blob/{branch}/{name}",
                            bool(BREAKING.search(body)),
                        )
                    )
            if notes:
                return sorted(notes, key=lambda n: safe_parse(ecosystem, n.version))
    return []


def notes_between(repo: str | None, ecosystem: str, current: str, target: str) -> list[Note]:
    if not repo:
        return []
    try:
        notes = from_releases(repo, ecosystem, current, target)
    except http.ToolUnavailable:
        notes = []
    return notes or from_changelog_file(repo, ecosystem, current, target)
