"""T-022d: the router fit joins agent keyword-visibility labels only when asked, only for the scenarios they were exported from, and
builds the keyword rows as the decision says (own-folder keywords of multi-keyword folders from the agents, single-keyword folders
from gold, other concepts' keywords as kept or dropped construction negatives, `is_own` honest). Pure tests on plain rows."""

from __future__ import annotations

import dataclasses
import math
from pathlib import Path
from typing import Any

import pytest
from cal_helpers import cal_settings, cal_values, router_world

from curation.fit.cal_inputs import _families
from curation.fit.cal_settings import CalSettings
from curation.fit.errors import FitError, FitInputError
from curation.fit.evidence import render_markdown
from curation.fit.pairs import (
    KIND_KEYWORD,
    KIND_KEYWORD_CROSS,
    KIND_KEYWORD_OWN_AGENT,
    KIND_KEYWORD_OWN_GOLD,
    KIND_KEYWORD_OWN_WRONG_FOLDER,
    ImageTruth,
    KeywordVerdicts,
    keyword_verdicts,
    router_pairs,
)
from curation.fit.result import FitResult
from curation.fit.router import KEYWORD_AGENT_NOTE, fit_router
from curation.fit.run import run_fit

INFO = {"embedding_model_id": "emb-1"}


def lrow(
    path: str, word: str, value: str = "visible", split: str = "dev", source: str = "s", content: str = "c1"
) -> dict[str, Any]:
    return {
        "source_id": source,
        "relative_path": path,
        "content_id": content,
        "split": split,
        "keyword": word,
        "value": value,
    }


def frow(path: str, content: str | None, status: str = "ok") -> dict[str, Any]:
    return {"source_id": "s", "relative_path": path, "content_id": content, "status": status}


TRUTH = {"c1": ImageTruth("dev", "dogs", frozenset({"dog", "puppy"}), frozenset())}
FILES = [frow("dogs/1.jpg", "c1"), frow("dogs/2.jpg", "c1"), frow("x.jpg", None, "undecodable")]


# ---- the join of labels to contents ---------------------------------------------------------------------------------------
def test_labels_and_exclusions_become_a_value_or_none_per_content_and_keyword() -> None:
    out, counts = keyword_verdicts(
        "s",
        [lrow("dogs/1.jpg", "dog"), lrow("dogs/1.jpg", "puppy", "not_visible")],
        [lrow("dogs/2.jpg", "dog", "unsure")],
        FILES,
        TRUTH,
    )
    # "dog": a label on one occurrence of the content and an exclusion on the other -> None, never a guess
    assert out == {"c1": {"dog": None, "puppy": False}}
    assert counts == {"keyword_conflicting_occurrences": 1, "keyword_labelled_images": 1}


def test_two_occurrences_that_agree_keep_their_value_and_other_sources_are_ignored() -> None:
    out, _ = keyword_verdicts(
        "s",
        [lrow("dogs/1.jpg", "dog"), lrow("dogs/2.jpg", "dog"), lrow("other.jpg", "dog", source="t")],
        [],
        FILES,
        TRUTH,
    )
    assert out == {"c1": {"dog": True}}


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([lrow("dogs/9.jpg", "dog")], "is not in the S0 files of scenario"),
        ([lrow("dogs/1.jpg", "dog", split="test")], "says split 'test' but gold has 'dev'"),
        ([lrow("dogs/1.jpg", "cat")], "which gold does not list for the image"),
    ],
)
def test_a_label_of_another_build_split_or_keyword_is_refused(
    rows: list[dict[str, Any]], message: str
) -> None:
    with pytest.raises(FitInputError, match=message):
        keyword_verdicts("s", rows, [], FILES, TRUTH)


def test_an_undecoded_or_gold_less_image_is_counted_not_joined() -> None:
    files = [*FILES, frow("dogs/3.jpg", "c9")]
    out, counts = keyword_verdicts(
        "s", [lrow("x.jpg", "dog"), lrow("dogs/3.jpg", "dog", content="c9")], [], files, TRUTH
    )
    assert out == {} and counts["keyword_not_decoded"] == 1 and counts["keyword_without_gold_truth"] == 1


# ---- review round 1, finding 2: a label belongs to the image content it was judged on --------------------------------------
def test_a_label_of_a_replaced_image_is_refused_not_joined_to_the_new_content() -> None:
    """`dogs/1.jpg` was judged as content `c0`; S0 now says `c1` for that path with the same split and keywords."""
    stale = lrow("dogs/1.jpg", "dog", content="c0")
    with pytest.raises(FitInputError, match="image was replaced after the judging"):
        keyword_verdicts("s", [stale], [], FILES, TRUTH)
    with pytest.raises(
        FitInputError, match="image was replaced after the judging"
    ):  # an exclusion is a judgment too
        keyword_verdicts("s", [], [{**stale, "value": "unsure"}], FILES, TRUTH)


# ---- the keyword rows -----------------------------------------------------------------------------------------------------
def concepts() -> list[dict[str, Any]]:
    return [
        {"concept_ordinal": 0, "folder": "dogs", "keywords": ["dog", "puppy"]},
        {"concept_ordinal": 1, "folder": "cats", "keywords": ["cat"]},
        {"concept_ordinal": 2, "folder": "cars", "keywords": ["car", "dog"]},
    ]


def kw(ordinal: int, index: int, rank: int = 2) -> dict[str, Any]:
    return {"content_id": "c1", "concept_ordinal": ordinal, "keyword_index": index, "rank": rank, "z": 1.0}


KEYWORD_ROWS = [kw(0, 0), kw(0, 1), kw(1, 0), kw(2, 0), kw(2, 1)]


def build(verdicts: KeywordVerdicts | None, truth: dict[str, ImageTruth] | None = None) -> Any:
    return router_pairs(
        "s",
        truth or TRUTH,
        concepts(),
        [],
        KEYWORD_ROWS,
        features=["rank_fraction", "z", "margin", "proto_cos", "is_own"],
        keyword_features=["rank_fraction", "z", "is_own"],
        top_k=2,
        n_keyword_texts=8,
        verdicts=verdicts,
    )


def summary(pairs: list[Any]) -> list[tuple[str, int, int | None, bool, float]]:
    return [(p.role, p.ordinal, p.keyword_index, p.label, p.features[2]) for p in pairs]


