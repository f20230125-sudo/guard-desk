"""VEX-Bench (arXiv 2609.08040, MIT licence): does the agent decide correctly whether a
real project is affected by a CVE in one of its dependencies?

Each task is a GitHub repository at a commit plus a CVE id; five security experts
labelled it exploitable or not_exploitable, with a reason. We run Vera on each task
and score it with the paper's metrics.

    python -m guard.bench.vex run --lang python [--limit N] [--tag NAME]
    python -m guard.bench.vex score --tag NAME
    python -m guard.bench.vex baselines
"""

from __future__ import annotations

import argparse
import json
import os
import time
import traceback
from collections import Counter
from pathlib import Path

from sqlalchemy import func, select

from .. import db, events, llm
from ..agents import vera
from ..config import LOCAL, ROOT
from ..tools import github, http
from ..tools.codesearch import Workspace

TASKS_URL = "https://raw.githubusercontent.com/steven1518/vex-bench/main/benchmark/tasks/vex_bench.jsonl"
TASKS = LOCAL / "vex" / "vex_bench.jsonl"
OUT = ROOT / "results" / "vex"
CATEGORIES = ["vulnerable", "code_not_present", "code_not_reachable", "requires_configuration", "requires_environment"]


def tasks(lang: str | None = None) -> list[dict]:
    if not TASKS.exists():
        TASKS.parent.mkdir(parents=True, exist_ok=True)
        TASKS.write_text(http.request("vexbench", "GET", TASKS_URL).text, encoding="utf-8")
    rows = [json.loads(line) for line in TASKS.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if not lang or r["metadata"]["language"] == lang]


def gold_status(task: dict) -> str:
    return "affected" if task["ground_truth"] == "exploitable" else "not_affected"


os.environ["GUARD_BENCH"] = "1"  # benchmark runs learn from the dev split only, never from desk approvals
os.environ.setdefault("GUARD_PATIENCE", "240")  # nobody is waiting on a benchmark: wait for busy models


def run_one(task: dict) -> dict:
    full = task["repo_url"].split("github.com/")[1].strip("/")
    t0 = time.time()
    ws = Workspace(
        github.workspace(full, task["commit_sha"], LOCAL / "vex" / "ws"), label=f"{full}@{task['commit_sha'][:7]}"
    )
    adv = vera.resolve_advisory(task["cve_id"])
    eco, pkg, ver = vera.guess_package(adv, ws)
    ctx = vera.build_context(ws, eco, pkg, ver, task["cve_id"], ws.label)
    out, verdict = vera.analyse(ctx, task["cve_id"], max_steps=22, exclude_lessons={task["task_id"]})
    row = {
        "task_id": task["task_id"],
        "language": task["metadata"]["language"],
        "cve": task["cve_id"],
        "package": f"{eco}:{pkg}@{ver}",
        "gold_status": gold_status(task),
        "gold_category": task["ground_truth_category"],
        "pred_status": verdict["status"] if verdict else None,
        "pred_category": verdict["justification"] if verdict else None,
        "confidence": verdict["confidence"] if verdict else None,
        "citation_validity": verdict.get("citation_validity") if verdict else None,
        "steps": out.steps,
        "tool_calls": len(out.tool_calls),
        "models": sorted(set(out.models)),
        "seconds": round(time.time() - t0, 1),
        "error": out.error,
        "lessons_used": (verdict or {}).get("lessons_used", []),
        "verdict": verdict,
    }
    return row


def model_cost(run_id: str) -> dict:
    """What one case cost: model calls (cache hits not counted), tokens, and dollars (all free tiers: 0)."""
    c = db.llm_calls.c
    with db.tx() as conn:
        n, failed, tin, tout = conn.execute(
            select(
                func.count(),
                func.count(c.error),
                func.coalesce(func.sum(c.tokens_in), 0),
                func.coalesce(func.sum(c.tokens_out), 0),
            ).where(c.run_id == run_id, c.cached.is_(False))
        ).one()
        by_model = dict(
            conn.execute(
                select(c.model, func.count()).where(c.run_id == run_id, c.cached.is_(False)).group_by(c.model)
            ).all()
        )
    return {
        "model_calls": int(n),
        "failed_calls": int(failed),
        "tokens_in": int(tin),
        "tokens_out": int(tout),
        "by_model": by_model,
        "usd": 0.0,
    }


CASE_ROOM = int(os.environ.get("GUARD_BENCH_CASE_ROOM", "40"))  # the most calls one case took on dev was 34


def _room_for_a_case() -> bool:
    """A pinned benchmark run stops before it eats the calls the live desk keeps for its scheduled watch
    (the same free key serves both): another case may take up to CASE_ROOM calls."""
    pinned = llm._only()
    if not pinned:
        return True
    m = llm.budget().get("models", {}).get(pinned[1])
    return m is None or (not m["spent"] and m["left"] >= llm.RESERVE + CASE_ROOM)


def _out_of_models(error: str | None) -> bool:
    e = (error or "").lower()
    return "model attempts failed" in e or "no model was free" in e or "no model could answer" in e


