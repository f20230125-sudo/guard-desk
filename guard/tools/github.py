"""GitHub: the repositories being watched, their files, and the two writes the desk may
make (start a verification workflow, open a pull request).

Reads of public repositories go through raw.githubusercontent.com and codeload, which
do not use the REST quota. The REST API is used for listings, trees and writes; with
a token the quota is 5,000 an hour, without one 60.

Writes check for an approval record before they do anything (see `guard.approvals`),
and in dry-run mode they only say what they would have done.
"""

from __future__ import annotations

import base64
import io
import os
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path

from .. import events
from ..config import LOCAL, settings
from . import http
from .manifests import is_manifest

API = "https://api.github.com"
WORKSPACES = LOCAL / "workspaces"
MAX_TARBALL = int(os.environ.get("GUARD_MAX_TARBALL_MB", "120")) * 1024 * 1024


def _headers(write: bool = False) -> dict[str, str]:
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token = settings().github_token
    if token:
        h["Authorization"] = f"Bearer {token}"
    elif write:
        raise http.ToolUnavailable("github", "no token configured, so the desk cannot write to GitHub")
    return h


@dataclass
class Repo:
    full_name: str
    default_branch: str
    private: bool
    language: str | None
    pushed_at: str | None
    archived: bool
    fork: bool
    head_sha: str | None = None


def list_repos(owner: str) -> list[Repo]:
    out: list[Repo] = []
    page = 1
    while True:
        rows = http.get_json(
            "github",
            f"{API}/users/{owner}/repos",
            params={"per_page": 100, "page": page, "sort": "pushed"},
            headers=_headers(),
        )
        for r in rows:
            out.append(
                Repo(
                    r["full_name"],
                    r.get("default_branch") or "main",
                    r.get("private", False),
                    r.get("language"),
                    r.get("pushed_at"),
                    r.get("archived", False),
                    r.get("fork", False),
                )
            )
        if len(rows) < 100:
            return out
        page += 1


class EmptyRepository(Exception):
    """The repository has no commits yet, so there is nothing to check."""


def head_sha(full_name: str, branch: str, etag: str | None = None) -> tuple[str | None, str | None, bool]:
    """(sha, etag, changed). A 304 answer costs no quota and means nothing changed.
    When the REST quota is used up, `git ls-remote` answers instead (it has no quota)."""
    try:
        resp = http.request(
            "github",
            "GET",
            f"{API}/repos/{full_name}/commits/{branch}",
            headers=_headers() | {"Accept": "application/vnd.github.sha"},
            etag=etag,
            retries=0,
            ok=(200, 409),
        )
    except http.ToolUnavailable:
        sha = _git_head(full_name, branch)
        changed = etag != f"git:{sha}"
        return (sha if changed else None), f"git:{sha}", changed
    if resp.status_code == 409:  # GitHub's answer for a repository with no commits
        raise EmptyRepository(full_name)
    if resp.status_code == 304:
        return None, etag, False
    return resp.text.strip(), resp.headers.get("ETag"), True


def _git(*args: str, cwd: Path | None = None, timeout: int = 120) -> str:
    import subprocess

    try:
        out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise http.ToolUnavailable("git", str(exc)[:200]) from exc
    events.count("git_requests")
    return out.stdout


def _git_head(full_name: str, branch: str) -> str:
    out = _git("ls-remote", f"https://github.com/{full_name}.git", f"refs/heads/{branch}")
    if not out.strip():
        if not _git("ls-remote", "--heads", f"https://github.com/{full_name}.git").strip():
            raise EmptyRepository(full_name)
        raise http.ToolUnavailable("git", f"no branch {branch} on {full_name}")
    return out.split()[0]


def manifest_paths(full_name: str, ref: str) -> list[str]:
    try:
        tree = http.get_json(
            "github",
            f"{API}/repos/{full_name}/git/trees/{ref}",
            params={"recursive": "1"},
            headers=_headers(),
            retries=0,
        )
        paths = [t["path"] for t in tree.get("tree", []) if t.get("type") == "blob"]
    except http.ToolUnavailable:
        paths = _git_paths(full_name, ref)
    return sorted(p for p in paths if is_manifest(p))


def _git_paths(full_name: str, ref: str) -> list[str]:
    """Every file path at `ref`, from a shallow clone without file contents (no API quota)."""
    import shutil
    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="guard-tree-"))
    try:
        _git(
            "clone",
            "--quiet",
            "--depth",
            "1",
            "--filter=blob:none",
            "--no-checkout",
            f"https://github.com/{full_name}.git",
            str(tmp / "r"),
        )
        events.emit("tool", f"git: listed {full_name} without the API (quota saved).", data={"service": "git"})
        return _git("ls-tree", "-r", "--name-only", "HEAD", cwd=tmp / "r").splitlines()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def raw_file(full_name: str, ref: str, path: str) -> str:
    return http.request("raw", "GET", f"https://raw.githubusercontent.com/{full_name}/{ref}/{path}").text


def manifest_files(full_name: str, ref: str) -> dict[str, str]:
    out = {}
    for path in manifest_paths(full_name, ref):
        try:
            out[path] = raw_file(full_name, ref, path)
        except http.ToolUnavailable:
            events.emit("tool", f"Could not read {path}; skipping it.")
    return out


