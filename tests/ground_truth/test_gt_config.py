"""The configuration table of docs/stages/G-ground-truth.md: one override test and one refusal test per key.

An override test sets a non-default value and checks that the built output changes accordingly; a refusal test
checks a clear error before any file is written (the data root holds no crawl and no shard afterwards).
"""

from __future__ import annotations

import io
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from gt_helpers import (
    crawl_files,
    folder_mode_values,
    gt_values,
    make_dir_link,
    only,
    override,
    settings_of,
)
from PIL import Image

from curation.ground_truth import (
    BuildError,
    GroundTruthConfigError,
    LoadedScenario,
    ScenarioResult,
    build_all,
    load_scenario,
    require_copies_for_pilot,
)
from curation.ground_truth.hooks import require_min_items_for_fit
from curation.storage import Storage

NONE_ENABLED = {k: {**v, "enabled": False} for k, v in gt_values()["scenarios"].items()}
Snap = tuple[ScenarioResult, LoadedScenario, dict[str, bytes]]


def run(
    project: Path, store: Storage, values: dict[str, Any], folder_mode: dict[str, Any] | None = None
) -> dict[str, list[Snap]]:
    out: dict[str, list[Snap]] = {}
    for r in build_all(settings_of(values, folder_mode), store, project):
        loaded = load_scenario(store, r.scenario_id)
        assert loaded is not None
        crawl = crawl_files(project, loaded.root) if loaded.root else {}
        out.setdefault(r.kind, []).append((r, loaded, crawl))
    return out


def baseline_only(**top: Any) -> dict[str, Any]:
    return gt_values(scenarios=NONE_ENABLED, **top)


def nothing_written(project: Path) -> None:
    data = project / "data"
    assert not (data / "gt").exists() and not (data / "shards").exists(), "a refusal comes before any write"


# ---- gold_source ---------------------------------------------------------------------------------------------
def test_gt_gold_root_override(project: Path, store: Storage) -> None:
    other = project / "gold2"
    shutil.copytree(project / "gold" / "Xe", other / "Xe")
    base = run(project, store, baseline_only())["gold_baseline"][0]
    moved = run(
        project, store, baseline_only(gold_source={"root": "gold2", "layout": "folder", "exclude": []})
    )["gold_baseline"][0]
    assert {p.split("/")[0] for p in moved[2]} == {"Xe"} and len(moved[2]) < len(base[2])
    assert moved[1].scenario["gold_fingerprint"] != base[1].scenario["gold_fingerprint"]


def test_gt_exclude_skips_folder(project: Path, store: Storage) -> None:
    gold = {"root": "gold", "layout": "folder", "exclude": ["Xe", "Núi"]}
    snap = run(project, store, baseline_only(gold_source=gold))["gold_baseline"][0]
    assert not any(p.startswith(("Xe/", "Núi/")) for p in snap[2]) and any(
        p.startswith("Cây/") for p in snap[2]
    )
    assert all(
        not r["source_occurrence_id"]["relative_path"].startswith(("Xe/", "Núi/")) for r in snap[1].labels
    )


def test_gt_gold_root_outside_project_refused(project: Path, store: Storage) -> None:
    outside = project.parent / "elsewhere"
    outside.mkdir()
    gold = {"root": str(outside), "layout": "folder", "exclude": []}
    with pytest.raises(GroundTruthConfigError, match="outside the project"):
        build_all(settings_of(baseline_only(gold_source=gold)), store, project)
    nothing_written(project)


def test_gt_layout_unknown_refused() -> None:
    with pytest.raises(GroundTruthConfigError, match="gold_source.layout"):
        settings_of(baseline_only(gold_source={"root": "gold", "layout": "flat", "exclude": []}))
    with pytest.raises(GroundTruthConfigError, match="gold_source.exclude"):
        settings_of(baseline_only(gold_source={"root": "gold", "layout": "folder", "exclude": "Xe"}))


