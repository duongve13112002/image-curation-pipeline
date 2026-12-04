"""T-SYNTH: `benchmark-import`: the downloaded benchmarks as a labelled source (decision 222).

Tiny synthetic stand-ins of the two benchmarks' layouts (labelled doubles, no real download). The label of a row comes
from the profile's class mapping; the files under `datasets/` are only read.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from gt_helpers import gt_values, settings_of, tree_signature
from PIL import Image

from curation.ground_truth import BuildError, GroundTruthConfigError
from curation.ground_truth.benchmarks import (
    BenchmarkSettings,
    import_benchmarks,
    read_benchmark_labels,
    split_groups,
)
from curation.ground_truth.rng import Stream
from curation.storage import Storage

SUFFIX = {"sharp": "_S", "defocused_blurred": "_F", "motion_blurred": "_M"}
TRIPLETS = ("0_CAM", "1_CAM", "2_CAM", "3_CAM", "4_CAM", "5_CAM")


def jpeg(seed: int) -> bytes:
    out = io.BytesIO()
    Image.effect_noise((16, 16), 30 + seed).convert("RGB").save(out, format="JPEG")
    return out.getvalue()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_kwentar(project: Path) -> None:
    base = project / "datasets" / "kw"
    sums: dict[str, dict[str, Any]] = {}
    for c, folder in enumerate(SUFFIX):
        for n, t in enumerate(TRIPLETS):
            data = jpeg(c * 10 + n)
            path = base / "extracted" / "blur_dataset" / folder / f"{t}{SUFFIX[folder]}.JPG"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            sums[f"blur_dataset/{folder}/{path.name}"] = {"bytes": len(data), "sha256": sha(data)}
    (base / "extracted.sha256.json").write_text(json.dumps(sums), encoding="utf-8")


def make_pita(project: Path, rows_per_file: int = 4) -> None:
    base = project / "datasets" / "pita"
    files = []
    ident = 0
    for split in ("train", "val", "test"):
        path = base / "default" / split / "0000.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        images, ids, cats = [], [], []
        for _ in range(rows_per_file):
            ident += 1
            images.append({"bytes": jpeg(ident), "path": f"{ident}.jpg"})
            ids.append(ident)
            cats.append(1 + ident % 2)
        table = pa.table(
            {
                "image": pa.array(images, type=pa.struct([("bytes", pa.binary()), ("path", pa.string())])),
                "image_id": pa.array(ids, type=pa.int64()),
                "category_id": pa.array(cats, type=pa.int64()),
            }
        )
        pq.write_table(table, path, row_group_size=2)
        raw = path.read_bytes()
        files.append({"file": path.relative_to(project).as_posix(), "bytes": len(raw), "sha256": sha(raw)})
    (base / "manifest.json").write_text(json.dumps({"pita": {"files": files}}), encoding="utf-8")


def block() -> dict[str, Any]:
    return {
        "kwentar": {
            "source_id": "bench-kwentar",
            "root": "datasets/kw/extracted/blur_dataset",
            "checksums": "datasets/kw/extracted.sha256.json",
            "dev_fraction": 0.5,
            "seed": 11,
            "classes": {
                "sharp": {"level": "none", "suffix": "_S", "clean_fields": ["watermark"]},
                "defocused_blurred": {"level": "severe", "suffix": "_F", "clean_fields": []},
                "motion_blurred": {"level": "mild", "suffix": "_M", "clean_fields": []},
            },
        },
        "pita": {
            "source_id": "bench-pita",
            "root": "datasets/pita/default",
            "manifest": "datasets/pita/manifest.json",
            "manifest_key": "pita",
            "level": "medium",
            "max_images": 5,
            "dev_fraction": 0.5,
            "seed": 11,
        },
    }


def run(project: Path, store: Storage, values: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    bench = BenchmarkSettings.from_values(values or block())
    assert bench is not None
    return import_benchmarks(settings_of(gt_values()), bench, store, project)


@pytest.fixture
def world(project: Path) -> Path:
    make_kwentar(project)
    make_pita(project)
    return project


def test_gt_kwentar_labels_come_from_the_profile_classes_and_triplets_stay_together(
    world: Path, store: Storage
) -> None:
    before = tree_signature(world / "datasets")
    out = run(world, store)
    assert tree_signature(world / "datasets") == before, "the benchmark folders are only read"
    assert out[0]["status"] == "built" and out[0]["rows"] == 18 + 6
    rows = read_benchmark_labels(store, "bench-kwentar")
    assert {r["label_source"] for r in rows} == {"benchmark"}
    blur = {r["occurrence_id"]["relative_path"]: r["level"] for r in rows if r["field"] == "blur"}
    assert {v for k, v in blur.items() if k.startswith("sharp/")} == {"none"}
    assert {v for k, v in blur.items() if k.startswith("defocused")} == {"severe"}
    assert {v for k, v in blur.items() if k.startswith("motion")} == {"mild"}, (
        "levels come from the profile only"
    )
    clean = [r for r in rows if r["field"] == "watermark"]
    assert len(clean) == 6 and {r["level"] for r in clean} == {"none"}
    assert all(r["occurrence_id"]["relative_path"].startswith("sharp/") for r in clean)
    side: dict[str, set[str]] = {}
    for r in rows:
        side.setdefault(r["split_group"], set()).add(r["split"])
    assert all(len(s) == 1 for s in side.values()), "a triplet is on one split side"
    assert {next(iter(s)) for s in side.values()} == {"dev", "test"}
    positive = next(r for r in rows if r["level"] == "severe")
    assert json.loads(positive["strength"]) == {"benchmark": "kwentar", "class": "defocused_blurred"}
    assert json.loads(positive["provenance"])["seed"] == 11


def test_gt_kwentar_import_resumes_and_a_changed_level_is_a_new_import(world: Path, store: Storage) -> None:
    assert run(world, store)[0]["status"] == "built"
    assert run(world, store)[0]["status"] == "resumed"
    values = copy.deepcopy(block())
    values["kwentar"]["classes"]["defocused_blurred"]["level"] = "mild"
    assert run(world, store, values)[0]["status"] == "built"
    levels = {r["level"] for r in read_benchmark_labels(store, "bench-kwentar") if r["field"] == "blur"}
    assert levels == {"none", "mild"}


def test_gt_kwentar_a_file_that_does_not_match_its_checksum_is_refused_before_any_write(
    world: Path, store: Storage
) -> None:
    victim = next((world / "datasets" / "kw" / "extracted" / "blur_dataset" / "sharp").iterdir())
    victim.write_bytes(victim.read_bytes() + b"x")
    with pytest.raises(BuildError, match="recorded size and SHA-256"):
        run(world, store)
    with pytest.raises(BuildError, match="not imported"):
        read_benchmark_labels(store, "bench-kwentar")


def test_gt_kwentar_a_same_size_file_with_other_bytes_is_refused(world: Path, store: Storage) -> None:
    victim = next((world / "datasets" / "kw" / "extracted" / "blur_dataset" / "sharp").iterdir())
    data = bytearray(victim.read_bytes())
    data[-1] ^= 0xFF  # same length, different content: only the SHA-256 can tell
    victim.write_bytes(bytes(data))
    with pytest.raises(BuildError, match="recorded size and SHA-256"):
        run(world, store)


def test_gt_kwentar_missing_recorded_file_is_refused(world: Path, store: Storage) -> None:
    victim = next((world / "datasets" / "kw" / "extracted" / "blur_dataset" / "sharp").iterdir())
    name = victim.name
    victim.unlink()
    with pytest.raises(BuildError, match=name):
        run(world, store)


def test_kwentar_identical_content_links_triplets(world: Path, store: Storage) -> None:
    base = world / "datasets" / "kw"
    folder = base / "extracted" / "blur_dataset" / "sharp"
    first, second = sorted(folder.iterdir())[:2]
    data = first.read_bytes()
    second.write_bytes(data)
    sums_path = base / "extracted.sha256.json"
    sums = json.loads(sums_path.read_text(encoding="utf-8"))
    sums[f"blur_dataset/sharp/{second.name}"] = {"bytes": len(data), "sha256": sha(data)}
    sums_path.write_text(json.dumps(sums), encoding="utf-8")
    run(world, store)
    rows = read_benchmark_labels(store, "bench-kwentar")
    selected = [
        r
        for r in rows
        if r["field"] == "blur"
        and r["occurrence_id"]["relative_path"] in {f"sharp/{first.name}", f"sharp/{second.name}"}
    ]
    assert len(selected) == 2
    assert len({(r["split"], r["split_group"]) for r in selected}) == 1


def test_kwentar_identical_content_with_conflicting_labels_is_refused(world: Path, store: Storage) -> None:
    base = world / "datasets" / "kw"
    root = base / "extracted" / "blur_dataset"
    first = next((root / "sharp").iterdir())
    second = next((root / "motion_blurred").iterdir())
    data = first.read_bytes()
    second.write_bytes(data)
    sums_path = base / "extracted.sha256.json"
    sums = json.loads(sums_path.read_text(encoding="utf-8"))
    sums[f"blur_dataset/motion_blurred/{second.name}"] = {"bytes": len(data), "sha256": sha(data)}
    sums_path.write_text(json.dumps(sums), encoding="utf-8")
    with pytest.raises(BuildError, match="conflicting benchmark labels"):
        run(world, store)


def test_pita_identical_content_shares_split(world: Path, store: Storage) -> None:
    base = world / "datasets" / "pita"
    manifest_path = base / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    data = jpeg(71)
    for item in manifest["pita"]["files"]:
        path = world / item["file"]
        table = pq.read_table(path)
        images = pa.array(
            [{"bytes": data, "path": "same.jpg"}] * table.num_rows, type=table.schema.field("image").type
        )
        table = table.set_column(table.schema.get_field_index("image"), "image", images)
        pq.write_table(table, path)
        raw = path.read_bytes()
        item.update(bytes=len(raw), sha256=sha(raw))
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    values = block()
    values["pita"]["max_images"] = 12
    run(world, store, values)
    rows = read_benchmark_labels(store, "bench-pita")
    assert len(rows) == 12
    assert len({(r["split"], r["split_group"]) for r in rows}) == 1


def test_gt_kwentar_a_file_without_the_class_suffix_is_refused(world: Path, store: Storage) -> None:
    values = copy.deepcopy(block())
    values["kwentar"]["classes"]["sharp"]["suffix"] = "_Z"
    with pytest.raises(BuildError, match="class suffix"):
        run(world, store, values)


def test_gt_pita_writes_a_capped_seeded_sample_as_files_and_labels_it_from_the_profile(
    world: Path, store: Storage
) -> None:
    out = run(world, store)[1]
    assert out["status"] == "built" and out["rows"] == 5
    rows = read_benchmark_labels(store, "bench-pita")
    assert {(r["field"], r["level"], r["label_source"]) for r in rows} == {
        ("watermark", "medium", "benchmark")
    }
    assert out["crawl"] == "gt/benchmarks/bench-pita"
    for r in rows:
        assert store.stat(f"{out['crawl']}/{r['occurrence_id']['relative_path']}") is not None
        assert json.loads(r["provenance"])["benchmark"] == "pita"
    assert run(world, store)[1]["status"] == "resumed"
    other = copy.deepcopy(block())
    other["pita"].update(seed=12, level="obvious", max_images=3)
    again = run(world, store, other)[1]
    assert again["rows"] == 3
    assert {r["level"] for r in read_benchmark_labels(store, "bench-pita")} == {"obvious"}


def test_gt_pita_files_that_differ_from_the_manifest_are_refused(world: Path, store: Storage) -> None:
    path = world / "datasets" / "pita" / "default" / "val" / "0000.parquet"
    path.write_bytes(path.read_bytes() + b"\0")
    with pytest.raises(BuildError, match="recorded size and SHA-256"):
        run(world, store)


@pytest.mark.parametrize(
    ("path", "value", "fragment"),
    [
        ("kwentar.classes", {"sharp": {"level": "none", "suffix": "_S", "clean_fields": []}}, "defect class"),
        ("kwentar.classes.sharp.level", "very", "level"),
        ("kwentar.classes.sharp.clean_fields", ["blur"], "clean_fields"),
        ("kwentar.root", "/abs/path", "project-relative"),
        ("kwentar.checksums", "../up.json", "project-relative"),
        ("kwentar.dev_fraction", 1.0, "dev_fraction"),
        ("kwentar.seed", -1, "seed"),
        ("pita.level", "mild", "level"),
        ("pita.max_images", 0, "max_images"),
        ("pita.manifest", "C:/x.json", "project-relative"),
    ],
)
def test_gt_benchmark_values_are_refused_when_bad(path: str, value: Any, fragment: str) -> None:
    values = copy.deepcopy(block())
    cur: Any = values
    parts = path.split(".")
    for part in parts[:-1]:
        cur = cur[part]
    cur[parts[-1]] = value
    with pytest.raises(GroundTruthConfigError, match=fragment):
        BenchmarkSettings.from_values(values)


def test_gt_benchmark_block_rejects_unknown_and_missing_keys_and_is_optional() -> None:
    assert BenchmarkSettings.from_values(None) is None
    for victim in ("source_id", "seed", "classes"):
        values = copy.deepcopy(block())
        del values["kwentar"][victim]
        with pytest.raises(GroundTruthConfigError, match="missing"):
            BenchmarkSettings.from_values(values)
    values = copy.deepcopy(block())
    values["extra"] = {}
    with pytest.raises(GroundTruthConfigError, match="unknown key"):
        BenchmarkSettings.from_values(values)
    only_pita = {"pita": block()["pita"]}
    parsed = BenchmarkSettings.from_values(only_pita)
    assert parsed is not None and parsed.kwentar is None and parsed.pita is not None


def test_gt_split_groups_is_seeded_and_leaves_both_sides_a_group() -> None:
    groups = [f"g{i}" for i in range(7)]
    a = split_groups(groups, 0.5, Stream(1, "s"))
    assert a == split_groups(groups, 0.5, Stream(1, "s")) and set(a.values()) == {"dev", "test"}
    assert a != split_groups(groups, 0.5, Stream(2, "s"))
    assert sum(1 for v in split_groups(groups, 0.99, Stream(1, "s")).values() if v == "test") >= 1
    assert sum(1 for v in split_groups(groups, 0.01, Stream(1, "s")).values() if v == "dev") >= 1
