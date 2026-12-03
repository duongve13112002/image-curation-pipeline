"""Every scenario of docs/stages/G-ground-truth.md, built from the synthetic gold tree and checked row by row.

The expectations come from the oracle in `gt_world` / `gt_helpers` (gold files read directly, rules applied by hand),
never from the builder's own helpers.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from typing import Any

import pytest
from gt_helpers import GOLD_SPEC, folded, gt_values, settings_of
from gt_world import World, folder_of
from PIL import Image

HEX20 = re.compile(r"^[0-9a-f]{20}$")


def test_folder_fallback_invalidates_previous_ground_truth_build(monkeypatch: pytest.MonkeyPatch) -> None:
    from curation.ground_truth import config

    settings = settings_of(gt_values())
    current = settings.stage_hash("gold_baseline")
    monkeypatch.setattr(config, "FORMAT_VERSION", "gt-1")
    assert settings.stage_hash("gold_baseline") != current


def description_of(folder: str) -> str:
    info = GOLD_SPEC[folder][0]
    return info.split("\n", 1)[1].strip() if info and "\n" in info else ""


def baseline_split(world: World) -> dict[str, str]:
    """Gold folder -> side, read from the untouched baseline."""
    return {
        folder_of(r["source_occurrence_id"]["relative_path"]): r["split"]
        for r in world.one("gold_baseline").labels
    }


def check_common(world: World, kind: str, *, allow_transformed: bool = False) -> None:
    """Invariants of every row and of the file list of one scenario."""
    loaded = world.one(kind)
    crawl = world.crawl(kind)
    sides = baseline_split(world)
    listed = {f["relative_path"]: f for f in loaded.files}
    assert set(listed) == set(crawl), "the file list must name exactly the files of the crawl"
    for path, entry in listed.items():
        assert (
            entry["size"] == len(crawl[path]) and entry["sha256"] == hashlib.sha256(crawl[path]).hexdigest()
        )
    for row in loaded.labels:
        path = row["occurrence_id"]["relative_path"]
        assert row["occurrence_id"]["source_id"] == loaded.scenario_id == row["scenario_id"]
        assert path in crawl
        src = row["source_occurrence_id"]
        assert src["source_id"] == "gold" and src["relative_path"] in world.gold.files
        assert row["task"] == "concept" and row["tier"] == "gold" and row["label"] is None
        assert not set(row["known_present_tags"]) & set(row["unknown_tags"])
        assert row["split"] in ("dev", "test") and row["split"] == sides[folder_of(src["relative_path"])]
        assert row["split_strategy"] == "keyword_components"
        if row["label_certainty"] != "construction_only" or not allow_transformed:
            assert crawl[path] == world.gold.files[src["relative_path"]], "a copy is byte-identical to gold"
    assert [r["occurrence_id"]["relative_path"] for r in loaded.labels] == sorted(
        r["occurrence_id"]["relative_path"] for r in loaded.labels
    ), "rows are sorted by key"


def foreign_expectations(
    world: World, row: dict[str, Any], dest: str, certainty: str = "gold_partial"
) -> None:
    src = folder_of(row["source_occurrence_id"]["relative_path"])
    k_src, k_dest = world.gold.keywords(src), world.gold.keywords(dest)
    assert row["expected_tags"] == k_src and row["known_present_tags"] == k_src
    folds_src = {folded(k) for k in k_src}
    assert row["unknown_tags"] == [k for k in k_dest if folded(k) not in folds_src]
    inter = folds_src & {folded(k) for k in k_dest}
    assert row["forbidden_outcomes"] == (["reject", "no_match"] if inter else [])
    assert row["label_certainty"] == certainty and row["mixed_folder"] is True


def test_gt_baseline_rows(world: World) -> None:
    kind = "gold_baseline"
    check_common(world, kind)
    crawl, rows = world.crawl(kind), world.rows(kind)
    assert crawl == world.gold.files, "gold_baseline copies every gold file as it is"
    dup = {"Núi/01.jpg", "Xe/dup.png"}
    image_names = {p for p in world.gold.files if not p.endswith((".json", ".txt"))}
    side_names = {p for p in world.gold.files if p.endswith(".json")}
    assert set(rows) == image_names | side_names, "info.txt has no row; every image and side file has one"
    groups = {rows[p]["dup_group"] for p in dup}
    assert len(groups) == 1 and None not in groups
    for path, row in rows.items():
        folder = folder_of(path)
        if path in side_names:
            assert row["expected_outcome"] == "non_image" and row["label_certainty"] == "construction_only"
            assert row["expected_tags"] == row["known_present_tags"] == row["unknown_tags"] == []
            continue
        assert row["expected_tags"] == row["known_present_tags"] == world.gold.keywords(folder)
        assert row["unknown_tags"] == [] and row["label_certainty"] == "gold_exact"
        assert row["source_occurrence_id"]["relative_path"] == path and row["mixed_folder"] is False
        if path in dup:
            assert row["expected_outcome"] is None, (
                "the representative of an exact-duplicate group is the pipeline's choice"
            )
        else:
            assert row["expected_outcome"] == "keep" and row["dup_group"] is None
    assert [s for s in world.steps(kind) if s["op"] == "copy_folder"]


def test_gt_merged_folders_rows(world: World) -> None:
    kind = "merged_folders"
    check_common(world, kind)
    crawl, rows = world.crawl(kind), world.rows(kind)
    merges = world.one(kind).report["plan"]["merges"]
    assert merges, "the test gold set must yield a merge"
    gone = {b for m in merges for b in m["from"]}
    assert len(rows) == sum(1 for p in world.gold.files if p.endswith((".png", ".jpg", ".webp")))
    assert not {folder_of(p) for p in crawl} & gone, "folder B disappears"
    for m in merges:
        assert crawl[f"{m['into']}/info.txt"] == world.gold.files[f"{m['into']}/info.txt"], (
            "A keeps its info.txt"
        )
    for path, row in rows.items():
        src, dest = folder_of(row["source_occurrence_id"]["relative_path"]), folder_of(path)
        if src in gone:
            into = next(m["into"] for m in merges if src in m["from"])
            assert dest == into
            foreign_expectations(world, row, dest)
            assert row["expected_outcome"] is None
        else:
            assert src == dest and row["label_certainty"] == "gold_exact"
            assert row["mixed_folder"] is (dest in {m["into"] for m in merges})
    for m in merges:  # same split side: a merge never combines dev and test folders
        sides = baseline_split(world)
        assert len({sides[m["into"]], *(sides[b] for b in m["from"])}) == 1


def test_gt_wrong_folder_rows(world: World) -> None:
    kind = "wrong_folder"
    check_common(world, kind)
    rows, crawl = world.rows(kind), world.crawl(kind)
    sides = baseline_split(world)
    moved = {
        p: r for p, r in rows.items() if folder_of(r["source_occurrence_id"]["relative_path"]) != folder_of(p)
    }
    per_side: dict[str, int] = {}
    for folder, spec in GOLD_SPEC.items():
        per_side[sides[folder]] = per_side.get(sides[folder], 0) + spec[1] + (1 if folder == "Xe" else 0)
    expected = sum(max(1, math.ceil(round(0.2 * n, 9))) for n in per_side.values())
    assert len(moved) == expected > 0
    received = set()
    for path, row in moved.items():
        dest = folder_of(path)
        foreign_expectations(world, row, dest)
        assert sides[dest] == row["split"], "images move only inside one split side"
        assert row["expected_outcome"] is None
        received.add(dest)
    for path, row in rows.items():
        assert row["mixed_folder"] is (folder_of(path) in received)
    for folder in GOLD_SPEC:  # B stays: every folder keeps its own info.txt where gold has one
        if GOLD_SPEC[folder][0] is not None:
            assert f"{folder}/info.txt" in crawl


def test_gt_split_folder_rows(world: World) -> None:
    kind = "split_folder"
    check_common(world, kind)
    crawl, rows = world.crawl(kind), world.rows(kind)
    split = world.one(kind).report["plan"]["split"]
    assert split
    for item in split:
        origin = item["folder"]
        parts = {
            folder_of(p)
            for p, r in rows.items()
            if folder_of(r["source_occurrence_id"]["relative_path"]) == origin
        }
        assert len(parts) == item["parts"] == 2 and origin not in parts
        for part in parts:
            assert re.fullmatch(r"[0-9a-f]{12}", part), "part folders have opaque names"
            assert crawl[f"{part}/info.txt"] == world.gold.files[f"{origin}/info.txt"], (
                "each part keeps info.txt"
            )
        n_origin = sum(
            1 for r in rows.values() if folder_of(r["source_occurrence_id"]["relative_path"]) == origin
        )
        assert n_origin == sum(
            1 for p in world.gold.files if p.startswith(f"{origin}/") and not p.endswith((".txt", ".json"))
        )
    for row in rows.values():
        src = folder_of(row["source_occurrence_id"]["relative_path"])
        assert row["expected_tags"] == row["known_present_tags"] == world.gold.keywords(src)
        assert row["label_certainty"] == "gold_exact" and row["mixed_folder"] is False


def test_gt_near_duplicates_rows(world: World) -> None:
    kind = "near_duplicates"
    check_common(world, kind, allow_transformed=True)
    rows, crawl = world.rows(kind), world.crawl(kind)
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in world.one(kind).labels:
        if r["near_dup_group"]:
            groups.setdefault(r["near_dup_group"], []).append(r)
    n_images = sum(1 for p in world.gold.files if p.endswith((".png", ".jpg", ".webp")))
    assert len(groups) == math.ceil(round(0.25 * n_images, 9))
    ops_seen = set()
    for members in groups.values():
        originals = [m for m in members if m["label_certainty"] != "construction_only"]
        copies = [m for m in members if m["label_certainty"] == "construction_only"]
        assert len(originals) == 1 and len(copies) == 2, "one original and copies_per_image copies"
        orig = originals[0]
        assert orig["expected_outcome"] is None
        for c in copies:
            assert c["source_occurrence_id"] == orig["source_occurrence_id"]
            assert c["expected_outcome"] is None
            dest = folder_of(c["occurrence_id"]["relative_path"])
            src = folder_of(c["source_occurrence_id"]["relative_path"])
            assert c["expected_tags"] == world.gold.keywords(src)
            if dest != src:
                foreign_expectations(world, c, dest, "construction_only")
            im = Image.open(io.BytesIO(crawl[c["occurrence_id"]["relative_path"]]))
            assert im.size[0] <= 8 and im.size[1] <= 8
    for step in world.steps(kind):
        if step["op"] == "transform_copy":
            t = step["transform"]
            ops_seen.add(t["op"])
            assert t["library"] == "Pillow" and t["version"] and t["encoder"] is not None
            path = step["dest"]
            im = Image.open(io.BytesIO(crawl[path]))
            if t["op"] == "resize":
                assert im.size == (4, 4) and path.endswith(".png") and t["resample"] == "LANCZOS"
            elif t["op"] == "crop":
                assert im.size == (6, 6) and len(t["box"]) == 4
            else:
                assert im.format == "JPEG" and t["quality"] == 70 and path.endswith(".jpeg")
    assert ops_seen == {"resize", "reencode", "crop"}, "each configured transform is used in turn"
    assert len(rows) == n_images + 2 * len(groups)


def test_gt_no_text_file_rows(world: World) -> None:
    kind = "no_text_file"
    check_common(world, kind)
    crawl, rows = world.crawl(kind), world.rows(kind)
    removed = set(world.one(kind).report["plan"]["folders_without_text_file"])
    assert len(removed) == math.ceil(round(0.3 * len(GOLD_SPEC), 9))
    for folder, (info, _) in GOLD_SPEC.items():
        assert (f"{folder}/info.txt" in crawl) is (info is not None and folder not in removed)
    for path, row in rows.items():
        folder = folder_of(path)
        if row["label_certainty"] == "construction_only":
            continue
        assert row["known_present_tags"] == world.gold.keywords(folder)
        formatted = " ".join(folder.replace("_", " ").split())
        assert row["expected_tags"] == ([formatted] if folder in removed else world.gold.keywords(folder))
        assert row["expected_outcome"] in ("keep", None)


def test_gt_csv_mapping_rows(world: World) -> None:
    kind = "csv_mapping"
    check_common(world, kind)
    crawl, rows = world.crawl(kind), world.rows(kind)
    chosen = world.one(kind).report["plan"]["folders_in_csv"]
    table = list(csv.reader(io.StringIO(crawl["mapping.csv"].decode("utf-8"))))
    assert table[0] == ["folder", "keywords", "description"] and sorted(r[0] for r in table[1:]) == sorted(
        chosen
    )
    assert len(chosen) == math.ceil(round(0.5 * len(GOLD_SPEC), 9))
    for name, keywords, description in table[1:]:
        assert keywords.split("|") == world.gold.keywords(name)
        assert description == description_of(name)
        assert f"{name}/info.txt" not in crawl, "write_text_files=false: no info.txt for a folder in the CSV"
    for folder, (info, _) in GOLD_SPEC.items():
        if folder not in chosen:
            assert (f"{folder}/info.txt" in crawl) is (info is not None)
    base = world.rows("gold_baseline")
    for path, row in rows.items():
        key = {k: v for k, v in row.items() if k not in ("scenario_id", "occurrence_id", "seed", "dup_group")}
        ref = base[path]
        assert key == {
            k: v for k, v in ref.items() if k not in ("scenario_id", "occurrence_id", "seed", "dup_group")
        }


def test_gt_free_style_mix_rows(world: World) -> None:
    kind = "free_style_mix"
    check_common(world, kind)
    crawl, rows = world.crawl(kind), world.rows(kind)
    chosen = world.one(kind).report["plan"]["folders"]
    assert len(chosen) == math.ceil(round(0.5 * len(GOLD_SPEC), 9))
    assert all("/" not in p for p in crawl), "one flat root: no folder, no concept file"
    assert not any(p.endswith((".txt", ".json", ".csv")) for p in crawl)
    for path, row in rows.items():
        assert HEX20.match(path.rsplit(".", 1)[0])
        src = folder_of(row["source_occurrence_id"]["relative_path"])
        assert src in chosen
        assert row["expected_tags"] == [] and row["known_present_tags"] == world.gold.keywords(src)
        assert row["label_certainty"] == "gold_partial"
    assert len(rows) == sum(spec[1] + (1 if f == "Xe" else 0) for f, spec in GOLD_SPEC.items() if f in chosen)


def test_gt_composite_receives_single_rows(world: World) -> None:
    kind = "composite_receives_single"
    check_common(world, kind)
    rows = world.rows(kind)
    pairs = world.one(kind).report["plan"]["pairs"]
    assert pairs == [{"composite": "Hoa_sen", "single": "Lotus_don"}], (
        "the only structural pair of the test gold set"
    )
    moved = {
        p: r for p, r in rows.items() if folder_of(r["source_occurrence_id"]["relative_path"]) != folder_of(p)
    }
    assert len(moved) == math.ceil(round(0.4 * GOLD_SPEC["Lotus_don"][1], 9)) == 2
    for path, row in moved.items():
        assert folder_of(path) == "Hoa_sen"
        assert row["expected_tags"] == ["LOTUS"] and row["known_present_tags"] == ["LOTUS"]
        assert row["unknown_tags"] == ["hoa sen"]
        assert row["forbidden_outcomes"] == ["reject", "no_match"], (
            "the intersection is non-empty by construction"
        )
        assert row["label_certainty"] == "gold_partial" and row["expected_outcome"] is None
    assert sum(1 for p in world.crawl(kind) if p.startswith("Lotus_don/") and p.endswith(".txt")) == 1, (
        "S stays"
    )


def test_gt_composite_split_by_keyword_rows(world: World) -> None:
    kind = "composite_split_by_keyword"
    check_common(world, kind)
    crawl, rows = world.crawl(kind), world.rows(kind)
    composites = world.one(kind).report["plan"]["composites"]
    assert composites
    for comp in composites:
        keywords = world.gold.keywords(comp)
        comp_rows = {
            p: r for p, r in rows.items() if r["source_occurrence_id"]["relative_path"].startswith(f"{comp}/")
        }
        folders = {folder_of(p) for p in comp_rows}
        assert len(folders) == len(keywords) and comp not in folders
        seen = []
        for folder in folders:
            head, _, rest = crawl[f"{folder}/info.txt"].decode("utf-8").partition("\n")
            first = head.rstrip("\r")  # line 1 keeps the source file's line ending
            assert first in keywords and rest.strip() == description_of(comp), "description copied verbatim"
            seen.append(first)
            for path, row in comp_rows.items():
                if folder_of(path) == folder:
                    assert row["expected_tags"] == [first] and row["known_present_tags"] == keywords
                    assert row["label_certainty"] == "gold_exact" and row["expected_outcome"] in (
                        "keep",
                        None,
                    )
        assert sorted(seen) == sorted(keywords), "one folder per keyword"
        assert len(comp_rows) == GOLD_SPEC[comp][1], "every image goes to exactly one folder"


def test_gt_shared_keyword_folders_rows(world: World) -> None:
    kind = "shared_keyword_folders"
    check_common(world, kind)
    crawl, rows = world.crawl(kind), world.rows(kind)
    assert {folder_of(p) for p in crawl} == {"Hoa_sen", "Lotus_don"}
    base = world.rows("gold_baseline")
    for path, row in rows.items():
        assert row == {
            **base[path],
            "scenario_id": row["scenario_id"],
            "occurrence_id": row["occurrence_id"],
            "seed": row["seed"],
        }
        assert row["label_certainty"] in ("gold_exact", "construction_only")
    report = world.one(kind).report["plan"]
    assert report["distinct_keyword_texts"] == len(
        {folded(k) for f in ("Hoa_sen", "Lotus_don") for k in world.gold.keywords(f)}
    )
    tags = {t for r in rows.values() for t in r["expected_tags"]}
    assert {folded(t) for t in tags} == {"hoa sen", "lotus"}, "distinct tags equal distinct keyword texts"


def test_gt_skipped_instance_is_listed_not_failed(project: Any) -> None:
    from gt_helpers import gt_values, only
    from gt_world import build_world

    gold = {
        "root": "gold",
        "layout": "folder",
        "exclude": ["Hoa_sen", "Chùa_cổ", "Biển"],
    }  # every composite folder
    world = build_world(project, gt_values(scenarios=only("composite_split_by_keyword"), gold_source=gold))
    try:
        loaded = world.one("composite_split_by_keyword")
        assert loaded.scenario["skipped_reason"] and loaded.scenario["n_rows"] == 0 and loaded.root is None
        assert world.results["composite_split_by_keyword"][0].status == "skipped"
    finally:
        world.store.close()


def test_gt_steps_are_json_with_ids(world: World) -> None:
    for kind in world.loaded:
        steps = json.loads(world.one(kind).scenario["steps"])
        assert isinstance(steps, list)
        for step in steps:
            assert "op" in step
    assert world.one("near_duplicates").scenario["config_hash"].startswith("sha256:")
    assert pytest is not None