def test_without_verdicts_the_keyword_rows_are_built_as_before() -> None:
    pairs, counts = build(None)
    # labels and `is_own` as before; since T-KWLEAK a keyword of another concept is told apart by its role (the own-folder
    # population of the fit must stay separable), not by its label or its features
    assert [p.role for p in pairs] == [
        KIND_KEYWORD,
        KIND_KEYWORD,
        KIND_KEYWORD_CROSS,
        KIND_KEYWORD_CROSS,
        KIND_KEYWORD_CROSS,
    ]
    assert {p.features[2] for p in pairs} == {1.0}
    # dogs' own keywords are "present" by gold, cats' is a construction negative, cars' "dog" is present by text
    assert [(p.ordinal, p.keyword_index, p.label) for p in pairs] == [
        (0, 0, True),
        (0, 1, True),
        (1, 0, False),
        (2, 0, False),
        (2, 1, True),
    ]
    assert not any(k.startswith("keyword_own") or k.startswith("keyword_cross") for k in counts)


def test_agent_labels_give_own_folder_keywords_their_label_and_an_honest_is_own() -> None:
    pairs, counts = build(KeywordVerdicts({"c1": {"dog": True, "puppy": False}}, "keep"))
    got = summary(pairs)
    assert got[0] == (KIND_KEYWORD_OWN_AGENT, 0, 0, True, 1.0) and got[1] == (
        KIND_KEYWORD_OWN_AGENT,
        0,
        1,
        False,
        1.0,
    )
    # the other concepts' keywords are construction negatives with is_own 0; cars' "dog" is a text the agents judged: dropped
    assert (KIND_KEYWORD_CROSS, 1, 0, False, 0.0) in got and (KIND_KEYWORD_CROSS, 2, 0, False, 0.0) in got
    assert (
        not any(p.ordinal == 2 and p.keyword_index == 1 for p in pairs)
        and counts["keyword_cross_text_judged"] == 1
    )


def test_an_own_keyword_the_agents_did_not_judge_or_excluded_is_dropped_never_given_golds_visible() -> None:
    pairs, counts = build(KeywordVerdicts({"c1": {"dog": None}}, "keep"))
    assert [p for p in pairs if p.role == KIND_KEYWORD_OWN_AGENT] == []
    assert counts["keyword_agent_excluded"] == 1 and counts["keyword_own_not_judged"] == 1
    pairs, counts = build(KeywordVerdicts({}, "keep"))
    assert [p for p in pairs if p.role == KIND_KEYWORD_OWN_AGENT] == [] and counts[
        "keyword_own_not_judged"
    ] == 2


def test_the_cross_rule_drop_removes_the_other_concepts_rows_and_counts_them() -> None:
    pairs, counts = build(KeywordVerdicts({"c1": {"dog": True, "puppy": False}}, "drop"))
    assert {p.role for p in pairs} == {KIND_KEYWORD_OWN_AGENT} and counts["keyword_cross_dropped"] == 3


def test_a_single_keyword_folder_keeps_golds_label_and_a_true_own_flag() -> None:
    truth = {"c1": ImageTruth("dev", "cats", frozenset({"cat"}), frozenset())}
    pairs, _ = build(KeywordVerdicts({}, "keep"), truth)
    own = [p for p in pairs if p.role == KIND_KEYWORD_OWN_GOLD]
    assert [(p.ordinal, p.label, p.features[2]) for p in own] == [(1, True, 1.0)]
    assert all(p.features[2] == 0.0 for p in pairs if p.role == KIND_KEYWORD_CROSS)


def test_features_other_than_is_own_do_not_change_with_the_join() -> None:
    plain, _ = build(None)
    joined, _ = build(KeywordVerdicts({"c1": {"dog": True, "puppy": True}}, "keep"))
    by_key = {(p.ordinal, p.keyword_index): p for p in joined}
    for p in plain:
        j = by_key.get((p.ordinal, p.keyword_index))
        if j is not None:
            assert j.features[:2] == p.features[:2] and math.isclose(j.features[0], 2 / 8)


# ---- settings, the fit's breakdown, the evidence --------------------------------------------------------------------------
def test_the_cross_rule_is_read_for_the_router_fit_only_and_a_non_default_value_reaches_the_settings() -> (
    None
):
    assert cal_settings(vlm=False).keyword_cross_rows == "keep"
    assert (
        cal_settings(vlm=False, **{"fit.keyword_labels": {"cross_concept_rows": "drop"}}).keyword_cross_rows
        == "drop"
    )
    assert CalSettings.from_values(cal_values(), router=False, vlm=True).keyword_cross_rows is None


@pytest.mark.parametrize("bad", ["maybe", "", None, True, 1])
def test_a_bad_cross_rule_is_refused_naming_its_key(bad: Any) -> None:
    with pytest.raises(Exception, match=r"fit\.keyword_labels\.cross_concept_rows"):
        cal_settings(vlm=False, **{"fit.keyword_labels": {"cross_concept_rows": bad}})


def test_a_missing_cross_rule_is_refused() -> None:
    values = cal_values()
    del values["fit"]["keyword_labels"]
    with pytest.raises(Exception, match=r"keyword_labels"):
        CalSettings.from_values(values, router=True, vlm=False)


def test_the_cross_rule_is_part_of_the_fit_identity() -> None:
    assert (
        cal_settings(vlm=False).view()
        != cal_settings(vlm=False, **{"fit.keyword_labels": {"cross_concept_rows": "drop"}}).view()
    )


def _with_roles(world: list[Any]) -> list[Any]:
    out, flip = [], 0
    for r in world:
        if r.head == "keyword":
            flip += 1
            # positives and negatives alternate in the world: both roles get both classes (the own population needs negatives)
            # (T-REFITFIX: a `keyword_cross` row is no longer fitted, so the second own role is `keyword_own_gold`)
            role = KIND_KEYWORD_OWN_AGENT if flip // 2 % 2 else KIND_KEYWORD_OWN_GOLD
            r = dataclasses.replace(r, role=role)
        out.append(r)
    return out


def test_the_router_fit_reports_class_counts_and_test_ece_per_keyword_role_when_roles_exist() -> None:
    s = cal_settings(vlm=False)
    plain = fit_router(s, router_world(), INFO)[0]
    assert "by_role" not in plain.counts["keyword"] and KEYWORD_AGENT_NOTE not in plain.notes
    result = fit_router(s, _with_roles(router_world()), INFO)[0]
    by_role = result.counts["keyword"]["by_role"]
    assert set(by_role) == {KIND_KEYWORD_OWN_AGENT, KIND_KEYWORD_OWN_GOLD}
    total = sum(e["dev_present"] + e["dev_absent"] for e in by_role.values())
    assert total == result.counts["keyword"]["dev_present"] + result.counts["keyword"]["dev_absent"]
    assert all("test_ece" in e for e in by_role.values()) and KEYWORD_AGENT_NOTE in result.notes


