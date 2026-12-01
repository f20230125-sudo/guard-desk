"""Read dependency manifests and lockfiles into one list of dependencies.

A lockfile gives the version that is really installed, so it wins over a manifest's
range. A manifest still tells us which packages are direct and which are dev-only.
Supported: npm (package-lock.json v1-v3, package.json), PyPI (uv.lock, poetry.lock,
Pipfile.lock, requirements*.txt, pyproject.toml), Go (go.mod) and Maven (pom.xml,
build.gradle[.kts], gradle/libs.versions.toml).
"""

from __future__ import annotations

import json
import re
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import PurePosixPath

MANIFEST_NAMES = {
    "package-lock.json": "npm",
    "package.json": "npm",
    "uv.lock": "PyPI",
    "poetry.lock": "PyPI",
    "Pipfile.lock": "PyPI",
    "pyproject.toml": "PyPI",
    "go.mod": "Go",
    "pom.xml": "Maven",
    "build.gradle": "Maven",
    "build.gradle.kts": "Maven",
    "libs.versions.toml": "Maven",
}
REQ_FILE = re.compile(r"(^|/)requirements[^/]*\.(txt|in)$")
SKIP_DIRS = (
    "node_modules/",
    "/node_modules/",
    ".venv/",
    "venv/",
    "vendor/",
    "site-packages/",
    "/dist/",
    "/build/",
    "test/fixtures",
    "tests/fixtures",
    "examples/",
)


@dataclass(frozen=True)
class Dep:
    ecosystem: str
    name: str
    version: str | None  # resolved, or the exact pin; None when only a range is known
    manifest: str
    direct: bool = True
    dev: bool = False
    spec: str | None = None  # the declared range, when there is one

    def key(self) -> tuple[str, str, str | None]:
        return (self.ecosystem, self.name, self.version)

    def as_dict(self) -> dict:
        return asdict(self)


def is_manifest(path: str) -> bool:
    p = "/" + path
    if any(s in p for s in SKIP_DIRS):
        return False
    name = PurePosixPath(path).name
    return name in MANIFEST_NAMES or bool(REQ_FILE.search(path))


def norm_py(name: str) -> str:
    """PEP 503 normalised name: lower case, runs of -_. become one dash."""
    return re.sub(r"[-_.]+", "-", name).lower()


# ---------- npm ----------


def parse_package_json(text: str, path: str) -> list[Dep]:
    data = json.loads(text)
    out: list[Dep] = []
    for section, dev in (("dependencies", False), ("devDependencies", True), ("optionalDependencies", False)):
        for name, spec in (data.get(section) or {}).items():
            exact = spec if re.fullmatch(r"\d+\.\d+\.\d+([-+][\w.]+)?", spec or "") else None
            out.append(Dep("npm", name, exact, path, True, dev, spec))
    return out


def parse_package_lock(text: str, path: str, direct_names: set[str] | None = None) -> list[Dep]:
    data = json.loads(text)
    out: list[Dep] = []
    direct_names = direct_names or set()
    packages = data.get("packages")
    if packages:  # lockfileVersion 2 and 3
        root = packages.get("", {})
        direct_names = direct_names | set(root.get("dependencies", {})) | set(root.get("devDependencies", {}))
        for key, meta in packages.items():
            if not key or "node_modules/" not in key or not meta.get("version"):
                continue
            name = meta.get("name") or key.rsplit("node_modules/", 1)[1]
            top_level = key.count("node_modules/") == 1
            out.append(
                Dep("npm", name, meta["version"], path, top_level and name in direct_names, bool(meta.get("dev")), None)
            )
        return out

    def walk(deps: dict, depth: int) -> None:  # lockfileVersion 1
        for name, meta in deps.items():
            if meta.get("version"):
                out.append(
                    Dep(
                        "npm",
                        name,
                        meta["version"],
                        path,
                        depth == 0 and name in direct_names,
                        bool(meta.get("dev")),
                        None,
                    )
                )
            if meta.get("dependencies"):
                walk(meta["dependencies"], depth + 1)

    walk(data.get("dependencies") or {}, 0)
    return out


