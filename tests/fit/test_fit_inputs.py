"""Joins of the answer key with stage rows (pure builders) and the refusals of `load_inputs` that name a stage.

The stage rows are labelled doubles (no stage ran). The scenario id is the input source id: labels join `files` rows on
`(scenario_id, relative_path)` (ground_truth/tables.py: the pilot profile names the source after the scenario id).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from curation.fit import FitInputError
from curation.fit import inputs as fit_inputs
from curation.fit.inputs import (
    ScenarioRows,
    dup_data,
    files_by_occurrence,
    folder_items,
    gold_images,
    load_inputs,
)
from curation.ground_truth import LoadedScenario
from fit_helpers import fit_audit, fit_file, fit_label, fit_open_store

SC = "sc-1111111111111111"


# ---- gold images -------------------------------------------------------------------------------------------------
def test_gold_images_preserves_duplicate_occurrences() -> None:
    labels = [fit_label(SC, "b.jpg"), fit_label(SC, "a.jpg")]
    files = [fit_file(SC, "b.jpg", content="same", size=100), fit_file(SC, "a.jpg", content="same", size=100)]
    images, counts = gold_images(labels, files)
    assert len(images) == 2
    assert counts == {"kept_gold_images": 2, "not_decoded_excluded": 0}
    assert gold_images(list(reversed(labels)), files) == (images, counts)


@pytest.mark.parametrize(
    "ineligible", [{"certainty": "gold_partial"}, {"annotator": "agent"}, {"outcome": None}]
)
def test_technical_representative_selects_eligible_keep(ineligible: dict[str, Any]) -> None:
    labels = [fit_label(SC, "a.jpg", **ineligible), fit_label(SC, "b.jpg")]
    files = [fit_file(SC, "a.jpg", content="same"), fit_file(SC, "b.jpg", content="same")]
    scenarios = [ScenarioRows(SC, "gold_baseline", labels, files)]
    reps = fit_inputs.production_representatives(scenarios, eligible=fit_inputs.technical_eligible)
    assert reps == {"same": (SC, "b.jpg")}
    assert len(gold_images(labels, files, representatives=reps)[0]) == 1


def test_production_representatives_use_one_stable_occurrence_across_sources() -> None:
    scenarios = [
        ScenarioRows(
            "b", "gold_baseline", [fit_label("b", "z.jpg")], [fit_file("b", "z.jpg", content="same")]
        ),
        ScenarioRows(
            "a", "gold_baseline", [fit_label("a", "x.jpg")], [fit_file("a", "x.jpg", content="same")]
        ),
    ]
    assert fit_inputs.production_representatives(scenarios) == {"same": ("a", "x.jpg")}
    assert fit_inputs.production_representatives(list(reversed(scenarios))) == {"same": ("a", "x.jpg")}


def test_production_technical_fit_does_not_promote_nonrepresentative_keep() -> None:
    labels = [fit_label(SC, "b.jpg"), fit_label(SC, "a.jpg", outcome="reject")]
    files = [fit_file(SC, "b.jpg", content="same"), fit_file(SC, "a.jpg", content="same")]
    images, counts = gold_images(labels, files, representatives={"same": (SC, "a.jpg")})
    assert not images
    assert counts["duplicate_excluded"] == 1


def test_gold_images_keep_only_kept_user_labelled_gold_that_decoded() -> None:
    labels = [
        fit_label(SC, "a.jpg"),
        fit_label(SC, "b.jpg", split="test"),
        fit_label(SC, "dup.jpg", outcome=None),  # an exact duplicate: gold supports no outcome
        fit_label(SC, "side.json", outcome="non_image"),
        fit_label(SC, "bad.jpg"),  # S0 could not decode it: a hard technical reason
        fit_label(SC, "silver.jpg", tier="silver", annotator="agent"),
        fit_label(SC, "built.jpg", annotator="builder"),  # R-007: only the user's labels are gold
        fit_label(SC, "copy.jpg", certainty="construction_only"),
    ]
    files = [
        fit_file(SC, "a.jpg", width=640, height=480, size=111),
        fit_file(SC, "b.jpg", width=100, height=500, size=222),
        fit_file(SC, "bad.jpg", status="corrupt", width=None, height=None, size=5),
    ]
    got, counts = gold_images(labels, files)
    assert [(g.split, g.min_side, g.size_bytes) for g in got] == [("dev", 480, 111), ("test", 100, 222)]
    assert got[1].aspect == 5.0 and got[0].aspect == pytest.approx(640 / 480)
    assert counts == {"kept_gold_images": 2, "not_decoded_excluded": 1}


def test_a_label_without_a_files_row_names_stage_s0() -> None:
    with pytest.raises(FitInputError, match=r"S0 `files` has no row for \('sc-1111111111111111', 'a.jpg'\)"):
        gold_images(
            [fit_label(SC, "a.jpg")], [fit_file("other-source", "a.jpg")]
        )  # the source id is the scenario id


def test_an_ok_row_without_sides_is_refused() -> None:
    with pytest.raises(FitInputError, match="no width, height or size"):
        gold_images([fit_label(SC, "a.jpg")], [fit_file(SC, "a.jpg", width=None)])


def test_an_unknown_split_value_is_refused() -> None:
    with pytest.raises(FitInputError, match="split"):
        gold_images([fit_label(SC, "a.jpg", split="train")], [fit_file(SC, "a.jpg")])


def test_files_are_indexed_by_source_and_path() -> None:
    idx = files_by_occurrence([fit_file(SC, "a.jpg"), fit_file("x", "a.jpg")])
    assert set(idx) == {(SC, "a.jpg"), ("x", "a.jpg")}


# ---- folder items ------------------------------------------------------------------------------------------------
CONCEPTS = [
    {"concept_ordinal": 0, "folder": "a"},
    {"concept_ordinal": 1, "folder": "b"},
    {"concept_ordinal": 2, "folder": "c"},
]


def test_production_folder_health_excludes_nonrepresentative_content() -> None:
    labels = [
        fit_label(SC, "a/1.jpg", split_group="ga"),
        fit_label(SC, "b/1.jpg", split_group="gb"),
        fit_label(SC, "b/2.jpg", split_group="gb"),
    ]
    files = [
        fit_file(SC, "a/1.jpg", folder="a", content="same"),
        fit_file(SC, "b/1.jpg", folder="b", content="same"),
        fit_file(SC, "b/2.jpg", folder="b", content="other"),
    ]
    scores = [
        {"content_id": "same", "own_concept_ids": [0, 1], "own_rank": [1, 2]},
        {"content_id": "other", "own_concept_ids": [1], "own_rank": [3]},
    ]
    representatives = {"same": (SC, "a/1.jpg"), "other": (SC, "b/2.jpg")}
    items, counts = folder_items(SC, labels, files, CONCEPTS, scores, representatives=representatives)
    assert {item.folder: item.ranks for item in items} == {"a": (1,), "b": (3,)}
    assert counts["duplicate_excluded"] == 1


def health_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    labels = [
        fit_label(SC, "a/1.jpg", split_group="ga"),
        fit_label(SC, "a/2.jpg", split_group="ga"),
        fit_label(SC, "b/1.jpg", mixed=True, split="test", split_group="gb"),
        fit_label(
            SC, "b/2.jpg", mixed=False, split="test", split_group="gc"
        ),  # one row says mixed, the other not: the folder is mixed; its images carry two groups
        fit_label(SC, "c/1.jpg", split_group="gc"),
        fit_label(SC, "d/1.jpg", split_group="gd"),  # a folder S3 did not make a concept
        fit_label(SC, "a/side.json", outcome="non_image"),
    ]
    files = [
        fit_file(SC, "a/1.jpg", folder="a", content="c1"),
        fit_file(SC, "a/2.jpg", folder="a", content="c2"),
        fit_file(SC, "b/1.jpg", folder="b", content="c3"),
        fit_file(
            SC, "b/2.jpg", folder="b", content="c1"
        ),  # the same bytes as a/1.jpg: one content, two folders
        fit_file(SC, "c/1.jpg", folder="c", content="c4"),
        fit_file(SC, "d/1.jpg", folder="d", content="c5"),
    ]
    files.append({**fit_file(SC, "a/side.json", folder="a"), "content_id": None, "status": "non_image"})
    scores = [
        {"content_id": "c1", "own_concept_ids": [0, 1], "own_rank": [2, 5]},
        {"content_id": "c2", "own_concept_ids": [0], "own_rank": [1]},
        {"content_id": "c3", "own_concept_ids": [1], "own_rank": [9]},
        {
            "content_id": "c2",
            "own_concept_ids": [0],
            "own_rank": [1],
        },  # the same content in a second S2 shard
    ]
    return labels, files, scores


def test_folder_items_carry_ranks_truth_and_split() -> None:
    labels, files, scores = health_rows()
    items, counts = folder_items(SC, labels, files, CONCEPTS, scores)
    by = {i.folder: i for i in items}
    assert (
        by["a"].ranks == (1, 2)
        and by["a"].mixed is False
        and by["a"].split == "dev"
        and by["a"].n_concepts == 3
    )
    assert by["b"].ranks == (5, 9) and by["b"].mixed is True and by["b"].split == "test"
    assert by["a"].groups == ("ga",) and by["b"].groups == (
        "gb",
        "gc",
    )  # the split groups of the folder's images
    assert "c" not in by and "d" not in by  # c has no scores, d has no concept
    assert counts == {"folders": 2, "without_concept": 1, "without_scores": 1}


def test_a_labelled_image_without_a_split_group_is_refused_by_the_health_inputs() -> None:
    labels, files, scores = health_rows()
    labels[0] = fit_label(SC, "a/1.jpg")  # a build that wrote no `split_group`
    with pytest.raises(FitInputError, match="no `split_group`"):
        folder_items(SC, labels, files, CONCEPTS, scores)


def test_a_folder_on_both_split_sides_is_refused() -> None:
    labels = [
        fit_label(SC, "a/1.jpg", split_group="ga"),
        fit_label(SC, "a/2.jpg", split="test", split_group="ga"),
    ]
    files = [
        fit_file(SC, "a/1.jpg", folder="a", content="c1"),
        fit_file(SC, "a/2.jpg", folder="a", content="c2"),
    ]
    with pytest.raises(FitInputError, match="both split sides"):
        folder_items(
            SC, labels, files, CONCEPTS, [{"content_id": "c1", "own_concept_ids": [0], "own_rank": [1]}]
        )


# ---- near duplicates ---------------------------------------------------------------------------------------------
def near_dup_world() -> list[ScenarioRows]:
    nd = [
        fit_label("sc-nd", "o1.png", near_group="g1"),
        fit_label("sc-nd", "o1_c1.png", near_group="g1", certainty="construction_only"),
        fit_label("sc-nd", "o1_c2.png", near_group="g1", certainty="construction_only"),
        fit_label("sc-nd", "o2.png", split="test", near_group="g2"),
        fit_label("sc-nd", "o2_c1.png", split="test", near_group="g2", certainty="construction_only"),
        fit_label("sc-nd", "o3.png", split="test"),
    ]
    nd_files = [
        fit_file("sc-nd", r, content=c)
        for r, c in [
            ("o1.png", "k1"),
            ("o1_c1.png", "k1a"),
            ("o1_c2.png", "k1b"),
            ("o2.png", "k2"),
            ("o2_c1.png", "k2a"),
            ("o3.png", "k3"),
        ]
    ]
    base = [fit_label("sc-b", "o1.png"), fit_label("sc-b", "o2.png", split="test")]
    base_files = [fit_file("sc-b", "o1.png", content="k1"), fit_file("sc-b", "o2.png", content="k2")]
    return [
        ScenarioRows("sc-nd", "near_duplicates", nd, nd_files),
        ScenarioRows("sc-b", "gold_baseline", base, base_files),
    ]


def test_the_semantic_cosine_of_the_audit_rows_reaches_the_pairs_only_when_the_audit_carries_it() -> None:
    """T-CROP (decision 213): `sem_cos` is in the audit only while the crop option is on; a null stays None."""
    plain = [fit_audit("k1", "k1a", 3, 0.95)]
    with_sem = [
        {**fit_audit("k1", "k1a", 3, 0.95), "sem_cos": 0.9},
        {**fit_audit("k1", "k1b", 5, 0.9), "sem_cos": None},
    ]
    off, on = dup_data(near_dup_world(), plain), dup_data(near_dup_world(), with_sem)
    assert off.semantic is False and [p.sem for p in off.pairs] == [None]
    assert on.semantic is True and [p.sem for p in on.pairs] == [0.9, None]


def test_true_pairs_come_from_near_dup_groups_and_every_audit_pair_is_judged() -> None:
    audit = [
        fit_audit("k1", "k1a", 3, 0.95),  # true
        fit_audit("k1a", "k1b", 4, 0.93),  # true: two copies of one original
        fit_audit("k1", "k1b", 5, 0.90),  # true
        fit_audit("k2", "k2a", 2, 0.97),  # true, test
        fit_audit("k1", "k3", 9, 0.70),  # one side dev, one side test: excluded
        fit_audit("k3", "zz", 9, 0.70),  # zz is in no key row: excluded
        fit_audit("k3", "k2", 10, 0.71),  # two labelled test contents that are not a group: a false merge
    ]
    d = dup_data(near_dup_world(), audit)
    assert d.positives == {"dev": 3, "test": 1}
    assert d.contents == {
        "dev": 3,
        "test": 3,
    }  # k1, k1a, k1b / k2, k2a, k3 (k1 and k2 shared with the baseline)
    assert d.excluded == {"cross_split": 1, "unlabelled_content": 1}
    assert d.largest_group == 3
    flags = {(p.a, p.b): p.positive for p in d.pairs}
    assert flags == {
        ("k1", "k1a"): True,
        ("k1a", "k1b"): True,
        ("k1", "k1b"): True,
        ("k2", "k2a"): True,
        ("k3", "k2"): False,
    }
    assert {p.split for p in d.pairs} == {"dev", "test"}


def test_groups_carry_their_split_and_the_cosines_of_the_descriptor_reader() -> None:
    seen: list[tuple[str, ...]] = []

    def cosines(members: Any) -> dict[str, float]:
        seen.append(tuple(members))
        return {m: 0.9 for m in members if m != "k1b"}  # k1b has no usable descriptor

    d = dup_data(near_dup_world(), [], cosines)
    assert [(g.split, g.members, g.cosines) for g in d.groups] == [
        ("dev", ("k1", "k1a", "k1b"), (0.9, 0.9, None)),
        ("test", ("k2", "k2a"), (0.9, 0.9)),
    ]
    assert seen == [("k1", "k1a", "k1b"), ("k2", "k2a")]  # one call per legitimate group, k3 is in none
    assert all(c is None for g in dup_data(near_dup_world(), []).groups for c in g.cosines)  # no reader given


def test_groups_that_share_a_content_across_scenarios_are_one_group() -> None:
    world = near_dup_world()
    more = [
        fit_label("sc-nd2", "o1.png", near_group="g9"),
        fit_label("sc-nd2", "o1_z.png", near_group="g9", certainty="construction_only"),
        fit_label("sc-nd2", "lonely.png", near_group="g8"),  # a group of one content is no group
    ]
    more_files = [
        fit_file("sc-nd2", r, content=c)
        for r, c in [("o1.png", "k1"), ("o1_z.png", "k1z"), ("lonely.png", "k9")]
    ]
    world.append(ScenarioRows("sc-nd2", "near_duplicates", more, more_files))
    d = dup_data(world, [])
    assert [(g.split, g.members) for g in d.groups] == [
        ("dev", ("k1", "k1a", "k1b", "k1z")),  # k1 is the original in both scenarios: S4 sees one node
        ("test", ("k2", "k2a")),
    ]
    assert d.largest_group == 3  # the construction group, not the merged one


def test_a_group_across_split_sides_is_refused() -> None:
    world = near_dup_world()
    moved = [*world[0].labels]
    moved[1] = fit_label("sc-nd", "o1_c1.png", split="test", near_group="g1", certainty="construction_only")
    world[0] = replace(world[0], labels=moved)
    with pytest.raises(FitInputError, match="split"):
        dup_data(world, [])


def test_a_content_on_both_split_sides_is_refused() -> None:
    world = near_dup_world()
    world[1] = replace(
        world[1], labels=[fit_label("sc-b", "o1.png", split="test"), *world[1].labels[1:]]
    )  # k1 is dev in the near-dup scenario
    with pytest.raises(FitInputError, match="both split sides"):
        dup_data(world, [])


# ---- load_inputs ---------------------------------------------------------------------------------------------------
# test-only: the embedding identity the S3 double stands for (T-020b)
TEST_EMBEDDING = {"model": "emb-test", "repository": "repo-test", "revision": "rev-test"}


class NoConfig:
    values: dict[str, Any] = {}


def loaded(
    scenario_id: str,
    kind: str,
    labels: list[dict[str, Any]],
    *,
    skipped: str | None = None,
    fingerprint: str = "fp-1",
    config_hash: str = "cfg-1",
) -> LoadedScenario:
    row = {
        "kind": kind,
        "skipped_reason": skipped,
        "gold_fingerprint": fingerprint,
        "config_hash": config_hash,
        "scenario_id": scenario_id,
    }
    return LoadedScenario(scenario_id, row, labels, [], {})


def test_production_health_selects_occurrence_with_own_score(monkeypatch: pytest.MonkeyPatch) -> None:
    labels = [fit_label(SC, "a/1.jpg", split_group="a"), fit_label(SC, "b/1.jpg", split_group="b")]
    scenario = replace(
        loaded(SC, "gold_baseline", labels),
        report={
            "schema": "production_scenario.v1",
            "snapshot_id": "snap",
            "production_provenance_digests": [],
        },
    )
    files = [
        fit_file(SC, "a/1.jpg", folder="a", content="same"),
        fit_file(SC, "b/1.jpg", folder="b", content="same"),
    ]
    monkeypatch.setattr(fit_inputs, "load_scenario", lambda *args: scenario)
    monkeypatch.setattr(fit_inputs, "_read_files", lambda *args: files)
    monkeypatch.setattr(fit_inputs, "embedding_identity", lambda *args: {})
    monkeypatch.setattr(
        fit_inputs,
        "_read_health_tables",
        lambda *args: (CONCEPTS, [{"content_id": "same", "own_concept_ids": [1], "own_rank": [3]}]),
    )
    result = load_inputs(None, NoConfig(), [SC], families=(fit_inputs.FAMILY_HEALTH,))
    assert [(item.folder, item.ranks) for item in result.folder_items or []] == [("b", (3,))]


def _run_two_builds(
    monkeypatch: pytest.MonkeyPatch, project: Path, kinds: tuple[str, str], split: str = "test", **second: str
) -> None:
    """Two scenarios sharing one content id, on `dev` in the first and on `split` in the second."""
    scenarios = {
        "sc-a": loaded("sc-a", kinds[0], [fit_label("sc-a", "x/1.jpg", split="dev", split_group="gx")]),
        "sc-b": loaded(
            "sc-b", kinds[1], [fit_label("sc-b", "x/1.jpg", split=split, split_group="gx")], **second
        ),
    }
    monkeypatch.setattr(fit_inputs, "load_scenario", lambda store, sid: scenarios[sid])
    monkeypatch.setattr(
        fit_inputs, "_read_files", lambda store, sid: [fit_file(sid, "x/1.jpg", folder="x", content="c1")]
    )
    monkeypatch.setattr(fit_inputs, "embedding_identity", lambda config: dict(TEST_EMBEDDING))
    monkeypatch.setattr(
        fit_inputs,
        "_read_health_tables",
        lambda store, config, sid: (
            [{"concept_ordinal": 0, "folder": "x"}],
            [{"content_id": "c1", "own_concept_ids": [0], "own_rank": [1]}],
        ),
    )
    store = fit_open_store(project)
    try:
        load_inputs(store, NoConfig(), ["sc-a", "sc-b"])
    finally:
        store.close("run-1")


@pytest.mark.parametrize(
    "kinds",
    [
        ("gold_baseline", "gold_baseline"),  # technical and health fits
        ("gold_baseline", "merged_folders"),  # health fit
        ("near_duplicates", "gold_baseline"),  # duplicate fit
    ],
)
def test_scenarios_of_two_builds_are_refused_for_every_fit_kind(
    monkeypatch: pytest.MonkeyPatch, project: Path, kinds: tuple[str, str]
) -> None:
    with pytest.raises(FitInputError, match="different ground-truth builds"):
        _run_two_builds(monkeypatch, project, kinds, fingerprint="fp-2", config_hash="cfg-2")


@pytest.mark.parametrize("kinds", [("gold_baseline", "gold_baseline"), ("gold_baseline", "merged_folders")])
def test_one_content_on_both_split_sides_is_refused_even_when_the_build_fields_agree(
    monkeypatch: pytest.MonkeyPatch, project: Path, kinds: tuple[str, str]
) -> None:
    with pytest.raises(FitInputError, match="both split sides"):
        _run_two_builds(monkeypatch, project, kinds)


def test_a_different_gold_fingerprint_alone_marks_another_build(
    monkeypatch: pytest.MonkeyPatch, project: Path
) -> None:
    with pytest.raises(FitInputError, match="gold fingerprints differ"):
        _run_two_builds(monkeypatch, project, ("gold_baseline", "merged_folders"), "dev", fingerprint="fp-2")


def test_a_different_config_hash_alone_is_no_reason_to_refuse(
    monkeypatch: pytest.MonkeyPatch, project: Path
) -> None:
    # review N1: one scenario's block was edited and only it was rebuilt; the splits still agree (the same content on
    # `dev` in both), so the fit runs
    _run_two_builds(monkeypatch, project, ("gold_baseline", "merged_folders"), "dev", config_hash="cfg-2")


@pytest.mark.parametrize("kinds", [("gold_baseline", "gold_baseline"), ("gold_baseline", "merged_folders")])
def test_scenarios_of_two_configs_that_split_one_content_both_ways_are_still_refused(
    monkeypatch: pytest.MonkeyPatch, project: Path, kinds: tuple[str, str]
) -> None:
    # the guard the config-hash comparison stood for: another seed or split setting moved a content to the other side;
    # the config hashes differ here and only `content_splits` can (and does) refuse it
    with pytest.raises(FitInputError, match="both split sides"):
        _run_two_builds(monkeypatch, project, kinds, "test", config_hash="cfg-2")


def test_no_scenario_and_a_repeated_scenario_are_refused(project: Path) -> None:
    store = fit_open_store(project)
    try:
        with pytest.raises(FitInputError, match="no scenario id"):
            load_inputs(store, NoConfig(), [])
        with pytest.raises(FitInputError, match="twice"):
            load_inputs(store, NoConfig(), [SC, SC])
    finally:
        store.close("run-1")


def test_a_scenario_that_is_not_built_names_stage_g(project: Path) -> None:
    store = fit_open_store(project)
    try:
        with pytest.raises(
            FitInputError, match=r"stage G \(ground truth\): scenario 'sc-1111111111111111' is not built"
        ):
            load_inputs(store, NoConfig(), [SC])  # the real reader: an empty store has no state file
    finally:
        store.close("run-1")


def test_a_missing_decode_pass_names_stage_s0_s1(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fit_inputs, "load_scenario", lambda store, sid: loaded(sid, "gold_baseline", []))
    store = fit_open_store(project)
    try:
        with pytest.raises(FitInputError, match=r"stage S0/S1 \(decode pass\).*score mode"):
            load_inputs(store, NoConfig(), [SC])  # the real reader: no decode index was committed
    finally:
        store.close("run-1")


def test_unreadable_s3_and_s4_settings_name_their_stage(
    monkeypatch: pytest.MonkeyPatch, project: Path
) -> None:
    for kind, stage in (("merged_folders", "stage S3"), ("near_duplicates", "stage S4")):
        monkeypatch.setattr(fit_inputs, "load_scenario", lambda store, sid, k=kind: loaded(sid, k, []))
        monkeypatch.setattr(fit_inputs, "_read_files", lambda store, sid: [])
        store = fit_open_store(project)
        try:
            with pytest.raises(FitInputError, match=stage):
                load_inputs(store, NoConfig(), [SC])  # the real S3 and S4 readers refuse an empty profile
        finally:
            store.close("run-1")


def test_load_inputs_routes_scenarios_by_kind_and_reports_the_rest(
    monkeypatch: pytest.MonkeyPatch, project: Path
) -> None:
    scenarios = {
        "sc-b": loaded("sc-b", "gold_baseline", [fit_label("sc-b", "x/1.jpg", split_group="gx")]),
        "sc-m": loaded("sc-m", "merged_folders", [fit_label("sc-m", "x/1.jpg", split_group="gx")]),
        "sc-s": loaded("sc-s", "split_folder", []),
        "sc-k": loaded("sc-k", "near_duplicates", [], skipped="no structure"),
    }
    monkeypatch.setattr(fit_inputs, "load_scenario", lambda store, sid: scenarios[sid])
    monkeypatch.setattr(
        fit_inputs, "_read_files", lambda store, sid: [fit_file(sid, "x/1.jpg", folder="x", content="c1")]
    )
    monkeypatch.setattr(fit_inputs, "embedding_identity", lambda config: dict(TEST_EMBEDDING))
    monkeypatch.setattr(
        fit_inputs,
        "_read_health_tables",
        lambda store, config, sid: (
            [{"concept_ordinal": 0, "folder": "x"}],
            [{"content_id": "c1", "own_concept_ids": [0], "own_rank": [1]}],
        ),
    )
    store = fit_open_store(project)
    try:
        got = load_inputs(store, NoConfig(), ["sc-b", "sc-m", "sc-s", "sc-k"])
    finally:
        store.close("run-1")
    assert len(got.gold_images or []) == 1 and len(got.folder_items or []) == 2 and got.dup is None
    assert got.info["ignored_scenarios"] == ["sc-s"] and got.info["skipped_scenarios"] == ["sc-k"]
    assert got.info["scenarios"]["sc-m"] == "merged_folders" and got.info["gold_fingerprints"] == ["fp-1"]
    assert got.info["split_strategies"] == ["keyword_components"]
    assert got.info["embedding_model"] == TEST_EMBEDDING  # T-020b: the model the S3 tables were scored with