def test_the_by_role_breakdown_says_why_a_role_has_no_ece() -> None:
    rows = [
        dataclasses.replace(
            r,
            role=KIND_KEYWORD_OWN_AGENT
            if r.split == "dev"
            else (
                KIND_KEYWORD_OWN_GOLD if r.label else KIND_KEYWORD_OWN_WRONG_FOLDER
            ),  # the own population keeps test negatives
        )
        if r.head == "keyword"
        else r
        for r in router_world()
    ]
    by_role = fit_router(cal_settings(vlm=False), rows, INFO)[0].counts["keyword"]["by_role"]
    assert by_role[KIND_KEYWORD_OWN_AGENT]["test_ece"] == "not computed: no test rows of this role"
    assert isinstance(by_role[KIND_KEYWORD_OWN_GOLD]["test_ece"], float)


def test_the_evidence_page_names_the_keyword_run_the_judges_and_what_the_ece_measures() -> None:
    info = {
        "keyword_labels": {
            "run_id": "kr-1",
            "min_judges": 2,
            "judges": [{"agent": "A", "model": "m", "effort": "low", "prompt_id": "p", "prompt_hash": "h"}],
            "labels": 9,
            "labels_by_value": {"visible": 6, "not_visible": 3},
            "excluded": {"unsure": 2},
            "input_digest": "sha256:abc",
            "cross_concept_rows": "keep",
        }
    }
    from fit_helpers import fit_settings

    text = render_markdown(
        [FitResult("x", "not_run", "r")],
        run_id="r",
        config_hash="c",
        settings=fit_settings(),
        info=info,
        overlay="o",
        bulk="b",
    )
    assert "keyword run `kr-1`" in text and "at least 2 judge(s)" in text and "sha256:abc" in text
    assert "agreement with the agents, not with ground truth" in text


def test_the_families_map_is_read_from_the_profile_or_refused() -> None:
    class C:
        values = {"ground_truth": {"silver": {"families": {"m": "fam"}}}}

    assert _families(C()) == {"m": "fam"}
    C.values = {"ground_truth": {"silver": {"families": {"m": ""}}}}
    with pytest.raises(FitInputError, match="families"):
        _families(C())


def test_keyword_labels_without_the_router_fit_are_refused_before_anything_is_read() -> None:
    with pytest.raises(FitError, match="needs --router"):
        run_fit(
            None,  # type: ignore[arg-type]
            None,
            None,  # type: ignore[arg-type]
            ["s"],
            project_root=Path("."),
            run_id="r",
            overlay=Path("o"),
            keyword_labels="kr",
        )


# ---- the load path, with doubles for the stage tables -----------------------------------------------------------------------
def _gold(path: str, split: str = "dev") -> dict[str, Any]:
    return {
        "occurrence_id": {"source_id": "s", "relative_path": path},
        "tier": "gold",
        "annotator": "user",
        "label_certainty": "gold_exact",
        "split": split,
        "split_strategy": "keyword_components",
        "known_present_tags": ["dog", "puppy"],
        "expected_tags": ["dog", "puppy"],
        "unknown_tags": [],
    }


def _loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    from curation.fit import cal_inputs

    scenario = types.SimpleNamespace(
        scenario={"kind": "gold_baseline", "skipped_reason": None, "gold_fingerprint": "g"},
        labels=[_gold("dogs/1.jpg")],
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
                "content_id": "c1",
                "status": "ok",
            }
        ],
    )
    s3_keywords = [
        {"content_id": "c1", "concept_ordinal": 0, "keyword_index": k, "rank": 1 + k, "z": 1.0}
        for k in (0, 1)
    ]
    monkeypatch.setattr(
        cal_inputs,
        "_s3_tables",
        lambda store, config, sid: (
            [{"concept_ordinal": 0, "folder": "dogs", "keywords": ["dog", "puppy"], "model_id": "emb"}],
            [],
            s3_keywords,
            5,
            "emb",
        ),
    )
    monkeypatch.setattr(cal_inputs, "embedding_identity", lambda config: {"model": "m"})
    # T-REFINFO B5: the S3 double has no references (no `reference_scores`, no reference content)
    monkeypatch.setattr(
        cal_inputs, "s3_references", lambda store, config, sid: cal_inputs.S3References(None, frozenset())
    )


def _prod_report(sid: str = "s") -> dict[str, Any]:
    return {
        "schema": "production_scenario.v1",
        "snapshot_id": f"snap-{sid}",
        "production_provenance_digests": [],
    }


