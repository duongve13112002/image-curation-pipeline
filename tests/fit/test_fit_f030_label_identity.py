"""F-030: R-013 equivalent NFC/casefold gold tags must compare consistently across fit pair paths."""

import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parents[1]
for part in ("stages", "fit"):
    if str(TESTS / part) not in sys.path:
        sys.path.insert(0, str(TESTS / part))
from cal_helpers import cal_values  # noqa: E402

from curation.fit.cal_settings import CalSettings  # noqa: E402
from curation.fit.errors import FitInputError  # noqa: E402
from curation.fit.pairs import (  # noqa: E402
    KEYWORD_SCORER,
    KIND_KEYWORD,
    ImageTruth,
    KeywordVerdicts,
    RoleIdentity,
    keyword_verdicts,
    label_concept,
    label_keyword,
    own_wrong_folder,
    production_concept_label,
    router_pairs,
    truth_of,
    vlm_rows,
)
from curation.ground_truth.keywords import Compare  # noqa: E402


def test_equivalent_gold_keyword_is_positive() -> None:
    compare = Compare("NFC", True)
    assert compare.fold("CAFÉ") == compare.fold("cafe\u0301")
    occurrence = {"source_id": "s", "relative_path": "folder/a.jpg"}
    labels = [
        dict(
            occurrence_id=occurrence,
            tier="gold",
            annotator="user",
            label_certainty="gold_exact",
            split="dev",
            known_present_tags=["CAFÉ"],
            expected_tags=["CAFÉ"],
            unknown_tags=[],
        )
    ]
    files = [dict(**occurrence, content_id="cid", status="ok", folder="folder")]
    truth = truth_of("s", labels, files)[0]["cid"]
    assert label_concept(["cafe\u0301"], truth) is True
    assert label_keyword("cafe\u0301", truth) is True


def test_folded_identity_across_wrong_folder_production_and_conflict_dedup() -> None:
    truth = ImageTruth(
        split="dev",
        folder="other",
        present=frozenset({"CAFÉ"}),
        unknown=frozenset({"LATTE"}),
        production=True,
        outcome="keep",
    )
    assert production_concept_label(["cafe\u0301"], truth, own=True) is True
    assert own_wrong_folder(["latte\u0301"[0:5], "LATTE"], truth) or own_wrong_folder(["latte"], truth)
    bad_prod = ImageTruth(
        split="dev",
        folder="f",
        present=frozenset({"CAFÉ"}),
        unknown=frozenset({"cafe\u0301"}),
        production=True,
        outcome="keep",
    )
    assert production_concept_label(["café"], bad_prod, own=True) is None

    # Equivalent tags across two occurrences of one content_id do not drop as a conflict
    occ1 = {"source_id": "s", "relative_path": "f/a.jpg"}
    occ2 = {"source_id": "s", "relative_path": "f/b.jpg"}
    labels = [
        dict(
            occurrence_id=occ1,
            tier="gold",
            annotator="user",
            label_certainty="gold_exact",
            split="dev",
            known_present_tags=["CAFÉ"],
            expected_tags=[],
            unknown_tags=[],
        ),
        dict(
            occurrence_id=occ2,
            tier="gold",
            annotator="user",
            label_certainty="gold_exact",
            split="dev",
            known_present_tags=["cafe\u0301"],
            expected_tags=[],
            unknown_tags=[],
        ),
    ]
    files = [
        dict(**occ1, content_id="cid", status="ok", folder="f"),
        dict(**occ2, content_id="cid", status="ok", folder="f"),
    ]
    got, counts = truth_of("s", labels, files)
    assert "cid" in got and counts.get("conflicting_labels", 0) == 0