# ---------- a local copy of the code, for reading and searching ----------


def workspace(full_name: str, ref: str, root: Path | None = None) -> Path:
    """Download the repository at `ref` once and unpack it; later calls reuse it."""
    base = (root or WORKSPACES) / full_name.replace("/", "__") / ref[:40]
    marker = base / ".complete"
    if marker.exists():
        return base
    url = f"https://codeload.github.com/{full_name}/tar.gz/{ref}"
    t0 = time.perf_counter()
    data = http.request("codeload", "GET", url, log=False).content
    if len(data) > MAX_TARBALL:
        raise http.ToolUnavailable("codeload", f"snapshot is {len(data) // 1024 // 1024} MB, over the limit")
    base.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar.getmembers():
            # Drop the top folder GitHub adds, and refuse anything that escapes the target.
            parts = Path(member.name).parts[1:]
            if not parts or member.issym() or member.islnk() or ".." in parts:
                continue
            if member.isdir():
                continue
            target = base.joinpath(*parts)
            if not str(target.resolve()).startswith(str(base.resolve())):
                continue
            src = tar.extractfile(member)
            if src is None:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(src.read())
    marker.write_text("ok", encoding="utf-8")
    events.emit(
        "tool",
        f"codeload: unpacked {full_name}@{ref[:7]} ({len(data) // 1024} KB) in {time.perf_counter() - t0:.1f} s",
        data={"service": "codeload"},
    )
    return base


# ---------- writes (approval-gated by the caller, dry-run aware) ----------


def dispatch_workflow(workflow: str, ref: str, inputs: dict[str, str]) -> None:
    repo = settings().guard_repo
    http.request(
        "github",
        "POST",
        f"{API}/repos/{repo}/actions/workflows/{workflow}/dispatches",
        json={"ref": ref, "inputs": inputs},
        headers=_headers(write=True),
        ok=(204,),
    )


def workflow_runs(workflow: str, *, created_after: str | None = None) -> list[dict]:
    repo = settings().guard_repo
    params = {"per_page": 20, "event": "workflow_dispatch"}
    if created_after:
        params["created"] = f">={created_after}"
    data = http.get_json(
        "github", f"{API}/repos/{repo}/actions/workflows/{workflow}/runs", params=params, headers=_headers()
    )
    return data.get("workflow_runs", [])


def run_artifact_json(run_id: int, name: str) -> dict | None:
    """Read a small JSON artifact a workflow uploaded (the verification result)."""
    import json
    import zipfile

    repo = settings().guard_repo
    arts = http.get_json("github", f"{API}/repos/{repo}/actions/runs/{run_id}/artifacts", headers=_headers())
    art = next((a for a in arts.get("artifacts", []) if a.get("name") == name), None)
    if not art:
        return None
    blob = http.request("github", "GET", art["archive_download_url"], headers=_headers(write=True)).content
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        first = next((n for n in zf.namelist() if n.endswith(".json")), None)
        return json.loads(zf.read(first)) if first else None


def open_pull_request(
    full_name: str, base: str, branch: str, title: str, body: str, files: dict[str, str], message: str
) -> dict:
    """Create `branch` from `base` with `files` changed, then open a pull request.

    The caller has already checked the approval. In dry-run mode nothing is sent.
    """
    if settings().dry_run:
        events.emit(
            "approval",
            f"Rehearsal: would open a pull request on {full_name} from {branch} ({len(files)} files).",
            data={"dry_run": True},
        )
        return {"dry_run": True, "html_url": None, "branch": branch}
    h = _headers(write=True)
    base_sha = http.get_json("github", f"{API}/repos/{full_name}/git/ref/heads/{base}", headers=h)["object"]["sha"]
    base_tree = http.get_json("github", f"{API}/repos/{full_name}/git/commits/{base_sha}", headers=h)["tree"]["sha"]
    tree_items = []
    for path, content in files.items():
        blob = http.request(
            "github",
            "POST",
            f"{API}/repos/{full_name}/git/blobs",
            json={"content": base64.b64encode(content.encode()).decode(), "encoding": "base64"},
            headers=h,
            ok=(201,),
        ).json()
        tree_items.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
    tree = http.request(
        "github",
        "POST",
        f"{API}/repos/{full_name}/git/trees",
        json={"base_tree": base_tree, "tree": tree_items},
        headers=h,
        ok=(201,),
    ).json()
    commit = http.request(
        "github",
        "POST",
        f"{API}/repos/{full_name}/git/commits",
        json={"message": message, "tree": tree["sha"], "parents": [base_sha]},
        headers=h,
        ok=(201,),
    ).json()
    http.request(
        "github",
        "POST",
        f"{API}/repos/{full_name}/git/refs",
        json={"ref": f"refs/heads/{branch}", "sha": commit["sha"]},
        headers=h,
        ok=(201,),
    )
    pr = http.request(
        "github",
        "POST",
        f"{API}/repos/{full_name}/pulls",
        json={"title": title, "head": branch, "base": base, "body": body},
        headers=h,
        ok=(201,),
    ).json()
    return {"dry_run": False, "html_url": pr.get("html_url"), "number": pr.get("number"), "branch": branch}