# ---------- PyPI ----------

_REQ_LINE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(.*)$")


def _split_req(line: str) -> tuple[str, str] | None:
    line = line.split("#", 1)[0].split(";", 1)[0].strip()
    if not line or line.startswith(("-", "git+", "http:", "https:", ".")):
        return None
    m = _REQ_LINE.match(line)
    if not m:
        return None
    return norm_py(m.group(1)), m.group(3).strip()


def _pin(spec: str) -> str | None:
    m = re.fullmatch(r"===?\s*([0-9][^\s,;]*)", spec.strip())
    return m.group(1) if m else None


def parse_requirements(text: str, path: str) -> list[Dep]:
    out = []
    dev = bool(re.search(r"(dev|test|lint|doc)", PurePosixPath(path).name))
    for raw in text.splitlines():
        got = _split_req(raw)
        if got:
            name, spec = got
            out.append(Dep("PyPI", name, _pin(spec), path, True, dev, spec or None))
    return out


def parse_pyproject(text: str, path: str) -> list[Dep]:
    data = tomllib.loads(text)
    out: list[Dep] = []
    project = data.get("project") or {}
    groups: list[tuple[list[str], bool]] = [(project.get("dependencies") or [], False)]
    for extra, reqs in (project.get("optional-dependencies") or {}).items():
        groups.append((reqs, extra in {"dev", "test", "tests", "lint", "docs"}))
    for _group, reqs in (data.get("dependency-groups") or {}).items():
        groups.append(([r for r in reqs if isinstance(r, str)], True))
    for reqs, dev in groups:
        for r in reqs:
            got = _split_req(r)
            if got:
                n, spec = got
                out.append(Dep("PyPI", n, _pin(spec), path, True, dev, spec or None))
    poetry = (data.get("tool") or {}).get("poetry") or {}
    for section, dev in (("dependencies", False), ("dev-dependencies", True)):
        for n, spec in (poetry.get(section) or {}).items():
            if n.lower() == "python":
                continue
            s = spec if isinstance(spec, str) else (spec.get("version") if isinstance(spec, dict) else None)
            out.append(Dep("PyPI", norm_py(n), _pin(s or ""), path, True, dev, s))
    return out


def parse_toml_lock(text: str, path: str) -> list[Dep]:
    """uv.lock and poetry.lock both list [[package]] tables with a name and a version."""
    data = tomllib.loads(text)
    out = []
    for pkg in data.get("package") or []:
        if pkg.get("name") and pkg.get("version"):
            source = pkg.get("source") or {}
            if isinstance(source, dict) and (source.get("editable") or source.get("virtual")):
                continue  # the project itself
            out.append(
                Dep("PyPI", norm_py(pkg["name"]), str(pkg["version"]), path, False, pkg.get("category") == "dev", None)
            )
    return out


def parse_pipfile_lock(text: str, path: str) -> list[Dep]:
    data = json.loads(text)
    out = []
    for section, dev in (("default", False), ("develop", True)):
        for name, meta in (data.get(section) or {}).items():
            out.append(Dep("PyPI", norm_py(name), _pin(meta.get("version", "")), path, False, dev, meta.get("version")))
    return out


# ---------- Go ----------


def parse_go_mod(text: str, path: str) -> list[Dep]:
    out = []
    in_block = False
    for raw in text.splitlines():
        line = raw.split("//", 1)[0].strip()
        indirect = "// indirect" in raw
        if line.startswith("require ("):
            in_block = True
            continue
        if in_block and line == ")":
            in_block = False
            continue
        if line.startswith("require ") and "(" not in line:
            line = line[len("require ") :]
        elif not in_block:
            continue
        parts = line.split()
        if len(parts) >= 2:
            out.append(Dep("Go", parts[0], parts[1].lstrip("v"), path, not indirect, False, parts[1]))
    return out


