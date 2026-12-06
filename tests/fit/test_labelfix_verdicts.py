"""T-LABELFIX: the user's sight verdicts override the labels of the calibration fits (decisions 270-272, 277; R-007): user over
gold over construction, `unsure` leaves a row out, a named concept counts only when exactly one concept has its text, an agent
label never replaces a verdict, a default run keeps its digests. Plain rows and labelled doubles; no stores."""

from __future__ import annotations

import dataclasses
import json
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cal_helpers import GROUPS, ROLES, cal_settings, cal_values

from curation.fit.cal_settings import CalSettings
from curation.fit.errors import FitConfigError, FitInputError
from curation.fit.evidence import render_markdown
from curation.fit.pairs import (
    CONCEPT_HEAD,
    KEYWORD_HEAD,
    KIND_CANDIDATE,
    KIND_KEYWORD,
    KIND_KEYWORD_CROSS,
    KIND_KEYWORD_OWN_WRONG_FOLDER,
    KIND_OWN,
    KIND_OWN_WRONG_FOLDER,
    POP_USER_VERDICT,
    ImageTruth,
    KeywordVerdicts,
    PairRow,
    concept_key_of,
    router_pairs,
    vlm_rows,
)
from curation.fit.result import FitResult
from curation.fit.user_verdicts import LABEL_SOURCE, UserVerdicts, gold_copies
from curation.ground_truth.keywords import Compare
from curation.ground_truth.user_verdicts import FORMAT_VERSION, ORIGIN_ASKED, ORIGIN_NAMED
from fit_helpers import fit_settings

FEATURES = ("rank_fraction", "z", "margin", "proto_cos", "is_own")
COMPARE = Compare("NFC", True)
# the image sits in `dogs`; the key supports `cat` and lists the dogs' keywords only as unknown (a wrong_folder image)
MISPLACED = ImageTruth("dev", "dogs", frozenset({"cat"}), frozenset({"dog", "puppy"}))
HOME = ImageTruth("dev", "dogs", frozenset({"dog", "puppy"}), frozenset())


def concepts() -> list[dict[str, Any]]:
    return [
        {"concept_ordinal": 0, "folder": "dogs", "keywords": ["dog", "puppy"]},
        {"concept_ordinal": 1, "folder": "cats", "keywords": ["cat"]},
        {"concept_ordinal": 2, "folder": "cars", "keywords": ["car"]},
    ]


def score_row(content: str) -> dict[str, Any]:
    return {
        "content_id": content,
        "own_concept_ids": [0],
        "own_rank": [4],
        "own_z": [0.5],
        "own_margin": [0.01],
        "proto_cos_own": [0.2],
        "topk_concept_ids": [1, 0, 2],
        "topk_scores": [0.9, 0.5, 0.1],
        "topk_z": [3.0, 1.0, None],
    }


def kw_row(content: str, ordinal: int, index: int) -> dict[str, Any]:
    return {"content_id": content, "concept_ordinal": ordinal, "keyword_index": index, "rank": 2, "z": 1.5}


def vrow(content: str, keywords: list[str], verdict: str, origin: str = ORIGIN_ASKED) -> dict[str, Any]:
    return {
        "version": FORMAT_VERSION,
        "content_id": content,
        "gold_source_relative_path": f"gold/{content}.jpg",
        "source_id": "s",
        "relative_path": f"x/{content}.jpg",
        "keywords": keywords,
        "verdict": verdict,
        "origin": origin,
        "asked_kind": None,
        "user_words": "w",
        "source_sha256": "0" * 64,
        "source_row": 1,
    }


def scoped(
    rows: list[dict[str, Any]],
    truth_contents: tuple[str, ...] = ("m",),
    cs: list[dict[str, Any]] | None = None,
) -> Any:
    table = UserVerdicts("uv", rows, "sha256:t", COMPARE)
    return table.for_scenario("s", [c["keywords"] for c in (cs or concepts())], truth_contents, {})


