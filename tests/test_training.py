"""The before/after report scores only the held-out test split and pairs the cases."""

import json

from guard.bench import training, vex


def _row(tid, lang, gold, pred):
    return {
        "task_id": tid,
        "language": lang,
        "gold_status": gold,
        "gold_category": "vulnerable" if gold == "affected" else "code_not_reachable",
        "pred_status": pred,
        "pred_category": "vulnerable" if pred == "affected" else "code_not_reachable",
    }


def test_before_after_on_the_test_split_only(tmp_path, monkeypatch):
    split = json.loads((vex.OUT / "split.json").read_text(encoding="utf-8"))
    tasks = {t["task_id"]: t for t in vex.tasks(None)}
    t0, t1 = split["test"][0], split["test"][1]
    d0 = next(i for i in split["dev"] if tasks[i]["metadata"]["language"] in ("go", "java"))
    g = {i: vex.gold_status(tasks[i]) for i in (t0, t1, d0)}
    flip = {"affected": "not_affected", "not_affected": "affected"}
    monkeypatch.setattr(vex, "OUT", tmp_path)
    (tmp_path / "split.json").write_text(json.dumps(split), encoding="utf-8")
    lang = lambda i: tasks[i]["metadata"]["language"]  # noqa: E731
    before = [
        _row(t0, lang(t0), g[t0], flip[g[t0]]),
        _row(t1, lang(t1), g[t1], g[t1]),
        _row(d0, lang(d0), g[d0], g[d0]),
    ]
    after = [_row(t0, lang(t0), g[t0], g[t0]), _row(t1, lang(t1), g[t1], g[t1])]
    (tmp_path / "b.jsonl").write_text("\n".join(json.dumps(r) for r in before), encoding="utf-8")
    (tmp_path / "a.jsonl").write_text("\n".join(json.dumps(r) for r in after), encoding="utf-8")
    monkeypatch.setattr(training, "SPLIT", tmp_path / "split.json")
    out = training.build("b", "a", None, None)
    assert out["test"]["before"]["n"] == 2 and out["test"]["before"]["complete"] is False  # the dev row is not scored
    assert out["test"]["before"]["status"]["accuracy"] == 0.5 and out["test"]["after"]["status"]["accuracy"] == 1.0
    assert out["test"]["paired_before_after"]["fixed"] == 1 and out["test"]["paired_before_after"]["broke"] == 0
    assert out["test"]["after_without_lessons"] == {
        "tag": None,
        "label": "with lessons switched off",
        "pending": True,
    }
    assert training._label("vera-v5-test", "after training") == "v5, after training"
    assert out["dev_go_java"]["before"]["n"] == 1

    # A run finished on a second model: joined for the full count, but the same-model pairing uses part one only.
    (tmp_path / "a1.jsonl").write_text(json.dumps(after[0]), encoding="utf-8")
    (tmp_path / "a2.jsonl").write_text("\n".join(json.dumps(r) for r in after), encoding="utf-8")
    out = training.build("b", "a1+a2", None, None)
    assert out["test"]["after"]["n"] == 2 and out["test"]["after"]["complete"] is False
    assert [p["cases"] for p in out["test"]["after"]["parts"]] == [1, 1]
    assert out["test"]["paired_before_after"]["cases"] == 2
    assert out["test"]["paired_same_model"]["cases"] == 1 and out["test"]["paired_same_model"]["fixed"] == 1
    same = out["test"]["before_same_cases"]
    assert same["n"] == 2 and same["status"]["accuracy"] == 0.5 and same["label"] == "v3 on the same 2 cases"


def test_a_pinned_benchmark_leaves_the_live_desk_its_reserve(monkeypatch):
    from guard import llm
    from guard.bench import vex

    monkeypatch.setenv("GUARD_ONLY_MODEL", "gemini:m")
    left = {"v": 500}
    monkeypatch.setattr(llm, "budget", lambda *a, **k: {"models": {"m": {"left": left["v"], "spent": False}}})
    assert vex._room_for_a_case()
    left["v"] = llm.RESERVE + vex.CASE_ROOM - 1
    assert not vex._room_for_a_case()
    monkeypatch.delenv("GUARD_ONLY_MODEL")
    assert vex._room_for_a_case()  # unpinned runs fall back across models and are not gated here