def test_custom_compare_case_sensitive_is_respected_and_wired_from_cal_settings() -> None:
    occ = {"source_id": "s", "relative_path": "f/a.jpg"}
    labels = [
        dict(
            occurrence_id=occ,
            tier="gold",
            annotator="user",
            label_certainty="gold_exact",
            split="dev",
            known_present_tags=["CAFÉ"],
            expected_tags=[],
            unknown_tags=[],
        )
    ]
    files = [dict(**occ, content_id="cid", status="ok", folder="f")]
    strict = Compare("NFC", False)
    truth = truth_of("s", labels, files, compare=strict)[0]["cid"]
    assert label_keyword("cafe\u0301", truth) is False
    assert label_keyword("CAFE\u0301".replace("E\u0301", "\u00c9"), truth) is True

    values = cal_values()
    values["input"] = {
        "folder_mode": {"keyword_compare": {"unicode_normalization": "NFC", "case_fold": False}}
    }
    settings = CalSettings.from_values(values, router=True, vlm=False)
    assert settings.keyword_compare == Compare("NFC", False)
    assert settings.view()["keyword_compare"] == ["NFC", False]


def test_keyword_verdicts_router_pairs_and_vlm_rows_fold_equivalent_tags() -> None:
    occ = {"source_id": "s", "relative_path": "f/a.jpg"}
    files = [dict(**occ, content_id="cid", status="ok", folder="f")]
    truth = {
        "cid": ImageTruth(
            split="dev",
            folder="f",
            present=frozenset({"CAFÉ", "TEA"}),
            unknown=frozenset(),
        )
    }
    agent_labels = [
        {
            "source_id": "s",
            "relative_path": "f/a.jpg",
            "content_id": "cid",
            "split": "dev",
            "keyword": "cafe\u0301",
            "value": "not_visible",
        },
        {
            "source_id": "s",
            "relative_path": "f/a.jpg",
            "content_id": "cid",
            "split": "dev",
            "keyword": "TEA",
            "value": "visible",
        },
    ]
    by_content, _ = keyword_verdicts("s", agent_labels, [], files, truth)
    assert by_content["cid"]["cafe\u0301"] is False

    # router_pairs looks up S3 keyword "CAFÉ" against agent verdict keyed by "cafe\u0301"
    concepts = [{"concept_ordinal": 0, "folder": "f", "keywords": ["CAFÉ", "TEA"]}]
    scores = [
        {
            "content_id": "cid",
            "own_concept_ids": [0],
            "own_rank": [1],
            "own_z": [1.0],
            "own_margin": [0.2],
            "proto_cos_own": [0.9],
            "topk_concept_ids": [],
            "topk_scores": [],
            "topk_z": [],
        }
    ]
    keywords = [{"content_id": "cid", "concept_ordinal": 0, "keyword_index": 0, "rank": 0, "z": 1.0}]
    pairs, _ = router_pairs(
        "s",
        truth,
        concepts,
        scores,
        keywords,
        features=["rank_fraction", "is_own"],
        keyword_features=["rank_fraction", "z", "is_own"],
        top_k=1,
        n_keyword_texts=2,
        verdicts=KeywordVerdicts(by_content, "keep"),
    )
    kw_rows = [p for p in pairs if p.head == "keyword"]
    assert len(kw_rows) == 1 and kw_rows[0].label is False

    # vlm_rows uses folded keyword comparison for production keyword rows
    prod_truth = {
        "cid": ImageTruth(
            split="dev",
            folder="f",
            present=frozenset({"CAFÉ"}),
            unknown=frozenset(),
            production=True,
            outcome="keep",
        )
    }
    role = RoleIdentity("prompt-1", "rev-1", 512, "score", ("score",), "req-1")
    calls = [
        {
            "call_id": "c1",
            "source_id": "s",
            "relative_path": "f/a.jpg",
            "content_id": "cid",
            "request_kind": KIND_KEYWORD,
            "prompt_id": "prompt-1",
            "concept_source_id": "s",
            "concept_folder": "f",
            "concept_ordinal": 0,
            "keyword_index": 0,
            "raw_p_present": 0.9,
            "p_present": None,
            "ask_key": "ask-1",
            "scoring_mode": "score",
            "provider": "openai_compatible",
            "model_id": "m-1",
        }
    ]
    rows, vcounts = vlm_rows(
        calls,
        {"s": prod_truth},
        {("s", 0): ["cafe\u0301"]},
        {KEYWORD_SCORER: role},
        {KIND_KEYWORD: "kw_group"},
        folders_of={("s", 0): "f"},
    )
    assert len(rows) == 1 and rows[0].label is True and vcounts["rows"] == 1

    # Non-existent tag still raises FitInputError in keyword_verdicts
    bad_agent = [{**agent_labels[0], "keyword": "mocha"}]
    with pytest.raises(FitInputError, match="does not list"):
        keyword_verdicts("s", bad_agent, [], files, truth)