def test_production_calibration_excludes_keep_without_own_tags(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from test_fit_cal_fits import concept_rows, score_row

    from curation.fit import cal_inputs

    _loaded(monkeypatch)
    label = {
        **_gold("dogs/1.jpg"),
        "known_present_tags": [],
        "expected_tags": ["cat"],
        "expected_outcome": "keep",
        "forbidden_outcomes": [],
    }
    scenario = SimpleNamespace(
        scenario={"kind": "gold_baseline", "skipped_reason": None, "gold_fingerprint": "g"},
        labels=[label],
        report=_prod_report("s"),
    )
    monkeypatch.setattr(cal_inputs, "_scenarios", lambda *args: {"s": scenario})
    monkeypatch.setattr(
        cal_inputs, "_s3_tables", lambda *args: (concept_rows(), [score_row("c1")], [], 2, "emb")
    )
    data = cal_inputs.load_cal_inputs(
        None, _Config(), Path("."), ["s"], cal_settings(vlm=False), router=True, vlm=False, production=True
    )
    assert not data.pairs


def test_production_calibration_excludes_cross_source_duplicate(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from test_fit_cal_fits import concept_rows, score_row

    from curation.fit import cal_inputs

    _loaded(monkeypatch)

    def scenario(sid: str) -> Any:
        label = {
            **_gold("dogs/1.jpg"),
            "occurrence_id": {"source_id": sid, "relative_path": "dogs/1.jpg"},
            "known_present_tags": ["dog"],
            "expected_tags": ["dog"],
            "expected_outcome": "keep",
            "forbidden_outcomes": [],
        }
        return SimpleNamespace(
            scenario={"kind": "gold_baseline", "skipped_reason": None, "gold_fingerprint": "g"},
            labels=[label],
            report=_prod_report(sid),
        )

    monkeypatch.setattr(cal_inputs, "_scenarios", lambda *args: {"s": scenario("s"), "a": scenario("a")})
    monkeypatch.setattr(
        cal_inputs,
        "_read_files",
        lambda store, sid: [
            {
                "source_id": sid,
                "relative_path": "dogs/1.jpg",
                "folder": "dogs",
                "content_id": "c1",
                "status": "ok",
            }
        ],
    )
    monkeypatch.setattr(
        cal_inputs, "_s3_tables", lambda *args: (concept_rows(), [score_row("c1")], [], 2, "emb")
    )
    data = cal_inputs.load_cal_inputs(
        None,
        _Config(),
        Path("."),
        ["s", "a"],
        cal_settings(vlm=False),
        router=True,
        vlm=False,
        production=True,
    )
    assert [row.scenario for row in data.pairs or []] == ["a"]
    assert data.info["calibration"]["truth"]["s"]["duplicate_excluded"] == 1


@pytest.mark.parametrize("first_outcome", ["keep", None])
def test_production_calibration_selects_before_truth(
    monkeypatch: pytest.MonkeyPatch, first_outcome: str | None
) -> None:
    from types import SimpleNamespace

    from test_fit_cal_fits import concept_rows, score_row

    from curation.fit import cal_inputs

    _loaded(monkeypatch)
    labels = [
        {**_gold("a/1.jpg"), "expected_outcome": first_outcome, "expected_tags": ["dog"]},
        {**_gold("z/2.jpg"), "expected_outcome": "keep", "expected_tags": ["cat"]},
    ]
    scenario = SimpleNamespace(
        scenario={"kind": "gold_baseline", "skipped_reason": None, "gold_fingerprint": "g"},
        labels=labels,
        report=_prod_report("s"),
    )
    monkeypatch.setattr(cal_inputs, "_scenarios", lambda *args: {"s": scenario})
    monkeypatch.setattr(
        cal_inputs,
        "_read_files",
        lambda *args: [
            {"source_id": "s", "relative_path": path, "folder": folder, "content_id": "c1", "status": "ok"}
            for path, folder in [("a/1.jpg", "dogs"), ("z/2.jpg", "cats")]
        ],
    )
    score = {**score_row("c1"), "own_concept_ids": [0 if first_outcome else 1]}
    monkeypatch.setattr(cal_inputs, "_s3_tables", lambda *args: (concept_rows(), [score], [], 2, "emb"))
    data = cal_inputs.load_cal_inputs(
        None, _Config(), Path("."), ["s"], cal_settings(vlm=False), router=True, vlm=False, production=True
    )
    assert data.info["calibration"]["truth"]["s"]["images"] == 1
    assert data.info["calibration"]["truth"]["s"].get("conflicting_labels", 0) == 0
    assert data.folders[("s", "c1")] == ("dogs" if first_outcome else "cats")


@pytest.mark.parametrize("path", ["router", "vlm"])
def test_production_pairs_select_usable_occurrence(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    from types import SimpleNamespace

    from test_fit_cal_fits import concept_rows, score_row

    from curation.fit import cal_inputs
    from curation.vlm.settings import VlmSettings

    _loaded(monkeypatch)
    labels = [
        {
            **_gold("a/1.jpg"),
            "known_present_tags": ["cat"],
            "expected_tags": ["cat"],
            "expected_outcome": "keep",
        },
        {
            **_gold("z/2.jpg"),
            "known_present_tags": ["cat"],
            "expected_tags": ["cat"],
            "expected_outcome": "keep",
        },
    ]
    scenario = SimpleNamespace(
        scenario={"kind": "gold_baseline", "skipped_reason": None, "gold_fingerprint": "g"},
        labels=labels,
        report=_prod_report("s"),
    )
    files = [
        {"source_id": "s", "relative_path": rel, "folder": folder, "content_id": "c1", "status": "ok"}
        for rel, folder in [("a/1.jpg", "dogs"), ("z/2.jpg", "cats")]
    ]
    monkeypatch.setattr(cal_inputs, "_scenarios", lambda *args: {"s": scenario})
    monkeypatch.setattr(cal_inputs, "_read_files", lambda *args: files)
    score = {**score_row("c1"), "own_concept_ids": [1]}
    monkeypatch.setattr(cal_inputs, "_s3_tables", lambda *args: (concept_rows(), [score], [], 2, "emb"))
    roles = {
        n: SimpleNamespace(prompt_id=p, mode="structured_answer", backend="main")
        for n, p in [("scorer", "p-scorer"), ("keyword_scorer", "p-keyword")]
    }
    backend = SimpleNamespace(model_revision=None, provider="openai_compatible", logprobs="supported")
    fake = SimpleNamespace(roles=roles, backends={"main": backend}, image_max_side=1024)
    monkeypatch.setattr(VlmSettings, "from_config", classmethod(lambda cls, *a, **k: fake))
    monkeypatch.setattr("curation.vlm.stage.request_identity", lambda *args: "id")
    monkeypatch.setattr(cal_inputs, "_check_request", lambda *args: None)
    monkeypatch.setattr(
        cal_inputs,
        "_vlm_calls",
        lambda *args: [_vlm_call(concept_ordinal=1, concept_folder="cats", relative_path="z/2.jpg")],
    )
    data = cal_inputs.load_cal_inputs(
        None,
        _Config(),
        Path("."),
        ["s"],
        cal_settings(vlm=path == "vlm"),
        router=path == "router",
        vlm=path == "vlm",
        production=True,
    )
    rows = data.pairs if path == "router" else data.vlm
    assert rows and rows[0].label is True
    assert data.folders[("s", "c1")] == "cats"


def _kw_labels(model: str = "sonnet", source: str = "s") -> Any:
    from curation.ground_truth.keyword_agent_labels import KeywordLabels

    # the family a real label stores (import writes the profile's name for the model, here the model id itself)
    judge = {
        "agent": "A",
        "model": model,
        "family": model,
        "effort": "low",
        "prompt_id": "p",
        "prompt_hash": "h",
    }
    rows = [
        {**lrow("dogs/1.jpg", "dog", source=source), "keyword_index": 0, "judges": [judge]},
        {**lrow("dogs/1.jpg", "puppy", "not_visible", source=source), "keyword_index": 1, "judges": [judge]},
    ]
    record = {
        "min_judges": 1,
        "judges": [judge],
        "labels_by_value": {"visible": 1, "not_visible": 1},
        "excluded": {},
        "input_digest": "sha256:x",
    }
    return KeywordLabels("kr", rows, [], record)


@pytest.mark.parametrize("variant", ["representative", "duplicate", "both", "excluded"])
def test_production_keyword_duplicate_occurrences_are_skipped(
    monkeypatch: pytest.MonkeyPatch, variant: str
) -> None:
    from types import SimpleNamespace

    from test_fit_cal_fits import concept_rows, score_row

    from curation.fit import cal_inputs
    from curation.ground_truth.keyword_agent_labels import KeywordLabels

    _loaded(monkeypatch)
    labels = [
        {**_gold(path), "known_present_tags": [tag], "expected_tags": [tag], "expected_outcome": "keep"}
        for path, tag in [("dogs/1.jpg", "dog"), ("cats/2.jpg", "cat")]
    ]
    sc = SimpleNamespace(
        scenario={"kind": "gold_baseline", "skipped_reason": None, "gold_fingerprint": "g"},
        labels=labels,
        report=_prod_report("s"),
    )
    files = [
        {"source_id": "s", "relative_path": path, "folder": folder, "content_id": "c1", "status": "ok"}
        for path, folder in [("dogs/1.jpg", "dogs"), ("cats/2.jpg", "cats")]
    ]
    monkeypatch.setattr(cal_inputs, "_scenarios", lambda *args: {"s": sc})
    monkeypatch.setattr(cal_inputs, "_read_files", lambda *args: files)
    score = {
        **score_row("c1"),
        "own_concept_ids": [0, 1],
        "own_rank": [1, 1],
        "own_z": [3.0, 3.0],
        "own_margin": [0.2, 0.2],
        "proto_cos_own": [None, None],
    }
    monkeypatch.setattr(cal_inputs, "_s3_tables", lambda *args: (concept_rows(), [score], [], 2, "emb"))
    base = _kw_labels()
    judge = base.labels[0]["judges"]
    dog = {**lrow("dogs/1.jpg", "dog"), "keyword_index": 0, "judges": judge}
    cat = {**lrow("cats/2.jpg", "cat"), "keyword_index": 0, "judges": judge}
    rows = {"representative": [cat], "duplicate": [dog], "both": [dog, cat], "excluded": []}[variant]
    excluded = [dog] if variant == "excluded" else []
    record = {**base.record, "labels_by_value": {"visible": len(rows)}}
    data = cal_inputs.load_cal_inputs(
        None,
        _Config(),
        Path("."),
        ["s"],
        cal_settings(vlm=False),
        router=True,
        vlm=False,
        keyword_labels=KeywordLabels("kr", rows, excluded, record),
        production=True,
    )
    counts = data.info["calibration"]["router_pairs"]["s"]
    assert counts.get("keyword_duplicate_excluded", 0) == (0 if variant == "representative" else 1)


def test_production_sole_null_outcome_is_not_a_duplicate(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from curation.fit import cal_inputs
    from curation.ground_truth.keyword_agent_labels import KeywordLabels

    _loaded(monkeypatch)
    label = {**_gold("dogs/1.jpg"), "expected_outcome": None}
    monkeypatch.setattr(
        cal_inputs,
        "_scenarios",
        lambda *args: {
            "s": SimpleNamespace(
                scenario={"kind": "gold_baseline", "skipped_reason": None, "gold_fingerprint": "g"},
                labels=[label],
                report=_prod_report("s"),
            )
        },
    )
    base = _kw_labels()
    labels = KeywordLabels(base.run_id, [base.labels[0]], [], base.record)
    data = cal_inputs.load_cal_inputs(
        None,
        _Config(),
        Path("."),
        ["s"],
        cal_settings(vlm=False),
        router=True,
        vlm=False,
        keyword_labels=labels,
        production=True,
    )
    counts = data.info["calibration"]["truth"]["s"]
    assert counts.get("duplicate_excluded", 0) == 0
    assert counts["unknown_or_partial"] == 1
    keyword_counts = data.info["calibration"]["router_pairs"]["s"]
    assert keyword_counts["keyword_without_gold_truth"] == 1
    assert "keyword_duplicate_excluded" not in keyword_counts


def test_production_vlm_counts_exclude_nonrepresentative_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from test_fit_cal_fits import concept_rows, score_row

    from curation.fit import cal_inputs
    from curation.vlm.settings import VlmSettings

    _loaded(monkeypatch)
    labels = [
        {**_gold(path), "known_present_tags": [tag], "expected_tags": [tag], "expected_outcome": "keep"}
        for path, tag in [("dogs/1.jpg", "dog"), ("cats/2.jpg", "cat")]
    ]
    sc = SimpleNamespace(
        scenario={"kind": "gold_baseline", "skipped_reason": None, "gold_fingerprint": "g"},
        labels=labels,
        report=_prod_report("s"),
    )
    files = [
        {"source_id": "s", "relative_path": path, "folder": folder, "content_id": "c1", "status": "ok"}
        for path, folder in [("dogs/1.jpg", "dogs"), ("cats/2.jpg", "cats")]
    ]
    monkeypatch.setattr(cal_inputs, "_scenarios", lambda *args: {"s": sc})
    monkeypatch.setattr(cal_inputs, "_read_files", lambda *args: files)
    monkeypatch.setattr(
        cal_inputs, "_s3_tables", lambda *args: (concept_rows(), [score_row("c1")], [], 2, "emb")
    )
    roles = {
        n: SimpleNamespace(prompt_id=p, mode="structured_answer", backend="main")
        for n, p in [("scorer", "p-scorer"), ("keyword_scorer", "p-keyword")]
    }
    backend = SimpleNamespace(model_revision=None, provider="openai_compatible", logprobs="supported")
    monkeypatch.setattr(
        VlmSettings,
        "from_config",
        classmethod(
            lambda cls, *a, **k: SimpleNamespace(roles=roles, backends={"main": backend}, image_max_side=1024)
        ),
    )
    monkeypatch.setattr("curation.vlm.stage.request_identity", lambda *args: "id")
    monkeypatch.setattr(cal_inputs, "_check_request", lambda *args: None)
    calls = [
        _vlm_call(concept_ordinal=1, concept_folder="cats", relative_path="cats/2.jpg"),
        _vlm_call(call_id="dup-noraw", raw_p_present=None),
        _vlm_call(call_id="dup-unknown", concept_ordinal=0),
        _vlm_call(call_id="dup-missing", concept_ordinal=9),
    ]
    monkeypatch.setattr(cal_inputs, "_vlm_calls", lambda *args: calls)
    data = cal_inputs.load_cal_inputs(
        None, _Config(), Path("."), ["s"], cal_settings(vlm=True), router=False, vlm=True, production=True
    )
    counts = data.info["calibration"]["vlm_rows"]["per_run_rows"]["main"]
    assert counts["rows"] == 1 and counts["duplicate_excluded"] == 3
    assert all(key not in counts for key in ("no_raw_probability", "unknown_or_partial", "without_label"))
    assert all(value != 0 for value in counts.values())


class _Config:
    # decision 190: a family is only what the map says; each model of these tests is mapped to itself
    values: dict[str, Any] = {
        "ground_truth": {"silver": {"families": {m: m for m in ("sonnet", "emb", "emb-1", "judge", "m")}}}
    }


def _load(keyword_labels: Any) -> Any:
    from curation.fit.cal_inputs import load_cal_inputs

    return load_cal_inputs(
        None,
        _Config(),
        Path("."),
        ["s"],
        cal_settings(vlm=False),
        router=True,
        vlm=False,
        keyword_labels=keyword_labels,
    )


def test_concept_join_refuses_stale_identity_and_same_family(monkeypatch: pytest.MonkeyPatch) -> None:
    from curation.fit import cal_inputs, inputs
    from curation.fit.pairs import concept_key_of
    from curation.ground_truth.errors import SilverError

    _loaded(monkeypatch)
    monkeypatch.setattr(inputs, "_read_files", vars(cal_inputs)["_read_files"])
    monkeypatch.setattr(inputs, "one_build", vars(cal_inputs)["one_build"])
    original = cal_inputs._s3_tables

    def with_candidate(*args: Any) -> Any:
        concepts, scores, keywords, count, model = original(*args)
        return (
            [*concepts, {"concept_ordinal": 1, "folder": "cats", "keywords": ["cat"], "model_id": "emb"}],
            scores,
            keywords,
            count,
            model,
        )

    monkeypatch.setattr(cal_inputs, "_s3_tables", with_candidate)
    row = {
        "content_id": "c1",
        "source_id": "s",
        "relative_path": "dogs/1.jpg",
        "split": "dev",
        "concept_key": concept_key_of(["cat"], None, 0),
        "role": "candidate",
        "value": True,
    }
    record = {"judges": [{"agent": "A", "model": "judge", "family": "judge"}]}

    def load(rows: Any, info: Any, config: Any = None) -> Any:
        return cal_inputs.load_cal_inputs(
            None,
            config or _Config(),
            Path("."),
            ["s"],
            cal_settings(vlm=False),
            router=True,
            vlm=False,
            concept_labels=(rows, info),
        )

    assert load([row], record).info["concept_labels"] == record
    with pytest.raises(SilverError, match="active build"):
        load([{**row, "content_id": "stale"}], record)
    with pytest.raises(FitInputError, match="R-007"):
        load([row], {"judges": [{"agent": "A", "model": "emb", "family": "emb"}]})
    with pytest.raises(
        SilverError, match="recorded with family 'judge-old'"
    ):  # stored family differs from the map's
        load([row], {"judges": [{"agent": "A", "model": "judge", "family": "judge-old"}]})
    # decision 235: a judge model with no entry is its own family (warned once), so it is not the scorer's
    assert load([row], {"judges": [{"agent": "A", "model": "unmapped", "family": "unmapped"}]}).info[
        "concept_labels"
    ]

    # decision 190, fix round 1: a legacy label (stored under `{}`: the family is the model id itself) is compared by the
    # recomputed family. The map now puts judge and scorer in one family `F`: the stored `judge` must not hide the clash.
    class _Joined(_Config):
        values: dict[str, Any] = {"ground_truth": {"silver": {"families": {"judge": "F", "emb": "F"}}}}

    legacy = {"judges": [{"agent": "A", "model": "judge", "family": "judge"}]}
    with pytest.raises(FitInputError, match="matches the scorer"):
        load([row], legacy, _Joined())

    # the same legacy label with a map that keeps the judge apart from the scorer is accepted (stored column ignored)
    class _Apart(_Config):
        values: dict[str, Any] = {"ground_truth": {"silver": {"families": {"judge": "F", "emb": "G"}}}}

    assert load([row], legacy, _Apart()).info["concept_labels"] == legacy


def test_the_load_path_joins_the_labels_and_records_who_judged_and_what_was_counted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _loaded(monkeypatch)
    data = _load(_kw_labels())
    roles = {(p.keyword_index, p.role, p.label, p.features[2]) for p in data.pairs or []}
    assert roles == {(0, KIND_KEYWORD_OWN_AGENT, True, 1.0), (1, KIND_KEYWORD_OWN_AGENT, False, 1.0)}
    kw = data.info["keyword_labels"]
    assert (kw["run_id"], kw["labels"], kw["min_judges"], kw["cross_concept_rows"]) == ("kr", 2, 1, "keep")
    assert data.info["calibration"]["router_pairs"]["s"]["keyword_labelled_images"] == 1
    plain = _load(None)
    assert {p.role for p in plain.pairs or []} == {KIND_KEYWORD} and "keyword_labels" not in plain.info


def test_the_load_path_refuses_labels_of_an_unfitted_source_and_a_judge_of_the_scorers_family(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from curation.ground_truth.errors import SameFamilyError, SilverError

    _loaded(monkeypatch)
    with pytest.raises(FitInputError, match="not among the scenarios being fitted"):
        _load(_kw_labels(source="other"))
    with pytest.raises(SameFamilyError, match="R-007"):
        _load(_kw_labels(model="emb"))  # the S3 embedding model id is the scorer under test
    # decision 190: the family is recomputed from the model id; a stored family is never trusted, whichever way it differs
    stored = _kw_labels(model="sonnet")
    for r in stored.labels:
        r["judges"] = [{**j, "family": "emb"} for j in r["judges"]]
    with pytest.raises(SilverError, match="recorded with family 'emb'") as excinfo:
        _load(stored)  # the stored family `emb` is the scorer's although the profile maps `sonnet` to itself
    assert not isinstance(excinfo.value, SameFamilyError) and "'sonnet'" in str(excinfo.value)
    for r in stored.labels:
        r["judges"] = [{**j, "family": "other"} for j in r["judges"]]
    with pytest.raises(SilverError, match="import the judgments again"):
        _load(stored)  # a stored family the profile does not give the model today is refused as stale
    assert _load(
        _kw_labels(model="unmapped-judge")
    )  # an id with no entry is its own family (decision 235), not refused


def test_the_router_job_digest_binds_the_keyword_labels_so_another_run_recomputes(project: Path) -> None:
    from cal_helpers import router_world

    from curation.fit.cal_inputs import CalData
    from curation.fit.inputs import FitInputs
    from curation.fit.run import run_experiments
    from fit_helpers import fit_open_store, fit_settings

    store = fit_open_store(project)
    s = cal_settings(vlm=False)

    def inputs(run: str | None) -> FitInputs:
        info: dict[str, Any] = dict(INFO)
        if run is not None:
            info["keyword_labels"] = {"run_id": run, "input_digest": run}
        return FitInputs(None, None, None, info, cal=CalData(pairs=router_world(), info={}))

    try:
        assert run_experiments(store, fit_settings(), inputs("a"), cal_settings=s)[1] == []
        assert run_experiments(store, fit_settings(), inputs("a"), cal_settings=s)[1] == ["router"]
        assert run_experiments(store, fit_settings(), inputs("b"), cal_settings=s)[1] == []
    finally:
        store.close("run-1")


def _vlm_call(**over: Any) -> dict[str, Any]:
    return {
        "call_id": "k1",
        "source_id": "s",
        "content_id": "c1",
        "request_kind": "own",
        "concept_source_id": "s",
        "concept_ordinal": 0,
        "concept_folder": "dogs",
        "relative_path": "dogs/1.jpg",
        "keyword_index": None,
        "prompt_id": "p-scorer",
        "scoring_mode": "structured_answer",
        "provider": "prov",
        "model_id": "m",
        "raw_p_present": 0.8,
        "p_present": None,
        "ask_key": "ak-1",
        **over,
    }


def _load_vlm(
    monkeypatch: pytest.MonkeyPatch,
    calls: list[dict[str, Any]],
    mode: str,
    *,
    by_set: dict[str | None, list[dict[str, Any]]] | None = None,
    runs: list[dict[str, Any]] | None = None,
    asked: list[tuple[str, str | None]] | None = None,
    run_id: str | None = None,
    store: Any = None,
    settings: Any = None,
) -> Any:
    """The VLM branch of `load_cal_inputs` over `_loaded` and stored calls (the profile's roles are TEST DOUBLES).
    `by_set` gives each chunk set its own stored calls (T-VLMFITID) and `asked` records (run id, chunk set) per read;
    `store` and `settings` default to none and the plain VLM settings (T-KWREFIT F2: a real store holds a named table)."""
    import types

    from curation.fit import cal_inputs
    from curation.vlm.settings import VlmSettings

    _loaded(monkeypatch)
    roles = {
        "scorer": types.SimpleNamespace(prompt_id="p-scorer", mode=mode, backend="main"),
        "keyword_scorer": types.SimpleNamespace(prompt_id="p-keyword", mode=mode, backend="main"),
    }
    # fix round 1: the loader reads the backend's provider and logprobs support (`expected_modes_of`, F4)
    backend = types.SimpleNamespace(model_revision=None, provider="openai_compatible", logprobs="supported")
    fake = types.SimpleNamespace(roles=roles, backends={"main": backend}, image_max_side=1024)
    monkeypatch.setattr(VlmSettings, "from_config", classmethod(lambda cls, *a, **k: fake))
    # F2: the request identity of the double settings; the per-chunk check itself is tested in tests/vlm/test_vlmcal_fix1.py
    monkeypatch.setattr(
        "curation.vlm.stage.request_identity", lambda v: "sha256:req" if v is fake else "other"
    )
    checked: list[tuple[str, str | None]] = []

    def stored(store: Any, run_id: str = "main", chunk_set: str | None = None) -> list[dict[str, Any]]:
        if asked is not None:
            asked.append((run_id, chunk_set))
        return calls if by_set is None else by_set[chunk_set]

    def check(store: Any, run_id: str, chunk_set: str | None, request: str) -> None:
        assert request == "sha256:req"
        checked.append((run_id, chunk_set))

    monkeypatch.setattr(cal_inputs, "_vlm_calls", stored)
    monkeypatch.setattr(cal_inputs, "_check_request", check)
    if settings is None:
        settings = cal_settings(vlm=True, **({"fit.vlm_runs": runs} if runs is not None else {}))
    data = cal_inputs.load_cal_inputs(
        store, _Config(), Path("."), ["s"], settings, router=False, vlm=True, run_id=run_id
    )
    want = [(r["id"], r["chunk_set"]) for r in runs] if runs is not None else None
    assert want is None or checked == want  # every run read is checked against the request identity
    assert checked  # the default run is checked too
    return data


def test_gold_vlm_rejects_first_run_before_reading_unreadable_second(monkeypatch: pytest.MonkeyPatch) -> None:
    runs = [
        {"id": "first", "data_root": None, "chunk_set": "a"},
        {"id": "second", "data_root": None, "chunk_set": "b"},
    ]
    asked: list[tuple[str, str | None]] = []
    with pytest.raises(FitInputError, match="first-run"):
        _load_vlm(
            monkeypatch,
            [],
            "structured_answer",
            runs=runs,
            by_set={"a": [_vlm_call(call_id="first-run", p_present=0.4)]},
            asked=asked,
        )
    assert asked == [("first", "a")]


class _ChunkStore:
    """TEST DOUBLE: a data root whose only S7 state is chunk 0, recorded under the request identity `request`."""

    def __init__(self, request: str) -> None:
        self.request = request

    def read_state(self, stage: str, shard: str) -> Any:
        import types

        from curation.vlm.chunk_sets import chunk_shard_id

        # the hash part name of `vlm.stage_calibration.PART_REQUEST` (a literal so this test also runs on the base commit)
        if shard != chunk_shard_id(None, 0):
            return None
        return types.SimpleNamespace(parts=lambda: {"request": self.request})


@pytest.mark.parametrize("recorded", ["sha256:asked-under-rev-A", "sha256:profile"])
def test_the_loader_never_keys_answers_asked_under_another_request_identity(
    monkeypatch: pytest.MonkeyPatch, recorded: str
) -> None:
    """Fix round 1 (F2, the Codex `fit_identity.py` probe through the loader): the key takes the revision and image size
    from the profile, so a chunk asked under another request identity would be relabelled as this profile's; the loader
    refuses it and keys a chunk of the profile's own identity. Base 1929d4d6 keys both (red); stores and settings are
    TEST DOUBLES."""
    import types

    from curation.fit import cal_inputs
    from curation.vlm.settings import VlmSettings

    _loaded(monkeypatch)
    role = {"mode": "structured_answer", "backend": "main"}
    roles = {
        "scorer": types.SimpleNamespace(prompt_id="p-scorer", **role),
        "keyword_scorer": types.SimpleNamespace(prompt_id="p-keyword", **role),
    }
    backend = types.SimpleNamespace(
        model_revision="rev-B", provider="openai_compatible", logprobs="supported"
    )
    fake = types.SimpleNamespace(roles=roles, backends={"main": backend}, image_max_side=1024)
    monkeypatch.setattr(VlmSettings, "from_config", classmethod(lambda cls, *a, **k: fake))
    # the profile's request identity (raising=False: the base commit has no such function and never asks for it)
    monkeypatch.setattr(
        "curation.vlm.stage.request_identity",
        lambda v: "sha256:profile" if v is fake else "other",
        raising=False,
    )
    monkeypatch.setattr(cal_inputs, "_vlm_calls", lambda store, run_id="main", chunk_set=None: [_vlm_call()])

    def load() -> Any:
        return cal_inputs.load_cal_inputs(
            _ChunkStore(recorded), _Config(), Path("."), ["s"], cal_settings(vlm=True), router=False, vlm=True
        )

    if recorded == "sha256:profile":
        data = load()
        # the profile's own identity: keyed as asked
        assert len(data.vlm) == 1 and data.vlm[0].key[3] == "rev-B"
        return
    with pytest.raises(FitInputError, match=r"asked-under-rev-A.*relabel those answers"):
        load()


def test_an_entry_with_another_data_root_is_read_there_under_its_own_chunk_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-VLMFITP3 (F3): the other-data-root branch of `load_cal_inputs` passes the entry's chunk set too. Before, only the
    profile-root branch was tested, so an entry `{data_root: <other>, chunk_set: "sc-x"}` could silently read the unnamed `vlm/N`
    layout of the other root (reviewer mutant x3). The stores and stored calls are TEST DOUBLES."""
    import types

    from curation.fit import cal_inputs

    opened: list[tuple[str, str]] = []
    closed: list[bool] = []

    def fake_open(store: Any, config: Any, root: Path, data_root: str, run_id: str) -> Any:
        opened.append((data_root, run_id))
        return types.SimpleNamespace(close=lambda: closed.append(True))

    monkeypatch.setattr(cal_inputs, "_open_run_store", fake_open)
    by_set: dict[str | None, list[dict[str, Any]]] = {
        "sc-main": [_vlm_call()],
        "sc-x": [_vlm_call(call_id="k2")],
    }
    runs: list[dict[str, Any]] = [
        {"id": "main", "data_root": None, "chunk_set": "sc-main"},
        {"id": "other", "data_root": "other-root", "chunk_set": "sc-x"},
    ]
    asked: list[tuple[str, str | None]] = []
    data = _load_vlm(
        monkeypatch, [], "structured_answer", by_set=by_set, runs=runs, asked=asked, run_id="fit-run"
    )
    assert asked == [
        ("main", "sc-main"),
        ("other", "sc-x"),
    ]  # a mutant that drops the set reads (other, None)
    assert opened == [("other-root", "fit-run")] and closed == [True]
    assert len(data.vlm) == 1  # the same question in both runs, counted once
    assert data.info["calibration"]["vlm_rows"]["runs"]["other"]["duplicate_of_an_earlier_run"] == 1


def test_the_loader_reads_each_listed_chunk_set_and_pools_one_answer_once_per_kind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-VLMFITID: three runs of one data root, one chunk set each (`fit.vlm_runs[].chunk_set`). The loader reads every
    entry under its own set and the merge counts the answer that set a asked as `own` and set b as `candidate` once per kind,
    whatever the order of the entries (the stored calls are TEST DOUBLES)."""
    by_set: dict[str | None, list[dict[str, Any]]] = {
        "sc-a": [_vlm_call()],
        "sc-b": [
            _vlm_call(call_id="k2", request_kind="candidate")
        ],  # same ask_key, same content: another kind
        "sc-c": [_vlm_call(call_id="k3")],  # the same own question again: a repeat
    }
    for order in (["sc-a", "sc-b", "sc-c"], ["sc-c", "sc-b", "sc-a"]):
        asked: list[tuple[str, str | None]] = []
        runs = [{"id": f"run-{n}", "data_root": None, "chunk_set": n} for n in order]
        data = _load_vlm(monkeypatch, [], "structured_answer", by_set=by_set, runs=runs, asked=asked)
        assert asked == [(f"run-{n}", n) for n in order]  # each entry is read under its own set
        assert sorted(r.kind for r in data.vlm) == ["candidate", "own"]
        merged = data.info["calibration"]["vlm_rows"]["runs"]
        assert (
            sum(s["kept"] for s in merged.values()) == 2
            and sum(s["kept_as_another_kind"] for s in merged.values()) == 1
        )
        assert sum(s["duplicate_of_an_earlier_run"] for s in merged.values()) == 1


def test_the_loader_follows_the_scoring_mode_the_answers_were_stored_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scoring-mode note (T-VLMKINDS review): a role configured `score_first_token` whose answers are all
    `structured_answer` (the client's fallback) is fitted on the stored mode, and the report says so; a role whose rows hold
    the configured mode is left alone."""
    data = _load_vlm(monkeypatch, [_vlm_call()], "score_first_token")
    assert len(data.vlm) == 1 and data.vlm[0].key[0] == "structured_answer"
    # only the role that has answers follows them; a role with no row keeps what the profile says
    assert {n: r.mode for n, r in data.roles.items()} == {
        "scorer": "structured_answer",
        "keyword_scorer": "score_first_token",
    }
    assert data.info["calibration"]["vlm_mode_follows_answers"] == {
        "scorer": {"configured": "score_first_token", "stored": "structured_answer"}
    }
    assert data.info["calibration"]["vlm_roles"]["scorer"]["mode"] == "structured_answer"
    same = _load_vlm(monkeypatch, [_vlm_call()], "structured_answer")
    assert same.info["calibration"]["vlm_mode_follows_answers"] == {}
    assert same.roles["scorer"].mode == "structured_answer"