# ---------- Maven (Java) ----------
# OSV names a Maven package "groupId:artifactId".

_PROP = re.compile(r"\$\{([^}]+)\}")
_DOCTYPE = re.compile(r"<!DOCTYPE[^\[>]*(\[[\s\S]*?\])?\s*>")


def _strip_ns(root: ET.Element) -> None:
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]


def _text(el: ET.Element | None, tag: str) -> str | None:
    x = el.find(tag) if el is not None else None
    return x.text.strip() if x is not None and x.text else None


def _pom_root(text: str) -> ET.Element:
    # no DTDs or entities: a pom never needs them, and they are how XML parsers get attacked
    root = ET.fromstring(_DOCTYPE.sub("", text))
    _strip_ns(root)
    return root


def _pom_props(root: ET.Element) -> dict[str, str]:
    props: dict[str, str] = {}
    sect = root.find("properties")
    for el in sect if sect is not None else []:
        if isinstance(el.tag, str) and el.text:
            props[el.tag] = el.text.strip()
    version = _text(root, "version") or _text(root.find("parent"), "version")
    if version:
        props.setdefault("project.version", version)
        props.setdefault("version", version)
    group = _text(root, "groupId") or _text(root.find("parent"), "groupId")
    if group:
        props.setdefault("project.groupId", group)
    return props


def _pom_managed(root: ET.Element, fill) -> dict[str, str]:
    managed: dict[str, str] = {}
    dm = root.find("dependencyManagement/dependencies")
    for d in dm if dm is not None else []:
        g, a, v = fill(_text(d, "groupId")), fill(_text(d, "artifactId")), fill(_text(d, "version"))
        if g and a and v:
            managed[f"{g}:{a}"] = v
            if _text(d, "scope") == "import" and _text(d, "type") == "pom":
                # an imported BOM (netty-bom, jackson-bom) sets the versions of its group's artifacts;
                # the BOM's own version is the release they share
                managed.setdefault(f"{g}:*", v)
    return managed


def _managed_version(managed: dict[str, str], group: str, artifact: str) -> str | None:
    """A version from <dependencyManagement>: the artifact's own entry, else an imported BOM of its group
    (or of a parent group: com.fasterxml.jackson's BOM covers com.fasterxml.jackson.core)."""
    if f"{group}:{artifact}" in managed:
        return managed[f"{group}:{artifact}"]
    for key, v in managed.items():
        if key.endswith(":*") and (group == key[:-2] or group.startswith(key[:-2] + ".")):
            return v
    return None


def _filler(props: dict[str, str]):
    def fill(v: str | None) -> str | None:
        for _ in range(5):  # properties may refer to properties
            if not v or "${" not in v:
                break
            v = _PROP.sub(lambda m: props.get(m.group(1), m.group(0)), v)
        return v

    return fill


def parse_pom(
    text: str, path: str, parent_props: dict[str, str] | None = None, parent_managed: dict[str, str] | None = None
) -> list[Dep]:
    """A pom.xml's dependencies, with ${properties} filled in (this pom's, then the parent's) and
    versions from <dependencyManagement> when a dependency declares none."""
    root = _pom_root(text)
    props = {**(parent_props or {}), **_pom_props(root)}
    fill = _filler(props)
    managed = {**(parent_managed or {}), **_pom_managed(root, fill)}
    out: list[Dep] = []
    deps = root.findall("dependencies/dependency") + root.findall("build/plugins/plugin/dependencies/dependency")
    for d in deps:
        g, a = fill(_text(d, "groupId")), fill(_text(d, "artifactId"))
        if not g or not a:
            continue
        spec = fill(_text(d, "version")) or _managed_version(managed, g, a)
        exact = spec if spec and "${" not in spec and not re.search(r"[\[\](),]", spec) else None
        scope = _text(d, "scope") or "compile"
        out.append(Dep("Maven", f"{g}:{a}", exact, path, True, scope in ("test", "provided"), spec))
    # managed versions also pin transitive dependencies: keep them, as indirect
    named = {x.name for x in out}
    for ga, v in _pom_managed(root, fill).items():
        if ga not in named and "${" not in v and not ga.endswith(":*"):
            out.append(Dep("Maven", ga, v, path, False, False, v))
    return out


