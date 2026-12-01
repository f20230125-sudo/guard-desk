"""Versions: compare them per ecosystem, test them against an advisory's affected
ranges, and pick the smallest upgrade that leaves every range.

npm and Go use semantic versions; PyPI uses PEP 440 (through `packaging`); Maven uses its own
ordering (numbers, then qualifiers: alpha < beta < milestone < rc < snapshot < release < sp).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import total_ordering

from packaging.version import InvalidVersion, Version

_SEMVER = re.compile(r"^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")


@total_ordering
@dataclass(frozen=True)
class SemVer:
    major: int
    minor: int
    patch: int
    pre: tuple = ()

    @classmethod
    def parse(cls, text: str) -> SemVer:
        m = _SEMVER.match(text.strip())
        if not m:
            raise ValueError(f"not a semantic version: {text!r}")
        pre: tuple = ()
        if m.group(4):
            pre = tuple(int(p) if p.isdigit() else p for p in m.group(4).split("."))
        return cls(int(m.group(1)), int(m.group(2) or 0), int(m.group(3) or 0), pre)

    def _key(self) -> tuple:
        # A release sorts after its pre-releases; numeric identifiers sort before alphanumeric.
        pre_key = (1,) if not self.pre else (0, *((0, p) if isinstance(p, int) else (1, p) for p in self.pre))
        return (self.major, self.minor, self.patch, pre_key)

    def __lt__(self, other: SemVer) -> bool:
        return self._key() < other._key()

    @property
    def is_prerelease(self) -> bool:
        return bool(self.pre)


_QUAL = {
    "alpha": 1,
    "a": 1,
    "beta": 2,
    "b": 2,
    "milestone": 3,
    "m": 3,
    "rc": 4,
    "cr": 4,
    "snapshot": 5,
    "ga": 6,
    "final": 6,
    "release": 6,
    "sp": 7,
}
_RELEASE = (1, 6, "")


def _rank(item: tuple) -> tuple:
    # at one position: alpha < ... < release < sp < an unknown qualifier (by name) < any number
    kind, val, word = item
    if kind == 0:
        return (2, val, "")
    if kind == 1:
        return (1, val, "")
    return (1, 8, word)


@total_ordering
@dataclass(frozen=True)
class MavenVersion:
    """Maven's ComparableVersion, simplified: 1.2.3.4 > 1.2.3; 1.0-rc1 < 1.0 < 1.0-sp1 < 1.0.1;
    5.3.20.RELEASE == 5.3.20 == 5.3.20.0."""

    items: tuple

    @classmethod
    def parse(cls, text: str) -> MavenVersion:
        t = text.strip().lower().lstrip("v")
        if not t or not t[0].isdigit():
            raise ValueError(f"not a Maven version: {text!r}")
        items: list[tuple] = []
        for tok in re.findall(r"\d+|[a-z]+", t):
            if tok.isdigit():
                items.append((0, int(tok), ""))
            else:
                while items and items[-1] == (0, 0, ""):  # 1.0-alpha1 is 1-alpha-1
                    items.pop()
                items.append((1, _QUAL[tok], "") if tok in _QUAL else (3, 0, tok))
        while items and items[-1] in ((0, 0, ""), _RELEASE):  # 1.0.0 == 1; 1.0-final == 1.0
            items.pop()
        return cls(tuple(items))

    def _padded(self, n: int) -> list[tuple]:
        # a missing part counts as a release marker: 1.0 vs 1.0-rc1 -> release > rc; 1.0 vs 1.0.1 -> number wins
        return list(self.items) + [_RELEASE] * (n - len(self.items))

    def __lt__(self, other: MavenVersion) -> bool:
        n = max(len(self.items), len(other.items))
        for x, y in zip(self._padded(n), other._padded(n), strict=True):
            if x != y:
                return _rank(x) < _rank(y)
        return False

    @property
    def is_prerelease(self) -> bool:
        return any(i[0] == 1 and i[1] < 6 for i in self.items)

    @property
    def release(self) -> tuple[int, ...]:
        out = []
        for i in self.items:
            if i[0] != 0:
                break
            out.append(i[1])
        return tuple(out)


def parse(ecosystem: str, text: str):
    if ecosystem == "PyPI":
        return Version(text)
    if ecosystem == "Maven":
        return MavenVersion.parse(text)
    return SemVer.parse(text)


def safe_parse(ecosystem: str, text: str | None):
    if not text:
        return None
    try:
        return parse(ecosystem, text)
    except (ValueError, InvalidVersion):
        return None


def is_prerelease(ecosystem: str, v) -> bool:
    return bool(v.is_prerelease)


def parts(ecosystem: str, v) -> tuple[int, int, int]:
    if ecosystem in ("PyPI", "Maven"):
        rel = list(v.release) + [0, 0, 0]
        return rel[0], rel[1], rel[2]
    return v.major, v.minor, v.patch


def bump_kind(ecosystem: str, current: str, target: str) -> str:
    """patch, minor or major (for 0.x, a minor change counts as major, as semver says)."""
    a, b = parts(ecosystem, parse(ecosystem, current)), parts(ecosystem, parse(ecosystem, target))
    if b[0] != a[0] or (a[0] == 0 and b[1] != a[1]):
        return "major"
    if b[1] != a[1]:
        return "minor"
    return "patch"


# ---------- OSV affected ranges ----------


def in_osv_range(ecosystem: str, version: str, affected: dict) -> bool:
    """Is `version` inside one OSV `affected` entry (explicit list or ranges)?"""
    if version in (affected.get("versions") or []):
        return True
    v = safe_parse(ecosystem, version)
    if v is None:
        return False
    for rng in affected.get("ranges") or []:
        if rng.get("type") not in ("ECOSYSTEM", "SEMVER"):
            continue
        intro, inside = None, False
        for ev in rng.get("events") or []:
            if "introduced" in ev:
                intro = ev["introduced"]
                lo = None if intro in ("0", "") else safe_parse(ecosystem, intro)
                inside = lo is None or v >= lo
            elif "fixed" in ev and intro is not None:
                hi = safe_parse(ecosystem, ev["fixed"])
                if inside and hi is not None and v < hi:
                    return True
                intro, inside = None, False
            elif "last_affected" in ev and intro is not None:
                hi = safe_parse(ecosystem, ev["last_affected"])
                if inside and hi is not None and v <= hi:
                    return True
                intro, inside = None, False
        if intro is not None and inside:  # open range: introduced and never fixed
            return True
    return False


def fixed_versions(affected: dict) -> list[str]:
    out = []
    for rng in affected.get("ranges") or []:
        for ev in rng.get("events") or []:
            if "fixed" in ev:
                out.append(ev["fixed"])
    return out


@dataclass(frozen=True)
class Choice:
    version: str | None
    kind: str | None  # patch | minor | major
    reason: str


def choose_upgrade(
    ecosystem: str,
    current: str,
    available: list[str],
    affected_entries: list[dict],
    *,
    allow_major: bool = True,
    allow_prerelease: bool = False,
    exclude: set[str] | None = None,
) -> Choice:
    """The smallest released version above `current` that no affected entry covers.

    Entries are the OSV `affected` items for this package from every advisory on the
    case. `exclude` holds versions already tried and rejected (a failed CI run).
    """
    exclude = exclude or set()
    cur = parse(ecosystem, current)
    candidates = []
    for text in available:
        v = safe_parse(ecosystem, text)
        if v is None or v <= cur or text in exclude:
            continue
        if not allow_prerelease and is_prerelease(ecosystem, v):
            continue
        candidates.append((v, text))
    candidates.sort()
    blocked_major = None
    for _v, text in candidates:
        if any(in_osv_range(ecosystem, text, a) for a in affected_entries):
            continue
        kind = bump_kind(ecosystem, current, text)
        if kind == "major" and not allow_major:
            blocked_major = blocked_major or text
            continue
        return Choice(text, kind, f"smallest release above {current} outside every affected range")
    if blocked_major:
        return Choice(
            None,
            None,
            f"only a major upgrade ({blocked_major}) leaves the affected ranges, and major upgrades are not allowed",
        )
    return Choice(None, None, "no released version is outside the affected ranges yet")


def npm_satisfies(version: str, spec: str) -> bool | None:
    """Whether a version meets an npm range: `*`, exact, `^`, `~`, comparators (AND by space),
    alternatives by `||`, and x-ranges like `1.x`. None when the range cannot be read."""
    try:
        v = SemVer.parse(version)
    except ValueError:
        return None

    def one(term: str) -> bool:
        term = term.strip()
        if term in ("", "*", "x", "latest"):
            return True
        for op in (">=", "<=", ">", "<", "="):
            if term.startswith(op):
                b = SemVer.parse(term[len(op) :].strip().lstrip("v"))
                return {">=": v >= b, "<=": v <= b, ">": v > b, "<": v < b, "=": v == b}[op]
        if term[0] in "^~":
            b = SemVer.parse(term[1:].replace("x", "0").replace("*", "0"))
            if v < b:
                return False
            if term[0] == "~":
                return (v.major, v.minor) == (b.major, b.minor)
            if b.major:
                return v.major == b.major
            return (v.major, v.minor) == (0, b.minor) if b.minor else v.major == 0 and v.minor == 0
        bits = term.lstrip("v").split(".")
        if any(p in ("x", "X", "*") for p in bits) or len(bits) < 3:
            nums = [int(p) for p in bits if p.isdigit()]
            return [v.major, v.minor, v.patch][: len(nums)] == nums
        return v == SemVer.parse(term)

    try:
        return any(all(one(t) for t in alt.split()) for alt in spec.split("||"))
    except ValueError:
        return None
