"""One repository's exposure as an OpenVEX document (openvex.dev, v0.2.0).

Every case becomes a statement: `not_affected` with the OpenVEX justification and the evidence
Vera cited, `affected` with the action (Mend's upgrade, or the first fixed version), and
`under_investigation` while Vera has not checked it. Each statement says whether the owner has
approved it; the document is a read of the desk's records, not a write anywhere.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from . import cases, db

CONTEXT = "https://openvex.dev/ns/v0.2.0"
SITE = "https://guard-desk.vercel.app"

# VEX-Bench's not-affected categories to OpenVEX justifications
JUSTIFICATION = {
    "code_not_present": "vulnerable_code_not_present",
    "code_not_reachable": "vulnerable_code_not_in_execute_path",
    "requires_configuration": "vulnerable_code_not_in_execute_path",
    "requires_environment": "vulnerable_code_cannot_be_controlled_by_adversary",
}
PLAIN = {
    "code_not_present": "the vulnerable code is not in this project",
    "code_not_reachable": "the project never runs the vulnerable code",
    "requires_configuration": "it needs a setting this project does not turn on",
    "requires_environment": "it needs a setup this project does not have",
}


def purl(ecosystem: str, name: str, version: str | None) -> str:
    kind = {"npm": "npm", "PyPI": "pypi", "Go": "golang"}.get(ecosystem, ecosystem.lower())
    n = name.lower() if kind == "pypi" else name
    if kind == "npm" and n.startswith("@"):
        n = "%40" + n[1:]
    return f"pkg:{kind}/{n}" + (f"@{version}" if version else "")


def _citations(verdict: dict) -> list[str]:
    seen: list[str] = []
    for c in verdict.get("claims") or []:
        for ref in c.get("citations") or []:
            ref = ref if isinstance(ref, str) else ref.get("ref", "")
            if ref and ref not in seen:
                seen.append(ref)
    return seen[:12]


def document(repo: str) -> dict[str, Any]:
    rows = cases.listing(repos=[repo])
    with db.tx() as conn:
        approved = {
            r[0]
            for r in conn.execute(
                select(db.approvals.c.case_id).where(
                    db.approvals.c.kind == "vex", db.approvals.c.status.in_(["approved", "edited"])
                )
            )
            if r[0]
        }
        advs = {r["id"]: dict(r) for r in conn.execute(select(db.advisories)).mappings()}
    now = datetime.now(UTC).isoformat()
    statements = []
    for c in rows:
        if c["status"] == "gone":
            continue
        adv = advs.get(c["advisory"]) or {}
        aliases = [a for a in (adv.get("aliases") or []) if a != c["advisory"]]
        cve = next((a for a in [c["advisory"], *aliases] if a.startswith("CVE-")), None)
        v = c.get("verdict") or {}
        st: dict[str, Any] = {
            "vulnerability": {
                "@id": f"https://osv.dev/vulnerability/{c['advisory']}",
                "name": cve or c["advisory"],
                "aliases": [a for a in [c["advisory"], *aliases] if a != (cve or c["advisory"])],
            },
            "products": [
                {
                    "@id": f"pkg:github/{repo}",
                    "subcomponents": [{"@id": purl(c["ecosystem"], c["package"], c["version"])}],
                }
            ],
            "timestamp": _iso(c.get("updated_at") or c.get("created_at")) or now,
        }
        status = v.get("status")
        if status == "not_affected":
            st["status"] = "not_affected"
            st["justification"] = JUSTIFICATION.get(v.get("justification", ""), "vulnerable_code_not_in_execute_path")
            st["impact_statement"] = (
                f"Not affected: {PLAIN.get(v.get('justification', ''), 'the vulnerable code is never used')}. "
                + (v.get("summary") or v.get("how_used") or "")
            ).strip()
        elif status == "affected":
            st["status"] = "affected"
            choice = ((c.get("fix") or {}).get("choice") or {}) if isinstance(c.get("fix"), dict) else {}
            target = choice.get("version")
            fixed = sorted({f for a in (adv.get("data") or {}).get("affected") or [] for f in _fixed(a)})
            st["action_statement"] = (
                f"Upgrade {c['package']} to {target}."
                if target
                else f"Upgrade {c['package']} to a release outside the affected range"
                + (f" (fixed in {', '.join(fixed[:3])})." if fixed else ".")
            )
            if v.get("summary"):
                st["impact_statement"] = v["summary"]
        else:
            st["status"] = "under_investigation"
        notes = []
        if v:
            notes.append(
                f"Analysed by Guard Desk (confidence {float(v.get('confidence') or 0):.2f})"
                + (f"; evidence: {', '.join(_citations(v))}" if _citations(v) else "")
                + "."
            )
        notes.append("Approved by the owner." if c["id"] in approved else "Not yet reviewed by the owner.")
        st["status_notes"] = " ".join(notes)
        statements.append(st)
    return {
        "@context": CONTEXT,
        "@id": f"{SITE}/api/vex?repo={repo}#{now}",
        "author": "Guard Desk",
        "role": "Automated analysis; statements approved by the owner say so",
        "timestamp": now,
        "version": 1,
        "tooling": f"Guard Desk ({SITE})",
        "statements": statements,
    }


def _fixed(affected: dict) -> list[str]:
    out = []
    for r in affected.get("ranges") or []:
        for e in r.get("events") or []:
            if e.get("fixed"):
                out.append(e["fixed"])
    return out


def _iso(t: Any) -> str | None:
    if t is None:
        return None
    if isinstance(t, str):
        return t
    return (t if t.tzinfo else t.replace(tzinfo=UTC)).isoformat()