# ---- output ---------------------------------------------------------------------------------------------------
def test_gt_output_root_override(project: Path, store: Storage) -> None:
    snap = run(project, store, override(baseline_only(), "output.root", "other/place"))["gold_baseline"][0]
    assert snap[1].root is not None and snap[1].root.startswith("other/place/sc-")
    assert (project / "data" / "other" / "place").is_dir() and not (project / "data" / "gt").exists()


@pytest.mark.parametrize(
    "bad",
    [
        "../x",
        "/abs",
        "a\\b",
        "registry/x",
        "shards",
        "",
        "a//b",
        "C:/x",
        "./x",
        # the layer's own folders in other case spellings (a case-folding file system reaches them)
        "Registry/x",
        "REGISTRY",
        "Shards",
        "sHaRdS/gt",
        "ſhards/x",
    ],
)
def test_gt_output_root_outside_data_root_refused(project: Path, store: Storage, bad: str) -> None:
    values = override(baseline_only(), "output.root", bad)
    with pytest.raises(GroundTruthConfigError):
        build_all(settings_of(values), store, project)
    nothing_written(project)


@pytest.mark.parametrize("target", ["registry", "shards"])
def test_gt_output_root_through_a_link_into_an_owned_folder_refused(
    project: Path, store: Storage, target: str
) -> None:
    data = project / "data"
    (data / target).mkdir(parents=True, exist_ok=True)
    make_dir_link(data / "alias", data / target)
    before = sorted(p.name for p in (data / target).rglob("*"))
    values = override(baseline_only(), "output.root", "alias/gt")
    with pytest.raises(GroundTruthConfigError, match="owns"):
        build_all(settings_of(values), store, project)
    assert sorted(p.name for p in (data / target).rglob("*")) == before, "a refusal comes before any write"


def test_gt_output_root_in_or_around_gold_refused(project: Path) -> None:
    from gt_helpers import open_store, storage_values

    inside = storage_values(project) | {"data_root": str(project / "gold" / "_data")}
    store = open_store(project, inside)
    try:
        with pytest.raises(GroundTruthConfigError, match="gold root"):
            build_all(settings_of(baseline_only()), store, project)
    finally:
        store.close()
    containing = storage_values(project) | {"data_root": str(project / "data")}
    store = open_store(project, containing)
    try:
        values = baseline_only(gold_source={"root": "data", "layout": "folder", "exclude": []})
        with pytest.raises(GroundTruthConfigError, match="gold root"):
            build_all(settings_of(values), store, project)
    finally:
        store.close()
    assert not (project / "gold" / "_data" / "gt").exists()


def test_gt_materialise_manifests_writes_no_images(project: Path, store: Storage) -> None:
    values = gt_values(scenarios=only("wrong_folder"), output={"root": "gt", "materialise": "manifests"})
    snaps = run(project, store, values)
    assert not (project / "data" / "gt").exists(), "manifests mode writes no image and no crawl folder"
    for kind in ("gold_baseline", "wrong_folder"):
        r, loaded, crawl = snaps[kind][0]
        assert loaded.root is None and crawl == {} and loaded.scenario["materialise"] == "manifests"
        assert len(loaded.labels) > 0 and len(loaded.files) >= len(loaded.labels)
        assert all(f["sha256"] and f["size"] > 0 for f in loaded.files)


def test_gt_materialise_unknown_refused() -> None:
    with pytest.raises(GroundTruthConfigError, match="materialise"):
        settings_of(override(baseline_only(), "output.materialise", "links"))


def test_gt_pilot_requires_copies() -> None:
    require_copies_for_pilot(settings_of(baseline_only()))
    with pytest.raises(GroundTruthConfigError, match="copies"):
        require_copies_for_pilot(settings_of(override(baseline_only(), "output.materialise", "manifests")))


