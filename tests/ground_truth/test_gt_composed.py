"""`composed_crawl` (decision 86): one shuffled, augmented copy built by chaining steps; its key describes the final tree.

The oracle derives each row's expectation from the crawl itself: the concept a folder now has is read from the
`info.txt` bytes in the crawl (what a pipeline would read), the gold source from the gold tree.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any

import pytest
from gt_helpers import GOLD_SPEC, folded, gt_values, only, override, settings_of
from gt_world import World, build_world, folder_of
from PIL import Image

from curation.ground_truth import GroundTruthConfigError, build_all, load_scenario
from curation.storage import Storage

KIND = "composed_crawl"
ALL_STEPS = ["merged_folders", "wrong_folder", "split_folder", "near_duplicates", "free_style_mix"]


def concept_keywords(crawl: dict[str, bytes], folder: str) -> list[str]:
    """What S3 reads for a crawl folder: line 1 of its info.txt split on '|' (oracle copy), else the folder name
    formatted as `folder_name_format: spaces` (gt_helpers) does since T-AF-19: underscores become spaces."""
    raw = crawl.get(f"{folder}/info.txt")
    if raw is None:
        return [" ".join(part for part in folder.replace("_", " ").split(" ") if part)]
    seen: set[str] = set()
    out: list[str] = []
    for piece in raw.decode("utf-8").split("\n")[0].rstrip("\r").split("|"):
        text = piece.strip()
        if text and folded(text) not in seen:
            seen.add(folded(text))
            out.append(text)
    return out


def check_rows(world: World, loaded_kind: str = KIND) -> dict[str, dict[str, Any]]:
    loaded = world.one(loaded_kind)
    crawl = world.crawl(loaded_kind)
    rows = {r["occurrence_id"]["relative_path"]: r for r in loaded.labels}
    folders = {p.split("/")[0] for p in rows if "/" in p}
    foreign_in: dict[str, bool] = {}
    for path, row in rows.items():
        src = folder_of(row["source_occurrence_id"]["relative_path"])
        if "/" in path:
            foreign_in[folder_of(path)] = foreign_in.get(folder_of(path), False) or (
                {folded(k) for k in concept_keywords(crawl, folder_of(path))}
                != {folded(k) for k in world.gold.keywords(src)}
            )
    for path, row in rows.items():
        src = folder_of(row["source_occurrence_id"]["relative_path"])
        k_src = world.gold.keywords(src)
        copy = row["label_certainty"] == "construction_only"
        stem = path.rsplit("/", 1)[-1].rpartition(".")[0]
        assert re.fullmatch(r"[0-9a-f]{20}", stem), "every image has an opaque name"
        assert row["known_present_tags"] == k_src and row["tier"] == "gold" and row["annotator"] == "user"
        if not copy:
            assert crawl[path] == world.gold.files[row["source_occurrence_id"]["relative_path"]]
        if "/" not in path:  # the flat root
            assert (
                row["expected_tags"] == [] and row["unknown_tags"] == [] and row["forbidden_outcomes"] == []
            )
            assert (
                row["label_certainty"] in ("gold_partial", "construction_only")
                and row["mixed_folder"] is False
            )
            assert row["expected_outcome"] == (
                "keep" if not copy and row["near_dup_group"] is None and row["dup_group"] is None else None
            )
            continue
        folder = folder_of(path)
        k_cur = concept_keywords(crawl, folder)
        foreign = {folded(k) for k in k_cur} != {folded(k) for k in k_src}
        assert row["expected_tags"] == k_src
        assert row["unknown_tags"] == (
            [k for k in k_cur if folded(k) not in {folded(x) for x in k_src}] if foreign else []
        )
        assert row["forbidden_outcomes"] == (
            ["reject", "no_match"]
            if foreign and {folded(k) for k in k_src} & {folded(k) for k in k_cur}
            else []
        )
        assert row["label_certainty"] == (
            "construction_only" if copy else "gold_partial" if foreign else "gold_exact"
        )
        undecided = copy or row["near_dup_group"] is not None or foreign
        assert row["expected_outcome"] in (("keep", None) if not undecided else (None,))
        if row["expected_outcome"] is None and not undecided:
            assert row["dup_group"] is not None
        assert row["mixed_folder"] is foreign_in[folder]
    assert folders <= {p.split("/")[0] for p in crawl}
    return rows


def test_gt_composed_crawl_rows_describe_the_final_tree(world: World) -> None:
    from test_gt_scenarios import check_common

    check_common(world, KIND, allow_transformed=True)
    rows = check_rows(world)
    loaded = world.one(KIND)
    steps = world.steps(KIND)
    chain_steps = [s["step"] for s in steps if s["op"] == "chain_step" and "skipped" not in s]
    assert chain_steps == ALL_STEPS, "every step found structure in the test gold set, in the listed order"
    crawl = world.crawl(KIND)
    assert not any(p.endswith((".json", ".csv", ".parquet")) for p in crawl), "no side file, table or mapping"
    flat = [p for p in rows if "/" not in p]
    assert flat and all(p.count("/") == 0 for p in flat), "the flat step left a flat root"
    assert not any(p.startswith("/") for p in crawl) and "info.txt" not in crawl
    parts = {f for f in {p.split("/")[0] for p in crawl if "/" in p} if re.fullmatch(r"[0-9a-f]{12}", f)}
    split_folders = next(s["folders"] for s in steps if s.get("step") == "split_folder")
    assert 1 <= len(parts) <= 2 * len(split_folders), (
        "parts=2 gives two part folders per split folder (a later flatten may remove some)"
    )
    assert loaded.report["plan"]["images"] == len(rows)
    copies = [r for r in rows.values() if r["label_certainty"] == "construction_only"]
    groups = {r["near_dup_group"] for r in rows.values() if r["near_dup_group"]}
    assert copies and len(copies) == len(groups), "copies_per_image=1: one copy per group"
    for step in steps:
        if step["op"] == "copy" or step["op"] == "transform_copy":
            assert "chain" in step
    moved = [s for s in steps if s["op"] == "copy" and "wrong_folder" in s["chain"]]
    assert moved or any(s["op"] == "chain_step" and s.get("images_moved") for s in steps)


def test_gt_composed_chain_is_recorded_per_row(world: World) -> None:
    steps = world.steps(KIND)
    by_dest = {s["dest"]: s for s in steps if "dest" in s}
    rows = world.rows(KIND)
    assert set(by_dest) == set(rows), "every row has its operation with the chain of steps that touched it"
    for step in by_dest.values():
        assert set(step["chain"]) <= set(ALL_STEPS)
        if step["op"] == "transform_copy":
            assert step["chain"][0] == "near_duplicates" and step["transform"]["library"] == "Pillow"
    flat_steps = [s for s in by_dest.values() if "free_style_mix" in s["chain"]]
    assert flat_steps and all("/" not in s["dest"] for s in flat_steps)
    assert any(len(s["chain"]) >= 2 for s in by_dest.values()), "some image went through several steps"


def test_gt_composed_is_reproducible_and_leaves_gold_alone(
    world: World, tmp_path_factory: pytest.TempPathFactory
) -> None:
    from gt_helpers import make_gold

    root = tmp_path_factory.mktemp("c") / "p"
    root.mkdir()
    make_gold(root)
    other = build_world(
        root,
        gt_values(scenarios={k: {**v, "enabled": k == KIND} for k, v in gt_values()["scenarios"].items()}),
    )
    try:
        a, b = world.one(KIND), other.one(KIND)
        assert (
            a.scenario_id == b.scenario_id
            and a.labels == b.labels
            and a.scenario["steps"] == b.scenario["steps"]
        )
        assert world.crawl(KIND) == other.crawl(KIND), "same profile, seed and gold: same names and bytes"
    finally:
        other.store.close()


# ---- configuration of the block --------------------------------------------------------------------------------
def composed(project: Path, store: Storage, **over: Any) -> Any:
    values = gt_values(scenarios=only(KIND, **over))
    result = next(r for r in build_all(settings_of(values), store, project) if r.kind == KIND)
    loaded = load_scenario(store, result.scenario_id)
    assert loaded is not None
    return result, loaded


def test_gt_composed_steps_override_selects_and_orders(project: Path, store: Storage) -> None:
    _, one = composed(project, store, steps=["near_duplicates"])
    assert [s["step"] for s in json.loads(one.scenario["steps"]) if s["op"] == "chain_step"] == [
        "near_duplicates"
    ]
    assert not any("/" not in r["occurrence_id"]["relative_path"] for r in one.labels), (
        "no flat root without the step"
    )
    _, two = composed(project, store, steps=["free_style_mix", "near_duplicates"])
    steps = [s["step"] for s in json.loads(two.scenario["steps"]) if s["op"] == "chain_step"]
    assert steps == ["free_style_mix", "near_duplicates"], "steps run in the listed order"
    rows = {r["occurrence_id"]["relative_path"]: r for r in two.labels}
    assert any("/" not in p and r["label_certainty"] == "construction_only" for p, r in rows.items()), (
        "a copy of a flattened image lands in the flat root"
    )


def test_gt_composed_parameters_override(project: Path, store: Storage) -> None:
    _, three = composed(project, store, steps=["merged_folders"], folders_per_merge=3)
    merges = [s["merges"] for s in json.loads(three.scenario["steps"]) if s.get("step") == "merged_folders"][
        0
    ]
    assert all(len(m["from"]) == 2 for m in merges)
    _, parts = composed(project, store, steps=["split_folder"], parts=3)
    part_folders = {
        r["occurrence_id"]["relative_path"].split("/")[0]
        for r in parts.labels
        if re.fullmatch(r"[0-9a-f]{12}", r["occurrence_id"]["relative_path"].split("/")[0])
    }
    assert len(part_folders) % 3 == 0 and part_folders
    _, flat = composed(project, store, steps=["free_style_mix"], folders_fraction=1.0)
    assert all("/" not in r["occurrence_id"]["relative_path"] for r in flat.labels), "every folder flattened"
    _, few = composed(
        project,
        store,
        steps=["near_duplicates"],
        copies_fraction=0.1,
        transforms=[{"op": "resize", "scale": 0.25, "resample": "LANCZOS"}],
    )
    _, many = composed(
        project,
        store,
        steps=["near_duplicates"],
        copies_fraction=1.0,
        transforms=[{"op": "resize", "scale": 0.25, "resample": "LANCZOS"}],
    )

    def count(loaded: Any) -> int:
        return sum(1 for r in loaded.labels if r["label_certainty"] == "construction_only")

    assert count(many) > count(few) >= 1


def test_gt_composed_skips_steps_without_structure_and_the_whole_scenario_without_any(
    project: Path, store: Storage
) -> None:
    gold = {"root": "gold", "layout": "folder", "exclude": [f for f in GOLD_SPEC if f != "Xe"]}
    values = gt_values(scenarios=only(KIND, steps=["merged_folders", "near_duplicates"]), gold_source=gold)
    result = next(r for r in build_all(settings_of(values), store, project) if r.kind == KIND)
    loaded = load_scenario(store, result.scenario_id)
    assert loaded is not None and result.status == "built", "near_duplicates still found structure"
    skipped = [s for s in json.loads(loaded.scenario["steps"]) if s.get("skipped")]
    assert [s["step"] for s in skipped] == ["merged_folders"]
    values = gt_values(scenarios=only(KIND, steps=["merged_folders", "wrong_folder"]), gold_source=gold)
    result = next(r for r in build_all(settings_of(values), store, project) if r.kind == KIND)
    assert result.status == "skipped" and result.skipped_reason


@pytest.mark.parametrize("bad", [[], ["merged_folders", "merged_folders"], ["rotate"], "merged_folders", [1]])
def test_gt_composed_steps_refused(bad: Any) -> None:
    with pytest.raises(GroundTruthConfigError, match="steps"):
        settings_of(override(gt_values(), "scenarios.composed_crawl.steps", bad))


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("folders_per_merge", 1),
        ("parts", 1),
        ("copies_per_image", 0),
        ("images_moved_fraction", 0),
        ("copies_fraction", 1.5),
        ("folders_fraction", 0),
        ("transforms", []),
    ],
)
def test_gt_composed_values_refused(key: str, bad: Any) -> None:
    with pytest.raises(GroundTruthConfigError, match=key):
        settings_of(override(gt_values(), f"scenarios.composed_crawl.{key}", bad))


def test_gt_composed_missing_field_refused() -> None:
    values = gt_values()
    del values["scenarios"]["composed_crawl"]["parts"]
    with pytest.raises(GroundTruthConfigError, match="parts"):
        settings_of(values)
    assert Image is not None and io is not None
