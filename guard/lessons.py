"""Past checked verdicts, as worked examples for Vera.

A lesson is a case whose right answer a person has checked: an expert label in VEX-Bench's
dev split, or (on the desk) a verdict Uzair approved. Before Vera decides a new case she is shown
the few most similar lessons (same package, same weakness, same language, similar wording):
what the answer was and what evidence settled it, or, where Vera got it wrong, what she missed.
They are examples to reason from, never evidence about the new repository.

Leakage rules, enforced here and tested:
- a lesson from a VEX-Bench case in the frozen test split is refused (results/vex/split.json);
- the case being decided is never its own lesson (same task, or same advisory on the same repo).
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

from .config import ROOT

BENCH_LESSONS = ROOT / "results" / "vex" / "lessons.jsonl"
SPLIT = ROOT / "results" / "vex" / "split.json"
WORD = re.compile(r"[a-z][a-z0-9_]{2,}")
STOP = set(
    "the and for with that this from are was were has have not can could which when into via its use used uses using "
    "may allow allows allowed vulnerability vulnerable version versions attacker attackers remote issue prior".split()
)


@dataclass
class Lesson:
    id: str  # the VEX-Bench task id, or "desk:<case id>"
    ecosystem: str
    package: str
    advisory: str
    cwes: list[str]
    summary: str
    answer: str  # the checked category: vulnerable, code_not_present, code_not_reachable, ...
    settled_by: str  # the evidence that decided it, in a sentence or two
    mistake: str | None = None  # what Vera missed, when her own answer was wrong
    repo: str = ""
    source: str = "bench-dev"
    words: set[str] = field(default_factory=set, repr=False)

    def as_dict(self) -> dict:
        d = asdict(self)
        d.pop("words")
        return d


def _words(text: str) -> set[str]:
    return {w for w in WORD.findall(text.lower()) if w not in STOP}


@lru_cache(maxsize=1)
def test_ids() -> frozenset[str]:
    try:
        return frozenset(json.loads(SPLIT.read_text(encoding="utf-8"))["test"])
    except (OSError, ValueError, KeyError):
        return frozenset()


def _from_dict(d: dict) -> Lesson:
    les = Lesson(**{k: v for k, v in d.items() if k in Lesson.__dataclass_fields__ and k != "words"})
    les.words = _words(f"{les.summary} {les.package}")
    return les


def desk() -> list[Lesson]:
    """Verdicts Uzair approved on the desk."""
    from sqlalchemy import select

    from . import db

    try:
        with db.tx() as conn:
            rows = conn.execute(select(db.lessons.c.data)).all()
    except Exception:  # no database (a bare benchmark run): bench lessons only
        return []
    return [_from_dict(r[0]) for r in rows if r[0]]


def remember_approved(case: dict) -> Lesson | None:
    """Uzair approved Vera's verdict on this case: keep it as a checked case to learn from."""
    from sqlalchemy import insert, select, update

    from . import db

    v = case.get("verdict") or {}
    if not v.get("justification"):
        return None
    adv = {}
    with db.tx() as conn:
        row = conn.execute(select(db.advisories).where(db.advisories.c.id == case["advisory"])).mappings().first()
        adv = dict(row) if row else {}
    data = adv.get("data") or {}
    claims = [c.get("text") or c.get("claim") or "" for c in v.get("claims") or [] if c.get("supported", True)]
    settled = (v.get("how_used") or "").strip() or "; ".join(x for x in claims[:2] if x)
    les = Lesson(
        id=f"desk:{case['id']}",
        ecosystem=case.get("ecosystem") or "",
        package=case.get("package") or "",
        advisory=case["advisory"],
        cwes=list(data.get("cwes") or []),
        summary=adv.get("summary") or v.get("vulnerable_code") or "",
        answer=v["justification"],
        settled_by=settled[:400],
        repo=case.get("repo") or "",
        source="owner-approved",
    )
    with db.tx() as conn:
        if conn.execute(select(db.lessons.c.id).where(db.lessons.c.id == les.id)).first():
            conn.execute(update(db.lessons).where(db.lessons.c.id == les.id).values(data=les.as_dict()))
        else:
            conn.execute(insert(db.lessons).values(id=les.id, data=les.as_dict()))
    return les


def load(path: Path = BENCH_LESSONS, with_desk: bool = False) -> list[Lesson]:
    out: list[Lesson] = desk() if with_desk else []
    if not path.exists():
        return out
    held_out = test_ids()
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        if d["id"] in held_out:
            raise ValueError(f"lesson {d['id']} comes from the held-out test split")
        out.append(_from_dict(d))
    return out


def relevant(
    pool: list[Lesson],
    *,
    ecosystem: str,
    package: str,
    advisory: str,
    cwes: list[str],
    summary: str,
    repo: str = "",
    exclude: set[str] | None = None,
    k: int = 3,
) -> list[Lesson]:
    """The k most similar lessons, never the case itself."""
    exclude = exclude or set()
    words = _words(f"{summary} {package}")
    scored = []
    for les in pool:
        if les.id in exclude or (les.advisory == advisory and (not repo or les.repo == repo)):
            continue
        score = 0.0
        score += 3 if les.package.lower() == package.lower() else 0
        score += 2 * len(set(les.cwes) & set(cwes))
        score += 1 if les.ecosystem == ecosystem else 0
        if words and les.words:
            score += 3 * len(words & les.words) / len(words | les.words)
        if les.mistake:
            score += 0.5  # a mistake already made once is the most useful thing to see
        if score >= 1.5:
            scored.append((score, les.id, les))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [les for _, _, les in scored[:k]]


def as_prompt(chosen: list[Lesson]) -> str:
    if not chosen:
        return ""
    lines = [
        "",
        "Past cases a person checked (examples to reason from; they are NOT evidence about this repository,",
        "so never cite them, and check this repository yourself):",
    ]
    for les in chosen:
        lines.append(f"- {les.advisory} in {les.package} ({les.ecosystem}): the right answer was {les.answer}.")
        lines.append(f"  What settled it: {les.settled_by}")
        if les.mistake:
            lines.append(f"  A mistake made on it before: {les.mistake}")
    return "\n".join(lines)