def pom_context(text: str) -> tuple[dict[str, str], dict[str, str]]:
    """The properties and managed versions a pom passes on to its modules."""
    root = _pom_root(text)
    props = _pom_props(root)
    return props, _pom_managed(root, _filler(props))


_GRADLE_STR = re.compile(r"""['"]([\w.\-]+):([\w.\-]+):([\w.\-+\[\]()$,{}]+?)(?::[\w-]+)?(?:@\w+)?['"]""")
_GRADLE_MAP = re.compile(
    r"""group\s*[:=]\s*['"]([\w.\-]+)['"]\s*,\s*name\s*[:=]\s*['"]([\w.\-]+)['"]\s*,\s*version\s*[:=]\s*['"]([^'"]+)['"]"""
)
_GRADLE_VAR = re.compile(r"""(?:ext\.|val\s+|def\s+|set\(\s*['"])?(\w+)['"]?\s*[=,]\s*['"]([\w.\-+]+)['"]""")
_TEST_CONF = re.compile(r"""^\s*(test\w*|androidTest\w*|testFixtures\w*)\s*[(\s'"]""", re.I)


def parse_gradle(text: str, path: str) -> list[Dep]:
    """Dependencies declared as "group:name:version" strings or group:/name:/version: maps."""
    variables = {m.group(1): m.group(2) for m in _GRADLE_VAR.finditer(text)}
    out: list[Dep] = []
    for line in text.splitlines():
        dev = bool(_TEST_CONF.match(line))
        for m in list(_GRADLE_STR.finditer(line)) + list(_GRADLE_MAP.finditer(line)):
            g, a, v = m.group(1), m.group(2), m.group(3)
            v = re.sub(r"\$\{?(\w+)\}?", lambda x: variables.get(x.group(1), x.group(0)), v)
            exact = v if re.fullmatch(r"[\w.\-]+", v) and not v.endswith("+") else None
            out.append(Dep("Maven", f"{g}:{a}", exact, path, True, dev, v))
    return out


def parse_version_catalog(text: str, path: str) -> list[Dep]:
    """gradle/libs.versions.toml: [libraries] entries with a module and a version or version.ref."""
    data = tomllib.loads(text)
    versions = data.get("versions") or {}
    out: list[Dep] = []
    for spec in (data.get("libraries") or {}).values():
        if isinstance(spec, str):
            parts = spec.split(":")
            if len(parts) >= 3:
                out.append(Dep("Maven", f"{parts[0]}:{parts[1]}", parts[2], path, True, False, parts[2]))
            continue
        module = spec.get("module") or (
            f"{spec['group']}:{spec['name']}" if spec.get("group") and spec.get("name") else None
        )
        v = spec.get("version")
        if isinstance(v, dict):
            v = versions.get(v["ref"]) if v.get("ref") else (v.get("strictly") or v.get("require"))
        elif v is None and spec.get("version.ref"):
            v = versions.get(spec["version.ref"])
        if isinstance(v, dict):
            v = v.get("strictly") or v.get("require")
        if module:
            v = v if isinstance(v, str) else None
            out.append(Dep("Maven", module, v, path, True, False, v))
    return out


# ---------- one directory of manifests ----------


