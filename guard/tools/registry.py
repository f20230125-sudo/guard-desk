"""Package registries (npm, PyPI, the Go module proxy): which versions exist, when they
were released, what a version needs alongside it, and where its source lives."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import quote

from . import http
from .versions import safe_parse


@dataclass
class PackageInfo:
    ecosystem: str
    name: str
    versions: list[str]
    released: dict[str, str] = field(default_factory=dict)
    latest: str | None = None
    source_repo: str | None = None  # owner/name on GitHub when known
    peers: dict[str, dict[str, str]] = field(default_factory=dict)  # version -> peerDependencies (npm)
    yanked: set[str] = field(default_factory=set)


def _github_repo(url: str | None) -> str | None:
    if not url:
        return None
    m = re.search(r"github\.com[/:]([^/\s]+)/([^/\s#?]+?)(?:\.git)?(?:[/#?]|$)", url)
    return f"{m.group(1)}/{m.group(2)}" if m else None


def npm(name: str) -> PackageInfo:
    # A scoped name (@scope/name) goes in the path as @scope%2Fname.
    data = http.get_json("npm", f"https://registry.npmjs.org/{quote(name, safe='@')}")
    versions = list((data.get("versions") or {}).keys())
    repo = data.get("repository")
    repo_url = repo.get("url") if isinstance(repo, dict) else repo
    # Optional peers (peerDependenciesMeta: optional) are not needed alongside the package.
    peers = {
        v: {
            k: r
            for k, r in (meta.get("peerDependencies") or {}).items()
            if not ((meta.get("peerDependenciesMeta") or {}).get(k) or {}).get("optional")
        }
        for v, meta in (data.get("versions") or {}).items()
        if meta.get("peerDependencies")
    }
    deprecated = {v for v, meta in (data.get("versions") or {}).items() if meta.get("deprecated")}
    return PackageInfo(
        "npm",
        name,
        versions,
        released={k: v for k, v in (data.get("time") or {}).items() if k not in ("created", "modified")},
        latest=(data.get("dist-tags") or {}).get("latest"),
        source_repo=_github_repo(repo_url),
        peers=peers,
        yanked=deprecated,
    )


def pypi(name: str) -> PackageInfo:
    data = http.get_json("pypi", f"https://pypi.org/pypi/{name}/json")
    releases = data.get("releases") or {}
    versions = [v for v, files in releases.items() if files]
    yanked = {v for v, files in releases.items() if files and all(f.get("yanked") for f in files)}
    released = {v: files[0].get("upload_time_iso_8601") for v, files in releases.items() if files}
    urls = (data.get("info") or {}).get("project_urls") or {}
    candidates = [
        urls.get(k) for k in ("Source", "Source Code", "Repository", "Code", "GitHub", "Homepage", "Changelog")
    ] + [(data.get("info") or {}).get("home_page")]
    repo = next((r for r in (_github_repo(u) for u in candidates) if r), None)
    return PackageInfo("PyPI", name, versions, released, (data.get("info") or {}).get("version"), repo, {}, yanked)


def go(module: str) -> PackageInfo:
    path = re.sub(r"[A-Z]", lambda m: "!" + m.group(0).lower(), module)
    text = http.request("goproxy", "GET", f"https://proxy.golang.org/{path}/@v/list").text
    versions = [v.lstrip("v") for v in text.split()]
    repo = module.split("/", 3)
    return PackageInfo(
        "Go",
        module,
        versions,
        {},
        None,
        f"{repo[1]}/{repo[2]}" if module.startswith("github.com/") and len(repo) >= 3 else None,
    )


def info(ecosystem: str, name: str) -> PackageInfo:
    if ecosystem == "npm":
        return npm(name)
    if ecosystem == "PyPI":
        return pypi(name)
    if ecosystem == "Go":
        return go(name)
    raise http.ToolUnavailable("registry", f"unknown ecosystem {ecosystem}")


def released_versions(pkg: PackageInfo) -> list[str]:
    """Versions that parse and are not yanked or deprecated, oldest first."""
    good = [(safe_parse(pkg.ecosystem, v), v) for v in pkg.versions if v not in pkg.yanked]
    return [v for parsed, v in sorted((p, v) for p, v in good if p is not None)]


def norm(name: str) -> str:
    """Package names compare case-insensitively, with -, _ and . treated alike (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def requires(ecosystem: str, name: str) -> list[str]:
    """What the latest release of a package depends on (runtime dependencies only)."""
    if ecosystem == "PyPI":
        data = http.get_json("pypi", f"https://pypi.org/pypi/{name}/json")
        out = []
        for spec in (data.get("info") or {}).get("requires_dist") or []:
            if ";" in spec and "extra" in spec.split(";", 1)[1]:
                continue  # optional extras are not installed by default
            m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", spec)
            if m:
                out.append(m.group(1))
        return out
    if ecosystem == "npm":
        data = http.get_json("npm", f"https://registry.npmjs.org/{quote(name, safe='@')}")
        latest = (data.get("dist-tags") or {}).get("latest")
        return list((((data.get("versions") or {}).get(latest) or {}).get("dependencies") or {}).keys())
    return []


def adoption(pkg: PackageInfo, version: str | None) -> dict | None:
    """How settled a release is: its age, and (npm) its share of last week's downloads.

    A version out for a few days with almost nobody on it is a riskier upgrade than one that has
    been out for months and most of the ecosystem runs; Mend weighs this next to the fix itself.
    """
    if not version:
        return None
    from datetime import UTC, datetime

    out: dict = {"version": version}
    when = pkg.released.get(version)
    if when:
        try:
            t = datetime.fromisoformat(when.replace("Z", "+00:00"))
            out["released"] = t.date().isoformat()
            out["age_days"] = (datetime.now(UTC) - (t if t.tzinfo else t.replace(tzinfo=UTC))).days
        except ValueError:
            pass
    if pkg.ecosystem == "npm":
        try:
            data = http.get_json(
                "npm", f"https://api.npmjs.org/versions/{quote(pkg.name, safe='@')}/last-week", log=False
            )
            dl = data.get("downloads") or {}
            total = sum(dl.values()) or 0
            if total:
                out["share_of_weekly_downloads"] = round(dl.get(version, 0) / total, 4)
                out["weekly_downloads"] = dl.get(version, 0)
        except http.ToolUnavailable:
            pass
    age = out.get("age_days")
    share = out.get("share_of_weekly_downloads")
    if age is not None and age < 3:
        out["note"] = "Released in the last three days: newer than most of the ecosystem has tried."
    elif share is not None and share < 0.001 and (age or 0) < 30:
        out["note"] = "Few people run this release yet."
    return out
