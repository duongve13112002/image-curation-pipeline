"""T-KWHOLD (decisions 549, 565, 570): the extras builder writes a held-out key of never-seen public items, refuses every
item an earlier build used (by item id and by file sha256) and reports both overlap counts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from experiments.e2elarge.build import build_corpus
from experiments.e2elarge.extras import (
    _hex,
    build_extras,
    digest_values,
    overlap_counts,
    plan_extras_report,
    spec_from_mapping,
    used_items,
)
from experiments.e2elarge.install import read_index
from experiments.e2elarge.sources import discover_set
from experiments.e2elarge.spec import CorpusSpec, SpecError
from experiments.e2elarge.spec import spec_from_mapping as corpus_spec
from experiments.e2elarge.test_extras import extras_values
from experiments.e2elarge.tiny_corpus import make_project, short_project_root, tiny_values


def held_values(used: list[dict[str, Any]], **over: Any) -> dict[str, Any]:
    return extras_values(
        output_root="xh",
        seed=11,
        source={"name": "calh", "key_kind": "wrong_folder"},
        folders={"numbered": 1, "plain": 1, "translated": 1, "ambiguous": 1},
        own_per_folder=1,
        misplaced_per_folder=1,
        dev_share=None,
        side="held_out",
        used_inputs=used,
        **over,
    )


@pytest.fixture(scope="module")
def world() -> dict[str, Any]:
    root = short_project_root()
    make_project(root, per_class=20)
    base = corpus_spec(tiny_values(root, gold=False), root)
    build_corpus(base, log=lambda s: None)
    cal = spec_from_mapping(extras_values(), root, base)  # an earlier calibration extras build
    build_extras(cal, log=lambda s: None)
    cal_rows = pq.read_table(cal.output_root / "label_table.parquet").to_pylist()
    # three unused public files listed only by content id (as the S1 export of a run root lists them)
    taken = set(used_items(base)) | {r["source_item_id"] for r in cal_rows}
    free = [i for e in base["public_sets"] for items in discover_set(base, e).values() for i in items]
    free = [i for i in free if i.item_id not in taken][:3]
    ids_file = root / "seen_ids.parquet"
    pq.write_table(
        pa.table(
            {"content_id": ["sha256:" + hashlib.sha256(Path(i.path).read_bytes()).hexdigest() for i in free]}
        ),
        ids_file,
    )
    used: list[dict[str, Any]] = [
        {
            "kind": "label_table",
            "path": str((cal.output_root / "label_table.parquet").relative_to(root)),
            "column": None,
        },
        {"kind": "content_ids", "path": "seen_ids.parquet", "column": "content_id"},
    ]
    logs: list[str] = []
    xs = spec_from_mapping(held_values(used), root, base)
    dry = plan_extras_report(xs)
    report = build_extras(xs, log=logs.append)
    rows = pq.read_table(xs.output_root / "label_table.parquet").to_pylist()
    return {
        "root": root, "base": base, "cal_rows": cal_rows, "free": free, "xs": xs, "dry": dry,
        "report": report, "rows": rows, "logs": logs, "used": used,
    }  # fmt: skip


def test_a_held_out_build_writes_a_held_out_key_of_test_rows_only(world: dict[str, Any]) -> None:
    xs, rows = world["xs"], world["rows"]
    assert rows and {r["split"] for r in rows} == {"held_out"} and {r["fit_split"] for r in rows} == {""}
    index = json.loads((xs.output_root / "key_index.json").read_text(encoding="utf-8"))
    assert set(index) == {"held_out"} and list(index["held_out"]["scenarios"]) == [xs.scenario_id]
    key_root, scenarios = read_index(xs.output_root, "held_out", world["root"])  # what `install-key` reads
    assert scenarios == {xs.scenario_id: "wrong_folder"} and key_root.is_dir()
    labels = pq.read_table(next(key_root.rglob("labels_gt*.parquet"))).to_pylist()
    assert len(labels) == len(rows) and {r["split"] for r in labels} == {"test"}
    assert world["dry"]["held_out_files"] == len(rows) and world["dry"]["side"] == "held_out"
    assert xs.scenario_id != spec_from_mapping(extras_values(), world["root"], world["base"]).scenario_id


def test_main_overlap_uses_historical_hashes_not_current_sources(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(*args: Any) -> Path:
        raise AssertionError("historical sources must not be reopened")

    monkeypatch.setattr("experiments.e2elarge.extras.source_path", unavailable)
    report = build_extras(world["xs"], log=lambda _: None)
    assert report["overlap"] == {"by_item_id": 0, "by_sha256": 0}


def test_no_item_of_any_earlier_build_is_taken_and_both_overlaps_are_zero(world: dict[str, Any]) -> None:
    rows = world["rows"]
    mine = {r["source_item_id"] for r in rows}
    assert not mine & set(used_items(world["base"]))
    assert not mine & {r["source_item_id"] for r in world["cal_rows"]}  # by item id (label table input)
    assert not mine & {i.item_id for i in world["free"]}  # by sha256 alone (content-id input)
    assert not {r["sha256"] for r in rows} & {r["sha256"] for r in world["cal_rows"]}
    assert world["report"]["overlap"] == {"by_item_id": 0, "by_sha256": 0}
    assert "overlap with earlier builds: by item id 0, by sha256 0" in world["logs"]


def test_the_content_id_input_changes_the_plan(world: dict[str, Any]) -> None:
    """Override test: the content-id input reaches the used hashes (the build bans by them); left out, it does not."""
    from experiments.e2elarge.extras import read_used_inputs

    listed = {hashlib.sha256(Path(i.path).read_bytes()).hexdigest() for i in world["free"]}
    with_ids = read_used_inputs(world["xs"])[1]
    without = read_used_inputs(
        spec_from_mapping(held_values(world["used"][:1]), world["root"], world["base"])
    )[1]
    assert listed <= set(with_ids) and not listed & set(without)


def test_earlier_label_table_item_ids_are_excluded(world: dict[str, Any]) -> None:
    from experiments.e2elarge.extras import all_used_ids

    earlier = {r["source_item_id"] for r in world["cal_rows"] if not r["is_gold_copy"]}
    assert earlier
    assert earlier <= set(all_used_ids(world["xs"]))


def test_a_calibration_spec_keeps_the_digest_its_builds_carry(world: dict[str, Any]) -> None:
    values = extras_values()
    xs = spec_from_mapping(values, world["root"], world["base"])
    legacy = {k: v for k, v in xs.values.items() if k not in ("side", "used_inputs")}
    old = hashlib.sha256(
        (json.dumps(legacy, sort_keys=True, ensure_ascii=False) + world["base"].digest).encode()
    ).hexdigest()
    assert xs.digest == old and digest_values(xs.values) == legacy
    assert world["xs"].digest != old  # the held-out spec's keys enter its digest


@pytest.mark.parametrize(
    "bad",
    [
        {"dev_share": 0.5},  # held_out has no dev rows
        {"used_inputs": []},  # held_out must list what it must not repeat
        {"used_inputs": [{"kind": "label_table", "path": "seen_ids.parquet", "column": "x"}]},
        {"used_inputs": [{"kind": "content_ids", "path": "seen_ids.parquet", "column": None}]},
        {"used_inputs": [{"kind": "content_ids", "path": "missing.parquet", "column": "content_id"}]},
        {"used_inputs": [{"kind": "content_ids", "path": "../outside.parquet", "column": "content_id"}]},
        {"used_inputs": [{"kind": "other", "path": "seen_ids.parquet", "column": None}]},
        {"used_inputs": [{"kind": "content_ids", "path": "seen_ids.parquet"}]},
        {"used_inputs": 2 * [{"kind": "content_ids", "path": "seen_ids.parquet", "column": "content_id"}]},
        {"side": "both"},
    ],
)
def test_refusals(world: dict[str, Any], bad: dict[str, Any]) -> None:
    used = [{"kind": "content_ids", "path": "seen_ids.parquet", "column": "content_id"}]
    with pytest.raises(SpecError):
        spec_from_mapping({**held_values(used), **bad}, world["root"], world["base"])


def test_a_calibration_side_without_a_dev_share_is_refused(world: dict[str, Any]) -> None:
    with pytest.raises(SpecError, match="dev_share"):
        spec_from_mapping(extras_values(dev_share=None), world["root"], world["base"])


def test_a_missing_column_or_a_bad_hash_is_refused(world: dict[str, Any]) -> None:
    root = world["root"]
    pq.write_table(pa.table({"content_id": ["not-a-hash"]}), root / "bad_ids.parquet")
    for used in (
        [{"kind": "content_ids", "path": "seen_ids.parquet", "column": "nope"}],
        [{"kind": "content_ids", "path": "bad_ids.parquet", "column": "content_id"}],
        [{"kind": "label_table", "path": "seen_ids.parquet", "column": None}],
    ):
        with pytest.raises(SpecError):
            plan_extras_report(spec_from_mapping(held_values(used), root, world["base"]))


def test_overlap_counts() -> None:
    rows = [{"source_item_id": "a/1", "sha256": "x"}, {"source_item_id": "a/2", "sha256": "y"}]
    assert overlap_counts(rows, {"a/1"}, {"y", "z"}) == {"by_item_id": 1, "by_sha256": 1}
    assert overlap_counts(rows, set(), set()) == {"by_item_id": 0, "by_sha256": 0}


@settings(max_examples=80, derandomize=True, deadline=None)
@given(st.text(alphabet="0123456789abcdefABCDEF:sha2", max_size=72), st.booleans())
def test_hash_reader_property(text: str, prefix: bool) -> None:
    value = ("sha256:" if prefix else "") + text
    ok = len(text) == 64 and set(text) <= set("0123456789abcdef")
    if ok:
        assert _hex(value, "t") == text
    else:
        with pytest.raises(SpecError):
            _hex(value, "t")


def test_spec_files_load_with_the_new_keys() -> None:
    """Both shipped extras specs state the new keys (a missing key is refused)."""
    import yaml

    here = Path(__file__).parent
    for name in ("corpus.extras.e2elarge.yaml", "corpus.extras2.e2elarge.yaml"):
        raw = yaml.safe_load((here / name).read_text(encoding="utf-8"))
        assert raw["side"] == "calibration" and raw["used_inputs"] == []


_ = CorpusSpec  # imported for the type of the fixture's base
