"""Verification: does the repository still install, build and pass its tests with the
upgrade applied? The check runs in GitHub Actions (verify.yml in Guard Desk's own
repository): it checks out the target, applies the bump, runs the project's own
commands, and uploads a JSON result plus the changed manifest files. Nothing is pushed
to the target repository; the pull request comes later, after approval.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime

from . import events
from .config import settings
from .tools import github, http

WORKFLOW = "verify.yml"


def verify(case: dict, target: str, wait_s: int = 900) -> dict:
    s = settings()
    if "ci_fail" in s.faults:
        events.emit(
            "tool", f"CI for {case['package']}@{target}: failed (fault injected).", agent="mend", data={"fault": True}
        )
        return {
            "status": "failed",
            "simulated": True,
            "steps": [
                {
                    "name": "build",
                    "ok": False,
                    "log_tail": f"Type error after upgrading {case['package']} to {target} (simulated).",
                }
            ],
        }
    if not s.github_token:
        events.emit(
            "tool",
            "No GitHub token is configured, so the upgrade cannot be verified in CI. Herald will say so.",
            agent="mend",
        )
        return {"status": "skipped", "reason": "no GitHub token configured"}
    manifest = (case.get("fix") or {}).get("manifest") or ""
    directory = manifest.rsplit("/", 1)[0] if "/" in manifest else "."
    started = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    inputs = {
        "repo": case["repo"],
        "dir": directory,
        "ecosystem": case["ecosystem"],
        "package": case["package"],
        "version": target,
        "case": case["id"],
    }
    try:
        github.dispatch_workflow(WORKFLOW, "main", inputs)
    except http.ToolUnavailable as exc:
        return {"status": "skipped", "reason": f"could not start CI: {exc.detail}"}
    events.emit(
        "tool",
        f"Started CI for {case['repo']}: {case['package']} {case['version']} -> {target}.",
        agent="mend",
        data={"inputs": inputs},
    )
    deadline = time.time() + wait_s
    run = None
    while time.time() < deadline:
        time.sleep(20)
        runs = [
            r
            for r in github.workflow_runs(WORKFLOW, created_after=started)
            if case["id"] in (r.get("display_title") or r.get("name") or "")
        ]
        run = runs[0] if runs else None
        if run and run.get("status") == "completed":
            break
    if not run or run.get("status") != "completed":
        return {"status": "timeout", "run_url": run.get("html_url") if run else None}
    result = github.run_artifact_json(run["id"], "verify-result") or {}
    result.setdefault("status", "passed" if run.get("conclusion") == "success" else "failed")
    result["run_url"] = run.get("html_url")
    events.emit(
        "tool",
        f"CI {result['status']} for {case['package']}@{target}: {result['run_url']}",
        agent="mend",
        data={"ci": {k: v for k, v in result.items() if k != "files"}},
    )
    return result


def summary(result: dict | None) -> str:
    if not result:
        return "not run"
    if result.get("status") == "skipped":
        return f"not run ({result.get('reason')})"
    return json.dumps({k: result.get(k) for k in ("status", "run_url", "steps")}, default=str)[:600]