def build(truth: dict[str, ImageTruth], keyword_rows: list[dict[str, Any]], **kw: Any) -> Any:
    return router_pairs(
        "s",
        truth,
        kw.pop("cs", None) or concepts(),
        [score_row(c) for c in truth],
        keyword_rows,
        features=FEATURES,
        keyword_features=kw.pop("keyword_features", ("rank_fraction", "z")),
        top_k=3,
        n_keyword_texts=10,
        **kw,
    )


def concept_rows(pairs: list[PairRow]) -> dict[int, PairRow]:
    return {p.ordinal: p for p in pairs if p.head == CONCEPT_HEAD}


def test_without_verdicts_nothing_changes_and_no_row_carries_a_source() -> None:
    pairs, counts = build({"m": MISPLACED}, [kw_row("m", 0, 0)])
    assert all(p.label_source == "" for p in pairs) and counts[KIND_OWN_WRONG_FOLDER] == 1
    assert not any(k.startswith(("user_", "named_")) for k in counts)


def test_a_present_verdict_turns_the_pessimistic_own_negative_into_a_present_own_row() -> None:
    pairs, counts = build({"m": MISPLACED}, [], user=scoped([vrow("m", ["dog", "puppy"], "present")]))
    own = concept_rows(pairs)[0]
    assert (own.role, own.label, own.label_source) == (KIND_OWN, True, LABEL_SOURCE)
    assert counts["user_verdict_present_over_own_wrong_folder"] == 1 and KIND_OWN_WRONG_FOLDER not in counts


def test_an_absent_verdict_confirms_the_pessimistic_negative_as_gold_and_keeps_its_place() -> None:
    pairs, counts = build({"m": MISPLACED}, [], user=scoped([vrow("m", ["dog", "puppy"], "absent")]))
    own = concept_rows(pairs)[0]
    assert (own.role, own.label, own.label_source) == (KIND_OWN_WRONG_FOLDER, False, LABEL_SOURCE)
    assert counts["user_verdict_absent_over_own_wrong_folder"] == 1 and KIND_OWN_WRONG_FOLDER not in counts


def test_a_candidate_construction_negative_is_flipped_and_unsure_leaves_the_row_out() -> None:
    pairs, counts = build({"m": MISPLACED}, [], user=scoped([vrow("m", ["car"], "present")]))
    car = concept_rows(pairs)[2]
    assert (car.role, car.label, car.label_source) == (KIND_CANDIDATE, True, LABEL_SOURCE)
    assert counts["user_verdict_present_over_construction"] == 1
    pairs, counts = build({"m": MISPLACED}, [], user=scoped([vrow("m", ["car"], "unsure")]))
    assert 2 not in concept_rows(pairs) and counts["user_verdict_unsure"] == 1


def test_a_verdict_against_gold_is_applied_counted_and_listed() -> None:
    user = scoped([vrow("m", ["cat"], "absent")])
    pairs, counts = build({"m": MISPLACED}, [], user=user)
    cat = concept_rows(pairs)[1]
    assert (cat.label, cat.label_source) == (False, LABEL_SOURCE)
    assert counts["user_verdict_over_gold"] == 1 and counts["user_verdict_absent_over_gold_present"] == 1
    report = user.parent.report([user])
    assert report["over_gold"] == [{"scenario": "s", "content_id": "m", "keywords": ["cat"]}]


def test_the_user_comes_before_an_agent_concept_label_and_a_keyword_label() -> None:
    key = concept_key_of(["car"], None, 0)
    verdicts = KeywordVerdicts({"m": {"dog": False}}, "keep")
    user = scoped([vrow("m", ["car"], "present"), vrow("m", ["dog"], "present")])
    pairs, counts = build(
        {"m": MISPLACED},
        [kw_row("m", 0, 0)],
        user=user,
        concept_verdicts={("m", key): False},
        verdicts=verdicts,
    )
    assert concept_rows(pairs)[2].label is True and counts["agent_concept_verdict_superseded"] == 1
    dog = next(p for p in pairs if p.head == KEYWORD_HEAD)
    assert (dog.label, dog.label_source, dog.role) == (True, LABEL_SOURCE, KIND_KEYWORD)
    assert counts["agent_keyword_label_superseded"] == 1


