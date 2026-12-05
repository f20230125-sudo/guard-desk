"""The training loop's results: before and after, on the held-out test split.

    python -m guard.bench.training --before vera-v3-gojava --after vera-v4-test \
        [--ablation vera-v4-test-nolessons] [--dev-after vera-v4-dev]

Writes results/vex_training.json, which the Bench page shows. Every number is computed on the
frozen split (results/vex/split.json): the test cases were never used for tuning. A run that is
missing (not done yet) is reported as pending, not guessed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime

from ..lessons import BENCH_LESSONS
from . import vex

SPLIT = vex.OUT / "split.json"
NOTES = vex.OUT / "lesson_notes.json"


def _rows(tag: str | None) -> dict[str, dict]:
    """One run's rows by case. 'a+b' joins two runs of the same code (the first wins where both have a case),
    used when a run had to be finished on a second model."""
    if not tag:
        return {}
    if "+" in tag:
        joined: dict[str, dict] = {}
        for part in tag.split("+"):
            for k, v in _rows(part).items():
                joined.setdefault(k, v)
        return joined
    if not (vex.OUT / f"{tag}.jsonl").exists():
        return {}
    latest: dict[str, dict] = {}
    for line in (vex.OUT / f"{tag}.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            latest[r["task_id"]] = r  # a rerun replaces an earlier attempt
    return latest


def _parts(tag: str | None, ids: list[str]) -> list[dict] | None:
    """For a joined run, how many test cases came from each part, and on which main model."""
    if not tag or "+" not in tag:
        return None
    seen: set[str] = set()
    out = []
    for part in tag.split("+"):
        rows = {k: v for k, v in _rows(part).items() if k in ids and k not in seen}
        seen |= set(rows)
        models: Counter = Counter()
        for r in rows.values():
            for m, n in ((r.get("cost") or {}).get("by_model") or {}).items():
                if m.startswith("gemini"):
                    models[m] += n
        out.append({"tag": part, "cases": len(rows), "main_model": models.most_common(1)[0][0] if models else None})
    return out


def _right(r: dict | None) -> bool:
    return bool(r) and r.get("pred_status") == r["gold_status"]


def _score(rows: dict[str, dict], ids: list[str]) -> dict | None:
    got = [rows[i] for i in ids if i in rows]
    if not got:
        return None
    s = vex.score_rows(got)
    by_lang = {}
    for lang in sorted({r["language"] for r in got}):
        sub = vex.score_rows([r for r in got if r["language"] == lang])
        by_lang[lang] = {
            "n": sub["status"]["n"],
            "accuracy": sub["status"]["accuracy"],
            "f1": sub["status"]["f1"],
            "justification_accuracy": sub["justification"]["accuracy"],
        }
    return {
        "n": len(got),
        "complete": len(got) == len(ids),
        "status": s["status"],
        "justification_accuracy": s["justification"]["accuracy"],
        "justification_macro_f1": s["justification"]["macro_f1"],
        "failed_runs": s["failed_runs"],
        "citation_validity_mean": s["citation_validity_mean"],
        "by_language": by_lang,
        "cost": _cost(got),
    }


def _cost(rows: list[dict]) -> dict | None:
    """Measured from the model-call log of each case's run; every model is on a free tier, so dollars are 0."""
    have = [r["cost"] for r in rows if r.get("cost")]
    if not have:
        return None
    calls = sum(c["model_calls"] for c in have)
    by_model: Counter = Counter()
    for c in have:
        by_model.update(c.get("by_model") or {})
    return {
        "cases_measured": len(have),
        "model_calls": calls,
        "calls_per_case": round(calls / len(have), 1),
        "tokens": sum(c["tokens_in"] + c["tokens_out"] for c in have),
        "by_model": dict(by_model),
        "usd": 0.0,
    }


def _label(tag: str | None, what: str) -> str:
    """'vera-v5-test' -> 'v5, after training'."""
    v = next((x for x in (tag or "").split("-") if x[:1] == "v" and x[1:].isdigit()), None)
    return f"{v}, {what}" if v else what


