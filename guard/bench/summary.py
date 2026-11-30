"""Turn a VEX-Bench run into results/vex_bench.json, which the site's Bench page reads.

python -m guard.bench.summary --tag trace-v3 [--lang python]
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime

from . import vex

PAPER_AGENTS = {
    "Claude Opus 4.6": {"f1": 0.816},
    "GPT-5.5": {"f1": 0.799},
    "GLM-5.1": {"f1": 0.725},
    "DeepSeek-V4-Flash": {"f1": 0.493},
}


def build(tag: str, lang: str | None) -> dict:
    rows = [
        json.loads(line) for line in (vex.OUT / f"{tag}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    rows = [r for r in rows if not lang or r.get("language") == lang]
    # Keep the last row per task (a rerun replaces an earlier attempt).
    latest: dict[str, dict] = {}
    for r in rows:
        latest[r["task_id"]] = r
    rows = list(latest.values())
    ours = vex.score_rows(rows)
    base = vex.baselines(lang)
    return {
        "updated": datetime.now(UTC).isoformat(timespec="seconds"),
        "tag": tag,
        "subset": f"{lang or 'all'} tasks",
        "runs": len(rows),
        "ours": {
            k: ours[k]
            for k in ("status", "justification", "failed_runs", "citation_validity_mean", "balanced", "confusion")
        },
        "baselines": {
            "Version matching (Dependabot-style), same tasks": {
                **base["version_matching"],
                "note": "flags every task, because every task has a vulnerable version installed",
            },
            "Paper: OSV-Scanner (all 75 tasks)": {**base["paper_osv_scanner_full_75"]},
            "Paper: Trivy (all 75 tasks)": {**base["paper_trivy_full_75"]},
        },
        "paper_agents": PAPER_AGENTS,
        "cases": [
            {
                k: r.get(k)
                for k in (
                    "task_id",
                    "gold_status",
                    "gold_category",
                    "pred_status",
                    "pred_category",
                    "models",
                    "seconds",
                    "steps",
                    "citation_validity",
                    "error",
                )
            }
            for r in sorted(rows, key=lambda r: r["task_id"])
        ],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--lang", default="python")
    a = ap.parse_args()
    out = build(a.tag, None if a.lang == "all" else a.lang)
    path = vex.ROOT / "results" / "vex_bench.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    s = out["ours"]["status"]
    print(f"wrote {path}: {out['runs']} tasks, status accuracy {s['accuracy']:.3f}, F1 {s['f1']:.3f}")


if __name__ == "__main__":
    main()