def test_production_candidates_respect_configured_keyword_compare() -> None:
    from curation.fit.cal_inputs import _production_candidates
    from curation.fit.inputs import ScenarioRows

    occ = {"source_id": "s", "relative_path": "f/a.jpg"}
    row = dict(
        occurrence_id=occ,
        tier="gold",
        annotator="user",
        label_certainty="gold_exact",
        split="dev",
        known_present_tags=["CAFÉ"],
        expected_tags=["CAFÉ"],
        unknown_tags=[],
        expected_outcome="keep",
    )
    files = [dict(**occ, content_id="cid", status="ok", folder="f")]
    sc = ScenarioRows("s", "gold_baseline", [row], files)
    (_, _, _, item_cs) = _production_candidates([sc], compare=Compare("NFC", False))[0]
    assert production_concept_label(["cafe\u0301"], item_cs, own=True) is None
    assert production_concept_label(["CAFÉ"], item_cs, own=True) is True
    (_, _, _, item_ci) = _production_candidates([sc], compare=Compare("NFC", True))[0]
    assert production_concept_label(["cafe\u0301"], item_ci, own=True) is True


def test_validate_against_build_respects_configured_keyword_compare(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    import curation.fit.cal_inputs as cal_inputs_mod
    import curation.fit.inputs as fit_inputs_mod
    from curation.fit.pairs import concept_key_of
    from curation.ground_truth.concept_pairs import PAIR_VERSION, pair_table, validate_against_build

    occurrence = {"source_id": "s", "relative_path": "f/a.jpg"}
    labels = [
        dict(
            occurrence_id=occurrence,
            tier="gold",
            annotator="user",
            label_certainty="gold_exact",
            split="dev",
            known_present_tags=["CAFÉ"],
            expected_tags=["CAFÉ"],
            unknown_tags=[],
        )
    ]
    files = [dict(**occurrence, content_id="cid", status="ok", folder="f")]
    concepts = [{"concept_ordinal": 0, "folder": "f", "keywords": ["cafe\u0301"]}]
    key = concept_key_of(["cafe\u0301"], None, 0)
    table = pair_table(
        [
            {
                "version": PAIR_VERSION,
                "content_id": "cid",
                "source_id": "s",
                "relative_path": "f/a.jpg",
                "concept_key": key,
                "keywords": ["cafe\u0301"],
                "split": "dev",
                "role": "candidate",
            }
        ]
    )

    monkeypatch.setattr(
        cal_inputs_mod,
        "_scenarios",
        lambda store, sids: {
            "s": SimpleNamespace(
                scenario={"gold_fingerprint": "fp"},
                labels=labels,
                report={"kind": "gold_baseline", "instance_index": 0, "seed": 3, "skipped_reason": None},
            )
        },
    )
    monkeypatch.setattr(cal_inputs_mod, "_s3_tables", lambda store, config, sid: (concepts, [], [], 1, "m-1"))
    monkeypatch.setattr(fit_inputs_mod, "_read_files", lambda store, sid: files)
    monkeypatch.setattr(fit_inputs_mod, "one_build", lambda scenarios: None)

    case_sensitive_cfg = SimpleNamespace(
        values={
            "input": {
                "folder_mode": {"keyword_compare": {"unicode_normalization": "NFC", "case_fold": False}}
            }
        }
    )
    validated = validate_against_build(table, object(), case_sensitive_cfg, ["s"])
    assert len(validated) == 1

    case_folded_cfg = SimpleNamespace(
        values={
            "input": {"folder_mode": {"keyword_compare": {"unicode_normalization": "NFC", "case_fold": True}}}
        }
    )
    from curation.ground_truth.errors import SilverError

    with pytest.raises(SilverError, match="not a construction negative"):
        validate_against_build(table, object(), case_folded_cfg, ["s"])
    with pytest.raises(SilverError, match="not a construction negative"):
        validate_against_build(table, object(), case_sensitive_cfg, ["s"], compare=Compare("NFC", True))
