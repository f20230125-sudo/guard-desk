"""Reading a repository's code: grep, read a file with line numbers, find where a
package is imported, and list configuration files. Every hit carries `path:line`, which
is what the agents cite.

This is Trace's main evidence. It works on an unpacked snapshot (see
`github.workspace`), so it costs no API quota however much it is used.
"""

from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path

SKIP_DIRS = {
    ".git",
    "node_modules",
    "dist",
    "build",
    ".next",
    "out",
    "vendor",
    "__pycache__",
    ".venv",
    "venv",
    "site-packages",
    ".tox",
    ".mypy_cache",
    "coverage",
    ".turbo",
    "target",
    "bower_components",
}
TEXT_EXT = {
    ".py",
    ".pyi",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".mts",
    ".cts",
    ".go",
    ".java",
    ".kt",
    ".json",
    ".toml",
    ".yaml",
    ".yml",
    ".cfg",
    ".ini",
    ".txt",
    ".md",
    ".rst",
    ".html",
    ".vue",
    ".svelte",
    ".env",
    ".sh",
    ".dockerfile",
    ".gradle",
    ".xml",
    ".properties",
    ".mod",
    ".sum",
    ".lock",
}
TEXT_NAMES = {"Dockerfile", "Makefile", "Procfile", "go.mod", "requirements.txt", ".npmrc", "setup.cfg"}
MAX_FILE = 1_000_000

# PyPI distribution name -> the module you import, where they differ.
PY_MODULES = {
    "pyyaml": ["yaml"],
    "pillow": ["PIL"],
    "beautifulsoup4": ["bs4"],
    "scikit-learn": ["sklearn"],
    "python-dateutil": ["dateutil"],
    "protobuf": ["google.protobuf"],
    "opencv-python": ["cv2"],
    "opencv-python-headless": ["cv2"],
    "pyjwt": ["jwt"],
    "python-multipart": ["multipart", "python_multipart"],
    "pycryptodome": ["Crypto"],
    "pycryptodomex": ["Cryptodome"],
    "python-jose": ["jose"],
    "msgpack-python": ["msgpack"],
    "pymupdf": ["fitz", "pymupdf"],
    "attrs": ["attr", "attrs"],
    "setuptools": ["setuptools", "pkg_resources"],
    "gitpython": ["git"],
    "python-dotenv": ["dotenv"],
    "pyopenssl": ["OpenSSL"],
    "google-cloud-storage": ["google.cloud.storage"],
    "llama-index": ["llama_index"],
    "aiohttp": ["aiohttp"],
    "jinja2": ["jinja2"],
    "markupsafe": ["markupsafe"],
}


@dataclass
class Hit:
    path: str
    line: int
    text: str
    before: list[str]
    after: list[str]

    def cite(self) -> str:
        return f"{self.path}:{self.line}"

    def as_dict(self) -> dict:
        d = asdict(self)
        d["cite"] = self.cite()
        return d