# ---- seed -------------------------------------------------------------------------------------------------------
def test_gt_seed_override_changes_output(project: Path, store: Storage) -> None:
    one = run(project, store, gt_values(scenarios=only("wrong_folder")))["wrong_folder"][0]
    two = run(project, store, gt_values(scenarios=only("wrong_folder"), seed=8))["wrong_folder"][0]
    assert one[0].scenario_id != two[0].scenario_id and one[1].scenario["seed"] != two[1].scenario["seed"]
    assert set(one[2]) != set(two[2]), "another seed gives other names"

    def moved(snap: Snap) -> set[str]:
        return {r["source_occurrence_id"]["relative_path"] for r in snap[1].labels if r["mixed_folder"]}

    assert moved(one) or moved(two)


def test_gt_seed_missing_refused() -> None:
    values = baseline_only()
    del values["seed"]
    with pytest.raises(GroundTruthConfigError, match="seed"):
        settings_of(values)


@pytest.mark.parametrize("bad", [-1, True, 1.5, "7"])
def test_gt_seed_negative_refused(bad: Any) -> None:
    with pytest.raises(GroundTruthConfigError, match="seed"):
        settings_of(baseline_only(seed=bad))


# ---- scenarios ------------------------------------------------------------------------------------------------
def test_gt_instances_override(project: Path, store: Storage) -> None:
    snaps = run(project, store, gt_values(scenarios=only("wrong_folder", instances=3)))["wrong_folder"]
    assert len(snaps) == 3 and len({s[0].scenario_id for s in snaps}) == 3
    assert [s[1].scenario["instance_index"] for s in snaps] == [0, 1, 2]
    assert len({s[1].scenario["seed"] for s in snaps}) == 3
    assert len({frozenset(s[2]) for s in snaps}) == 3


def test_gt_scenario_disabled(project: Path, store: Storage) -> None:
    snaps = run(project, store, gt_values(scenarios=only("split_folder")))
    assert set(snaps) == {"gold_baseline", "split_folder"}, (
        "gold_baseline is always built, a disabled scenario is not"
    )


def test_gt_scenario_unknown_name_refused() -> None:
    values = baseline_only()
    values["scenarios"]["bogus"] = {"enabled": True, "instances": 1}
    with pytest.raises(GroundTruthConfigError, match="unknown scenario name"):
        settings_of(values)
    values = baseline_only()
    del values["scenarios"]["split_folder"]
    with pytest.raises(GroundTruthConfigError, match="split_folder"):
        settings_of(values)
    values = baseline_only()
    values["scenarios"]["split_folder"]["extra"] = 1
    with pytest.raises(GroundTruthConfigError, match="unknown key"):
        settings_of(values)


@pytest.mark.parametrize("bad", [0, -1, True, 1.0])
def test_gt_instances_zero_refused(bad: Any) -> None:
    with pytest.raises(GroundTruthConfigError, match="instances"):
        settings_of(override(baseline_only(), "scenarios.wrong_folder.instances", bad))


FRACTION_KEYS = [
    ("wrong_folder", "images_moved_fraction"),
    ("near_duplicates", "copies_fraction"),
    ("no_text_file", "folders_fraction"),
    ("csv_mapping", "folders_fraction"),
    ("free_style_mix", "folders_fraction"),
    ("composite_receives_single", "images_moved_fraction"),
]


def measure(kind: str, snap: Snap) -> int:
    """A number that grows with the fraction of the scenario."""
    rows = snap[1].labels
    if kind == "wrong_folder" or kind == "composite_receives_single":
        return sum(1 for r in rows if r["mixed_folder"] and r["label_certainty"] == "gold_partial")
    if kind == "near_duplicates":
        return sum(1 for r in rows if r["label_certainty"] == "construction_only")
    if kind == "free_style_mix":
        return len(rows)
    report: dict[str, Any] = snap[1].report["plan"]
    return len(report.get("folders_without_text_file", report.get("folders_in_csv", [])))


