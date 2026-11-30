"""Security advisories: which ones touch a dependency, and what each one says.

Sources: OSV (osv.dev, covers npm, PyPI and Go, includes GitHub's advisories), the
GitHub advisory REST API (CWE ids, CVSS score, sometimes the vulnerable functions) and
FIRST's EPSS (the probability of exploitation in the next 30 days). Numbers come from
these services or from the CVSS calculator below, never from a model.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..config import LOCAL
from . import http
from .manifests import Dep
from .versions import fixed_versions, in_osv_range

OSV = "https://api.osv.dev/v1"
CACHE = LOCAL / "cache" / "advisories"
SEVERITY_ORDER = {"critical": 4, "high": 3, "moderate": 2, "medium": 2, "low": 1, "unknown": 0}


@dataclass
class Advisory:
    id: str
    aliases: list[str]
    summary: str
    details: str
    severity: str  # critical | high | moderate | low | unknown
    cvss: float | None
    cvss_vector: str | None
    cwes: list[str]
    published: str | None
    modified: str | None
    references: list[dict]
    affected: list[dict]  # raw OSV affected entries
    vulnerable_functions: list[str] = field(default_factory=list)
    epss: float | None = None
    conflicts: list[str] = field(default_factory=list)  # where the sources disagree, and what was kept

    @property
    def cve(self) -> str | None:
        return next((a for a in [self.id, *self.aliases] if a.startswith("CVE-")), None)

    @property
    def ghsa(self) -> str | None:
        return next((a for a in [self.id, *self.aliases] if a.startswith("GHSA-")), None)

    def affected_for(self, ecosystem: str, name: str) -> list[dict]:
        return [
            a
            for a in self.affected
            if (a.get("package") or {}).get("ecosystem") == ecosystem
            and _same(ecosystem, (a.get("package") or {}).get("name", ""), name)
        ]

    def covers(self, dep: Dep) -> bool:
        return bool(dep.version) and any(
            in_osv_range(dep.ecosystem, dep.version, a) for a in self.affected_for(dep.ecosystem, dep.name)
        )

    def fixed_in(self, ecosystem: str, name: str) -> list[str]:
        return sorted({f for a in self.affected_for(ecosystem, name) for f in fixed_versions(a)})

    def fix_commits(self) -> list[str]:
        urls = [
            r["url"] for r in self.references if re.search(r"github\.com/[^/]+/[^/]+/(commit|pull)/", r.get("url", ""))
        ]
        return list(dict.fromkeys(urls))

    def as_dict(self) -> dict:
        d = asdict(self)
        d["cve"] = self.cve
        d["ghsa"] = self.ghsa
        return d


def _same(ecosystem: str, a: str, b: str) -> bool:
    if ecosystem == "PyPI":
        n = lambda s: re.sub(r"[-_.]+", "-", s).lower()  # noqa: E731
        return n(a) == n(b)
    return a == b


# ---------- cache ----------


def _cache_get(kind: str, key: str):
    p = CACHE / kind / (re.sub(r"[^A-Za-z0-9._-]", "_", key) + ".json")
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return None


def _cache_put(kind: str, key: str, value) -> None:
    try:
        p = CACHE / kind / (re.sub(r"[^A-Za-z0-9._-]", "_", key) + ".json")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(value), encoding="utf-8")
    except OSError:  # read-only file system: no cache, no problem
        pass


def set_cache_dir(path: Path) -> None:
    global CACHE
    CACHE = path


# ---------- OSV ----------


def query_batch(deps: list[Dep]) -> dict[tuple[str, str, str], list[str]]:
    """Advisory ids per (ecosystem, name, version), for dependencies with a known version."""
    wanted = list(dict.fromkeys((d.ecosystem, d.name, d.version) for d in deps if d.version))
    out: dict[tuple[str, str, str], list[str]] = {}
    for start in range(0, len(wanted), 500):
        chunk = wanted[start : start + 500]
        body = {"queries": [{"package": {"ecosystem": e, "name": n}, "version": v} for e, n, v in chunk]}
        data = http.request("osv", "POST", f"{OSV}/querybatch", json=body).json()
        for (e, n, v), res in zip(chunk, data.get("results", []), strict=False):
            ids = [x["id"] for x in res.get("vulns", []) or []]
            # A query with more results than one page carries a token; follow it.
            token = res.get("next_page_token")
            while token:
                more = http.request(
                    "osv",
                    "POST",
                    f"{OSV}/query",
                    json={"package": {"ecosystem": e, "name": n}, "version": v, "page_token": token},
                ).json()
                ids += [x["id"] for x in more.get("vulns", []) or []]
                token = more.get("next_page_token")
            if ids:
                out[(e, n, v)] = ids
    return out


def osv_vuln(vuln_id: str) -> dict:
    cached = _cache_get("osv", vuln_id)
    if cached is not None:
        return cached
    data = http.get_json("osv", f"{OSV}/vulns/{vuln_id}")
    _cache_put("osv", vuln_id, data)
    return data


# ---------- GitHub advisories ----------


def ghsa(ghsa_id: str) -> dict | None:
    cached = _cache_get("ghsa", ghsa_id)
    if cached is not None:
        return cached
    try:
        data = http.get_json(
            "github", f"https://api.github.com/advisories/{ghsa_id}", headers={"Accept": "application/vnd.github+json"}
        )
    except http.ToolUnavailable:
        return None
    _cache_put("ghsa", ghsa_id, data)
    return data


# ---------- EPSS ----------


def epss(cves: list[str]) -> dict[str, float]:
    cves = [c for c in dict.fromkeys(cves) if c and c.startswith("CVE-")]
    out: dict[str, float] = {}
    for start in range(0, len(cves), 50):
        chunk = cves[start : start + 50]
        try:
            data = http.get_json("epss", "https://api.first.org/data/v1/epss", params={"cve": ",".join(chunk)})
        except http.ToolUnavailable:
            continue
        for row in data.get("data", []):
            try:
                out[row["cve"]] = float(row["epss"])
            except (KeyError, ValueError):
                pass
    return out


# ---------- CVSS v3.x base score (FIRST specification, section 7) ----------

_W = {
    "AV": {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.2},
    "AC": {"L": 0.77, "H": 0.44},
    "UI": {"N": 0.85, "R": 0.62},
    "C": {"H": 0.56, "L": 0.22, "N": 0.0},
    "I": {"H": 0.56, "L": 0.22, "N": 0.0},
    "A": {"H": 0.56, "L": 0.22, "N": 0.0},
}


def _roundup(x: float) -> float:
    i = round(x * 100000)
    return i / 100000.0 if i % 10000 == 0 else (math.floor(i / 10000) + 1) / 10.0


def cvss3_base(vector: str) -> float | None:
    """Base score of a CVSS:3.0/3.1 vector; None for anything else (v4 vectors included)."""
    if not vector or not vector.startswith("CVSS:3"):
        return None
    try:
        m = dict(p.split(":") for p in vector.split("/")[1:])
        scope_changed = m["S"] == "C"
        pr = {"N": 0.85, "L": 0.68 if scope_changed else 0.62, "H": 0.5 if scope_changed else 0.27}[m["PR"]]
        iss = 1 - (1 - _W["C"][m["C"]]) * (1 - _W["I"][m["I"]]) * (1 - _W["A"][m["A"]])
        impact = 7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15 if scope_changed else 6.42 * iss
        exploit = 8.22 * _W["AV"][m["AV"]] * _W["AC"][m["AC"]] * pr * _W["UI"][m["UI"]]
    except (KeyError, ValueError):
        return None
    if impact <= 0:
        return 0.0
    if scope_changed:
        return _roundup(min(1.08 * (impact + exploit), 10))
    return _roundup(min(impact + exploit, 10))


def label_for(score: float | None) -> str:
    if score is None:
        return "unknown"
    if score >= 9.0:
        return "critical"
    if score >= 7.0:
        return "high"
    if score >= 4.0:
        return "moderate"
    return "low" if score > 0 else "unknown"


# ---------- one normalised advisory ----------


def load(vuln_id: str, with_ghsa: bool = True) -> Advisory:
    raw = osv_vuln(vuln_id)
    aliases = [a for a in raw.get("aliases", []) if a != vuln_id]
    vector = next(
        (s.get("score") for s in raw.get("severity", []) or [] if str(s.get("type", "")).startswith("CVSS_V3")), None
    )
    score = cvss3_base(vector) if vector else None
    db_sev = str((raw.get("database_specific") or {}).get("severity") or "").lower() or None
    cwes = list((raw.get("database_specific") or {}).get("cwe_ids") or [])
    vuln_funcs: list[str] = []
    osv_sev = db_sev
    gh_sev: str | None = None
    gh_patched: dict[str, str] = {}
    gh_id = next((a for a in [vuln_id, *aliases] if a.startswith("GHSA-")), None)
    if with_ghsa and gh_id:
        g = ghsa(gh_id)
        if g:
            if score is None and (g.get("cvss") or {}).get("score"):
                score = float(g["cvss"]["score"])
                vector = vector or (g.get("cvss") or {}).get("vector_string")
            gh_sev = (g.get("severity") or "").lower() or None
            db_sev = db_sev or gh_sev
            for v in g.get("vulnerabilities", []) or []:
                pkg = v.get("package") or {}
                if v.get("first_patched_version"):
                    gh_patched[pkg.get("name", "")] = v["first_patched_version"]
            cwes = cwes or [c["cwe_id"] for c in g.get("cwes", []) or []]
            for v in g.get("vulnerabilities", []) or []:
                vuln_funcs += v.get("vulnerable_functions") or []
    for a in raw.get("affected", []) or []:  # Go advisories name the vulnerable symbols
        for imp in (a.get("ecosystem_specific") or {}).get("imports") or []:
            vuln_funcs += [f"{imp.get('path')}.{s}" for s in imp.get("symbols", []) or []]
    # Sources can disagree. Keep the stricter severity and say so: a miss costs more than a false alarm.
    labels = {
        "OSV": _norm_sev(osv_sev),
        "GitHub": _norm_sev(gh_sev),
        "CVSS score": label_for(score) if score is not None else None,
    }
    known = {k: v for k, v in labels.items() if v and v != "unknown"}
    severity = max(known.values(), key=lambda x: SEVERITY_ORDER.get(x, 0)) if known else "unknown"
    conflicts: list[str] = []
    if len(set(known.values())) > 1:
        conflicts.append(
            "Severity differs: "
            + ", ".join(f"{k} says {v}" for k, v in known.items())
            + f". Kept the stricter: {severity}."
        )
    for a in raw.get("affected", []) or []:
        name = (a.get("package") or {}).get("name", "")
        osv_fix = sorted({f for f in fixed_versions(a)})
        if name in gh_patched and osv_fix and gh_patched[name] not in osv_fix:
            conflicts.append(
                f"Fixed version for {name} differs: OSV lists {', '.join(osv_fix)}, GitHub lists {gh_patched[name]}. The upgrade must clear both."
            )
    return Advisory(
        id=vuln_id,
        aliases=aliases,
        summary=raw.get("summary") or (raw.get("details") or "")[:160],
        details=raw.get("details") or "",
        severity=severity,
        cvss=score,
        cvss_vector=vector,
        cwes=cwes,
        published=raw.get("published"),
        modified=raw.get("modified"),
        references=raw.get("references", []) or [],
        affected=raw.get("affected", []) or [],
        vulnerable_functions=list(dict.fromkeys(vuln_funcs)),
        conflicts=conflicts,
    )


def _norm_sev(s: str | None) -> str | None:
    if not s:
        return None
    s = s.lower()
    return "moderate" if s == "medium" else s


def dedupe(advisories: list[Advisory]) -> list[Advisory]:
    """OSV can list the same flaw twice (a PYSEC id and a GHSA id). Keep one, preferring GHSA."""
    groups: dict[frozenset, Advisory] = {}
    for a in advisories:
        names = frozenset([a.id, *a.aliases])
        hit = next((k for k in groups if k & names), None)
        if hit is None:
            groups[names] = a
        else:
            keep = groups.pop(hit)
            best = a if a.id.startswith("GHSA-") and not keep.id.startswith("GHSA-") else keep
            groups[hit | names] = best
    return list(groups.values())


def priority(a: Advisory) -> float:
    """Order cases: severity first, then the chance of exploitation, then the CVSS score."""
    return SEVERITY_ORDER.get(a.severity, 0) * 10 + (a.epss or 0) * 5 + (a.cvss or 0) / 10