class Workspace:
    def __init__(self, root: Path | str, label: str = ""):
        self.root = Path(root)
        self.label = label or self.root.name
        self._files: list[str] | None = None

    # ---------- listing ----------

    def files(self) -> list[str]:
        if self._files is None:
            out = []
            for dirpath, dirnames, filenames in os.walk(self.root):
                dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".cache")]
                for f in filenames:
                    p = Path(dirpath) / f
                    if (p.suffix.lower() in TEXT_EXT or f in TEXT_NAMES) and p.stat().st_size <= MAX_FILE:
                        out.append(p.relative_to(self.root).as_posix())
            self._files = sorted(out)
        return self._files

    def overview(self, limit: int = 60) -> dict:
        """Top-level layout, languages by file count, and the configuration files."""
        langs: dict[str, int] = {}
        top: dict[str, int] = {}
        for f in self.files():
            ext = Path(f).suffix.lower() or Path(f).name
            langs[ext] = langs.get(ext, 0) + 1
            head = f.split("/", 1)[0] if "/" in f else "."
            top[head] = top.get(head, 0) + 1
        return {
            "files": len(self.files()),
            "top_level": dict(sorted(top.items(), key=lambda kv: -kv[1])[:limit]),
            "languages": dict(sorted(langs.items(), key=lambda kv: -kv[1])[:15]),
            "config_files": self.config_files()[:limit],
        }

    def config_files(self) -> list[str]:
        pats = (
            "next.config.*",
            "vite.config.*",
            "nuxt.config.*",
            "webpack.config.*",
            "settings.py",
            "config.py",
            "*.toml",
            "*.cfg",
            "*.ini",
            "docker-compose*.yml",
            "Dockerfile",
            "vercel.json",
            "netlify.toml",
            "*.env.example",
            "app.yaml",
            "serverless.yml",
            "*.config.ts",
            "*.config.js",
        )
        return [f for f in self.files() if any(fnmatch.fnmatch(Path(f).name, p) for p in pats)]

    # ---------- reading ----------

    def _lines(self, rel: str) -> list[str]:
        p = (self.root / rel).resolve()
        if not str(p).startswith(str(self.root.resolve())) or not p.is_file():
            raise FileNotFoundError(rel)
        return p.read_text(encoding="utf-8", errors="replace").splitlines()

    def read(self, rel: str, start: int = 1, end: int | None = None, max_lines: int = 160) -> str:
        lines = self._lines(rel)
        start = max(1, start)
        end = min(len(lines), end or start + max_lines - 1, start + max_lines - 1)
        body = "\n".join(f"{i:>5}  {lines[i - 1]}" for i in range(start, end + 1))
        more = f"\n... ({len(lines) - end} more lines)" if end < len(lines) else ""
        return f"{rel} (lines {start}-{end} of {len(lines)})\n{body}{more}"

    # ---------- searching ----------

    def grep(
        self,
        pattern: str,
        *,
        regex: bool = False,
        glob: str | None = None,
        ignore_case: bool = True,
        max_hits: int = 40,
        context: int = 1,
    ) -> list[Hit]:
        flags = re.I if ignore_case else 0
        rx = re.compile(pattern if regex else re.escape(pattern), flags)
        hits: list[Hit] = []
        for rel in self.files():
            if glob and not fnmatch.fnmatch(rel, glob) and not fnmatch.fnmatch(Path(rel).name, glob):
                continue
            try:
                lines = self._lines(rel)
            except (OSError, FileNotFoundError):
                continue
            for i, line in enumerate(lines):
                if rx.search(line):
                    hits.append(
                        Hit(
                            rel,
                            i + 1,
                            line.strip()[:300],
                            [x.strip()[:200] for x in lines[max(0, i - context) : i]],
                            [x.strip()[:200] for x in lines[i + 1 : i + 1 + context]],
                        )
                    )
                    if len(hits) >= max_hits:
                        return hits
        return hits

    def imports_of(self, ecosystem: str, package: str, max_hits: int = 60) -> list[Hit]:
        """Where the code imports a dependency (not where a manifest lists it)."""
        if ecosystem == "PyPI":
            mods = PY_MODULES.get(package.lower(), [package.replace("-", "_").lower(), package.replace("-", "_")])
            alt = "|".join(re.escape(m) for m in dict.fromkeys(mods))
            pattern = rf"^\s*(from\s+({alt})(\.[\w.]+)?\s+import\b|import\s+({alt})(\.[\w.]+)?\b)"
            return [h for h in self.grep(pattern, regex=True, glob="*.py", ignore_case=False, max_hits=max_hits)]
        if ecosystem == "npm":
            name = re.escape(package)
            pattern = rf"""(from\s+['"]{name}(/[^'"]*)?['"]|require\(\s*['"]{name}(/[^'"]*)?['"]\s*\)|import\(\s*['"]{name}(/[^'"]*)?['"]\s*\)|import\s+['"]{name}(/[^'"]*)?['"])"""
            return [
                h
                for h in self.grep(pattern, regex=True, ignore_case=False, max_hits=max_hits)
                if not h.path.endswith((".json", ".lock", ".md"))
            ]
        if ecosystem == "Go":
            pattern = rf'"{re.escape(package)}(/[^"]*)?"'
            return self.grep(pattern, regex=True, glob="*.go", ignore_case=False, max_hits=max_hits)
        return []
