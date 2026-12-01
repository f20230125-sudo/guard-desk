"""What to do about a case, and why: a decision adapted from CISA's SSVC.

CISA's Stakeholder-Specific Vulnerability Categorization (cisa.gov/ssvc) sorts a vulnerability
into Track, Track*, Attend or Act from a few decision points. Guard Desk uses four of them, each
filled from data it already has, plus the question SSVC leaves to the reader's own environment
and Vera answers with evidence: does this repository actually run the vulnerable code?

  exploitation  active  the CVE is on CISA's Known Exploited Vulnerabilities list (KEV)
                poc     not on KEV, but FIRST's EPSS gives a 10% or higher chance of
                        exploitation activity in the next 30 days
                none    neither
  automatable   yes when the CVSS vector says network reach and no user interaction
  impact        total when the CVSS vector says high confidentiality and high integrity
                impact; partial otherwise
  exposure      affected / not affected (Vera's verdict) / unchecked

The decision:
  not affected                       -> Track (record the VEX statement; nothing to fix)
  affected   + active                -> Act
  affected   + poc, automatable or total impact -> Attend
  affected   + poc otherwise, or none + automatable and total -> Track*
  affected   + none otherwise        -> Track
  unchecked  + active                -> Attend (Vera should check it first, and soon)
  unchecked  + poc, or automatable and total -> Track*
  unchecked  otherwise               -> Track

The KEV list is fetched during the scheduled check (Scout) and the matches are stored on the
advisories, so pages never wait for CISA.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import insert, select, update

from . import db, events
from .tools import http

KEV_URLS = (
    "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json",
    "https://raw.githubusercontent.com/cisagov/kev-data/main/known_exploited_vulnerabilities.json",
)
KV_KEY = "kev"
EPSS_POC = 0.10

ORDER = {"Act": 4, "Attend": 3, "Track*": 2, "Track": 1}
MEANING = {
    "Act": "Fix now: it is exploited in the wild and this repository runs the vulnerable code.",
    "Attend": "Fix sooner than the normal upgrade cycle.",
    "Track*": "Watch closely; fix in the normal upgrade cycle.",
    "Track": "No action needed now.",
}


# ---------- the KEV list ----------


def kev_catalog() -> dict[str, Any]:
    """CISA's Known Exploited Vulnerabilities list: {version, count, entries: {cve: {...}}}."""
    last = None
    for url in KEV_URLS:
        try:
            data = http.get_json("kev", url, log=False)
        except http.ToolUnavailable as exc:
            last = exc
            continue
        entries = {
            v["cveID"]: {
                "added": v.get("dateAdded"),
                "due": v.get("dueDate"),
                "ransomware": v.get("knownRansomwareCampaignUse") == "Known",
                "name": v.get("vulnerabilityName"),
            }
            for v in data.get("vulnerabilities", [])
            if v.get("cveID")
        }
        return {"version": data.get("catalogVersion"), "count": len(entries), "entries": entries}
    raise last or http.ToolUnavailable("kev", "no response")


def refresh_kev() -> dict[str, Any] | None:
    """Mark every stored advisory that is on the KEV list (and unmark any that left it)."""
    try:
        cat = kev_catalog()
    except http.ToolUnavailable as exc:
        events.emit("tool", f"CISA's known-exploited list could not be loaded ({exc.detail}).", agent="scout")
        return None
    entries = cat["entries"]
    matched: list[str] = []
    with db.tx() as conn:
        rows = conn.execute(select(db.advisories.c.id, db.advisories.c.aliases, db.advisories.c.data)).all()
        for aid, aliases, data in rows:
            cves = [a for a in [aid, *(aliases or [])] if a.startswith("CVE-")]
            hit = next((entries[c] | {"cve": c} for c in cves if c in entries), None)
            data = dict(data or {})
            if (data.get("kev") or None) == hit:
                if hit:
                    matched.append(aid)
                continue
            if hit:
                data["kev"] = hit
                matched.append(aid)
            else:
                data.pop("kev", None)
            conn.execute(update(db.advisories).where(db.advisories.c.id == aid).values(data=data))
        status = {
            "checked_at": datetime.now(UTC).isoformat(),
            "version": cat["version"],
            "count": cat["count"],
            "advisories": len(rows),
            "matched": matched,
        }
        if conn.execute(select(db.kv.c.key).where(db.kv.c.key == KV_KEY)).first():
            conn.execute(update(db.kv).where(db.kv.c.key == KV_KEY).values(value=status, updated_at=db.now()))
        else:
            conn.execute(insert(db.kv).values(key=KV_KEY, value=status))
    events.emit(
        "say",
        f"Checked {len(rows)} advisories against CISA's known-exploited list ({cat['count']} entries): "
        + (f"{len(matched)} on it." if matched else "none of them is known to be exploited."),
        agent="scout",
        data={"kev": {"version": cat["version"], "matched": len(matched)}},
    )
    return status


