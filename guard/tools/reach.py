"""Can the project's own entry points reach the code that uses a package?

A cheap, deterministic map instead of a full call graph: find the entry points (web routes and
pages, servers, command-line mains), follow the project's own imports from them (Python modules,
JS/TS relative and "@/" imports), and say which of the files that import the package are on a
path from an entry point, with the chain. Also find where the code calls the functions an
advisory names. It answers the question commercial reachability tools answer with call graphs,
at the level of files: enough to tell "imported by a route handler" from "imported only by a
script nobody runs", and to point Vera at the right file to read.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Callable
from pathlib import PurePosixPath

SKIP = re.compile(
    r"(^|/)(node_modules|\.venv|venv|vendor|dist|build|\.next|\.git|site-packages|__pycache__|coverage)/"
    r"|(^|/)(tests?|__tests__|e2e|examples?|docs?|benchmarks?|fixtures?)/"
    r"|(^|/)(test_[^/]*\.py|[^/]*_test\.py|conftest\.py|[^/]*\.(test|spec|stories)\.[jt]sx?)$"
)
PY = (".py",)
JS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
MAX_FILES = 12000

ENTRY_NAMES = {"manage.py", "wsgi.py", "asgi.py", "main.py", "app.py", "__main__.py", "cli.py", "server.py", "run.py"}
ENTRY_PATH = re.compile(
    r"(^|/)(app|src/app)/.*(page|route|layout)\.[jt]sx?$|(^|/)(pages|src/pages)/.+\.[jt]sx?$"
    r"|(^|/)(server|index|main)\.(js|ts|mjs|cjs)$|(^|/)bin/[^/]+$|(^|/)api/[^/]+\.(py|js|ts)$"
)
ENTRY_TEXT = re.compile(
    r"if __name__ == ['\"]__main__['\"]|@\w+\.(route|get|post|put|delete|patch|websocket)\(|\bFastAPI\(|\bFlask\("
    r"|urlpatterns\s*=|@click\.(command|group)|typer\.Typer\(|ArgumentParser\(|\.listen\(|createServer\(|express\(\)"
)

PY_IMPORT = re.compile(r"^\s*(?:from\s+(\.*[\w.]*)\s+import\s+([\w*, ()]+)|import\s+([\w., ]+))", re.M)
JS_IMPORT = re.compile(
    r"""(?:import\s[^'"]*?from\s*|import\s*\(\s*|require\s*\(\s*|export\s[^'"]*?from\s*)['"]([^'"]+)['"]"""
)


def _is_source(path: str) -> bool:
    return path.endswith(PY + JS) and not SKIP.search(path)


def entry_points(files: dict[str, str]) -> list[str]:
    out = []
    for path, text in files.items():
        name = PurePosixPath(path).name
        if name in ENTRY_NAMES or ENTRY_PATH.search(path) or ENTRY_TEXT.search(text[:20000]):
            out.append(path)
    return sorted(out)


def _py_module_index(paths: list[str]) -> dict[str, str]:
    """Dotted module names to files, under every plausible source root (., src/, the top folder)."""
    idx: dict[str, str] = {}
    for p in paths:
        if not p.endswith(".py"):
            continue
        parts = p[:-3].split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        for start in range(len(parts)):
            mod = ".".join(parts[start:])
            if mod:
                idx.setdefault(mod, p)
    return idx


def _resolve_js(src: str, spec: str, known: set[str]) -> str | None:
    if spec.startswith("@/"):
        bases = ["src/" + spec[2:], spec[2:]]
    elif spec.startswith("~/"):
        bases = ["src/" + spec[2:], spec[2:]]
    elif spec.startswith("."):
        bases = [str(PurePosixPath(src).parent / spec)]
    else:
        return None
    for base in bases:
        norm = str(PurePosixPath(*[p for p in PurePosixPath(base).parts if p != "."]))
        parts: list[str] = []
        for seg in norm.split("/"):
            if seg == "..":
                if parts:
                    parts.pop()
            else:
                parts.append(seg)
        b = "/".join(parts)
        for cand in [b, *(b + e for e in JS), *(b + "/index" + e for e in JS)]:
            if cand in known:
                return cand
    return None


def import_graph(files: dict[str, str]) -> dict[str, set[str]]:
    """Each source file to the project files it imports."""
    known = set(files)
    pyidx = _py_module_index(list(files))
    graph: dict[str, set[str]] = {p: set() for p in files}
    for path, text in files.items():
        if path.endswith(".py"):
            pkg = path[:-3].split("/")[:-1]
            for m in PY_IMPORT.finditer(text):
                if m.group(1) is not None:
                    base = m.group(1)
                    names = [n.strip(" ()") for n in m.group(2).split(",") if n.strip(" ()") and n.strip() != "*"]
                    if base.startswith("."):
                        dots = len(base) - len(base.lstrip("."))
                        root = pkg[: len(pkg) - (dots - 1)] if dots > 1 else pkg
                        base = ".".join([*root, base.lstrip(".")]).strip(".")
                    cands = [base] + [f"{base}.{n}".strip(".") for n in names]
                else:
                    cands = [x.strip().split(" as ")[0] for x in m.group(3).split(",")]
                for c in cands:
                    while c:
                        if c in pyidx and pyidx[c] != path:
                            graph[path].add(pyidx[c])
                            break
                        c = c.rpartition(".")[0]
        else:
            for m in JS_IMPORT.finditer(text):
                hit = _resolve_js(path, m.group(1), known)
                if hit and hit != path:
                    graph[path].add(hit)
    return graph


def paths_from_entries(graph: dict[str, set[str]], entries: list[str]) -> dict[str, list[str]]:
    """For every file reachable from an entry point, the shortest chain of imports to it."""
    prev: dict[str, str | None] = {}
    q: deque[str] = deque()
    for e in entries:
        if e in graph and e not in prev:
            prev[e] = None
            q.append(e)
    while q:
        cur = q.popleft()
        for nxt in sorted(graph.get(cur, ())):
            if nxt not in prev:
                prev[nxt] = cur
                q.append(nxt)
    chains: dict[str, list[str]] = {}
    for f in prev:
        chain, x = [], f
        while x is not None:
            chain.append(x)
            x = prev[x]
        chains[f] = chain[::-1]
    return chains


def call_sites(files: dict[str, str], functions: list[str], limit: int = 25) -> list[tuple[str, int, str]]:
    """Where the code calls one of the named functions (by its last name segment)."""
    names = sorted({f.split(".")[-1].split(":")[-1] for f in functions if f}, key=len, reverse=True)
    names = [n for n in names if len(n) > 2]
    if not names:
        return []
    rx = re.compile(r"\b(" + "|".join(re.escape(n) for n in names) + r")\s*\(")
    out = []
    for path, text in files.items():
        for i, line in enumerate(text.splitlines(), 1):
            if rx.search(line) and not line.lstrip().startswith(("def ", "function ", "#", "//", "*")):
                out.append((path, i, line.strip()[:160]))
                if len(out) >= limit:
                    return out
    return out


def analyse(read: Callable[[str], str], paths: list[str], users: list[str], functions: list[str]) -> dict:
    """The whole map for one case. `read(path)` returns a file's text; `users` are the files that
    import the package (or a framework that runs it)."""
    src = [p for p in paths if _is_source(p)]
    if len(src) > MAX_FILES:  # keep the files that use the package, then the rest up to the cap
        keep = set(users)
        src = [p for p in src if p in keep] + [p for p in src if p not in keep][: MAX_FILES - len(keep)]
    files: dict[str, str] = {}
    for p in src:
        try:
            t = read(p)
        except Exception:  # unreadable or binary: not part of the map
            continue
        if t is not None and len(t) < 400_000:
            files[p] = t
    entries = entry_points(files)
    graph = import_graph(files)
    chains = paths_from_entries(graph, entries)
    report_users = []
    for u in dict.fromkeys(users):
        if SKIP.search(u):
            report_users.append({"file": u, "reachable": False, "why": "test, example or tooling code"})
        elif u in chains:
            report_users.append({"file": u, "reachable": True, "chain": chains[u][-6:]})
        else:
            report_users.append(
                {"file": u, "reachable": False, "why": "no entry point imports it, directly or through other files"}
            )
    calls = call_sites(files, functions)
    return {
        "source_files_mapped": len(files),
        "entry_points": entries[:15],
        "entry_points_total": len(entries),
        "files_that_import_it": report_users[:20],
        "calls_to_the_named_functions": [
            {"cite": f"{p}:{n}", "line": line, "reachable": p in chains} for p, n, line in calls
        ],
        "limits": "Imports between the project's own files only; dynamic imports, plugins and framework conventions "
        "(handlers registered by name) can hide paths, so 'not reachable' here is a strong hint to check, not proof.",
    }