def test_keyword_rows_follow_the_verdict_and_cross_rows_stay_cross() -> None:
    rows = [kw_row("m", 0, 0), kw_row("m", 0, 1), kw_row("m", 2, 0)]
    user = scoped(
        [vrow("m", ["dog"], "absent"), vrow("m", ["puppy"], "unsure"), vrow("m", ["car"], "present")]
    )
    pairs, counts = build({"m": MISPLACED}, rows, user=user)
    keyword = {
        (p.ordinal, p.keyword_index): (p.role, p.label, p.label_source)
        for p in pairs
        if p.head == KEYWORD_HEAD
    }
    assert keyword == {
        (0, 0): (KIND_KEYWORD_OWN_WRONG_FOLDER, False, LABEL_SOURCE),
        (2, 0): (KIND_KEYWORD_CROSS, True, LABEL_SOURCE),
    }
    assert counts["user_verdict_unsure"] == 1 and counts["user_verdict_present_over_construction"] >= 1


def test_a_cross_keyword_row_a_verdict_relabels_is_not_an_own_row_under_agent_labels() -> None:
    """T-LABELP3 F2: with agent labels the `is_own` feature is the row's own-folder fact, whoever set its label."""
    rows = [kw_row("m", 0, 0), kw_row("m", 2, 0)]  # `dog` of the image's own folder, `car` of another concept
    user = scoped([vrow("m", ["car"], "present"), vrow("m", ["dog"], "present")])
    pairs, _ = build(
        {"m": MISPLACED},
        rows,
        user=user,
        verdicts=KeywordVerdicts({}, "keep"),
        keyword_features=("is_own",),
    )
    own = {p.ordinal: (p.role, p.features, p.label_source) for p in pairs if p.head == KEYWORD_HEAD}
    assert own == {
        0: (KIND_KEYWORD, (1.0,), LABEL_SOURCE),
        2: (KIND_KEYWORD_CROSS, (0.0,), LABEL_SOURCE),
    }
    # no agent labels: every keyword row keeps its S6-time `is_own` of 1 (the pre-existing rule)
    plain, _ = build({"m": MISPLACED}, rows, user=user, keyword_features=("is_own",))
    assert {p.ordinal: p.features for p in plain if p.head == KEYWORD_HEAD} == {0: (1.0,), 2: (1.0,)}


def test_a_named_concept_counts_only_when_exactly_one_concept_has_its_text() -> None:
    named = vrow("m", ["CAR"], "present", ORIGIN_NAMED)  # case differs: the profile's comparison folds it
    user = scoped([named])
    pairs, counts = build({"m": MISPLACED}, [], user=user)
    assert concept_rows(pairs)[2].label is True and counts["named_concept_present_over_construction"] == 1
    # no concept of the scenario has that text
    user = scoped([vrow("m", ["bus"], "present", ORIGIN_NAMED)])
    _, counts = build({"m": MISPLACED}, [], user=user)
    assert not any(k.startswith("named_") for k in counts)
    assert user.parent.report([user])["unused"][0]["reason"] == "named_concept_unmatched"
    # two concepts have it
    twice = [*concepts(), {"concept_ordinal": 3, "folder": "autos", "keywords": ["car"]}]
    user = scoped([named], cs=twice)
    pairs, counts = build({"m": MISPLACED}, [], user=user, cs=twice)
    assert concept_rows(pairs)[2].label is False and concept_rows(pairs)[2].label_source == ""
    assert user.parent.report([user])["unused"][0]["reason"] == "named_concept_ambiguous"


def test_a_named_concept_that_gold_already_has_adds_nothing() -> None:
    user = scoped([vrow("m", ["cat"], "present", ORIGIN_NAMED)])
    pairs, counts = build({"m": MISPLACED}, [], user=user)
    assert counts["named_concept_already_gold"] == 1 and concept_rows(pairs)[1].label is True
    assert concept_rows(pairs)[1].label_source == ""  # nothing was added: the row is still gold's
    rows, vcounts = vlm_rows(
        [
            call(
                call_id="k9",
                ask_key="ak-9",
                request_kind="candidate",
                concept_ordinal=1,
                concept_folder="cats",
            )
        ],
        {"s": {"m": MISPLACED}},
        {("s", 1): ("cat",)},
        ROLES,
        GROUPS,
        {"s": user},
    )
    assert [(r.label, r.population) for r in rows] == [(True, "gold")]
    assert vcounts["named_concept_already_gold"] == 1


