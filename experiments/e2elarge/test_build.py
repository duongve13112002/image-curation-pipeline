"""Augment ops, defect generators and the end-to-end build on a tiny synthetic project (labelled test doubles)."""

from __future__ import annotations

import copy
import io
import json
import shutil
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest
import yaml
from PIL import Image

from curation.ground_truth import load_scenario
from curation.ground_truth.rng import Stream
from experiments.e2elarge.augment import apply_chain, plan_chain, planned_extension
from experiments.e2elarge.build import build_corpus
from experiments.e2elarge.defects import EXPECTED, make_defect
from experiments.e2elarge.label_table import open_key_store, split_units
from experiments.e2elarge.layout import EDITABLE, load_names, plan_corpus
from experiments.e2elarge.spec import OP_NAMES, SpecError, spec_from_mapping, validate_values
from experiments.e2elarge.tiny_corpus import EXAMPLE, make_project, noise_image, tiny_values


def example_values() -> dict[str, Any]:
    return validate_values(yaml.safe_load(EXAMPLE.read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    root = tmp_path_factory.mktemp("p")
    make_project(root)
    spec = spec_from_mapping(tiny_values(root), root)
    report = build_corpus(spec, log=lambda s: None)
    rows = pq.read_table(spec.output_root / "label_table.parquet").to_pylist()
    return {"root": root, "spec": spec, "report": report, "rows": rows}


# ---- edits and defects -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("op", OP_NAMES)
def test_every_edit_op_applies_and_names_its_extension(op: str, tmp_path: Path) -> None:
    aug = copy.deepcopy(example_values()["augment"])
    for name, cfg in aug["ops"].items():
        cfg["weight"] = 1.0 if name == op else 0.0
    aug["ops_per_image_weights"] = {"1": 1.0, "2": 0.0, "3": 0.0}
    noise_image(tmp_path / "a.jpg", "x", size=120)
    data = (tmp_path / "a.jpg").read_bytes()
    chain = plan_chain(aug, Stream(5, "t", op), "caption")
    assert [c["op"] for c in chain] == [op]
    out, ext, done = apply_chain(chain, data, ".jpg", Stream(5, "a"))
    assert done[0]["applied"], done
    assert planned_extension(chain, ".jpg") == ext
    with Image.open(io.BytesIO(out)) as im:
        im.load()
        assert im.width >= 1


def test_chain_length_follows_weights() -> None:
    aug = example_values()["augment"]
    sizes = {len(plan_chain(aug, Stream(9, "c", str(i)), "t")) for i in range(200)}
    assert sizes == {1, 2, 3}


@pytest.mark.parametrize("kind", sorted(EXPECTED))
def test_each_defect_is_a_hard_technical_fact(kind: str, tmp_path: Path) -> None:
    cfg = example_values()["defects"]
    noise_image(tmp_path / "a.jpg", "d", size=100)
    data, ext, rec = make_defect(kind, (tmp_path / "a.jpg").read_bytes(), ".jpg", cfg, Stream(3, kind))
    assert rec["defect"] == kind
    if kind == "zero_byte":
        assert data == b""
    elif kind == "not_image":
        with pytest.raises(Exception):  # noqa: B017, PT011  (any decoder error)
            Image.open(io.BytesIO(data))
    elif kind == "truncated":
        with pytest.raises(OSError):
            Image.open(io.BytesIO(data)).load()
    elif kind == "animated":
        assert getattr(Image.open(io.BytesIO(data)), "n_frames", 1) > 1
    elif kind == "tiny":
        assert max(Image.open(io.BytesIO(data)).size) <= cfg["tiny_max_side_px"]
    else:
        extrema: Any = Image.open(io.BytesIO(data)).getextrema()
        assert all(lo == hi for lo, hi in extrema)
    assert EXPECTED[kind][0] in {"TRUNCATED", "NON_IMAGE", "ANIMATED", "TOO_SMALL", "ZERO_VARIANCE"}


# ---- the plan ---------------------------------------------------------------------------------------------------
def test_plan_is_deterministic_and_counts_follow_the_spec(tmp_path: Path) -> None:
    make_project(tmp_path)
    spec = spec_from_mapping(tiny_values(tmp_path), tmp_path)
    names = load_names(spec.names_file)
    a, b = plan_corpus(spec, names), plan_corpus(spec, names)
    assert [(o.out_id, o.stem, o.src.item_id) for o in a.outs] == [
        (o.out_id, o.stem, o.src.item_id) for o in b.outs
    ]
    assert a.notes["folders"] == {"numbered": 2, "plain": 2, "translated": 2, "ambiguous": 2}
    eligible = [o for o in a.outs if o.kind in EDITABLE and o.group is None]
    assert sum(1 for o in a.outs if o.chain) == round(0.4 * len(a.outs))  # 40% of all non-gold files
    assert all(o in eligible for o in a.outs if o.chain)
    assert all(1 <= len(o.chain) <= 3 for o in eligible if o.chain)
    assert len({o.stem for o in a.outs}) == len(a.outs)
    copies = [o for o in a.outs if o.kind == "near_dup_copy"]
    reps = {o.group: o for o in a.outs if o.is_rep}
    assert copies and all(c.folder != reps[c.group].folder for c in copies)
    # off-topic images carry another class than their folder's
    assert all(o.off_topic for o in a.outs if o.kind == "off_topic")


def test_seed_and_split_share_overrides_take_effect(tmp_path: Path) -> None:
    make_project(tmp_path)
    base = spec_from_mapping(tiny_values(tmp_path), tmp_path)
    other_values = tiny_values(tmp_path)
    other_values["seed"] = 7
    other_values["split"]["calibration_share"] = 0.5
    other_values["gold_copy"]["ground_truth"]["split"]["dev_fraction"] = 0.5
    other = spec_from_mapping(other_values, tmp_path)
    names = load_names(base.names_file)
    p1, p2 = plan_corpus(base, names), plan_corpus(other, names)
    assert [o.src.item_id for o in p1.outs] != [o.src.item_id for o in p2.outs]
    sides = split_units(other, p2, {})
    assert 0.4 <= sum(1 for s in sides.values() if s == "calibration") / len(sides) <= 0.6
    mismatch = tiny_values(tmp_path)
    mismatch["split"]["calibration_share"] = 0.5  # the gold block still says 0.2
    with pytest.raises(SpecError, match="dev_fraction"):
        spec_from_mapping(mismatch, tmp_path)


def test_too_few_classes_for_a_naming_kind_is_refused(tmp_path: Path) -> None:
    make_project(tmp_path)
    values = tiny_values(tmp_path)
    values["layout"]["folder_source"]["folders"]["translated"] = 9
    spec = spec_from_mapping(values, tmp_path)
    with pytest.raises(SpecError, match="translated"):
        plan_corpus(spec, load_names(spec.names_file))


# ---- the build --------------------------------------------------------------------------------------------------
def test_counts_in_the_label_table_equal_files_on_disk(built: dict[str, Any]) -> None:
    spec, rows, report = built["spec"], built["rows"], built["report"]
    corpus = spec.crawl_root
    on_disk = {p.relative_to(corpus).as_posix() for p in corpus.rglob("*") if p.is_file()}
    assert {r["relative_path"] for r in rows} <= on_disk
    assert report["disk"]["label_rows"] == len(rows) and report["disk"]["files_on_disk"] == len(on_disk)
    assert not [p for p in on_disk if ".part" in p]
    assert all((corpus / r["relative_path"]).stat().st_size == r["size_bytes"] for r in rows)
    assert {r["source_name"] for r in rows} == {"web-folders", "mixed-crawl", "root-files", "gold-copy"}
    assert len(rows) <= 30000


def test_every_file_lies_in_its_sides_source_root_with_the_run_source_id(built: dict[str, Any]) -> None:
    spec, rows = built["spec"], built["rows"]
    dirs = {"calibration": "calibration", "held_out": "heldout"}
    for r in rows:
        side = r["split"]
        assert r["relative_path"].startswith(f"{dirs[side]}/{r['source_name']}/"), r["relative_path"]
        assert r["relative_path"] == f"{dirs[side]}/{r['source_name']}/{r['relative_path_in_source']}"
        assert r["source_id"] == r["source_name"] + {"calibration": "-cal", "held_out": ""}[side]
    # a side's folder-source root holds the concept files of exactly the folders it has images in
    for side in dirs:
        root = spec.crawl_root / dirs[side] / "web-folders"
        folders = {p.name for p in root.iterdir() if p.is_dir()}
        have = {r["folder_name"] for r in rows if r["split"] == side and r["source_name"] == "web-folders"}
        assert folders == have, (side, folders ^ have)


def test_split_keeps_items_and_groups_whole_and_is_stratified(built: dict[str, Any]) -> None:
    rows = [r for r in built["rows"] if not r["is_gold_copy"]]
    side: dict[str, str] = {}
    for r in rows:
        unit = r["near_dup_group"] or r["source_item_id"]
        assert side.setdefault(unit, r["split"]) == r["split"], unit
    assert {r["split"] for r in rows} == {"calibration", "held_out"}
    assert {r["split"] for r in built["rows"] if r["is_gold_copy"]} <= {"calibration", "held_out"}


def test_defects_and_expectations_follow_the_documented_semantics(built: dict[str, Any]) -> None:
    rows = built["rows"]
    by_defect = {k: [r for r in rows if r["defect"] == k] for k in EXPECTED}
    assert all(by_defect[k] for k in EXPECTED), {k: len(v) for k, v in by_defect.items()}
    corpus = built["spec"].crawl_root
    for k, rs in by_defect.items():
        for r in rs:
            assert (r["hard_reason_expected"], r["expected_outcome"]) == EXPECTED[k]
            assert r["certainty"] == "construction_only" and r["expected_tags"] == []
    assert all((corpus / r["relative_path"]).stat().st_size == 0 for r in by_defect["zero_byte"])
    kept = [r for r in rows if r["expected_outcome"] == "keep"]
    assert kept and all(r["certainty"] in ("gold_exact", "gold_partial") for r in kept)
    assert all(r["expected_outcome"] is None for r in rows if r["soft_edit"] or r["off_topic"])
    grouped = [r for r in rows if r["near_dup_group"] and not r["is_gold_copy"]]
    assert grouped and all(
        r["expected_outcome"] is None for r in grouped
    )  # the representative is the pipeline's
    offs = [r for r in rows if r["off_topic"] and not r["is_gold_copy"] and r["pool_defect"] == "none"]
    assert offs and all(r["forbidden_outcomes"] == [] and r["certainty"] == "gold_partial" for r in offs)
    pooled = [r for r in rows if r["pool_defect"] != "none"]  # a soft defect known from provenance: undecided
    assert pooled and all(
        r["expected_outcome"] is None and r["certainty"] == "construction_only" for r in pooled
    )
    soft_rows = [r for r in rows if set(r["edit_ops"]) & {"blur", "watermark", "caption"}]
    assert soft_rows and all(
        r["soft_edit"] and r["expected_outcome"] is None for r in soft_rows
    )  # R-003: soft
    assert not any(r["soft_edit"] for r in rows if not set(r["edit_ops"]) & {"blur", "watermark", "caption"})
    # the hard reasons of the decision policy (src/curation/decision/policy.py), written out independently
    assert {k: v[0] for k, v in EXPECTED.items()} == {
        "truncated": "TRUNCATED", "zero_byte": "NON_IMAGE", "not_image": "NON_IMAGE",
        "animated": "ANIMATED", "tiny": "TOO_SMALL", "zero_variance": "ZERO_VARIANCE",
    }  # fmt: skip
    assert {k: v[1] for k, v in EXPECTED.items()} == {
        "truncated": "invalid", "zero_byte": "non_image", "not_image": "non_image",
        "animated": "invalid", "tiny": "invalid", "zero_variance": "invalid",
    }  # fmt: skip
    assert all(r["annotator"] == "benchmark" for r in rows if not r["is_gold_copy"])
    assert all(r["annotator"] in ("user", "builder") for r in rows if r["is_gold_copy"])


def test_key_tables_load_in_the_existing_reader_per_split(built: dict[str, Any]) -> None:
    from curation.fit.inputs import gold_images, split_of

    spec, rows = built["spec"], built["rows"]
    seen_ids: dict[str, set[str]] = {}
    for side, key_split in (("calibration", "dev"), ("held_out", "test")):
        store = open_key_store(spec, side, f"read-{side}")
        try:
            suffix = {"calibration": "-cal", "held_out": ""}[side]
            for name, kind in (
                ("web-folders", "wrong_folder"),
                ("mixed-crawl", "free_style_mix"),
                ("root-files", "free_style_mix"),
                ("gold-copy", "wrong_folder"),
            ):
                scenario = name + suffix
                loaded = load_scenario(store, scenario)
                assert loaded is not None, (side, scenario)
                assert loaded.scenario["kind"] == kind and loaded.scenario["scenario_id"] == scenario
                want = [r for r in rows if r["source_id"] == scenario and r["split"] == side]
                assert len(loaded.labels) == len(want) == loaded.scenario["n_rows"]
                # the fit readers take only user/gold rows of gold certainty; construction rows are the builder's
                if name != "gold-copy":  # the gold copy keeps build.py's own rows
                    assert all(
                        (r["annotator"], r["tier"])
                        == (
                            ("user", "gold")
                            if r["label_certainty"].startswith("gold")
                            else ("builder", "gold")
                        )
                        for r in loaded.labels
                    )
                # held-out: all test; calibration: its own dev/test split (every fit fits on dev, confirms on test)
                assert {split_of(r) for r in loaded.labels} <= {key_split, "test"}
                if side == "held_out":
                    assert {split_of(r) for r in loaded.labels} <= {"test"}
                assert all(r["occurrence_id"]["source_id"] == scenario for r in loaded.labels)
                seen_ids.setdefault(side, set()).update(
                    r["occurrence_id"]["relative_path"] + scenario for r in loaded.labels
                )
                if scenario == "gold-copy" and loaded.labels:
                    s0 = [
                        {"source_id": scenario, "relative_path": r["occurrence_id"]["relative_path"], "status": "ok",
                         "width": 8, "height": 8, "size_bytes": 100}
                        for r in loaded.labels
                    ]  # fmt: skip
                    images, counts = gold_images(loaded.labels, s0)  # the fit's own reader function
                    assert counts["kept_gold_images"] == len(images)
        finally:
            store.close(f"read-{side}")
    assert not seen_ids["calibration"] & seen_ids["held_out"]


def test_resume_rebuilds_only_the_unfinished_shard_and_is_deterministic(built: dict[str, Any]) -> None:
    spec = built["spec"]
    shards = sorted((spec.output_root / ".shards").glob("shard-*.parquet"))
    assert len(shards) >= 3
    mtimes = {p.name: p.stat().st_mtime_ns for p in shards}
    before = {r["relative_path"]: r["sha256"] for r in built["rows"]}
    again = build_corpus(spec, log=lambda s: None)
    assert again["shards"]["built_now"] == 0
    shards[1].unlink()  # an interrupted build: one shard has no result
    resumed = build_corpus(spec, log=lambda s: None)
    assert resumed["shards"] == {"total": len(shards), "built_now": 1, "resumed": len(shards) - 1}
    assert all(p.stat().st_mtime_ns == mtimes[p.name] for p in shards if p != shards[1])
    after = {
        r["relative_path"]: r["sha256"]
        for r in pq.read_table(spec.output_root / "label_table.parquet").to_pylist()
    }
    assert after == before


def test_other_spec_other_workers_same_bytes(built: dict[str, Any]) -> None:
    root = built["root"]
    values = tiny_values(root, workers=1)
    values["output_root"] = "o2"
    spec = spec_from_mapping(values, root)
    build_corpus(spec, log=lambda s: None)
    rows = pq.read_table(spec.output_root / "label_table.parquet").to_pylist()
    got = {r["relative_path"]: r["sha256"] for r in rows if not r["is_gold_copy"]}
    want = {r["relative_path"]: r["sha256"] for r in built["rows"] if not r["is_gold_copy"]}
    assert got == want  # the worker count changes nothing
    shutil.rmtree(spec.output_root)


def test_build_state_of_another_spec_is_refused(built: dict[str, Any]) -> None:
    values = tiny_values(built["root"])
    values["seed"] = 99
    with pytest.raises(SpecError, match="another specification"):
        build_corpus(spec_from_mapping(values, built["root"]), log=lambda s: None)


# ---- containment ------------------------------------------------------------------------------------------------
def test_roots_must_resolve_inside_the_project_and_not_overlap(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    make_project(proj)
    outside = tmp_path / "elsewhere"
    shutil.copytree(proj / "data/datasets/seta/gold", outside)
    values = tiny_values(proj)
    values["public_sets"][0]["root"] = str(outside)
    with pytest.raises(SpecError, match="outside the project root"):
        spec_from_mapping(values, proj)
    values = tiny_values(proj)
    values["output_root"] = "data/datasets/seta/gold/out"
    with pytest.raises(SpecError, match="overlaps"):
        spec_from_mapping(values, proj)
    values = tiny_values(proj)
    values["output_root"] = "../escape"
    with pytest.raises(SpecError, match="outside the project root"):
        spec_from_mapping(values, proj)
    assert json.dumps(sorted(values)) != ""
