"""T-KWREFIT (decisions 552, 561): the VLM fit leaves out the keyword pairs of `fit.vlm_label_exclusions.file`, and nothing
else: concept rows with the same text, other kinds, the test split and a pair a user verdict judged keep their labels."""

from __future__ import annotations

from typing import Any

import pytest
from cal_helpers import GROUPS, ROLES, cal_settings, cal_values

from curation.fit.cal_settings import CalSettings
from curation.fit.errors import FitConfigError
from curation.fit.label_exclusions import (
    REASON_NOT_BUILT,
    REASON_TEST,
    REASON_USER_WINS,
    VlmLabelExclusions,
)
from curation.fit.pairs import POP_USER_VERDICT, ImageTruth, vlm_rows
from curation.fit.user_verdicts import UserVerdicts
from curation.ground_truth.keywords import Compare
from curation.ground_truth.user_verdicts import FORMAT_VERSION as UV_VERSION
from curation.ground_truth.vlm_label_exclusions import FORMAT_VERSION, REASON_TWO_FAMILY

COMPARE = Compare("NFC", True)
# `m` sits in `dogs`, the key supports `dog` and `goat` (a single-keyword concept); `t` is the same on the test split
HOME = ImageTruth("dev", "dogs", frozenset({"dog", "puppy"}), frozenset())
TEST_HOME = ImageTruth("test", "dogs", frozenset({"dog", "puppy"}), frozenset())
KW = {("s", 0): ("dog", "puppy"), ("s", 1): ("goat",), ("s", 2): ("plant",)}


def xrow(content: str, asked: str, n: int = 1, kind: str = "keyword") -> dict[str, Any]:
    return {
        "version": FORMAT_VERSION,
        "source_id": "s",
        "relative_path": f"dogs/{content}.jpg",
        "content_id": content,
        "request_kind": kind,
        "keywords": [asked],
        "decision": 552,
        "reason": REASON_TWO_FAMILY,
        "evidence_sha256": ["a" * 64, "b" * 64],
        "source_sha256": "0" * 64,
        "source_row": n,
    }


def table(*rows: dict[str, Any]) -> VlmLabelExclusions:
    return VlmLabelExclusions("ex", list(rows), "sha256:x", COMPARE)


def call(**over: Any) -> dict[str, Any]:
    base = {
        "call_id": "k1",
        "source_id": "s",
        "content_id": "m",
        "request_kind": "keyword",
        "concept_source_id": "s",
        "concept_ordinal": 2,
        "concept_folder": "plants",
        "relative_path": "dogs/m.jpg",
        "keyword_index": 0,
        "prompt_id": "p-keyword",
        "scoring_mode": "score_first_token",
        "provider": "prov",
        "model_id": "m",
        "raw_p_present": 0.9,
        "p_present": None,
        "ask_key": "ak-0",
    }
    if over.get("request_kind") in ("own", "candidate"):
        base.update(prompt_id="p-scorer", keyword_index=None)
    return {**base, **over}


def test_an_excluded_keyword_pair_leaves_the_keyword_rows_and_is_counted() -> None:  # (1)
    truth = {"s": {"m": HOME}}
    ex = table(xrow("m", "PLANT"))  # folded like the user verdicts (case_fold)
    rows, counts = vlm_rows([call()], truth, KW, ROLES, GROUPS, None, ex)
    assert rows == [] and counts["excluded_ground_truth_error"] == 1
    assert counts["excluded_ground_truth_error_construction"] == 1
    plain, _ = vlm_rows([call()], truth, KW, ROLES, GROUPS)
    assert [(r.label, r.population) for r in plain] == [(False, "construction")]
    report = ex.report()
    assert (report["file"], report["digest"], report["rows"], report["used"], report["unused"]) == (
        "ex",
        "sha256:x",
        1,
        1,
        [],
    )


def test_a_concept_row_with_the_same_text_keeps_its_label() -> (
    None
):  # (2) the spill case of a single-keyword concept
    truth = {"s": {"m": HOME}}
    ex = table(xrow("m", "goat"))
    calls = [
        call(
            call_id="k1", ask_key="ak-0", request_kind="candidate", concept_ordinal=1, concept_folder="goats"
        ),
        call(call_id="k2", ask_key="ak-1", concept_ordinal=1, concept_folder="goats"),
    ]
    rows, counts = vlm_rows(calls, truth, KW, ROLES, GROUPS, None, ex)
    assert [(r.ask_key, r.kind) for r in rows] == [("ak-0", "candidate")]
    assert counts["excluded_ground_truth_error"] == 1