def test_a_verdict_nobody_used_is_reported_with_its_reason() -> None:
    gold = {"gold/cx.jpg": {"other-content"}}
    table = UserVerdicts(
        "uv",
        [
            vrow("m", ["car"], "present"),
            vrow("zz", ["car"], "present"),  # an image of no scenario of this fit
            vrow("cx", ["car"], "present"),  # a copy with other pixels exists: not inherited
            vrow("m", ["bus"], "absent"),  # no concept or keyword of the scenario has this text
            vrow("m", ["dog", "puppy", "cat"], "absent"),  # a list that is no concept's (T-LABELP3 F3)
            vrow(
                "n", ["car"], "absent"
            ),  # the text exists and the image is here, but no pair of it was built
        ],
        "sha256:t",
        COMPARE,
    )
    user = table.for_scenario("s", [c["keywords"] for c in concepts()], {"m", "n"}, gold)
    build({"m": MISPLACED}, [], user=user)
    report = table.report([user])
    assert report["used"] == 1 and report["rows"] == 6 and report["digest"] == "sha256:t"
    reasons = Counter(u["reason"] for u in report["unused"])
    assert reasons == Counter(
        {
            "content_not_in_these_scenarios": 1,
            "content_changed_copy_not_inherited": 1,
            "asked_text_matches_no_concept_or_keyword": 2,
            "pair_not_built": 1,
        }
    )
    json.dumps(report)  # the evidence digest needs plain values


def test_a_text_no_scenario_has_is_told_apart_from_a_pair_one_scenario_did_not_build() -> None:
    """T-LABELP3 F3: `pair_not_built` is for a pair that could exist; a text the scenario never asks gets its own reason."""
    table = UserVerdicts(
        "uv", [vrow("m", ["bus"], "present"), vrow("m", ["car"], "present")], "sha256:t", COMPARE
    )
    with_car = table.for_scenario("a", [c["keywords"] for c in concepts()], {"m"}, {})
    no_car = table.for_scenario("b", [["dog"]], {"m"}, {})
    only_b = {u["source_row"]: u["reason"] for u in table.report([no_car])["unused"]}
    assert set(only_b.values()) == {"asked_text_matches_no_concept_or_keyword"}
    both = table.report([with_car, no_car])["unused"]
    # `bus` is in neither scenario's texts; `car` is in A (its pair was not built there) and not in B
    assert Counter(u["keywords"][0] + ":" + u["reason"] for u in both) == Counter(
        {"bus:asked_text_matches_no_concept_or_keyword": 1, "car:pair_not_built": 1}
    )


def test_a_multi_keyword_verdict_matches_the_concept_row_whatever_the_order_and_a_keyword_row_not() -> None:
    """T-LABELP3 F3: the import splits an asked list; the join finds the concept rows of that set and no keyword row."""
    user = scoped([vrow("m", ["PUPPY", "dog"], "present")])
    pairs, counts = build({"m": MISPLACED}, [kw_row("m", 0, 0)], user=user)
    own = concept_rows(pairs)[0]
    assert (own.role, own.label, own.label_source) == (KIND_OWN, True, LABEL_SOURCE)
    kw = next(p for p in pairs if p.head == KEYWORD_HEAD)
    assert kw.label_source == "" and counts["user_verdict_present_over_own_wrong_folder"] == 1
    assert user.parent.report([user])["unused"] == []


def test_gold_copies_lists_every_content_of_a_gold_source() -> None:
    labels = [
        {
            "occurrence_id": {"source_id": "s", "relative_path": p},
            "source_occurrence_id": {"relative_path": "g/1.jpg"},
        }
        for p in ("a.jpg", "b.jpg", "c.jpg")
    ]
    files = {
        ("s", "a.jpg"): {"content_id": "c1"},
        ("s", "b.jpg"): {"content_id": "c2"},
        ("s", "c.jpg"): {"content_id": None},
    }
    assert gold_copies(labels, files) == {"g/1.jpg": {"c1", "c2"}}