def kev_status() -> dict[str, Any] | None:
    with db.tx() as conn:
        row = conn.execute(select(db.kv.c.value).where(db.kv.c.key == KV_KEY)).first()
    if not row or not row[0]:
        return None
    v = dict(row[0])
    return {k: v.get(k) for k in ("checked_at", "version", "count", "advisories")} | {
        "matched": len(v.get("matched") or [])
    }


# ---------- the decision ----------


def _vector(adv: dict) -> dict[str, str]:
    vec = (adv.get("data") or {}).get("cvss_vector") or ""
    if not vec.startswith("CVSS:"):
        return {}
    try:
        return dict(p.split(":", 1) for p in vec.split("/")[1:] if ":" in p)
    except ValueError:
        return {}


def decide(case: dict, adv: dict | None) -> dict[str, Any]:
    """The decision for one case, with the reasons in plain words."""
    adv = adv or {}
    data = adv.get("data") or {}
    kev = data.get("kev")
    epss = adv.get("epss")
    v = _vector(adv)
    verdict = (case.get("verdict") or {}).get("status")
    exposure = "affected" if verdict == "affected" else "not affected" if verdict == "not_affected" else "unchecked"
    exploitation = "active" if kev else "poc" if (epss or 0) >= EPSS_POC else "none"
    automatable = v.get("AV") == "N" and v.get("UI", "N") == "N" if v else None
    total = v.get("C") == "H" and v.get("I") == "H" if v else None

    why: list[str] = []
    if kev:
        why.append(
            f"Exploited in the wild: on CISA's known-exploited list since {kev.get('added')}"
            + (", used in ransomware campaigns" if kev.get("ransomware") else "")
            + "."
        )
    elif epss is not None:
        why.append(
            f"Not on CISA's known-exploited list; EPSS gives a {epss * 100:.1f}% chance of exploitation in the next 30 days."
        )
    else:
        why.append("Not on CISA's known-exploited list; no EPSS score.")
    if automatable is not None:
        why.append(
            "An attack can be automated (network reach, no user action)."
            if automatable
            else "An attack needs local access or a user's action."
        )
    if total is not None:
        why.append("A successful attack gives total control of the data." if total else "The impact is partial.")
    why.append(
        {
            "affected": "Vera found that this repository runs the vulnerable code.",
            "not affected": "Vera showed this repository does not run the vulnerable code.",
            "unchecked": "Vera has not checked this repository yet.",
        }[exposure]
    )

    a, t = bool(automatable), bool(total)
    if exposure == "not affected":
        decision = "Track"
    elif exposure == "affected":
        if exploitation == "active":
            decision = "Act"
        elif exploitation == "poc":
            decision = "Attend" if (a or t) else "Track*"
        else:
            decision = "Track*" if (a and t) else "Track"
    else:
        if exploitation == "active":
            decision = "Attend"
        elif exploitation == "poc" or (a and t):
            decision = "Track*"
        else:
            decision = "Track"
    return {
        "decision": decision,
        "meaning": MEANING[decision],
        "exploitation": exploitation,
        "automatable": automatable,
        "impact": None if total is None else ("total" if total else "partial"),
        "exposure": exposure,
        "kev": kev,
        "why": why,
    }
