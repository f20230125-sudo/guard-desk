"""Runs inside GitHub Actions (verify.yml): apply one upgrade to a checked-out repository,
run its own install, build and test commands, and write result.json with what happened
and the manifest files that changed. It never pushes anything.

    python -m guard.verify_job --root target --dir web --ecosystem npm --package next --version 16.4.5
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import time
from pathlib import Path

MANIFESTS = (
    "package.json",
    "package-lock.json",
    "requirements.txt",
    "requirements-dev.txt",
    "pyproject.toml",
    "uv.lock",
    "poetry.lock",
)


def sh(cmd: str, cwd: Path, timeout: int = 900) -> dict:
    t0 = time.time()
    try:
        p = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True, timeout=timeout)
        out = (p.stdout or "") + (p.stderr or "")
        return {
            "name": cmd,
            "ok": p.returncode == 0,
            "code": p.returncode,
            "seconds": round(time.time() - t0, 1),
            "log_tail": out[-2500:],
        }
    except subprocess.TimeoutExpired:
        return {"name": cmd, "ok": False, "code": -1, "seconds": timeout, "log_tail": "timed out"}


def snapshot(d: Path) -> dict[str, str]:
    return {f: (d / f).read_text(encoding="utf-8") for f in MANIFESTS if (d / f).exists()}


def npm(d: Path, package: str, version: str) -> list[dict]:
    steps = [sh("npm ci --no-audit --no-fund || npm install --no-audit --no-fund", d)]
    if not steps[-1]["ok"]:
        return steps
    steps.append(sh(f"npm install --no-audit --no-fund {package}@{version}", d))
    if not steps[-1]["ok"]:
        return steps
    scripts = json.loads((d / "package.json").read_text(encoding="utf-8")).get("scripts", {})
    for name in ("build", "lint", "test"):
        body = scripts.get(name, "")
        if body and "no test specified" not in body:
            steps.append(sh(f"npm run {name}", d))
    return steps


def python(d: Path, package: str, version: str) -> list[dict]:
    steps = [sh("python -m pip install -q --upgrade pip", d)]
    req = d / "requirements.txt"
    if req.exists():
        text = req.read_text(encoding="utf-8")
        pat = re.compile(rf"(?im)^({re.escape(package)}\s*)(==|>=|~=)\s*[^\s;#]+")
        if pat.search(text):
            req.write_text(pat.sub(r"\g<1>==" + version, text), encoding="utf-8")
        steps.append(sh("python -m pip install -q -r requirements.txt", d))
    elif (d / "pyproject.toml").exists():
        steps.append(sh("python -m pip install -q -e '.[dev]' || python -m pip install -q -e .", d))
    steps.append(sh(f"python -m pip install -q '{package}=={version}'", d))
    if any((d / t).exists() for t in ("tests", "test")) or list(d.glob("test_*.py")):
        steps.append(sh("python -m pip install -q pytest && python -m pytest -q -x", d))
    return steps


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--dir", default=".")
    ap.add_argument("--ecosystem", required=True)
    ap.add_argument("--package", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", default="result.json")
    a = ap.parse_args()
    d = Path(a.root) / a.dir
    before = snapshot(d)
    steps = npm(d, a.package, a.version) if a.ecosystem == "npm" else python(d, a.package, a.version)
    after = snapshot(d)
    changed = {
        f"{a.dir}/{f}".lstrip("./") if a.dir not in (".", "") else f: after[f]
        for f in after
        if before.get(f) != after[f]
    }
    ok = all(s["ok"] for s in steps)
    result = {
        "status": "passed" if ok else "failed",
        "package": a.package,
        "version": a.version,
        "steps": steps,
        "files": changed,
    }
    Path(a.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "files"} | {"files": list(changed)}, indent=1))


if __name__ == "__main__":
    main()