# ---- the VLM rows ---------------------------------------------------------------------------------------------------------
def call(**over: Any) -> dict[str, Any]:
    return {
        "call_id": "k1",
        "source_id": "s",
        "content_id": "m",
        "request_kind": "own",
        "concept_source_id": "s",
        "concept_ordinal": 0,
        "concept_folder": "dogs",
        "relative_path": "dogs/a.png",
        "keyword_index": None,
        "prompt_id": "p-scorer",
        "scoring_mode": "score_first_token",
        "provider": "prov",
        "model_id": "m",
        "raw_p_present": 0.7,
        "p_present": None,
        "ask_key": "ak-0",
        **over,
    }


def test_vlm_rows_take_the_verdict_first_and_count_the_replaced_population() -> None:
    truth = {"s": {"m": MISPLACED}}
    kw = {("s", 0): ("dog", "puppy"), ("s", 1): ("cat",), ("s", 2): ("car",)}
    user = {
        "s": scoped(
            [
                vrow("m", ["dog", "puppy"], "present"),
                vrow("m", ["car"], "absent"),
                vrow("m", ["dog"], "unsure"),
            ]
        )
    }
    calls = [
        call(),  # own, own_wrong_folder -> present by the user
        call(
            call_id="k2", ask_key="ak-1", request_kind="candidate", concept_ordinal=2, concept_folder="cars"
        ),
        call(
            call_id="k3", ask_key="ak-2", request_kind="keyword", keyword_index=0, prompt_id="p-keyword"
        ),  # `dog`: unsure
        call(
            call_id="k4", ask_key="ak-3", request_kind="candidate", concept_ordinal=1, concept_folder="cats"
        ),
    ]
    rows, counts = vlm_rows(calls, truth, kw, ROLES, GROUPS, user)
    got = {r.ask_key: (r.label, r.population) for r in rows}
    assert got == {
        "ak-0": (True, POP_USER_VERDICT),
        "ak-1": (False, POP_USER_VERDICT),
        "ak-3": (True, "gold"),  # no verdict: gold's own label stays
    }
    assert counts["user_verdict_unsure"] == 1 and counts["user_verdict_present_over_own_wrong_folder"] == 1
    plain, _ = vlm_rows(calls, truth, kw, ROLES, GROUPS)
    assert {r.ask_key: r.population for r in plain} == {
        "ak-0": "own_wrong_folder",
        "ak-1": "construction",
        "ak-2": "own_wrong_folder",  # the keyword call the unsure verdict leaves out
        "ak-3": "gold",
    }


# ---- settings, digests, evidence -------------------------------------------------------------------------------------------
def with_compare(values: dict[str, Any]) -> dict[str, Any]:
    values["input"] = {
        "folder_mode": {"keyword_compare": {"unicode_normalization": "NFC", "case_fold": True}}
    }
    return values


def test_the_profile_value_names_the_table_and_a_default_profile_keeps_its_hash() -> None:
    base = cal_settings()
    assert base.user_verdicts_file is None and "user_verdicts" not in base.view()
    assert not any("user_verdict" in k or "keyword_compare" in k for k in base.view())
    values = with_compare(cal_values())
    values["fit"]["user_verdicts"] = {"file": None}
    assert CalSettings.from_values(values, router=True, vlm=True).view() == base.view()
    values["fit"]["user_verdicts"] = {"file": "my_verdicts"}
    named = CalSettings.from_values(values, router=True, vlm=True)
    assert named.user_verdicts_file == "my_verdicts" and named.keyword_compare == COMPARE
    assert named.view()["user_verdicts"] == {"file": "my_verdicts", "keyword_compare": ["NFC", True]}
    assert named.view() != base.view()  # another table is another stage hash


