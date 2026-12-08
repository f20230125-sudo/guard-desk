"""Cases and the sweep that finds them.

A case is one advisory meeting one installed version in one repository. The sweep is
rules only (no model): for each watched repository it asks GitHub whether anything
changed (a 304 costs nothing), reads the manifests, looks every installed version up in
OSV, and opens, updates or closes cases. Scout's model call comes after, to decide
which cases matter now.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from sqlalchemy import delete, insert, select, update

from . import db, events
from .tools import advisories, github, http, manifests
from .tools.advisories import Advisory


def case_id(repo: str, ecosystem: str, package: str, version: str, advisory_id: str) -> str:
    h = hashlib.sha1(f"{repo}|{ecosystem}|{package}|{version}|{advisory_id}".encode()).hexdigest()[:10]
    return f"case-{h}"


@dataclass
class SweepResult:
    checked: int = 0
    unchanged: int = 0
    failed: list[str] = field(default_factory=list)
    new_cases: list[str] = field(default_factory=list)
    closed_cases: list[str] = field(default_factory=list)
    open_cases: int = 0


def upsert_advisory(conn, a: Advisory) -> None:
    values = dict(aliases=a.aliases, summary=a.summary, severity=a.severity, cvss=a.cvss, epss=a.epss, data=a.as_dict())
    exists = conn.execute(select(db.advisories.c.id).where(db.advisories.c.id == a.id)).first()
    if exists:
        conn.execute(update(db.advisories).where(db.advisories.c.id == a.id).values(**values))
    else:
        conn.execute(insert(db.advisories).values(id=a.id, **values))


def sweep_repo(full_name: str, branch: str, result: SweepResult, force: bool = False) -> None:
    with db.tx() as conn:
        row = conn.execute(select(db.repos).where(db.repos.c.id == full_name)).mappings().first()
    etag = None if force or not row else row["etag"]
    result.checked += 1
    try:
        sha, new_etag, changed = github.head_sha(full_name, branch, etag)
    except github.EmptyRepository:
        result.unchanged += 1
        events.emit("tool", f"{full_name}: empty repository (no commits), nothing to check.", agent="scout")
        return
    if not changed:
        result.unchanged += 1
        events.emit("tool", f"{full_name}: nothing changed since the last check (free 304).", agent="scout")
        with db.tx() as conn:
            conn.execute(update(db.repos).where(db.repos.c.id == full_name).values(checked_at=db.now()))
        return
    files = github.manifest_files(full_name, sha)
    deps = manifests.merge(files)
    hits = advisories.query_batch(deps) if deps else {}
    found: dict[str, dict] = {}
    loaded: dict[str, Advisory] = {}
    for (eco, name, ver), ids in hits.items():
        advs = []
        for vid in ids:
            if vid not in loaded:
                try:
                    loaded[vid] = advisories.load(vid)
                except http.ToolUnavailable as exc:
                    events.emit("tool", f"Could not load {vid}: {exc}", agent="scout")
                    continue
            advs.append(loaded[vid])
        dep = next((d for d in deps if (d.ecosystem, d.name, d.version) == (eco, name, ver)), None)
        for a in advisories.dedupe(advs):
            found[case_id(full_name, eco, name, ver, a.id)] = {"advisory": a, "dep": dep}
    scores = advisories.epss([x["advisory"].cve for x in found.values() if x["advisory"].cve])
    with db.tx() as conn:
        conn.execute(delete(db.deps).where(db.deps.c.repo == full_name))
        if deps:
            conn.execute(
                insert(db.deps),
                [
                    dict(
                        repo=full_name,
                        ecosystem=d.ecosystem,
                        name=d.name,
                        version=d.version,
                        manifest=d.manifest,
                        direct=d.direct,
                        dev=d.dev,
                    )
                    for d in deps
                ],
            )
        existing = {r["id"]: r for r in conn.execute(select(db.cases).where(db.cases.c.repo == full_name)).mappings()}
        for cid, x in found.items():
            a, d = x["advisory"], x["dep"]
            a.epss = scores.get(a.cve or "")
            upsert_advisory(conn, a)
            if cid not in existing:
                conn.execute(
                    insert(db.cases).values(
                        id=cid,
                        repo=full_name,
                        ecosystem=d.ecosystem,
                        package=d.name,
                        version=d.version,
                        advisory=a.id,
                        severity=a.severity,
                        status="open",
                        fix={"manifest": d.manifest, "direct": d.direct, "dev": d.dev},
                    )
                )
                result.new_cases.append(cid)
            elif existing[cid]["status"] in ("fixed", "gone"):
                conn.execute(update(db.cases).where(db.cases.c.id == cid).values(status="open", updated_at=db.now()))
                result.new_cases.append(cid)
        for cid, r in existing.items():
            if cid not in found and r["status"] not in ("fixed", "gone"):
                conn.execute(update(db.cases).where(db.cases.c.id == cid).values(status="gone", updated_at=db.now()))
                result.closed_cases.append(cid)
        summary = {"deps": len(deps), "manifests": list(files), "cases": len(found)}
        if row:
            conn.execute(
                update(db.repos)
                .where(db.repos.c.id == full_name)
                .values(etag=new_etag, checked_at=db.now(), summary=summary)
            )
        else:
            conn.execute(
                insert(db.repos).values(
                    id=full_name,
                    default_branch=branch,
                    etag=new_etag,
                    checked_at=db.now(),
                    summary=summary,
                    watched=True,
                )
            )
    events.emit(
        "tool",
        f"{full_name}: {len(deps)} dependencies in {len(files)} manifests, {len(found)} advisory matches.",
        agent="scout",
        data={"repo": full_name, **summary},
    )


def sweep(repo_names: list[str] | None = None, owner: str | None = None, force: bool = False) -> SweepResult:
    from .config import settings

    owner = owner or settings().github_owner
    result = SweepResult()
    try:
        repos = [r for r in github.list_repos(owner) if not r.archived and not r.fork]
    except http.ToolUnavailable:
        # The listing needs the REST API; when its quota is gone, use the repositories already known.
        with db.tx() as conn:
            known = conn.execute(select(db.repos)).mappings().all()
        repos = [github.Repo(r["id"], r["default_branch"] or "main", False, None, None, False, False) for r in known]
        events.emit(
            "tool",
            f"GitHub's listing is rate-limited; checking the {len(repos)} repositories already known.",
            agent="scout",
        )
    if repo_names:
        wanted = {n.lower() for n in repo_names}
        repos = [r for r in repos if r.full_name.lower() in wanted or r.full_name.split("/")[1].lower() in wanted]
    for r in repos:
        try:
            sweep_repo(r.full_name, r.default_branch, result, force=force)
        except http.ToolUnavailable as exc:
            result.failed.append(r.full_name)
            events.emit(
                "error", f"{r.full_name}: check failed ({exc}). It will be tried again next sweep.", agent="scout"
            )
    with db.tx() as conn:
        result.open_cases = len(
            conn.execute(select(db.cases.c.id).where(db.cases.c.status.in_(["open", "queued", "analysing"]))).all()
        )
    try:  # which of the advisories are known to be exploited in the wild (CISA's list)
        from . import priority

        priority.refresh_kev()
    except Exception as exc:  # the sweep itself has succeeded; the list is tried again next time
        events.emit("tool", f"CISA's known-exploited list was not checked: {str(exc)[:120]}", agent="scout")
    return result


def get(cid: str) -> dict | None:
    with db.tx() as conn:
        row = conn.execute(select(db.cases).where(db.cases.c.id == cid)).mappings().first()
        if not row:
            return None
        adv = conn.execute(select(db.advisories).where(db.advisories.c.id == row["advisory"])).mappings().first()
    from . import priority

    out = dict(row)
    out["advisory_data"] = dict(adv) if adv else None
    out["priority"] = priority.decide(out, out["advisory_data"])
    return out


def set_fields(cid: str, **values) -> None:
    with db.tx() as conn:
        conn.execute(update(db.cases).where(db.cases.c.id == cid).values(updated_at=db.now(), **values))


# The parts of a case's fix a listing carries. "ci" (the files of a CI check, hundreds of KB for one
# case) is left out: only code that loads one case with get() reads it, and every byte a listing reads
# counts against the database's free monthly transfer.
LIST_FIX_KEYS = ("dev", "direct", "manifest", "choice", "tried", "review", "vex")


def listing(status: list[str] | None = None, repos: list[str] | None = None, light: bool = False) -> list[dict]:
    """Cases, most urgent first. light=True is for pages: no fix, and only the verdict's status and
    justification."""
    C = db.cases.c
    plain = [col for col in db.cases.columns if col.name not in ("fix", "verdict")]
    if light:
        extra = [C.verdict["status"].label("_v_status"), C.verdict["justification"].label("_v_just")]
    else:
        extra = [C.verdict] + [C.fix[k].label(f"_fix_{k}") for k in LIST_FIX_KEYS]
    q = select(*plain, *extra)
    if status:
        q = q.where(C.status.in_(status))
    if repos:
        q = q.where(C.repo.in_(repos))
    A = db.advisories.c
    with db.tx() as conn:
        rows = [dict(r) for r in conn.execute(q).mappings()]
        for r in rows:
            if light:
                v, j = r.pop("_v_status"), r.pop("_v_just")
                r["verdict"] = {"status": v, "justification": j} if (v is not None or j is not None) else None
                r["fix"] = None
            else:
                parts = {k: r.pop(f"_fix_{k}") for k in LIST_FIX_KEYS}
                r["fix"] = {k: v for k, v in parts.items() if v is not None}
        # only the few advisory fields a listing uses, and only for these cases: the full advisory
        # (details, affected ranges, references) is several KB each and pages poll this often
        ids = sorted({r["advisory"] for r in rows if r.get("advisory")})
        advs = {}
        for i in range(0, len(ids), 500):
            for aid, summary, epss, cvss, vector, kev in conn.execute(
                select(A.id, A.summary, A.epss, A.cvss, A.data["cvss_vector"], A.data["kev"]).where(
                    A.id.in_(ids[i : i + 500])
                )
            ).all():
                advs[aid] = {
                    "summary": summary,
                    "epss": epss,
                    "cvss": cvss,
                    "data": {"cvss_vector": vector, "kev": kev},
                }
    from . import priority

    for r in rows:
        a = advs.get(r["advisory"]) or {}
        r["summary"] = a.get("summary")
        r["epss"] = a.get("epss")
        r["cvss"] = a.get("cvss")
        r["kev"] = bool((a.get("data") or {}).get("kev"))
        r["decision"] = priority.decide(r, a)["decision"]
    order = {"critical": 4, "high": 3, "moderate": 2, "low": 1}
    # known exploited first, then the decision, then severity and the chance of exploitation
    rows.sort(
        key=lambda r: (
            -r["kev"],
            -priority.ORDER.get(r["decision"], 0),
            -order.get(r["severity"] or "", 0),
            -(r["epss"] or 0),
        )
    )
    return rows


def installed(repo: str, ecosystem: str) -> dict[str, str]:
    """The versions a repository has installed, by lower-case package name (from the last sweep)."""
    with db.tx() as conn:
        rows = conn.execute(
            select(db.deps.c.name, db.deps.c.version).where(db.deps.c.repo == repo, db.deps.c.ecosystem == ecosystem)
        ).all()
    return {n.lower(): v for n, v in rows if v}
