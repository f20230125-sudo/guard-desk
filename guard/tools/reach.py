"""Can the project's own entry points reach the code that uses a package?

A cheap, deterministic map instead of a full call graph: find the entry points (web routes and
pages, servers, command-line mains), follow the project's own imports from them (Python modules,
JS/TS relative and "@/" imports, Go packages of the module, Java/Kotlin classes and packages), and say which of the files that import the package are on a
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
    r"|(^|/)(src/test|src/it|testdata|integration-tests?)/|[^/]*_test\.go$|(^|/)[^/]*Tests?\.(java|kt)$"
)
PY = (".py",)
JS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
GO = (".go",)
JVM = (".java", ".kt")
MAX_FILES = 12000

ENTRY_NAMES = {"manage.py", "wsgi.py", "asgi.py", "main.py", "app.py", "__main__.py", "cli.py", "server.py", "run.py"}
ENTRY_PATH = re.compile(
    r"(^|/)(app|src/app)/.*(page|route|layout)\.[jt]sx?$|(^|/)(pages|src/pages)/.+\.[jt]sx?$"
    r"|(^|/)(server|index|main)\.(js|ts|mjs|cjs)$|(^|/)bin/[^/]+$|(^|/)api/[^/]+\.(py|js|ts)$"
)
ENTRY_TEXT = re.compile(
    r"if __name__ == ['\"]__main__['\"]|@\w+\.(route|get|post|put|delete|patch|websocket)\(|\bFastAPI\(|\bFlask\("
    r"|urlpatterns\s*=|@click\.(command|group)|typer\.Typer\(|ArgumentParser\(|\.listen\(|createServer\(|express\(\)"
    # Go: HTTP servers and routers
    r"|http\.HandleFunc\(|http\.ListenAndServe|\bgin\.(Default|New)\(|\becho\.New\(|\bmux\.NewRouter\(|\bchi\.NewRouter\("
    r"|\bfiber\.New\(|grpc\.NewServer\(|cobra\.Command\{"
    # Java/Kotlin: mains, Spring, JAX-RS, servlets, AWS Lambda handlers
    r"|public\s+static\s+void\s+main\s*\(|\bfun\s+main\s*\(|@SpringBootApplication|@(Rest)?Controller\b"
    r"|@(Request|Get|Post|Put|Delete|Patch)Mapping\b|@Path\(|extends\s+HttpServlet|@WebServlet|implements\s+RequestHandler"
)
GO_MAIN = re.compile(r"^package\s+main\b", re.M)
GO_IMPORT_BLOCK = re.compile(r"^import\s*\(([^)]*)\)", re.M)
GO_IMPORT_ONE = re.compile(r'^import\s+(?:[\w.]+\s+)?"([^"]+)"', re.M)
GO_QUOTED = re.compile(r'"([^"]+)"')
JVM_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)", re.M)
JVM_IMPORT = re.compile(r"^\s*import\s+(static\s+)?([\w.]+)(\.\*)?\s*;?\s*$", re.M)

PY_IMPORT = re.compile(r"^\s*(?:from\s+(\.*[\w.]*)\s+import\s+([\w*, ()]+)|import\s+([\w., ]+))", re.M)
JS_IMPORT = re.compile(
    r"""(?:import\s[^'"]*?from\s*|import\s*\(\s*|require\s*\(\s*|export\s[^'"]*?from\s*)['"]([^'"]+)['"]"""
)


JVM_ROOT = re.compile(r"(^|/)src/main/(java|kotlin|scala)/")


def skipped(path: str) -> bool:
    """Tests, examples, vendored and built code. Below src/main/java the folders are Java package
    names (com/example/...), so only the part above it is checked."""
    m = JVM_ROOT.search(path)
    return bool(SKIP.search(path[: m.start() + 1] if m else path))


def _is_source(path: str) -> bool:
    return path.endswith(PY + JS + GO + JVM) and not skipped(path)


def entry_points(files: dict[str, str]) -> list[str]:
    out = []
    for path, text in files.items():
        name = PurePosixPath(path).name
        head = text[:20000]
        go_main = path.endswith(".go") and GO_MAIN.search(head) and "func main()" in text
        if name in ENTRY_NAMES or ENTRY_PATH.search(path) or ENTRY_TEXT.search(head) or go_main:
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


def _go_edges(files: dict[str, str], gomods: dict[str, str], graph: dict[str, set[str]]) -> None:
    """Go: a file imports packages (directories); a package's files see each other."""
    by_dir: dict[str, list[str]] = {}
    for p in files:
        if p.endswith(".go"):
            by_dir.setdefault(str(PurePosixPath(p).parent), []).append(p)
    mods = sorted(((m, d) for d, m in gomods.items()), key=lambda x: -len(x[0]))  # longest module path first
    for members in by_dir.values():
        for p in members:
            graph[p].update(x for x in members if x != p)
            text = files[p]
            specs = GO_IMPORT_ONE.findall(text)
            for block in GO_IMPORT_BLOCK.findall(text):
                specs += GO_QUOTED.findall(block)
            for spec in specs:
                for mod, mdir in mods:
                    if spec == mod or spec.startswith(mod + "/"):
                        rel = spec[len(mod) :].strip("/")
                        target = str(PurePosixPath(mdir) / rel) if rel else mdir
                        target = "." if target in ("", ".") else target
                        graph[p].update(by_dir.get(target, []))
                        break


def _jvm_edges(files: dict[str, str], graph: dict[str, set[str]]) -> None:
    """Java/Kotlin: imports name classes (or whole packages); classes of one package use each
    other without imports, so a file also reaches the same-package classes it names."""
    cls: dict[str, str] = {}
    pkg_files: dict[str, list[str]] = {}
    pkg_of: dict[str, str] = {}
    for p, text in files.items():
        if not p.endswith(JVM):
            continue
        m = JVM_PACKAGE.search(text[:5000])
        pkg = m.group(1) if m else ""
        stem = PurePosixPath(p).stem
        cls[f"{pkg}.{stem}".strip(".")] = p
        pkg_files.setdefault(pkg, []).append(p)
        pkg_of[p] = pkg
    for p, pkg in pkg_of.items():
        text = files[p]
        for m in JVM_IMPORT.finditer(text):
            name, star = m.group(2), m.group(3)
            if star:
                graph[p].update(x for x in pkg_files.get(name, []) if x != p)
                continue
            # a class, or (import static) a member of one: try the longest prefix that is a class
            while name and name not in cls:
                name = name.rpartition(".")[0]
            if name and cls[name] != p:
                graph[p].add(cls[name])
        siblings = [x for x in pkg_files.get(pkg, []) if x != p]
        if siblings and len(siblings) < 400:
            names = {PurePosixPath(x).stem: x for x in siblings}
            rx = re.compile(r"\b(" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")\b")
            graph[p].update(names[n] for n in set(rx.findall(text)))


def import_graph(files: dict[str, str], gomods: dict[str, str] | None = None) -> dict[str, set[str]]:
    """Each source file to the project files it imports. `gomods` maps each go.mod's directory to
    its module path."""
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
        elif path.endswith(JS):
            for m in JS_IMPORT.finditer(text):
                hit = _resolve_js(path, m.group(1), known)
                if hit and hit != path:
                    graph[path].add(hit)
    if gomods:
        _go_edges(files, gomods, graph)
    _jvm_edges(files, graph)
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


JVM_DEF = re.compile(
    r"^\s*(public|private|protected|static|final|abstract|synchronized|override)\b[^=;]*\)\s*(throws [\w., ]+)?\s*\{?\s*$"
)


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
            stripped = line.lstrip()
            if stripped.startswith(("def ", "function ", "func ", "fun ", "#", "//", "*")):
                continue
            if JVM_DEF.match(line):  # a Java method's own declaration, not a call
                continue
            if rx.search(line):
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
    gomods: dict[str, str] = {}
    for p in paths:
        if PurePosixPath(p).name == "go.mod" and not skipped(p):
            try:
                m = re.search(r"^module\s+(\S+)", read(p) or "", re.M)
            except Exception:
                m = None
            if m:
                d = str(PurePosixPath(p).parent)
                gomods["." if d in ("", ".") else d] = m.group(1)
    entries = entry_points(files)
    graph = import_graph(files, gomods)
    chains = paths_from_entries(graph, entries)
    # A library (or framework) has few entry points of its own: its public classes are what other
    # programs call. If the entry points reach little of the code, "not reachable" from them means
    # nothing; say so instead of answering no.
    coverage = len(chains) / len(files) if files else 0.0
    library = len(files) > 150 and coverage < 0.15
    report_users = []
    for u in dict.fromkeys(users):
        if skipped(u):
            report_users.append({"file": u, "reachable": False, "why": "test, example or tooling code"})
        elif u in chains:
            report_users.append({"file": u, "reachable": True, "chain": chains[u][-6:]})
        elif library:
            report_users.append(
                {
                    "file": u,
                    "reachable": None,
                    "why": "library code: no entry point of its own reaches it, but applications that use the "
                    "library call its public classes; decide from whether those pass outside input to the "
                    "vulnerable code",
                }
            )
        else:
            report_users.append(
                {"file": u, "reachable": False, "why": "no entry point imports it, directly or through other files"}
            )
    calls = call_sites(files, functions)
    return {
        "source_files_mapped": len(files),
        "looks_like_a_library": library,
        "share_of_code_reached_from_entry_points": round(coverage, 2),
        "entry_points": entries[:15],
        "entry_points_total": len(entries),
        "files_that_import_it": report_users[:20],
        "calls_to_the_named_functions": [
            {"cite": f"{p}:{n}", "line": line, "reachable": p in chains} for p, n, line in calls
        ],
        "limits": "Imports between the project's own files only; dynamic imports, plugins and framework conventions "
        "(handlers registered by name) can hide paths, so 'not reachable' here is a strong hint to check, not proof.",
    }
