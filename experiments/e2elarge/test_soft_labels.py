"""Corpus soft-edit labels for the soft fits (T-E2EX): the map, the rows, the key scenario and its installation.

TEST-ONLY: hand-made label rows for the pure function; the integration uses the tiny synthetic corpus (noise images).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from curation.ground_truth import load_scenario
from curation.ground_truth.hooks import load_defect_rows
from curation.storage import StorageSettings
from experiments.e2elarge.build import build_corpus
from experiments.e2elarge.install import install_key_tables, open_store, read_index
from experiments.e2elarge.soft_labels import (
    _SCHEMA,
    NONE_LEVEL,
    _passes,
    soft_edit_rows,
    validate_soft_spec,
    write_soft_labels,
)
from experiments.e2elarge.spec import CorpusSpec, SpecError, spec_from_mapping
from experiments.e2elarge.tiny_corpus import make_project, short_project_root, tiny_values

SPEC: dict[str, Any] = {
    "scenario_id": "softedits-cal",
    "ops": {
        "blur": {"field": "blur", "level": "severe", "gate": None},
        "watermark": {"field": "watermark", "level": "medium", "gate": None},
        "reencode": {
            "field": "compression",
            "level": "severe",
            "gate": {"param": "quality", "cmp": "<=", "value": 50},
        },
    },
    "pools": {"watermark": {"field": "watermark", "level": "medium", "gate": None}},
}


def row(name: str, chain: list[dict[str, Any]], **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "source_id": "web-folders-cal", "relative_path_in_source": name, "source_dataset": "seta",
        "source_item_id": f"seta/c/{name}", "split": "calibration", "fit_split": "dev", "split_group": name,
        "is_gold_copy": False, "edit_count": len(chain), "defect": "none", "pool_defect": "none", "off_topic": False,
        "near_dup_group": None, "edit_chain": json.dumps(chain),
    }  # fmt: skip
    return {**base, **over}


def step(op: str, applied: bool = True, **params: Any) -> dict[str, Any]:
    return {"op": op, "params": params, "applied": applied}


def labels_of(rows: list[dict[str, Any]], spec: dict[str, Any] = SPEC) -> dict[tuple[str, str], str]:
    out, _ = soft_edit_rows(rows, validate_soft_spec(spec), 5, "sc")
    return {(r["occurrence_id"]["relative_path"], r["field"]): r["level"] for r in out}


def test_clean_edited_pool_and_unmapped_rows() -> None:
    rows = [
        row("clean", []),
        row("blurred", [step("blur", kind="gaussian", radius=2.0)]),
        row("low_q", [step("reencode", quality=40)]),
        row("high_q", [step("reencode", quality=80)]),  # the gate leaves it out of both classes
        row("cropped", [step("crop", keep_fraction=0.7)]),  # no filter: neither positive nor negative
        row("not_applied", [step("blur", applied=False)]),
        row("pool", [], pool_defect="watermark", edit_count=0),
        row("held", [step("blur")], split="held_out", fit_split=""),
        row("gold", [step("blur")], is_gold_copy=True),
    ]
    got = labels_of(rows)
    assert {f: v for (n, f), v in got.items() if n == "clean"} == {
        "blur": NONE_LEVEL, "compression": NONE_LEVEL, "watermark": NONE_LEVEL,
    }  # fmt: skip
    assert got[("blurred", "blur")] == "severe" and ("blurred", "watermark") not in got
    assert got[("low_q", "compression")] == "severe"
    assert not [k for k in got if k[0] in ("high_q", "cropped", "not_applied", "held", "gold")]
    assert got[("pool", "watermark")] == "medium"


def test_report_names_edits_without_a_filter_and_the_filters_without_a_fit() -> None:
    rows = [row("a", [step("crop"), step("border")]), row("b", [step("crop"), step("reencode", quality=10)])]
    _, report = soft_edit_rows(rows, validate_soft_spec(SPEC), 5, "sc")
    assert report["edits_without_filter"] == {"border": 1, "crop": 2}
    assert report["class_sizes"] == {"dev/compression/severe": 1}
    assert (
        "text_heavy" in report["filters_without_a_soft_fit"]
        and "ai_detected" in report["filters_without_a_soft_fit"]
    )


def test_every_row_carries_provenance_and_the_strength_of_a_positive() -> None:
    out, _ = soft_edit_rows(
        [row("a", [step("blur", radius=2.0)]), row("c", [])], validate_soft_spec(SPEC), 5, "sc"
    )
    pos = next(r for r in out if r["level"] == "severe")
    assert json.loads(pos["strength"]) == {"op": "blur", "params": {"radius": 2.0}}
    assert pos["label_source"] == "synthetic" and pos["split"] == "dev" and pos["scenario_id"] == "sc"
    assert all(r["strength"] is None for r in out if r["level"] == NONE_LEVEL)
    assert json.loads(pos["provenance"])["seed"] == 5


@pytest.mark.parametrize("key", sorted(_SCHEMA))
def test_a_missing_key_is_refused(key: str) -> None:
    raw = {k: v for k, v in SPEC.items() if k != key}
    with pytest.raises(SpecError, match=key):
        validate_soft_spec(raw)


@pytest.mark.parametrize(
    "bad",
    [
        {"ops": {"blur": {"field": "blur", "level": "slight", "gate": None}}},  # not a level of blur
        {
            "ops": {"blur": {"field": "text_heavy", "level": "severe", "gate": None}}
        },  # no soft fit for the field
        {"ops": {"blur": {"field": "blur", "level": "severe"}}},  # gate missing
        {
            "ops": {
                "blur": {"field": "blur", "level": "severe", "gate": {"param": "r", "cmp": "=", "value": 1}}
            }
        },
        {
            "pools": {
                "blur": {"field": "blur", "level": "severe", "gate": {"param": "r", "cmp": ">=", "value": 1}}
            }
        },
        {"ops": {}, "pools": {}},
        {"surprise": 1},
    ],
)
def test_bad_specs_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(SpecError):
        validate_soft_spec({**SPEC, **bad})


@settings(max_examples=60, derandomize=True, deadline=None)
@given(st.floats(-1000, 1000), st.floats(-1000, 1000), st.sampled_from([">=", "<="]))
def test_gate_property(value: float, bound: float, cmp: str) -> None:
    got = _passes({"param": "p", "cmp": cmp, "value": bound}, {"p": value})
    assert got == (value >= bound if cmp == ">=" else value <= bound)
    assert (
        _passes({"param": "p", "cmp": cmp, "value": bound}, {}) is None
    )  # an unrecorded parameter: strength unknown
    assert _passes(None, {}) is True


# ---- the key scenario and its installation -----------------------------------------------------------------------------
@pytest.fixture(scope="module")
def world() -> dict[str, Any]:
    root = short_project_root()
    make_project(root)
    spec = spec_from_mapping(tiny_values(root, gold=False), root)
    build_corpus(spec, log=lambda s: None)
    soft = {
        **SPEC,
        "ops": {**SPEC["ops"], "reencode": {"field": "compression", "level": "severe", "gate": None}},
    }
    report = write_soft_labels(spec, validate_soft_spec(soft))
    return {"root": root, "spec": spec, "report": report}


def storage(spec: CorpusSpec, data_root: str) -> StorageSettings:
    values = {**spec["storage"], "data_root": data_root}
    values["scratch"] = {**spec["storage"]["scratch"], "path": "r/s"}
    return StorageSettings.from_values(values, resume=True)


def test_the_scenario_is_written_listed_and_has_both_splits(world: dict[str, Any]) -> None:
    spec: CorpusSpec = world["spec"]
    src_root, scenarios = read_index(spec.output_root, "calibration", world["root"])
    assert scenarios["softedits-cal"] == "defect_positives"
    store = open_store(storage(spec, "r/c"), world["root"], "t", data_root=src_root)
    try:
        sc = load_scenario(store, "softedits-cal")
        rows = load_defect_rows(store, "softedits-cal")
    finally:
        store.close("t")
    assert sc is not None and sc.scenario["kind"] == "defect_positives" and sc.labels == [] and sc.files == []
    assert sc.scenario["n_rows"] == len(rows) == world["report"]["rows"] > 0
    assert {r["split"] for r in rows} == {"dev", "test"}
    assert {r["source_id"] for r in (x["occurrence_id"] for x in rows)} <= {
        "web-folders-cal",
        "mixed-crawl-cal",
        "root-files-cal",
    }
    assert any(r["level"] == NONE_LEVEL for r in rows) and any(r["level"] != NONE_LEVEL for r in rows)
    assert not any(x["split"] == "held_out" for x in rows)


def test_install_copies_the_defect_rows_and_refuses_a_different_table(world: dict[str, Any]) -> None:
    spec: CorpusSpec = world["spec"]
    settings = storage(spec, "r/d")
    first = install_key_tables(spec.output_root, "calibration", settings, world["root"])
    assert {r["scenario_id"]: r["status"] for r in first}["softedits-cal"] == "installed"
    store = open_store(settings, world["root"], "chk")
    try:
        got = load_defect_rows(store, "softedits-cal")
    finally:
        store.close("chk")
    assert len(got) == world["report"]["rows"]
    again = install_key_tables(spec.output_root, "calibration", settings, world["root"])
    assert {r["status"] for r in again} == {"already_installed"}


def test_writing_into_a_corpus_without_a_label_table_is_refused(
    tmp_path: Path, world: dict[str, Any]
) -> None:
    from dataclasses import replace

    empty = replace(world["spec"], output_root=tmp_path)
    with pytest.raises(SpecError, match="build the corpus first"):
        write_soft_labels(empty, validate_soft_spec(SPEC))