@pytest.mark.parametrize(("kind", "key"), FRACTION_KEYS)
def test_gt_fraction_override(project: Path, store: Storage, kind: str, key: str) -> None:
    low = run(project, store, gt_values(scenarios=only(kind, **{key: 0.1})))[kind][0]
    high = run(project, store, gt_values(scenarios=only(kind, **{key: 1.0})))[kind][0]
    assert measure(kind, high) > measure(kind, low) >= 1


@pytest.mark.parametrize(("kind", "key"), FRACTION_KEYS)
@pytest.mark.parametrize("bad", [0, 0.0, -0.1, 1.0001, 2, True, "0.5"])
def test_gt_fraction_zero_refused(kind: str, key: str, bad: Any) -> None:
    with pytest.raises(GroundTruthConfigError, match=key):
        settings_of(override(baseline_only(), f"scenarios.{kind}.{key}", bad))


def test_gt_fraction_above_one_refused() -> None:
    for kind, key in FRACTION_KEYS:
        with pytest.raises(GroundTruthConfigError, match="in \\(0, 1\\]"):
            settings_of(override(baseline_only(), f"scenarios.{kind}.{key}", 1.5))


def test_gt_csv_write_text_files_true(project: Path, store: Storage) -> None:
    off = run(project, store, gt_values(scenarios=only("csv_mapping", write_text_files=False)))[
        "csv_mapping"
    ][0]
    on = run(project, store, gt_values(scenarios=only("csv_mapping", write_text_files=True)))["csv_mapping"][
        0
    ]
    chosen = on[1].report["plan"]["folders_in_csv"]
    assert on[1].report["plan"]["text_files_written"] is True
    assert any(f"{n}/info.txt" in on[2] and f"{n}/info.txt" not in off[2] for n in chosen)


def test_gt_csv_write_text_files_not_bool_refused() -> None:
    for bad in ("yes", 1, None):
        with pytest.raises(GroundTruthConfigError, match="write_text_files"):
            settings_of(override(baseline_only(), "scenarios.csv_mapping.write_text_files", bad))


def test_gt_merge_parts_copies_override(project: Path, store: Storage) -> None:
    three = run(project, store, gt_values(scenarios=only("merged_folders", folders_per_merge=3)))[
        "merged_folders"
    ][0]
    assert all(len(m["from"]) == 2 for m in three[1].report["plan"]["merges"])
    parts = run(project, store, gt_values(scenarios=only("split_folder", parts=3)))["split_folder"][0]
    assert all(item["parts"] == 3 for item in parts[1].report["plan"]["split"])
    for item in parts[1].report["plan"]["split"]:
        folders = {
            r["occurrence_id"]["relative_path"].split("/")[0]
            for r in parts[1].labels
            if r["source_occurrence_id"]["relative_path"].startswith(item["folder"] + "/")
        }
        assert len(folders) == 3, "parts=3 gives three part folders"
    one = run(project, store, gt_values(scenarios=only("near_duplicates", copies_per_image=1)))[
        "near_duplicates"
    ][0]
    groups: dict[str, int] = {}
    for r in one[1].labels:
        if r["near_dup_group"]:
            groups[r["near_dup_group"]] = groups.get(r["near_dup_group"], 0) + 1
    assert groups and set(groups.values()) == {2}, "one original and one copy per group"


@pytest.mark.parametrize(
    ("kind", "key", "bad"),
    [("merged_folders", "folders_per_merge", 1), ("split_folder", "parts", 1), ("split_folder", "parts", 0)],
)
def test_gt_merge_parts_below_two_refused(kind: str, key: str, bad: int) -> None:
    with pytest.raises(GroundTruthConfigError, match=key):
        settings_of(override(baseline_only(), f"scenarios.{kind}.{key}", bad))


def test_gt_copies_per_image_zero_refused() -> None:
    for bad in (0, -2, 1.5):
        with pytest.raises(GroundTruthConfigError, match="copies_per_image"):
            settings_of(override(baseline_only(), "scenarios.near_duplicates.copies_per_image", bad))