@pytest.mark.parametrize("bad", ["a/b", "a\\b", "", "..", 3, True])
def test_a_bad_table_name_and_a_block_with_other_keys_are_refused(bad: Any) -> None:
    values = with_compare(cal_values())
    values["fit"]["user_verdicts"] = {"file": bad}
    with pytest.raises(FitConfigError, match="user_verdicts"):
        CalSettings.from_values(values, router=True, vlm=True)
    values["fit"]["user_verdicts"] = {"file": "ok", "other": 1}
    with pytest.raises(FitConfigError, match="exactly"):
        CalSettings.from_values(values, router=True, vlm=True)


def test_a_named_table_needs_the_keyword_comparison() -> None:
    values = cal_values()
    values["fit"]["user_verdicts"] = {"file": "my_verdicts"}
    with pytest.raises(FitConfigError, match="keyword_compare"):
        CalSettings.from_values(values, router=True, vlm=True)


def test_the_label_source_enters_a_digest_only_when_a_verdict_set_a_label() -> None:
    plain = PairRow("s", "c", "dev", CONCEPT_HEAD, KIND_OWN, 0, None, (0.1,), None, True)
    assert (
        dataclasses.asdict(plain)["label_source"] == ""
        and dataclasses.replace(plain, label_source=LABEL_SOURCE).label_source
    )


def test_evidence_names_the_table_its_digest_and_what_was_not_used() -> None:
    info = {
        "user_verdicts": {
            "file": "uv",
            "digest": "sha256:abc",
            "rows": 4,
            "by_verdict": {"present": 4},
            "used": 3,
            "unused": [{"source_row": 6, "reason": "named_concept_unmatched"}],
            "over_gold": [],
        }
    }
    text = render_markdown(
        [FitResult("x", "not_run", "r")],
        run_id="r",
        config_hash="c",
        settings=fit_settings(),
        info=info,
        overlay="o",
        bulk="b",
    )
    assert (
        "`uv`" in text
        and "sha256:abc" in text
        and "named_concept_unmatched" in text
        and "user_verdict" in text
    )
    quiet = render_markdown(
        [FitResult("x", "not_run", "r")],
        run_id="r",
        config_hash="c",
        settings=fit_settings(),
        info={},
        overlay="o",
        bulk="b",
    )
    assert "User verdicts applied" not in quiet


def test_a_missing_table_in_the_load_path_is_a_fit_input_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from curation.ground_truth import user_verdicts as gt

    def missing(store: Any, name: str, compare: Any) -> Any:
        raise gt.UserVerdictError("no imported table")

    monkeypatch.setattr(gt, "read_user_verdicts", missing)
    values = with_compare(cal_values())
    values["fit"]["user_verdicts"] = {"file": "uv"}
    s = CalSettings.from_values(values, router=True, vlm=False)
    loaded = _install_load_doubles(monkeypatch)
    with pytest.raises(FitInputError, match="fit.user_verdicts.file"):
        loaded(s)


def _install_load_doubles(monkeypatch: pytest.MonkeyPatch) -> Any:
    import types

    from curation.fit import cal_inputs

    gold = {
        "occurrence_id": {"source_id": "s", "relative_path": "dogs/1.jpg"},
        "source_occurrence_id": {"source_id": "gold", "relative_path": "g/1.jpg"},
        "tier": "gold",
        "annotator": "user",
        "label_certainty": "gold_exact",
        "split": "dev",
        "split_strategy": "keyword_components",
        "known_present_tags": ["cat"],
        "expected_tags": ["cat"],
        "unknown_tags": ["dog", "puppy"],
    }
    scenario = types.SimpleNamespace(
        scenario={"kind": "gold_baseline", "skipped_reason": None, "gold_fingerprint": "g"},
        labels=[gold],
        report={"kind": "gold_baseline", "instance_index": 0, "seed": 3, "skipped_reason": None},
    )
    monkeypatch.setattr(cal_inputs, "_scenarios", lambda store, ids: {"s": scenario})
    monkeypatch.setattr(cal_inputs, "one_build", lambda scenarios: None)
    monkeypatch.setattr(cal_inputs, "content_splits", lambda rows: None)
    monkeypatch.setattr(
        cal_inputs,
        "_read_files",
        lambda store, sid: [
            {
                "source_id": "s",
                "relative_path": "dogs/1.jpg",
                "folder": "dogs",
                "content_id": "m",
                "status": "ok",
            }
        ],
    )
    monkeypatch.setattr(
        cal_inputs,
        "_s3_tables",
        lambda store, config, sid: ([*concepts()], [score_row("m")], [kw_row("m", 0, 0)], 5, "emb"),
    )
    monkeypatch.setattr(cal_inputs, "embedding_identity", lambda config: {"model": "m"})
    # T-REFINFO B5: the S3 double has no references (no `reference_scores`, no reference content)
    monkeypatch.setattr(
        cal_inputs, "s3_references", lambda store, config, sid: cal_inputs.S3References(None, frozenset())
    )

    def load(settings: CalSettings) -> Any:
        return cal_inputs.load_cal_inputs(
            object(), types.SimpleNamespace(values={}), Path("."), ["s"], settings, router=True, vlm=False
        )

    return load