def test_a_user_verdict_on_the_same_pair_wins() -> None:  # (3)
    truth = {"s": {"m": HOME}}
    verdict = {
        "version": UV_VERSION,
        "content_id": "m",
        "gold_source_relative_path": "g/m.jpg",
        "source_id": "s",
        "relative_path": "dogs/m.jpg",
        "keywords": ["plant"],
        "verdict": "absent",
        "origin": "asked",
        "asked_kind": "keyword",
        "user_words": "no",
        "source_sha256": "0" * 64,
        "source_row": 1,
    }
    user = {
        "s": UserVerdicts("uv", [verdict], "sha256:u", COMPARE).for_scenario(
            "s", [list(v) for v in KW.values()], ("m",), {}
        )
    }
    ex = table(xrow("m", "plant"))
    rows, counts = vlm_rows([call()], truth, KW, ROLES, GROUPS, user, ex)
    assert [(r.label, r.population) for r in rows] == [(False, POP_USER_VERDICT)]
    assert "excluded_ground_truth_error" not in counts
    assert ex.report()["unused"][0]["reason"] == REASON_USER_WINS


def test_the_test_split_is_never_corrected() -> None:
    truth = {"s": {"t": TEST_HOME}}
    ex = table(xrow("t", "plant"))
    rows, counts = vlm_rows([call(content_id="t")], truth, KW, ROLES, GROUPS, None, ex)
    assert [(r.split, r.label) for r in rows] == [("test", False)]
    assert counts["vlm_label_exclusion_test_kept"] == 1 and "excluded_ground_truth_error" not in counts
    assert ex.report()["unused"][0]["reason"] == REASON_TEST


def test_a_row_matching_nothing_is_reported_unused() -> None:  # (8)
    truth = {"s": {"m": HOME}}
    ex = table(xrow("m", "plant", 1), xrow("zz", "plant", 2))
    vlm_rows([call()], truth, KW, ROLES, GROUPS, None, ex)
    report = ex.report()
    assert report["used"] == 1
    assert [(u["source_row"], u["reason"]) for u in report["unused"]] == [(2, REASON_NOT_BUILT)]


def test_a_stored_row_of_another_kind_is_refused_at_load() -> None:
    with pytest.raises(ValueError, match="request kind"):
        table(xrow("m", "plant", kind="own"))


def test_the_block_is_required_for_the_vlm_fit_and_null_means_none() -> None:  # (9)
    assert cal_settings().vlm_label_exclusions_file is None
    values = cal_values()
    del values["fit"]["vlm_label_exclusions"]
    with pytest.raises(FitConfigError, match="fit.vlm_label_exclusions"):
        CalSettings.from_values(values, router=False, vlm=True)
    CalSettings.from_values(values, router=True, vlm=False)  # the router fit does not read it
    values = cal_values()
    values["fit"]["vlm_label_exclusions"] = {"file": "ex"}
    values["input"] = {
        "folder_mode": {"keyword_compare": {"unicode_normalization": "NFKC", "case_fold": False}}
    }
    s = CalSettings.from_values(values, router=False, vlm=True)
    assert s.vlm_label_exclusions_file == "ex" and s.keyword_compare == Compare("NFKC", False)
    assert s.view()["vlm_label_exclusions"] == {"file": "ex", "keyword_compare": ["NFKC", False]}
    assert "vlm_label_exclusions" not in cal_settings().view()  # `file: null` keeps the stage hashes
    for bad in ({"file": "../ex"}, {"file": "ex", "other": 1}, "ex"):
        values["fit"]["vlm_label_exclusions"] = bad
        with pytest.raises(FitConfigError, match="fit.vlm_label_exclusions"):
            CalSettings.from_values(values, router=False, vlm=True)


def test_the_table_report_enters_the_vlm_digest_only(monkeypatch: pytest.MonkeyPatch) -> None:  # (10)
    from cv_helpers import INFO

    from curation.fit import run as fit_run
    from curation.fit.cal_inputs import CalData
    from curation.fit.inputs import FitInputs
    from curation.fit.run import RULE_REVISIONS, run_experiments
    from fit_helpers import fit_settings

    assert RULE_REVISIONS["vlm"] == 3
    seen: dict[str, Any] = {}

    def fake(
        store: Any, view: Any, name: str, digest: Any, compute: Any, info: Any
    ) -> tuple[list[Any], bool]:
        seen[name] = digest
        return [], False

    monkeypatch.setattr(fit_run, "_experiment", fake)
    rows, _ = vlm_rows([call()], {"s": {"m": HOME}}, KW, ROLES, GROUPS)

    def digest(extra: dict[str, Any]) -> dict[str, Any]:
        seen.clear()
        inputs = FitInputs(None, None, None, {**INFO, **extra}, cal=CalData(vlm=rows, roles=ROLES, info={}))
        run_experiments(None, fit_settings(), inputs, cal_settings=cal_settings(router=False))
        return dict(seen)

    base = digest({})
    report = {"file": "ex", "digest": "sha256:1", "rows": 9}
    got = digest({"vlm_label_exclusions": report})
    assert "vlm_label_exclusions" not in base["vlm"] and got["vlm"]["vlm_label_exclusions"] == report
    assert got["vlm"]["rows"] == base["vlm"]["rows"]
