"""Build results/vex/lessons.jsonl from benchmark runs on the dev split.

    python -m guard.bench.lessons_build vera-v3 vera-v3-gojava

A dev case Vera got right becomes a lesson whose "what settled it" is her own account of how the
repository uses the package. A dev case she got wrong becomes a lesson only if the failure
analysis (results/vex/lesson_notes.json) explains it: what settles it and what she missed. Cases
in the frozen test split are never read.
"""

from __future__ import annotations

import json
import sys

from ..agents import vera
from ..lessons import BENCH_LESSONS, Lesson, test_ids
from ..tools import http
from .vex import OUT

NOTES = OUT / "lesson_notes.json"


def build(tags: list[str]) -> list[Lesson]:
    held_out = test_ids()
    notes = json.loads(NOTES.read_text(encoding="utf-8")) if NOTES.exists() else {}
    rows: dict[str, dict] = {}
    for tag in tags:  # a later tag's run of the same case wins
        for line in (OUT / f"{tag}.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                if r["task_id"] not in held_out:
                    rows[r["task_id"]] = r
    out: list[Lesson] = []
    skipped: list[str] = []
    for tid, r in sorted(rows.items()):
        v = r.get("verdict") or {}
        right = r.get("pred_status") == r["gold_status"] and r.get("pred_category") == r["gold_category"]
        note = notes.get(tid)
        if not right and not note:
            skipped.append(tid)
            continue
        try:
            adv = vera.resolve_advisory(r["cve"])
            cwes, summary = list(adv.cwes or []), adv.summary
        except http.ToolUnavailable:
            cwes, summary = [], v.get("vulnerable_code") or ""
        eco, _, rest = (r.get("package") or "::").partition(":")
        package = rest.rsplit("@", 1)[0]
        out.append(
            Lesson(
                id=tid,
                ecosystem=eco,
                package=package,
                advisory=r["cve"],
                cwes=cwes,
                summary=summary,
                answer=r["gold_category"],
                settled_by=(note or {}).get("settled_by") or (v.get("how_used") or "").strip()[:400],
                mistake=(note or {}).get("mistake") if not right else None,
                repo=tid.rsplit("-CVE-", 1)[0],
                source="bench-dev",
            )
        )
    BENCH_LESSONS.write_text("".join(json.dumps(x.as_dict()) + "\n" for x in out), encoding="utf-8")
    print(f"{len(out)} lessons written; {len(skipped)} wrong dev cases skipped (no failure analysis yet): {skipped}")
    return out


if __name__ == "__main__":
    build(sys.argv[1:] or ["vera-v3"])