def test_gt_transform_params_override(project: Path, store: Storage) -> None:
    def sizes(transforms: list[dict[str, Any]]) -> set[tuple[int, int]]:
        snap = run(project, store, gt_values(scenarios=only("near_duplicates", transforms=transforms)))[
            "near_duplicates"
        ][0]
        steps = json.loads(snap[1].scenario["steps"])
        return {Image.open(io.BytesIO(snap[2][s["dest"]])).size for s in steps if s["op"] == "transform_copy"}

    assert sizes([{"op": "resize", "scale": 0.25, "resample": "LANCZOS"}]) == {(2, 2)}
    assert sizes([{"op": "resize", "scale": 0.75, "resample": "LANCZOS"}]) == {(6, 6)}
    assert sizes([{"op": "crop", "keep_fraction": 0.5}]) == {(4, 4)}
    snap = run(
        project,
        store,
        gt_values(
            scenarios=only("near_duplicates", transforms=[{"op": "reencode", "format": "png", "quality": 30}])
        ),
    )["near_duplicates"][0]
    steps = [s for s in json.loads(snap[1].scenario["steps"]) if s["op"] == "transform_copy"]
    assert steps and all(
        s["transform"]["output_format"] == "PNG" and s["dest"].endswith(".png") for s in steps
    )
    q = run(
        project,
        store,
        gt_values(
            scenarios=only("near_duplicates", transforms=[{"op": "reencode", "format": "jpeg", "quality": 5}])
        ),
    )["near_duplicates"][0]
    q2 = run(
        project,
        store,
        gt_values(
            scenarios=only(
                "near_duplicates", transforms=[{"op": "reencode", "format": "jpeg", "quality": 95}]
            )
        ),
    )["near_duplicates"][0]
    assert sum(len(b) for b in q[2].values()) < sum(len(b) for b in q2[2].values()), (
        "quality changes the bytes"
    )


@pytest.mark.parametrize(
    "transform",
    [
        {"op": "rotate", "angle": 3},
        {"op": "resize"},
        {"op": "resize", "scale": 0.5, "resample": "LANCZOS", "extra": 1},
        {"op": "resize", "scale": 0.5},
        {"scale": 0.5, "resample": "LANCZOS"},
        "resize",
    ],
)
def test_gt_transform_op_unknown_refused(transform: Any) -> None:
    with pytest.raises(GroundTruthConfigError, match="transforms"):
        settings_of(override(baseline_only(), "scenarios.near_duplicates.transforms", [transform]))
    with pytest.raises(GroundTruthConfigError, match="transforms"):
        settings_of(override(baseline_only(), "scenarios.near_duplicates.transforms", []))


@pytest.mark.parametrize(
    "transform",
    [
        {"op": "resize", "scale": 1.0, "resample": "LANCZOS"},
        {"op": "resize", "scale": 0, "resample": "LANCZOS"},
        {"op": "resize", "scale": 1.5, "resample": "LANCZOS"},
        {"op": "resize", "scale": 0.5, "resample": ""},
        {"op": "resize", "scale": 0.5, "resample": 3},
        {"op": "crop", "keep_fraction": 1.0},
        {"op": "crop", "keep_fraction": 0},
        {"op": "reencode", "format": "jpeg", "quality": 0},
        {"op": "reencode", "format": "jpeg", "quality": 101},
        {"op": "reencode", "format": "", "quality": 50},
    ],
)
def test_gt_transform_scale_out_of_range_refused(transform: dict[str, Any]) -> None:
    with pytest.raises(GroundTruthConfigError, match="transforms"):
        settings_of(override(baseline_only(), "scenarios.near_duplicates.transforms", [transform]))


def test_gt_transform_format_unwritable_refused(project: Path, store: Storage) -> None:
    bad = [{"op": "reencode", "format": "no-such-format", "quality": 50}]
    with pytest.raises(BuildError, match="cannot be written"):
        build_all(settings_of(gt_values(scenarios=only("near_duplicates", transforms=bad))), store, project)
    nothing_written(project)