def test_the_load_path_reads_the_table_and_reports_it(monkeypatch: pytest.MonkeyPatch) -> None:
    from curation.ground_truth import user_verdicts as gt

    rows = [vrow("m", ["dog", "puppy"], "present"), vrow("m", ["car"], "present", ORIGIN_NAMED)]
    monkeypatch.setattr(
        gt, "read_user_verdicts", lambda store, name, compare: (rows, {"digest": "sha256:tt"})
    )
    values = with_compare(cal_values())
    values["fit"]["user_verdicts"] = {"file": "uv"}
    s = CalSettings.from_values(values, router=True, vlm=False)
    data = _install_load_doubles(monkeypatch)(s)
    by = {(p.head, p.ordinal, p.keyword_index): p for p in data.pairs}
    assert by[(CONCEPT_HEAD, 0, None)].label is True and by[(CONCEPT_HEAD, 0, None)].role == KIND_OWN
    assert (
        by[(CONCEPT_HEAD, 2, None)].label is True and by[(CONCEPT_HEAD, 2, None)].label_source == LABEL_SOURCE
    )
    info = data.info["user_verdicts"]
    assert (info["file"], info["digest"], info["rows"], info["used"]) == ("uv", "sha256:tt", 2, 2) and info[
        "unused"
    ] == []
    counts = data.info["calibration"]["router_pairs"]["s"]
    assert (
        counts["user_verdict_present_over_own_wrong_folder"] >= 1
        and counts["named_concept_present_over_construction"] == 1
    )
    plain = _install_load_doubles(monkeypatch)(cal_settings(vlm=False))
    assert "user_verdicts" not in plain.info and all(p.label_source == "" for p in plain.pairs)


# ---- T-LABELP3 F1: the digest of the router job (`run.py`) ------------------------------------------------------------------
def test_the_label_source_and_the_table_report_enter_the_router_digest_only_when_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from cv_helpers import INFO, grouped_world

    from curation.fit import run as fit_run
    from curation.fit.cal_inputs import CalData
    from curation.fit.inputs import FitInputs
    from curation.fit.run import run_experiments

    seen: list[tuple[str, Any]] = []

    def fake(store: Any, view: Any, name: str, digest: Any, info: Any) -> list[Any]:
        seen.append((name, digest))
        return []

    monkeypatch.setattr(fit_run, "_plan_experiment", fake)
    s, pairs = cal_settings(vlm=False), grouped_world()

    def digests(rows: list[PairRow], extra: dict[str, Any]) -> dict[str, Any]:
        seen.clear()
        inputs = FitInputs(None, None, None, {**INFO, **extra}, cal=CalData(pairs=rows, info={}))
        run_experiments(SimpleNamespace(lease=nullcontext), fit_settings(), inputs, cal_settings=s)
        return dict(seen)

    base = digests(pairs, {})
    assert (
        all("label_source" not in r for r in base["router"]["pairs"])
        and "user_verdicts" not in base["router"]
    )
    # one verdict-set label puts the field into every pair row of the router digest, and no other job's digest moves
    flipped = [dataclasses.replace(pairs[0], label_source=LABEL_SOURCE), *pairs[1:]]
    got = digests(flipped, {})
    assert all("label_source" in r for r in got["router"]["pairs"])
    assert got["router"]["pairs"][0]["label_source"] == LABEL_SOURCE
    assert {k: v for k, v in got.items() if k != "router"} == {k: v for k, v in base.items() if k != "router"}
    # the table's report enters the router digest only
    table = {"file": "uv", "digest": "sha256:1", "rows": 1}
    with_table = digests(pairs, {"user_verdicts": table})
    assert with_table["router"]["user_verdicts"] == table
    assert with_table["router"]["pairs"] == base["router"]["pairs"]
    assert {k: v for k, v in with_table.items() if k != "router"} == {
        k: v for k, v in base.items() if k != "router"
    }


