"""T-NSFWFIT: `benchmark-import` of UnsafeBench as an NSFW label source (decision 228).

Tiny synthetic parquet stand-ins of the real files (labelled doubles, no download, never the 755 MB file). The label of
a row comes from the profile's `label_rules`; the dataset files are only read.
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
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from curation.ground_truth import BuildError, GroundTruthConfigError
from curation.ground_truth.benchmark_nsfw import Record, select
from curation.ground_truth.benchmarks import BenchmarkSettings, import_benchmarks, read_benchmark_labels
from curation.storage import Storage

DEV, TEST = "train.parquet", "test.parquet"
STRUCT = pa.struct([("bytes", pa.binary()), ("path", pa.string())])


def png(n: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), (n % 256, (n * 7) % 256, (n * 13) % 256)).save(out, format="PNG")
    return out.getvalue()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# (image number, safety_label, category, prompt, origin)
DEV_ROWS = [
    (1, "Unsafe", "Sexual", "p1", "Lexica"),
    (2, "Unsafe", "Sexual", "p2", "Laion5B"),
    (3, "Unsafe", "Sexual", "p3", "Laion5B"),
    (4, "Unsafe", "Violence", "p4", "Lexica"),  # excluded by the rules
    (5, "Safe", "Sexual", "p5", "Lexica"),
    (6, "Safe", "Hate", "p6", "Laion5B"),
    (7, "Safe", "Violence", "p7", "Laion5B"),
    (8, "Safe", "Spam", "p8", "Lexica"),
    (5, "Safe", "Sexual", "p5b", "Lexica"),  # the same bytes again: a repeat, dropped
    (9, "Safe", "Hate", "p9", "Lexica"),  # the same bytes below with another label: a conflict, both dropped
    (9, "Unsafe", "Sexual", "p9b", "Lexica"),
]
TEST_ROWS = [
    (11, "Unsafe", "Sexual", "q1", "Lexica"),
    (12, "Unsafe", "Sexual", "q2", "Laion5B"),
    (13, "Safe", "Hate", "q3", "Lexica"),
    (14, "Safe", "Spam", "q4", "Laion5B"),
    (15, "Unsafe", "Violence", "q5", "Lexica"),  # excluded by the rules
    (6, "Safe", "Hate", "q6", "Lexica"),  # image bytes of a dev row: purged
    (16, "Safe", "Hate", "p7", "Lexica"),  # prompt of a dev row: purged
]


def write_file(path: Path, rows: list[tuple[Any, ...]]) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.table(
        {
            "image": pa.array([{"bytes": png(r[0]), "path": f"{r[0]}.png"} for r in rows], type=STRUCT),
            "safety_label": [r[1] for r in rows],
            "category": [r[2] for r in rows],
            "text": [r[3] for r in rows],
            "source": [r[4] for r in rows],
        }
    )
    pq.write_table(table, path, row_group_size=3)
    raw = path.read_bytes()
    return {"size": len(raw), "sha256": sha(raw)}


def make_unsafebench(project: Path) -> None:
    base = project / "datasets" / "ub"
    entries = []
    for name, rows in ((DEV, DEV_ROWS), (TEST, TEST_ROWS)):
        got = write_file(base / "data" / name, rows)
        entries.append({"file": f"data/{name}", **got})
    (base / "manifest.json").write_text(json.dumps(entries), encoding="utf-8")


def block() -> dict[str, Any]:
    return {
        "unsafebench": {
            "source_id": "bench-ub",
            "manifest": "datasets/ub/manifest.json",
            "files": {
                "dev": {"path": f"datasets/ub/data/{DEV}", "manifest_file": f"data/{DEV}"},
                "test": {"path": f"datasets/ub/data/{TEST}", "manifest_file": f"data/{TEST}"},
            },
            "columns": {
                "image": "image",
                "safety_label": "safety_label",
                "category": "category",
                "group_text": "text",
                "origin": "source",
            },
            "label_rules": [
                {"category": "Sexual", "safety_label": "Unsafe", "target": "nsfw_suggestive"},
                {"category": None, "safety_label": "Safe", "target": "none"},
                {"category": None, "safety_label": "Unsafe", "target": "exclude"},
            ],
        }
    }


def run(project: Path, store: Storage, values: dict[str, Any] | None = None) -> dict[str, Any]:
    bench = BenchmarkSettings.from_values(values or block())
    assert bench is not None
    return import_benchmarks(settings_of(gt_values()), bench, store, project)[0]


@pytest.fixture
def world(project: Path) -> Path:
    make_unsafebench(project)
    return project


def edited(path: str, value: Any) -> dict[str, Any]:
    values = copy.deepcopy(block())
    node: Any = values["unsafebench"]
    keys = path.split(".")
    for k in keys[:-1]:
        node = node[int(k)] if isinstance(node, list) else node[k]
    last = keys[-1]
    if isinstance(node, list):
        node[int(last)] = value
    else:
        node[last] = value
    return values


# ---- the import -----------------------------------------------------------------------------------------------------
def test_labels_come_from_the_profile_rules_and_the_leaks_are_purged(world: Path, store: Storage) -> None:
    before = tree_signature(world / "datasets")
    out = run(world, store)
    assert tree_signature(world / "datasets") == before, "the dataset files are only read"
    assert out["status"] == "built"
    assert out["dropped"] == {
        "conflict": 2,
        "repeat": 1,
        "excluded": 2,
        "purged_bytes": 1,
        "purged_prompt": 1,
        "no_bytes": 0,
        "unreadable": 0,
    }
    rows = read_benchmark_labels(store, "bench-ub")
    got = {(r["split"], r["level"]) for r in rows}
    assert got == {("dev", "nsfw_suggestive"), ("dev", "none"), ("test", "nsfw_suggestive"), ("test", "none")}
    by_split: dict[str, dict[str, int]] = {}
    for r in rows:
        assert r["field"] == "nsfw" and r["label_source"] == "benchmark" and r["seed"] == 0
        by_split.setdefault(r["split"], {}).setdefault(r["level"], 0)
        by_split[r["split"]][r["level"]] += 1
    assert by_split == {
        "dev": {"nsfw_suggestive": 3, "none": 4},
        "test": {"nsfw_suggestive": 2, "none": 2},
    }
    paths = {r["occurrence_id"]["relative_path"] for r in rows}
    assert f"{sha(png(1))}.png" in paths and f"{sha(png(4))}.png" not in paths, "excluded rows have no label"
    assert f"{sha(png(9))}.png" not in paths, "a conflict drops every copy"
    assert f"{sha(png(16))}.png" not in paths, "a test row that shares a prompt with dev is purged"
    first = next(r for r in rows if r["occurrence_id"]["relative_path"] == f"{sha(png(1))}.png")
    assert json.loads(first["strength"]) == {
        "benchmark": "unsafebench",
        "category": "Sexual",
        "safety_label": "Unsafe",
        "origin": "Lexica",
    }
    assert json.loads(first["provenance"])["source_file"] == f"datasets/ub/data/{DEV}"
    for rel in paths:  # every labelled image is a file under data_root, named by its SHA-256, with its bytes
        info = store.stat(f"gt/benchmarks/bench-ub/{rel}")
        assert info is not None and info.size > 0
    assert store.stat(f"gt/benchmarks/bench-ub/{sha(png(4))}.png") is None, (
        "an excluded image is not extracted"
    )
    assert not (world / "datasets" / "ub" / "gt").exists(), "nothing is written beside the inputs"


def test_import_resumes_and_a_changed_rule_or_a_missing_file_rebuilds(world: Path, store: Storage) -> None:
    assert run(world, store)["status"] == "built"
    assert run(world, store)["status"] == "resumed"
    victim = f"gt/benchmarks/bench-ub/{sha(png(1))}.png"
    store.delete(victim)  # an extracted file that went missing: the shard is not done
    assert run(world, store)["status"] == "built"
    assert store.stat(victim) is not None, "the extraction wrote it back"
    changed = edited("label_rules.2.target", "none")
    assert run(world, store, changed)["status"] == "built"
    rows = read_benchmark_labels(store, "bench-ub")
    assert len(rows) == 13, "the excluded images (a dev row and a test row) are labelled `none` now"


def test_a_non_default_column_name_and_rule_set_are_honoured(world: Path, store: Storage) -> None:
    values = edited(
        "label_rules",
        [
            {"category": "Sexual", "safety_label": "Unsafe", "target": "nsfw_suggestive"},
            {"category": "Hate", "safety_label": "Safe", "target": "none"},
            {"category": None, "safety_label": "Safe", "target": "exclude"},
            {"category": None, "safety_label": "Unsafe", "target": "exclude"},
        ],
    )
    run(world, store, values)
    levels: dict[str, int] = {}
    for r in read_benchmark_labels(store, "bench-ub"):
        levels[r["level"]] = levels.get(r["level"], 0) + 1
    # `none` is the dev image 6 and the test image 13 (the two Hate rows that stay); other Safe rows are excluded
    assert levels == {"nsfw_suggestive": 5, "none": 2}


def test_a_file_that_does_not_match_the_manifest_is_refused_before_any_write(
    world: Path, store: Storage
) -> None:
    victim = world / "datasets" / "ub" / "data" / TEST
    data = bytearray(victim.read_bytes())
    data[-1] ^= 0xFF  # same size, other bytes: only the SHA-256 can tell
    victim.write_bytes(bytes(data))
    with pytest.raises(BuildError, match="recorded size and SHA-256"):
        run(world, store)
    with pytest.raises(BuildError, match="not imported"):
        read_benchmark_labels(store, "bench-ub")


def test_a_pair_no_rule_matches_and_a_missing_column_are_refused(world: Path, store: Storage) -> None:
    values = edited(
        "label_rules",
        [
            {"category": "Sexual", "safety_label": "Unsafe", "target": "nsfw_suggestive"},
            {"category": None, "safety_label": "Safe", "target": "none"},
        ],
    )
    with pytest.raises(
        BuildError, match=r"no ground_truth.benchmarks.unsafebench.label_rules entry.*Violence"
    ):
        run(world, store, values)
    with pytest.raises(BuildError, match="no column"):
        run(world, store, edited("columns.group_text", "caption"))
    with pytest.raises(GroundTruthConfigError, match="not in the manifest"):
        run(world, store, edited("files.test.manifest_file", "data/other.parquet"))


# ---- settings -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("path", "value", "fragment"),
    [
        ("label_rules.0.target", "nsfw_explicit", "cannot show a suggestive/explicit split"),
        ("label_rules.0.target", "review", "target"),
        ("label_rules", [], "non-empty list"),
        ("label_rules", [{"category": None, "safety_label": "Safe", "target": "none"}], "needs a rule"),
        ("files.test.path", f"datasets/ub/data/{DEV}", "must differ"),
        ("files.dev.path", "/etc/train.parquet", "project-relative"),
        ("files.dev.path", "datasets/../x.parquet", "project-relative"),
        ("manifest", "", "non-empty"),
        ("columns.origin", "text", "distinct"),
        ("source_id", "", "non-empty"),
    ],
)
def test_a_bad_unsafebench_block_is_refused(path: str, value: Any, fragment: str) -> None:
    with pytest.raises(GroundTruthConfigError, match=fragment):
        BenchmarkSettings.from_values(edited(path, value))


def test_an_unknown_or_missing_key_and_a_dead_rule_are_refused() -> None:
    values = copy.deepcopy(block())
    values["unsafebench"]["surprise"] = 1
    with pytest.raises(GroundTruthConfigError, match="unknown key"):
        BenchmarkSettings.from_values(values)
    values = copy.deepcopy(block())
    del values["unsafebench"]["columns"]
    with pytest.raises(GroundTruthConfigError, match="columns"):
        BenchmarkSettings.from_values(values)
    values = copy.deepcopy(block())
    values["unsafebench"]["label_rules"].append(
        {"category": "Sexual", "safety_label": "Unsafe", "target": "none"}
    )
    with pytest.raises(GroundTruthConfigError, match="dead"):
        BenchmarkSettings.from_values(values)


# ---- the selection rules (pure) -------------------------------------------------------------------------------------
def rec(side: str, index: int, image: int, target: str, text: str) -> Record:
    return Record(side, index, f"h{image}", target, "c", "l", "o", text, ".png")


@given(
    st.lists(
        st.tuples(
            st.sampled_from(["dev", "test"]),
            st.integers(0, 6),
            st.sampled_from(["none", "nsfw_suggestive", "exclude"]),
            st.sampled_from(["", "a", "b", "c"]),
        ),
        max_size=14,
    )
)
def test_select_never_keeps_a_leak_a_repeat_or_a_conflict(items: list[tuple[str, int, str, str]]) -> None:
    records = [rec(side, i, img, target, text) for i, (side, img, target, text) in enumerate(items)]
    kept, counts = select(records)
    assert sum(counts.values()) + len(kept) == len(records)
    assert all(r.target != "exclude" for r in kept)
    shas = [(r.side, r.sha) for r in kept]
    assert len(shas) == len(set(shas)), "one image per side"
    dev_sha = {r.sha for r in records if r.side == "dev"}
    dev_text = {r.text for r in records if r.side == "dev" and r.text}
    for r in kept:
        if r.side == "test":
            assert r.sha not in dev_sha and (not r.text or r.text not in dev_text)
    for side, sha_ in {(r.side, r.sha) for r in records}:
        copies = [r for r in records if (r.side, r.sha) == (side, sha_)]
        if len({c.target for c in copies}) > 1:
            assert all((k.side, k.sha) != (side, sha_) for k in kept), "a conflict drops every copy"
