"""OpenVEX statements: a machine-readable "this product is not affected by this
vulnerability, and here is why" (https://github.com/openvex/spec, Apache-2.0)."""

from __future__ import annotations

from datetime import UTC, datetime

JUSTIFICATION = {
    "code_not_present": "vulnerable_code_not_present",
    "code_not_reachable": "vulnerable_code_not_in_execute_path",
    "requires_configuration": "vulnerable_code_cannot_be_controlled_by_adversary",
    "requires_environment": "vulnerable_code_cannot_be_controlled_by_adversary",
}


def purl(ecosystem: str, name: str, version: str | None) -> str:
    kind = {"npm": "npm", "PyPI": "pypi", "Go": "golang"}.get(ecosystem, ecosystem.lower())
    n = name.replace("@", "%40") if kind == "npm" else name.lower()
    return f"pkg:{kind}/{n}" + (f"@{version}" if version else "")


def statement(case: dict, review: dict) -> dict:
    verdict = case.get("verdict") or {}
    now = datetime.now(UTC).replace(microsecond=0).isoformat()
    return {
        "@context": "https://openvex.dev/ns/v0.2.0",
        "@id": f"https://github.com/f20230125-sudo/guard-desk/vex/{case['id']}",
        "author": "Guard Desk (approved by the repository owner)",
        "timestamp": now,
        "version": 1,
        "statements": [
            {
                "vulnerability": {"name": case["advisory"]},
                "products": [
                    {
                        "@id": f"https://github.com/{case['repo']}",
                        "subcomponents": [{"@id": purl(case["ecosystem"], case["package"], case["version"])}],
                    }
                ],
                "status": "not_affected",
                "justification": JUSTIFICATION.get(
                    verdict.get("justification", ""), "vulnerable_code_not_in_execute_path"
                ),
                "impact_statement": (review.get("body") or verdict.get("summary") or "")[:2000],
            }
        ],
    }