def test_gt_transform_resample_override(project: Path, store: Storage) -> None:
    """A non-default filter is recorded in `steps` and changes the scenario's stage hash."""

    def recorded(name: str) -> set[str]:
        transforms = [{"op": "resize", "scale": 0.5, "resample": name}]
        snap = run(project, store, gt_values(scenarios=only("near_duplicates", transforms=transforms)))[
            "near_duplicates"
        ][0]
        steps = json.loads(snap[1].scenario["steps"])
        return {s["transform"]["resample"] for s in steps if s["op"] == "transform_copy"}

    assert recorded("LANCZOS") == {"LANCZOS"} and recorded("NEAREST") == {"NEAREST"}

    def stage_hash(name: str) -> str:
        transforms = [{"op": "resize", "scale": 0.5, "resample": name}]
        return settings_of(gt_values(scenarios=only("near_duplicates", transforms=transforms))).stage_hash(
            "near_duplicates"
        )

    assert stage_hash("LANCZOS") != stage_hash("BOX") and stage_hash("BOX") == stage_hash("BOX")


@pytest.mark.parametrize("name", ["lanczos", "Lanczos", "SINC", "ANTIALIAS", " BOX"])
def test_gt_transform_resample_unknown_refused(project: Path, store: Storage, name: str) -> None:
    """A name the installed library does not offer is refused by name before any file is written."""
    bad = [{"op": "resize", "scale": 0.5, "resample": name}]
    for scenarios in (
        only("near_duplicates", transforms=bad),
        only("composed_crawl", steps=["near_duplicates"], transforms=bad),
    ):
        with pytest.raises(BuildError, match="not a filter of the image library"):
            build_all(settings_of(gt_values(scenarios=scenarios)), store, project)
        nothing_written(project)


# ---- split --------------------------------------------------------------------------------------------------
def test_gt_split_per_folder_override(project: Path, store: Storage) -> None:
    kc = run(project, store, baseline_only())["gold_baseline"][0][1].labels
    pf = run(
        project, store, baseline_only(split={"strategy": "per_folder", "dev_fraction": 0.5, "pinned": None})
    )["gold_baseline"][0][1].labels
    assert {r["split_strategy"] for r in kc} == {"keyword_components"} and {
        r["split_strategy"] for r in pf
    } == {"per_folder"}
    assert all(r["split_group"].startswith("kc-") for r in kc) and all(
        r["split_group"].startswith("f-") for r in pf
    )

    def by_folder(rows: list[dict[str, Any]]) -> dict[str, str]:
        return {r["source_occurrence_id"]["relative_path"].split("/")[0]: r["split"] for r in rows}

    assert by_folder(kc)["Hoa_sen"] == by_folder(kc)["Lotus_don"], "a shared keyword keeps folders together"
    assert len({r["split_group"] for r in pf}) > len({r["split_group"] for r in kc})


def test_gt_dev_fraction_override(project: Path, store: Storage) -> None:
    def dev_images(frac: float) -> int:
        values = baseline_only(split={"strategy": "per_folder", "dev_fraction": frac, "pinned": None})
        snap = run(project, store, values)["gold_baseline"][0]
        return int(snap[1].report["split"]["image_share"]["dev"])

    assert dev_images(0.2) < dev_images(0.5) < dev_images(0.8)


def test_gt_split_strategy_unknown_refused() -> None:
    with pytest.raises(GroundTruthConfigError, match="split.strategy"):
        settings_of(baseline_only(split={"strategy": "random", "dev_fraction": 0.5, "pinned": None}))


@pytest.mark.parametrize("bad", [0, 1, -0.1, 1.5, True, "0.5"])
def test_gt_dev_fraction_out_of_range_refused(bad: Any) -> None:
    with pytest.raises(GroundTruthConfigError, match="dev_fraction"):
        settings_of(baseline_only(split={"strategy": "per_folder", "dev_fraction": bad, "pinned": None}))