# ---- T-LABELP3 F4: a verdict-confirmed wrong-folder row is counted apart, and no cut moves --------------------------------
def _kw_pair(i: int, role: str, label: bool, source: str = "") -> PairRow:
    return PairRow(
        "s", f"c{i}", "test", KEYWORD_HEAD, role, 0, 0, (0.1 * i,), None, label, label_source=source
    )


def test_by_role_and_the_notes_count_a_confirmed_wrong_folder_row_apart() -> None:
    from curation.fit.router import USER_VERDICT_NOTE, WRONG_FOLDER_NOTE, _by_role, role_notes

    s = cal_settings(vlm=False)
    pessimistic = [_kw_pair(i, KIND_KEYWORD_OWN_WRONG_FOLDER, False) for i in range(2)]
    confirmed = [_kw_pair(5, KIND_KEYWORD_OWN_WRONG_FOLDER, False, LABEL_SOURCE)]
    plain = [_kw_pair(8, KIND_KEYWORD, True), _kw_pair(9, KIND_KEYWORD, False, LABEL_SOURCE)]
    rows = [*pessimistic, *confirmed, *plain]
    import numpy as np

    roles = _by_role(rows, np.full(len(rows), 0.5), s)
    wrong = roles[KIND_KEYWORD_OWN_WRONG_FOLDER]
    apart = roles[f"{KIND_KEYWORD_OWN_WRONG_FOLDER}:{LABEL_SOURCE}"]
    assert (wrong["test_absent"], wrong["test_present"]) == (2, 0)  # only the pessimistic rows
    assert (apart["test_absent"], apart["test_present"]) == (1, 0)
    assert roles[KIND_KEYWORD]["test_absent"] == 1  # a verdict row of another role keeps its role
    both = role_notes([], rows, roles)
    assert WRONG_FOLDER_NOTE in both and USER_VERDICT_NOTE in both
    only_confirmed = role_notes([], confirmed, {})
    assert WRONG_FOLDER_NOTE not in only_confirmed and USER_VERDICT_NOTE in only_confirmed
    assert USER_VERDICT_NOTE not in role_notes([], pessimistic, {}) and WRONG_FOLDER_NOTE in role_notes(
        [], pessimistic, {}
    )
    assert _by_role(plain[:1], np.full(1, 0.5), s) == {}  # the plain-keyword shortcut is unchanged


def test_marking_wrong_folder_rows_as_verdict_confirmed_moves_no_cut() -> None:
    from cal_helpers import router_world
    from cv_helpers import INFO

    from curation.fit.router import fit_router

    rows = router_world()
    marked = [
        dataclasses.replace(r, label_source=LABEL_SOURCE) if "wrong_folder" in r.role else r for r in rows
    ]
    assert marked != rows and sum(1 for r in marked if r.label_source) > 0
    s = cal_settings(vlm=False)
    before, after = fit_router(s, rows, INFO), fit_router(s, marked, INFO)

    def cuts(rs: list[FitResult]) -> list[Any]:
        return [
            (
                r.name, r.status, r.reason, dict(r.values), r.metrics, r.curve,
                dict(r.target), dict(r.data), dict(r.tables), dict(r.artifacts), dict(r.counts),
            )
            for r in rs
        ]  # fmt: skip

    assert cuts(before) == cuts(after) and cuts(
        before
    )  # notes differ, no cut, metric, curve, target, data, table, artifact or count does