def run(lang: str | None, limit: int | None, tag: str, only: list[str] | None = None) -> Path:
    db.init_db()
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{tag}.jsonl"
    done = (
        {json.loads(line)["task_id"] for line in path.read_text(encoding="utf-8").splitlines()}
        if path.exists()
        else set()
    )
    todo = [t for t in tasks(lang) if t["task_id"] not in done and (not only or t["task_id"] in only)]
    if limit:
        todo = todo[:limit]
    for t in todo:
        if not _room_for_a_case():
            print(
                "stopping: today's model budget is down to the live desk's reserve. Not run:", t["task_id"], flush=True
            )
            break
        events.start_run("bench", f"VEX-Bench {t['task_id']}", agent="vera", where="local")
        try:
            row = run_one(t)
            cur = events.current()
            row["cost"] = model_cost(cur.run_id) if cur else None
            events.finish_run(
                "done",
                f"{row['pred_status']} ({row['pred_category']}); expert: {row['gold_status']} ({row['gold_category']}).",
            )
        except Exception as exc:  # keep going; the row records the failure
            row = {
                "task_id": t["task_id"],
                "language": t["metadata"]["language"],
                "gold_status": gold_status(t),
                "gold_category": t["ground_truth_category"],
                "pred_status": None,
                "pred_category": None,
                "error": f"{type(exc).__name__}: {exc}",
                "trace": traceback.format_exc()[-1500:],
            }
            events.finish_run("failed", row["error"])
        if not row.get("pred_status") and _out_of_models(row.get("error")):
            # the models were out of quota, not wrong: leave the case unrecorded so a later run does it
            print("stopping: no model could answer (quota). Not recorded:", t["task_id"], flush=True)
            break
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, default=str) + "\n")
        ok = "OK " if row["pred_status"] == row["gold_status"] else "-- "
        print(
            ok,
            t["task_id"],
            "pred",
            row["pred_status"],
            row["pred_category"],
            "| gold",
            row["gold_status"],
            row["gold_category"],
            "|",
            row.get("error") or "",
            flush=True,
        )
    return path


# ---------- metrics, as in the paper (section 4.2) ----------


def prf(pairs: list[tuple[str, str]], positive: str = "affected") -> dict:
    tp = sum(1 for g, p in pairs if g == positive and p == positive)
    fp = sum(1 for g, p in pairs if g != positive and p == positive)
    fn = sum(1 for g, p in pairs if g == positive and p != positive)
    acc = sum(1 for g, p in pairs if g == p) / len(pairs) if pairs else 0.0
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"accuracy": acc, "precision": prec, "recall": rec, "f1": f1, "n": len(pairs)}


def category_scores(pairs: list[tuple[str, str]]) -> dict:
    labels = sorted({g for g, _ in pairs})
    acc = sum(1 for g, p in pairs if g == p) / len(pairs) if pairs else 0.0
    f1s, weights = [], []
    for lab in labels:
        tp = sum(1 for g, p in pairs if g == lab and p == lab)
        fp = sum(1 for g, p in pairs if g != lab and p == lab)
        fn = sum(1 for g, p in pairs if g == lab and p != lab)
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * prec * rec / (prec + rec) if prec + rec else 0.0)
        weights.append(sum(1 for g, _ in pairs if g == lab))
    macro = sum(f1s) / len(f1s) if f1s else 0.0
    weighted = sum(f * w for f, w in zip(f1s, weights, strict=True)) / sum(weights) if weights else 0.0
    return {"accuracy": acc, "macro_f1": macro, "weighted_f1": weighted, "labels": labels}


def score_rows(rows: list[dict]) -> dict:
    # A run that failed to give a verdict counts as wrong (as timeouts do in the paper).
    status_pairs = [(r["gold_status"], r.get("pred_status") or "failed") for r in rows]
    cat_pairs = [(r["gold_category"], r.get("pred_category") or "failed") for r in rows]
    out = {"status": prf(status_pairs), "justification": category_scores(cat_pairs)}
    s, j = out["status"], out["justification"]
    out["balanced"] = 0.5 * ((s["accuracy"] + s["f1"]) / 2 + (j["accuracy"] + j["macro_f1"] + j["weighted_f1"]) / 3)
    out["failed_runs"] = sum(1 for r in rows if not r.get("pred_status"))
    validity = [r["citation_validity"] for r in rows if r.get("citation_validity") is not None]
    out["citation_validity_mean"] = sum(validity) / len(validity) if validity else None
    out["confusion"] = dict(Counter(f"{g}->{p}" for g, p in cat_pairs))
    return out


def baselines(lang: str | None) -> dict:
    rows = tasks(lang)
    gold = [gold_status(t) for t in rows]
    # Version matching (what Dependabot and plain SCA tools do): every task here has a
    # vulnerable version installed, so every task is flagged as affected.
    version_only = prf([(g, "affected") for g in gold])
    majority = prf([(g, "not_affected") for g in gold])
    return {
        "n": len(rows),
        "version_matching": version_only,
        "always_not_affected": majority,
        "paper_osv_scanner_full_75": {"accuracy": 0.333, "precision": 0.274, "recall": 0.773, "f1": 0.405},
        "paper_trivy_full_75": {"accuracy": 0.387, "precision": 0.260, "recall": 0.591, "f1": 0.361},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "score", "baselines"])
    ap.add_argument("--lang", default="python")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--tag", default="vera-v1")
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    lang = None if a.lang == "all" else a.lang
    if a.cmd == "run":
        print("results:", run(lang, a.limit, a.tag, a.only))
    elif a.cmd == "score":
        rows = [json.loads(line) for line in (OUT / f"{a.tag}.jsonl").read_text(encoding="utf-8").splitlines()]
        rows = [r for r in rows if not lang or r.get("language") == lang]
        print(json.dumps(score_rows(rows), indent=1))
    else:
        print(json.dumps(baselines(lang), indent=1))


if __name__ == "__main__":
    main()