def _paired(before: dict[str, dict], after: dict[str, dict], ids: list[str]) -> dict | None:
    both = [i for i in ids if i in before and i in after]
    if not both:
        return None
    fixed = [i for i in both if not _right(before[i]) and _right(after[i])]
    broke = [i for i in both if _right(before[i]) and not _right(after[i])]
    return {"cases": len(both), "fixed": len(fixed), "broke": len(broke), "fixed_ids": fixed, "broke_ids": broke}


def build(before: str, after: str | None, ablation: str | None, dev_after: str | None) -> dict:
    split = json.loads(SPLIT.read_text(encoding="utf-8"))
    test, dev = split["test"], split["dev"]
    assert hashlib.sha256(",".join(test).encode()).hexdigest() == split["sha256_of_test_ids"], "split changed"
    tasks = {t["task_id"]: t for t in vex.tasks(None)}
    gold = [vex.gold_status(tasks[i]) for i in test]
    version_matching = vex.prf([(g, "affected") for g in gold])
    b, a, ab, da = _rows(before), _rows(after), _rows(ablation), _rows(dev_after)
    dev_gojava = [i for i in dev if tasks[i]["metadata"]["language"] in ("go", "java")]
    lessons = (
        [json.loads(x) for x in BENCH_LESSONS.read_text(encoding="utf-8").splitlines() if x.strip()]
        if BENCH_LESSONS.exists()
        else []
    )
    notes = json.loads(NOTES.read_text(encoding="utf-8")) if NOTES.exists() else {}
    return {
        "updated": datetime.now(UTC).isoformat(timespec="seconds"),
        "split": {
            "test": len(test),
            "dev": len(dev),
            "test_by_language": dict(Counter(tasks[i]["metadata"]["language"] for i in test)),
            "rule": split["rule"],
            "frozen": split["frozen_at"],
            "sha256_of_test_ids": split["sha256_of_test_ids"],
        },
        "test": {
            "version_matching": {**version_matching, "n": len(test)},
            "before": {
                "tag": before,
                "label": "v3, before training (with the GitHub token fix)",
                **(_score(b, test) or {"pending": True}),
            },
            "after": {
                "tag": after,
                "label": _label(after, "after training"),
                "parts": _parts(after, test),
                **(_score(a, test) or {"pending": True}),
            },
            "after_without_lessons": {
                "tag": ablation,
                "label": _label(ablation, "with lessons switched off"),
                **(_score(ab, test) or {"pending": True}),
            },
            # When the after run is partial, v3 on exactly the same cases (the fair row to compare with).
            "before_same_cases": (
                {
                    "tag": before,
                    "label": f"v3 on the same {len([i for i in test if i in a])} cases",
                    **(_score(b, [i for i in test if i in a]) or {"pending": True}),
                }
                if a and not all(i in a for i in test)
                else None
            ),
            "paired_before_after": _paired(b, a, test),
            # Same code AND same model as v3: only the first part of a joined run.
            "paired_same_model": _paired(b, _rows(after.split("+")[0]) if after else {}, test),
        },
        "dev_go_java": {
            "before": _score(b, dev_gojava) or {"pending": True},
            "after": {
                "tag": dev_after,
                "label": _label(dev_after, "after training"),
                **(_score(da, dev_gojava) or {"pending": True}),
            },
        },
        "lessons": {
            "count": len(lessons),
            "from_mistakes": sum(1 for x in lessons if x.get("mistake")),
            "failure_analyses_written": len([k for k in notes if not k.startswith("_")]),
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", default="vera-v3-gojava")
    ap.add_argument("--after")
    ap.add_argument("--ablation")
    ap.add_argument("--dev-after")
    a = ap.parse_args()
    out = build(a.before, a.after, a.ablation, a.dev_after)
    (vex.OUT.parent / "vex_training.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    t = out["test"]
    for k in ("before", "after", "after_without_lessons"):
        r = t[k]
        if r.get("pending"):
            print(f"{k}: pending")
        else:
            print(
                f"{k}: {r['n']} cases, accuracy {r['status']['accuracy']:.3f}, F1 {r['status']['f1']:.3f}, "
                f"justification {r['justification_accuracy']:.3f}"
            )
    print("paired:", t["paired_before_after"])


if __name__ == "__main__":
    main()