def parse_file(path: str, text: str, direct_npm: set[str] | None = None) -> list[Dep]:
    name = PurePosixPath(path).name
    try:
        if name == "package-lock.json":
            return parse_package_lock(text, path, direct_npm)
        if name == "package.json":
            return parse_package_json(text, path)
        if name in ("uv.lock", "poetry.lock"):
            return parse_toml_lock(text, path)
        if name == "Pipfile.lock":
            return parse_pipfile_lock(text, path)
        if name == "pyproject.toml":
            return parse_pyproject(text, path)
        if name == "go.mod":
            return parse_go_mod(text, path)
        if name == "pom.xml":
            return parse_pom(text, path)
        if name in ("build.gradle", "build.gradle.kts"):
            return parse_gradle(text, path)
        if name == "libs.versions.toml":
            return parse_version_catalog(text, path)
        if REQ_FILE.search(path):
            return parse_requirements(text, path)
    except (ValueError, tomllib.TOMLDecodeError, KeyError, TypeError, ET.ParseError):
        return []
    return []


def _root_pom_context(files: dict[str, str]) -> tuple[str, dict[str, str], dict[str, str]] | None:
    """Multi-module Maven builds keep versions in the top pom's <properties> and
    <dependencyManagement>, or in a BOM module next to it; the modules inherit or import them.
    Properties and managed versions are gathered from every pom, the top one first (it wins)."""
    poms = sorted((p for p in files if PurePosixPath(p).name == "pom.xml"), key=lambda p: (p.count("/"), p))
    if len(poms) < 2:
        return None
    props: dict[str, str] = {}
    managed: dict[str, str] = {}
    for pom in poms:
        try:
            pr, mg = pom_context(files[pom])
        except (ValueError, ET.ParseError):
            continue
        if pom != poms[0]:  # a module's own version is not the project's
            pr = {k: v for k, v in pr.items() if k not in ("project.version", "version", "project.groupId")}
        for k, v in pr.items():
            props.setdefault(k, v)
        for k, v in mg.items():
            managed.setdefault(k, v)
    # managed versions written with a property that another pom defines
    fill = _filler(props)
    managed = {k: fill(v) or v for k, v in managed.items()}
    return poms[0], props, managed


def merge(files: dict[str, str]) -> list[Dep]:
    """All dependencies of a repository from its manifest files, lockfile versions first.

    For each directory, a lockfile's resolved versions replace the manifest's ranges;
    a manifest entry with no lockfile stays, with its exact pin if it has one.
    """
    parent = _root_pom_context(files)
    by_dir: dict[str, dict[str, str]] = {}
    for path, text in files.items():
        by_dir.setdefault(str(PurePosixPath(path).parent), {})[path] = text
    out: list[Dep] = []
    seen: set[tuple[str, str, str | None, str]] = set()
    for directory, group in sorted(by_dir.items()):
        declared: list[Dep] = []
        locked: list[Dep] = []
        for path, text in group.items():
            if parent and PurePosixPath(path).name == "pom.xml" and path != parent[0]:
                try:
                    deps = parse_pom(text, path, parent[1], parent[2])
                except (ValueError, ET.ParseError):
                    deps = []
            else:
                deps = parse_file(path, text)
            (
                locked
                if PurePosixPath(path).name in ("package-lock.json", "uv.lock", "poetry.lock", "Pipfile.lock")
                else declared
            ).extend(deps)
        direct = {(d.ecosystem, d.name): d for d in declared}
        if locked:
            for d in locked:
                decl = direct.get((d.ecosystem, d.name))
                d2 = Dep(
                    d.ecosystem,
                    d.name,
                    d.version,
                    d.manifest,
                    d.direct or decl is not None,
                    decl.dev if decl else d.dev,
                    decl.spec if decl else None,
                )
                k = (d2.ecosystem, d2.name, d2.version, directory)
                if k not in seen:
                    seen.add(k)
                    out.append(d2)
            locked_names = {(d.ecosystem, d.name) for d in locked}
            out.extend(d for d in declared if (d.ecosystem, d.name) not in locked_names and d.version)
        else:
            out.extend(declared)
    return out