# ---- min_items_per_class and intervals ------------------------------------------------------------------------------
def test_gt_min_items_override(project: Path, store: Storage) -> None:
    low = run(project, store, baseline_only(min_items_per_class=1))["gold_baseline"][0][1].report
    high = run(project, store, baseline_only(min_items_per_class=1000))["gold_baseline"][0][1].report
    assert low["classes_below_min_items"] == [] and high["classes_below_min_items"] == sorted(
        high["class_sizes"]
    )
    assert high["min_items_per_class"] == 1000


@pytest.mark.parametrize("bad", [0, -3, True, 2.5, "ten"])
def test_gt_min_items_zero_refused(bad: Any) -> None:
    with pytest.raises(GroundTruthConfigError, match="min_items_per_class"):
        settings_of(baseline_only(min_items_per_class=bad))


def test_gt_min_items_sentinel_refused_by_fit(project: Path, store: Storage) -> None:
    settings = settings_of(baseline_only(min_items_per_class="design_required"))
    report = run(project, store, baseline_only(min_items_per_class="design_required"))["gold_baseline"][0][
        1
    ].report
    assert report["classes_below_min_items"] == [], "the build accepts the sentinel; it marks nothing"
    with pytest.raises(GroundTruthConfigError, match="design_required"):
        require_min_items_for_fit(settings)
    assert require_min_items_for_fit(settings_of(baseline_only(min_items_per_class=5))) == 5


def test_gt_interval_normal_override() -> None:
    base = settings_of(baseline_only())
    normal = settings_of(baseline_only(intervals={"method": "normal", "confidence": 0.95}))
    assert (base.interval_method, normal.interval_method) == ("wilson", "normal")
    assert base.config_hash() != normal.config_hash(), "the block hash records the method"
    assert base.stage_hash("gold_baseline") == normal.stage_hash("gold_baseline"), (
        "intervals do not change a build"
    )


def test_gt_confidence_override() -> None:
    a, b = (
        settings_of(baseline_only()),
        settings_of(baseline_only(intervals={"method": "wilson", "confidence": 0.9})),
    )
    assert (a.confidence, b.confidence) == (0.95, 0.9) and a.config_hash() != b.config_hash()


def test_gt_interval_method_unknown_refused() -> None:
    with pytest.raises(GroundTruthConfigError, match="intervals.method"):
        settings_of(baseline_only(intervals={"method": "bayes", "confidence": 0.95}))


@pytest.mark.parametrize("bad", [0, 1, 1.5, -0.2, True])
def test_gt_confidence_out_of_range_refused(bad: Any) -> None:
    with pytest.raises(GroundTruthConfigError, match="confidence"):
        settings_of(baseline_only(intervals={"method": "wilson", "confidence": bad}))


# ---- input.folder_mode (read, not owned) --------------------------------------------------------------------------
def test_gt_folder_mode_separator_override(project: Path, store: Storage) -> None:
    fm = folder_mode_values() | {"keyword_separator": ";"}
    snap = run(project, store, baseline_only(), fm)["gold_baseline"][0]
    row = next(
        r
        for r in snap[1].labels
        if r["occurrence_id"]["relative_path"].startswith("Hoa_sen/0") and r["expected_tags"]
    )
    assert row["expected_tags"] == ["hoa sen | Lotus"], "another separator reads line 1 as one keyword"


def test_gt_folder_mode_missing_value_refused() -> None:
    fm = folder_mode_values()
    del fm["keyword_compare"]
    with pytest.raises(GroundTruthConfigError, match="keyword_compare"):
        settings_of(baseline_only(), fm)
    fm = folder_mode_values() | {"precedence": ["text_file", "guess"]}
    with pytest.raises(GroundTruthConfigError, match="precedence"):
        settings_of(baseline_only(), fm)
