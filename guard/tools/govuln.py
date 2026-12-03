"""govulncheck: the Go team's own reachability analysis, as a tool for Vera.

govulncheck (golang.org/x/vuln) type-checks the module, builds its call graph, and for each Go
vulnerability says how far the code gets: the module is only required, a vulnerable package is
imported, or a vulnerable function is actually called (with the call stack). That is the question
Vera answers for Go cases, settled the way a Go engineer would settle it.

It needs a Go toolchain and the module's dependencies, so it runs where those exist (this PC, the
GitHub Actions worker) and reports "unavailable" elsewhere (the Vercel API). Results are cached per
repository snapshot, because one run covers every advisory.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from ..config import LOCAL

CACHE = LOCAL / "govuln"
TIMEOUT = int(os.environ.get("GUARD_GOVULN_TIMEOUT", "900"))


# On this PC Go's files live on D: (the system GOPATH the installer set points at C:, which stays unused)
LOCAL_GOPATH = Path("D:/claude-workspace/.gopath")


def _gopath() -> str:
    if os.environ.get("GUARD_GOPATH"):
        return os.environ["GUARD_GOPATH"]
    if os.name == "nt" and LOCAL_GOPATH.exists():
        return LOCAL_GOPATH.as_posix()
    return os.environ.get("GOPATH") or str(Path.home() / "go")


def _binary() -> str | None:
    exe = "govulncheck.exe" if os.name == "nt" else "govulncheck"
    for cand in (
        os.environ.get("GOVULNCHECK"),
        str(Path(_gopath()) / "bin" / exe),
        shutil.which("govulncheck"),
        str(Path.home() / "go" / "bin" / exe),
    ):
        if cand and Path(cand).exists():
            return cand
    return None


def _go_env() -> dict[str, str]:
    env = dict(os.environ)
    gopath = _gopath()
    env["GOPATH"] = gopath
    env["GOMODCACHE"] = f"{gopath}/pkg/mod"
    env["GOCACHE"] = f"{gopath}/cache"
    env["GOTOOLCHAIN"] = "local"  # never download another toolchain
    # Server projects (Kubernetes, Cilium, Istio, Moby) build for Linux only: analyse them as deployed
    env["GOOS"] = os.environ.get("GUARD_GOOS", "linux")
    env["GOFLAGS"] = "-mod=mod"
    go_bin = "C:/Program Files/Go/bin"
    if os.name == "nt" and Path(go_bin).exists():
        env["PATH"] = go_bin + os.pathsep + env.get("PATH", "")
    return env


def _parse(text: str) -> list[dict]:
    dec, objs, i = json.JSONDecoder(), [], 0
    while i < len(text):
        rest = text[i:].lstrip()
        if not rest:
            break
        obj, n = dec.raw_decode(rest)
        objs.append(obj)
        i = len(text) - len(rest) + n
    return objs


def scan(root: Path, label: str) -> dict:
    """govulncheck over the whole module, cached. {"ok": bool, "error"?, "osv": {id: aliases}, "findings": [...]}"""
    CACHE.mkdir(parents=True, exist_ok=True)
    cached = CACHE / (label.replace("/", "__").replace("@", "_") + ".json")
    if cached.exists():
        return json.loads(cached.read_text(encoding="utf-8"))
    binary = _binary()
    if binary is None:
        return {"ok": False, "error": "govulncheck is not installed here"}
    if not (root / "go.mod").exists():
        return {"ok": False, "error": "no go.mod at the repository root"}
    try:
        proc = subprocess.run(
            [binary, "-format", "json", "./..."],
            cwd=root,
            env=_go_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"govulncheck did not finish in {TIMEOUT} s"}
    objs = _parse(proc.stdout)
    out = {
        "ok": any("finding" in o for o in objs) or proc.returncode == 0,
        "osv": {o["osv"]["id"]: o["osv"].get("aliases", []) for o in objs if "osv" in o},
        "findings": [o["finding"] for o in objs if "finding" in o],
    }
    if not out["ok"]:
        out["error"] = (proc.stderr or "govulncheck failed")[-600:]
        return out  # failures are not cached: the next run may have the dependencies
    cached.write_text(json.dumps(out), encoding="utf-8")
    return out


def verdict_for(result: dict, advisory_ids: set[str], module_path: str | None = None) -> dict:
    """What govulncheck says about one advisory: level "called" | "imported" | "required" | "none",
    with the call chain into the project's own code (as path:line) when it is called."""
    if not result.get("ok"):
        return {"available": False, "why": result.get("error", "not run")}
    ids = {i for i in advisory_ids if i}
    go_ids = {gid for gid, aliases in result["osv"].items() if gid in ids or ids & set(aliases)}
    if not go_ids:
        return {
            "available": True,
            "level": "none",
            "meaning": "govulncheck reports nothing for this advisory: the module is not required at an affected "
            "version (or the Go vulnerability database does not list it).",
        }
    level, chains = "required", []
    for f in result["findings"]:
        if f["osv"] not in go_ids:
            continue
        trace = f.get("trace") or []
        top = trace[0] if trace else {}
        if top.get("function"):
            level = "called"
            own = [
                t
                for t in trace[1:]
                if t.get("position") and (module_path is None or (t.get("module") or "") == module_path)
            ]
            chains.append(
                {
                    "vulnerable_symbol": ".".join(
                        x for x in (top.get("package"), top.get("receiver"), top.get("function")) if x
                    ),
                    "called_from": [
                        {
                            "function": ".".join(x for x in (t.get("receiver"), t.get("function")) if x),
                            "cite": f"{t['position']['filename']}:{t['position']['line']}",
                        }
                        for t in own[:4]
                    ],
                }
            )
        elif top.get("package") and level != "called":
            level = "imported"
    meaning = {
        "called": "govulncheck found a call path from this module's code to a vulnerable function.",
        "imported": "A vulnerable package is imported, but govulncheck found no call path to the vulnerable functions.",
        "required": "The vulnerable module is required at an affected version, but no vulnerable package is imported.",
    }[level]
    return {"available": True, "go_ids": sorted(go_ids), "level": level, "meaning": meaning, "call_paths": chains[:5]}
