"""Calibration-only extras (T-E2EX): spec refusals, the dry plan equals the build, balance, content uniqueness, held-out untouched.

TEST-ONLY: a tiny synthetic project (noise images) from `tiny_corpus`; the main corpus is built first, as the procedure requires.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from curation.fit.pairs import label_keyword, truth_of
from experiments.e2elarge.build import build_corpus
from experiments.e2elarge.extras import (
    _SCHEMA,
    balance_table,
    build_extras,
    expected_pairs,
    extra_rows,
    key_rows,
    plan_extras,
    plan_extras_report,
    spec_from_mapping,
    used_items,
    v_name,
    verify_unique,
)
from experiments.e2elarge.layout import load_names, metadata_files
from experiments.e2elarge.spec import CorpusSpec, SpecError
from experiments.e2elarge.spec import spec_from_mapping as corpus_spec
from experiments.e2elarge.tiny_corpus import make_project, short_project_root, tiny_values


def extras_values(**over: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "base_spec": "unused.yaml",  # the base spec object is passed in; the path is never read
        "output_root": "x",
        "seed": 7,
        "workers": 2,
        "source": {"name": "calx", "key_kind": "wrong_folder"},
        "folders": {"numbered": 1, "plain": 2, "translated": 2, "ambiguous": 1},
        "keyword_origin_shares": {"text_file": 0.5, "csv": 0.25, "folder_name": 0.25},
        "own_per_folder": 1,
        "misplaced_per_folder": 2,
        "dev_share": 0.5,
        "side": "calibration",
        "used_inputs": [],
    }
    values.update(over)
    return values


@pytest.fixture(scope="module")
def main() -> tuple[Path, CorpusSpec]:
    root = short_project_root()
    make_project(root)
    spec = corpus_spec(tiny_values(root, gold=False), root)
    build_corpus(spec, log=lambda s: None)
    return root, spec


@pytest.fixture(scope="module")
def built(main: tuple[Path, CorpusSpec]) -> dict[str, Any]:
    root, base = main
    before = (base.output_root / "label_table.parquet").read_bytes()
    xs = spec_from_mapping(extras_values(), root, base)
    dry = plan_extras_report(xs)
    report = build_extras(xs, log=lambda s: None)
    rows = pq.read_table(xs.output_root / "label_table.parquet").to_pylist()
    return {"xs": xs, "dry": dry, "report": report, "rows": rows, "base": base, "main_before": before}


# ---- the spec --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", sorted(_SCHEMA))
def test_a_missing_key_is_refused(main: tuple[Path, CorpusSpec], key: str) -> None:
    raw = extras_values()
    del raw[key]
    with pytest.raises(SpecError, match=key):
        spec_from_mapping(raw, main[0], main[1])


def test_unknown_key_and_bad_values_are_refused(main: tuple[Path, CorpusSpec]) -> None:
    root, base = main
    for bad in (
        {"surprise": 1},
        {"dev_share": 1.0},
        {"dev_share": 0.0},
        {"own_per_folder": 0},
        {"misplaced_per_folder": 0},
        {
            "folders": {"numbered": 1, "plain": 0, "translated": 0, "ambiguous": 0}
        },  # one folder: nothing to misplace into
        {"source": {"name": "web-folders", "key_kind": "wrong_folder"}},  # a source of the main corpus
        {"source": {"name": "a b", "key_kind": "wrong_folder"}},
        {"source": {"name": "calx", "key_kind": "composed_crawl_x"}},
        {"output_root": "o"},  # the main corpus's output root
        {"output_root": "o/inside"},
        {"output_root": "../outside"},
    ):
        with pytest.raises(SpecError):
            spec_from_mapping(extras_values(**bad), root, base)


def test_non_default_override_changes_the_plan(main: tuple[Path, CorpusSpec]) -> None:
    root, base = main
    a = plan_extras_report(spec_from_mapping(extras_values(), root, base))
    b = plan_extras_report(
        spec_from_mapping(extras_values(misplaced_per_folder=1, own_per_folder=2), root, base)
    )
    assert a["misplaced"] == 12 and b["misplaced"] == 6 and a["own"] == 6 and b["own"] == 12


def merged_values(k: int = 2, count: int = 2) -> dict[str, Any]:
    return extras_values(
        folders={"numbered": 0, "plain": 0, "translated": 0, "ambiguous": 0, "merged": count},
        merged_keywords_per_folder=k,
        own_per_folder=6,
        misplaced_per_folder=1,
        keyword_origin_shares={"text_file": 0.01, "csv": 0, "folder_name": 0.99},
    )


def test_merged_plan_and_key_truth(main: tuple[Path, CorpusSpec]) -> None:
    root, base = main
    xs = spec_from_mapping(merged_values(), root, base)
    names = load_names(base.names_file)
    plan = plan_extras(xs, names, {})
    assert plan == plan_extras(xs, names, {})
    assert len(plan.folders) == 2
    assert all(f.origin == "text_file" and len(f.keywords) == 2 for f in plan.folders)
    assert not set(plan.folders[0].keywords) & set(plan.folders[1].keywords)
    for folder in plan.folders:
        own = [o for o in plan.outs if o.folder == folder.name and o.kind == "base"]
        assert sorted(Counter(o.true_tags for o in own).values()) == [3, 3]
        assert {o.true_tags[0] for o in own} == set(folder.keywords)
    assert all(len(o.true_tags) == 1 for o in plan.outs)
    assert all(o.true_tags[0] not in o.folder_keywords for o in plan.outs if o.kind == "off_topic")
    rows = extra_rows(xs, plan, None)
    labels, _ = key_rows(xs, rows)
    files = [
        {
            "source_id": xs.scenario_id,
            "relative_path": r["relative_path_in_source"],
            "status": "ok",
            "content_id": r["source_item_id"],
            "folder": r["folder_name"],
        }
        for r in rows
    ]
    truth, _ = truth_of(xs.scenario_id, labels, files)
    for row in rows:
        if row["folder_correct"]:
            t = truth[row["source_item_id"]]
            for keyword in row["folder_concept_tags"]:
                assert label_keyword(keyword, t) == (keyword in row["true_tags"])
    report = plan_extras_report(xs)
    assert report["folders"]["merged"] == report["multi_keyword_folders"] == 2
    changed_seed = spec_from_mapping({**merged_values(), "seed": 8}, root, base)
    assert plan != plan_extras(changed_seed, names, {})
    values = copy.deepcopy(base.values)
    fs = values["layout"]["folder_source"]
    fs["keyword_separator"] = ";"
    fs["description_template"] = "Classes: {keywords} ({dataset})"
    changed_base = dataclasses.replace(base, values=values)
    raw = merged_values()
    raw["keyword_origin_shares"] = {"text_file": 0, "csv": 1, "folder_name": 0}
    csv_spec = spec_from_mapping(raw, root, changed_base)
    csv_plan = plan_extras(csv_spec, names, {})
    csv_bytes = b"".join(metadata_files(csv_spec.view, csv_plan).values())
    assert all(f.origin == "csv" for f in csv_plan.folders)
    assert b";" in csv_bytes and b"Classes:" in csv_bytes


def test_merged_three_and_refusals(main: tuple[Path, CorpusSpec]) -> None:
    root, base = main
    names = load_names(base.names_file)
    xs = spec_from_mapping(merged_values(3), root, base)
    plan = plan_extras(xs, names, {})
    assert all(len(f.keywords) == 3 for f in plan.folders)
    assert plan != plan_extras(spec_from_mapping(merged_values(2), root, base), names, {})
    for change in (
        {"merged_keywords_per_folder": 1},
        {"own_per_folder": 5},
        {"merged_keywords_per_folder": True},
        {"keyword_origin_shares": {"text_file": 0, "csv": 0, "folder_name": 1}},
    ):
        with pytest.raises(SpecError):
            spec_from_mapping({**merged_values(), **change}, root, base)
    for key in ("merged_keywords_per_folder", "folders.merged"):
        raw = merged_values()
        if key == "folders.merged":
            del raw["folders"]["merged"]
        else:
            del raw[key]
        with pytest.raises(SpecError, match="supplied together"):
            spec_from_mapping(raw, root, base)
    with pytest.raises(SpecError, match="folders.merged"):
        plan_extras(spec_from_mapping(merged_values(count=100), root, base), names, {})
    with pytest.raises(SpecError, match="folders.merged"):
        spec_from_mapping(merged_values(count=0), root, base)


def test_legacy_spec_digest_is_unchanged(main: tuple[Path, CorpusSpec]) -> None:
    root, base = main
    raw = extras_values()
    xs = spec_from_mapping(raw, root, base)
    legacy = {k: v for k, v in raw.items() if k not in ("side", "used_inputs")}
    expected = hashlib.sha256(
        (json.dumps(legacy, sort_keys=True, ensure_ascii=False) + base.digest).encode()
    ).hexdigest()
    assert xs.digest == expected
    plan = dataclasses.asdict(plan_extras(xs, load_names(base.names_file), {}))
    for out in plan["outs"]:
        out["src"].pop("path")
    body = json.dumps(plan, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert hashlib.sha256(body.encode()).hexdigest() == (
        "246347176c45cac42a2a5a82261984164ed14d1fb20c16da414df3f377154b46"
    )


@settings(max_examples=60, derandomize=True, deadline=None)
@given(st.text(max_size=12))
def test_source_name_validator_property(text: str) -> None:
    ok = bool(text) and not any(c in text for c in "/\\ \t\n")
    if ok:
        assert v_name(text, "p") == text
    else:
        with pytest.raises(SpecError):
            v_name(text, "p")


# ---- the dry plan and the build --------------------------------------------------------------------------------------
def test_dry_plan_equals_the_build(built: dict[str, Any]) -> None:
    dry, report = built["dry"], built["report"]
    assert dry["expected_pairs"] == report["expected_pairs"]
    assert dry["files"] == report["label_rows"] == len(built["rows"])
    assert dry["by_fit_split"] == report["by_fit_split"]


def test_expected_pairs_have_every_binding_cell(built: dict[str, Any]) -> None:
    pairs = built["dry"]["expected_pairs"]
    for split in ("dev", "test"):
        assert pairs["own"][split]["absent"] > 0 and pairs["own"][split]["present"] > 0
        assert pairs["keyword"][split]["absent"] > 0
        assert pairs["candidate"][split]["present"] > 0


def test_split_is_balanced_per_stratum(built: dict[str, Any]) -> None:
    rows = built["rows"]
    xs = built["xs"]
    cells: Counter[tuple[str, str]] = Counter(
        (("own" if r["folder_correct"] else f"mis{len(r['folder_concept_tags'])}"), r["fit_split"])
        for r in rows
    )
    for stratum in {s for s, _ in cells}:
        dev, test = cells[(stratum, "dev")], cells[(stratum, "test")]
        assert abs(dev - test) <= 1, (stratum, dev, test)  # dev_share 0.5: floor or ceil of half
    assert xs["dev_share"] == 0.5


def test_misplaced_images_sit_in_another_folder_whose_class_exists(built: dict[str, Any]) -> None:
    rows = built["rows"]
    keywords = {tuple(r["folder_concept_tags"]) for r in rows if r["folder_correct"]}
    off = [r for r in rows if r["off_topic"]]
    assert off
    for r in off:
        assert tuple(r["true_tags"]) in keywords  # the true folder is a folder of this source
        assert tuple(r["true_tags"]) != tuple(r["folder_concept_tags"])
        assert r["forbidden_outcomes"] == [] and r["expected_tags"] == r["true_tags"]


def test_extras_are_calibration_only_and_leave_the_main_corpus_alone(built: dict[str, Any]) -> None:
    xs: Any = built["xs"]
    assert {r["split"] for r in built["rows"]} == {"calibration"}
    assert (built["base"].output_root / "label_table.parquet").read_bytes() == built["main_before"]
    index = (xs.output_root / "key_index.json").read_text(encoding="utf-8")
    assert '"held_out"' not in index and '"calibration"' in index
    assert not list(xs.output_root.glob("crawl/heldout/**/*"))


def test_extras_are_content_unique_against_both_sides(built: dict[str, Any]) -> None:
    base: CorpusSpec = built["base"]
    used = used_items(base)
    assert all(r["source_item_id"] not in used for r in built["rows"])  # an unused item
    hashes: set[str] = set()
    for item in used:
        name, rest = item.split("/", 1)
        hashes.add(hashlib.sha256((base.source_roots[name] / rest).read_bytes()).hexdigest())
    mine = {r["sha256"] for r in built["rows"]}
    assert len(mine) == len(built["rows"]) and not mine & hashes
    assert (
        built["report"]["content_checked_against"]["held_out"] > 0
    )  # both sides of the main corpus were read


# ---- the uniqueness check and the balance table ----------------------------------------------------------------------
def test_verify_unique_refuses_an_overlap() -> None:
    rows = [{"source_item_id": "s/a/1.jpg", "sha256": "h1"}, {"source_item_id": "s/a/2.jpg", "sha256": "h2"}]
    assert verify_unique(rows, {"s/b/1.jpg": "h9"}, {"s/b/1.jpg": {"held_out"}}) == {
        "calibration": 0,
        "held_out": 1,
    }
    with pytest.raises(SpecError, match="not content-unique"):
        verify_unique(rows, {"s/b/1.jpg": "h2"}, {"s/b/1.jpg": {"held_out"}})
    with pytest.raises(SpecError, match="repeat"):
        verify_unique([*rows, {"source_item_id": "s/a/3.jpg", "sha256": "h1"}], {}, {})


@settings(max_examples=60, derandomize=True, deadline=None)
@given(st.lists(st.sampled_from("abcdef"), max_size=6), st.lists(st.sampled_from("abcdef"), max_size=6))
def test_verify_unique_property(mine: list[str], theirs: list[str]) -> None:
    rows = [{"source_item_id": f"x/{i}", "sha256": h} for i, h in enumerate(mine)]
    used = {f"u/{i}": h for i, h in enumerate(theirs)}
    clash = bool(set(mine) & set(theirs)) or len(set(mine)) != len(mine)
    if clash:
        with pytest.raises(SpecError):
            verify_unique(rows, used, {})
    else:
        verify_unique(rows, used, {})


def test_balance_table_names_the_shortfall_and_the_needed_yield() -> None:
    existing = [{"kind": "candidate", "split": "test", "class": "present", "n": 4}]
    extras = {"candidate": {"test": {"present": 52, "absent": 0}, "dev": {"present": 0, "absent": 0}}}
    got = {(r["kind"], r["split"], r["class"]): r for r in balance_table(existing, extras, 30)}
    cell = got[("candidate", "test", "present")]
    assert cell["short"] == 26 and cell["needed_yield"] == 0.5
    assert got[("own", "dev", "absent")]["needed_yield"] == float("inf")  # short, and no extra can close it
    assert (
        balance_table([{"kind": "own", "split": "dev", "class": "present", "n": 30}], {}, 30)[0][
            "needed_yield"
        ]
        is None
    )


def test_expected_pairs_follow_the_key(built: dict[str, Any]) -> None:
    xs = built["xs"]
    rows = copy.deepcopy(built["rows"])
    base = expected_pairs(xs, rows)
    for r in rows:  # no image is misplaced any more: no absent own request and no candidate-present
        if r["off_topic"]:
            r["off_topic"], r["folder_correct"] = False, True
            r["unknown_tags"], r["expected_tags"], r["known_present_tags"] = (
                [],
                r["folder_concept_tags"],
                r["folder_concept_tags"],
            )
    clean = expected_pairs(xs, rows)
    assert sum(base["own"][s]["absent"] for s in ("dev", "test")) > 0
    assert sum(clean["own"][s]["absent"] for s in ("dev", "test")) == 0
    assert sum(clean["candidate"][s]["present"] for s in ("dev", "test")) == 0
