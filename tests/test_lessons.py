"""Lessons from past checked verdicts: retrieval, and the rules against leaking test answers."""

import json

import pytest

from guard import lessons
from guard.lessons import Lesson, as_prompt, relevant


def _l(id_, **kw) -> Lesson:
    base = dict(
        ecosystem="Maven",
        package="com.fasterxml.jackson.core:jackson-databind",
        advisory="CVE-2020-0001",
        cwes=["CWE-502"],
        summary="Polymorphic deserialization gadget in jackson-databind",
        answer="code_not_reachable",
        settled_by="Default typing is never enabled; ObjectMapper reads fixed DTO classes only.",
        repo="a/b",
    )
    base.update(kw)
    les = Lesson(id=id_, **base)
    les.words = lessons._words(f"{les.summary} {les.package}")
    return les


def test_most_similar_first_and_never_the_case_itself():
    pool = [
        _l("t1"),
        _l(
            "t2",
            package="org.yaml:snakeyaml",
            advisory="CVE-2022-1471",
            summary="SnakeYAML Constructor deserialization",
        ),
        _l(
            "t3",
            ecosystem="Go",
            package="golang.org/x/net",
            advisory="CVE-2023-1",
            cwes=["CWE-400"],
            summary="HTTP/2 rapid reset",
        ),
    ]
    got = relevant(
        pool,
        ecosystem="Maven",
        package="com.fasterxml.jackson.core:jackson-databind",
        advisory="CVE-2020-9999",
        cwes=["CWE-502"],
        summary="jackson-databind deserialization of untrusted data",
        exclude={"t9"},
    )
    assert [x.id for x in got][:2] == ["t1", "t2"] and "t3" not in [x.id for x in got]
    # the same advisory on the same repository is the case itself
    same = relevant(
        pool, ecosystem="Maven", package="x:y", advisory="CVE-2020-0001", cwes=["CWE-502"], summary="", repo="a/b"
    )
    assert "t1" not in [x.id for x in same]
    assert relevant(pool, ecosystem="Maven", package="x", advisory="A", cwes=[], summary="", exclude={"t1", "t2"}) == []


def test_lessons_from_the_test_split_are_refused(tmp_path, monkeypatch):
    split = tmp_path / "split.json"
    split.write_text(json.dumps({"dev": ["d1"], "test": ["held-1"]}), encoding="utf-8")
    monkeypatch.setattr(lessons, "SPLIT", split)
    lessons.test_ids.cache_clear()
    good = tmp_path / "ok.jsonl"
    good.write_text(json.dumps(_l("d1").as_dict()) + "\n", encoding="utf-8")
    assert [x.id for x in lessons.load(good)] == ["d1"]
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps(_l("held-1").as_dict()) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="held-out"):
        lessons.load(bad)
    lessons.test_ids.cache_clear()


def test_the_real_split_and_lessons_file_never_overlap():
    lessons.test_ids.cache_clear()
    held = lessons.test_ids()
    assert len(held) == 35
    for les in lessons.load():  # raises if any lesson came from the test split
        assert les.id not in held


def test_prompt_says_examples_are_not_evidence():
    text = as_prompt(
        [_l("t1", mistake="Called it vulnerable because the class was imported; nothing enables default typing.")]
    )
    assert "NOT evidence" in text and "never cite them" in text and "A mistake made on it before" in text
    assert as_prompt([]) == ""


def test_an_approved_verdict_becomes_a_desk_lesson_but_never_a_bench_one(monkeypatch):
    from sqlalchemy import insert

    from guard import db

    with db.tx() as conn:
        conn.execute(
            insert(db.advisories).values(
                id="GHSA-aaaa-bbbb-cccc",
                aliases=["CVE-2025-1"],
                summary="Server Actions denial of service",
                severity="high",
                data={"cwes": ["CWE-400"]},
            )
        )
    case = {
        "id": "case-1",
        "repo": "me/site",
        "ecosystem": "npm",
        "package": "next",
        "advisory": "GHSA-aaaa-bbbb-cccc",
        "verdict": {
            "status": "not_affected",
            "justification": "code_not_reachable",
            "how_used": "The app uses the App Router but defines no Server Actions.",
            "claims": [{"text": "No 'use server' anywhere.", "supported": True}],
        },
    }
    les = lessons.remember_approved(case)
    assert les and les.id == "desk:case-1" and les.source == "owner-approved" and les.cwes == ["CWE-400"]
    assert [x.id for x in lessons.desk()] == ["desk:case-1"]
    assert "desk:case-1" in [x.id for x in lessons.load(with_desk=True)]
    assert "desk:case-1" not in [x.id for x in lessons.load()]  # the benchmark's view
