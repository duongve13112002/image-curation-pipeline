"""S9 provenance of a mixed corpus (T-ADOPTSTALE, decision 265): a manifest built over a decode stage that kept stale shards
says so in its report (counts from the committed states, both stage hashes), the input digest binds the counts, and a run
that lists nothing writes the report and digest it wrote before. Real storage and decode pass; the S8 side is the labelled
`MemInputs` double of `test_s9_stage.py`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from s8_helpers import settings, world
from s9_helpers import export_settings

import stage_helpers as h
from curation.decision import run_decisions
from curation.decision.run import committed_shards
from curation.decode import run as decode_run
from curation.export import LATEST_KEY, run_export
from curation.export.adopted import REPORT_KEY, StageStates, collect, provenance
from curation.export.report import build_report, report_bytes
from curation.export.run import input_digest
from curation.storage import Storage

S8 = settings()
ADOPT = "runtime.adopt_stale_config"


def _world() -> Any:
    w = world()
    w.vlm = [
        dict(r, warnings=[]) for r in w.vlm
    ]  # the double's `vlm_calls` rows carry the warnings column of the real table
    return w


def decode_settings(root: Path, inp: Path, *, adopt: list[str], **dotted: Any) -> Any:
    values = h.override(h.profile_values(root, inp), "integrity.decode_fallbacks", [])
    for key, value in dotted.items():
        values = h.override(values, key.replace("__", "."), value)
    return h.settings_of(h.override(values, ADOPT, adopt))


def mixed(root: Path) -> tuple[Storage, Any, Any, Any, Any]:
    """Two decode shards made under config A, then config B (listed) with one new file: 2 stale, 1 new."""
    store, w = h.open_store(root), _world()
    assert run_decisions(store, S8, w, run_id="r1").status == "done"
    inp = root / "in"
    inp.mkdir()
    h.write_tree(
        inp,
        {
            f"{d}/{i:02d}.png": h.png(i, size=(40 + i, 30))
            for d, r in (("b", range(4)), ("c", range(4, 8)))
            for i in r
        },
    )
    a = decode_settings(root, inp, adopt=["decode"])
    h.run_inline(store, a)
    h.write_tree(inp, {"d/00.png": h.png(30, size=(50, 30))})  # lists last: a third shard
    # an adoptable row-policy key (`decode.adopt.CONFIG_KEYS`); since T-AF-08 (F-047) `integrity.min_side_px` is identity
    b = decode_settings(root, inp, adopt=["decode"], integrity__max_file_bytes=4_000_000)
    report = h.run_inline(store, b)
    assert report.adopted["kept_stale"] == 2 and report.adopted["ran_new"] == 1
    return store, w, a, b, inp


def read_report(root: Path) -> dict[str, Any]:
    latest = json.loads((root / "data" / LATEST_KEY).read_bytes())
    parsed: dict[str, Any] = json.loads((root / "data" / latest["report"]).read_bytes())
    return parsed


def test_the_report_of_a_mixed_manifest_counts_stale_and_new_shards_and_names_both_hashes(root: Path) -> None:
    store, w, a, b, _inp = mixed(root)
    listed = collect(store, ["decode"], b, None)
    summary = run_export(store, export_settings(), S8, w, run_id="r1", adopted=listed)
    assert summary.status == "done"
    got = read_report(root)[REPORT_KEY]
    assert got == {
        "decode": {
            "stale_shards": 2,
            "new_shards": 1,
            "stale_stage_hashes": [decode_run.stage_hash_of(a)],
            "current_stage_hash": decode_run.stage_hash_of(b),
        }
    }
    assert "adopted_stale_config decode: 2 stale shards, 1 new" in summary.text()


def test_recomputing_a_stale_shard_changes_the_counts_and_rebuilds_the_manifest(root: Path) -> None:
    store, w, _a, b, inp = mixed(root)
    assert (
        run_export(
            store, export_settings(), S8, w, run_id="r1", adopted=collect(store, ["decode"], b, None)
        ).status
        == "done"
    )
    again = run_export(
        store, export_settings(), S8, w, run_id="r2", adopted=collect(store, ["decode"], b, None)
    )
    assert again.status == "resumed"  # nothing changed: the same counts, the same digest
    (inp / "b" / "00.png").write_bytes(
        h.png(99, size=(50, 30))
    )  # one stale shard is recomputed under the current hash
    assert h.run_inline(store, b).adopted["kept_stale"] == 1
    rebuilt = run_export(
        store, export_settings(), S8, w, run_id="r3", adopted=collect(store, ["decode"], b, None)
    )
    assert rebuilt.status == "done"
    counts = read_report(root)[REPORT_KEY]["decode"]
    assert (counts["stale_shards"], counts["new_shards"]) == (1, 2)


def test_the_published_digest_is_the_one_a_second_reader_recomputes_with_the_same_provenance(
    root: Path,
) -> None:
    """Reviewer probe of F1: the apply script's check (d) calls `input_digest(committed_shards(...), adopted)`."""
    store, w, _a, b, _inp = mixed(root)
    listed = collect(store, ["decode"], b, None)
    assert run_export(store, export_settings(), S8, w, run_id="r1", adopted=listed).status == "done"
    latest = json.loads((root / "data" / LATEST_KEY).read_bytes())
    shards = committed_shards(store, S8, w)
    assert input_digest(shards, listed) == latest["input_digest"]
    assert (
        input_digest(shards) != latest["input_digest"]
    )  # without the provenance the digest differs: the F1 defect


def test_without_a_listed_stage_the_report_and_the_digest_are_those_of_a_run_without_the_key(
    root: Path,
) -> None:
    store, w = h.open_store(root), _world()
    assert run_decisions(store, S8, w, run_id="r1").status == "done"
    shards = committed_shards(store, S8, w)
    assert input_digest(shards) == input_digest(shards, None) == input_digest(shards, {})
    summary = run_export(store, export_settings(), S8, w, run_id="r1")
    assert summary.report is not None and REPORT_KEY not in summary.report
    assert REPORT_KEY not in read_report(root)
    empty = run_export(store, export_settings(), S8, w, run_id="r2", adopted={})
    assert empty.status == "resumed"  # an empty mapping is the same input as none


def test_the_counts_enter_the_digest_and_the_report_only_when_given() -> None:
    counts = {
        "decode": {
            "stale_shards": 1,
            "new_shards": 0,
            "stale_stage_hashes": ["sha256:a"],
            "current_stage_hash": "sha256:b",
        }
    }
    base = dict(
        run_id="r",
        stage_hash="h",
        input_digest="d",
        fmt="parquet",
        sources={},
        warnings={"vlm_calls": {}, "decisions": {}},
        review_budget_fraction=0.1,
    )
    plain = build_report(**base)  # type: ignore[arg-type]
    assert REPORT_KEY not in plain and report_bytes(build_report(**base, adopted={})) == report_bytes(plain)  # type: ignore[arg-type]
    with_key = build_report(**base, adopted=counts)  # type: ignore[arg-type]
    assert with_key[REPORT_KEY] == counts and {k: v for k, v in with_key.items() if k != REPORT_KEY} == plain


@pytest.mark.parametrize(
    ("hashes", "current", "stale", "new"),
    [(["x", "x", "y"], "y", 2, 1), (["y", "y"], "y", 0, 2), (["x", "z"], "y", 2, 0), ([], "y", 0, 0)],
)
def test_provenance_counts_a_shard_as_stale_exactly_when_its_hash_is_not_the_current_one(
    root: Path, hashes: list[str], current: str, stale: int, new: int
) -> None:
    store = h.open_store(root)
    h.write_tree(root / "in", {"a/00.png": h.png(1)})
    state = None
    report = h.run_inline(store, decode_settings(root, root / "in", adopt=[]))
    state = store.read_state("decode", report.shards[0].shard_id)
    assert state is not None
    import dataclasses

    states = tuple(dataclasses.replace(state, stage_hash=x) for x in hashes)
    got = provenance({"decode": StageStates(current, states)})["decode"]
    assert (got["stale_shards"], got["new_shards"]) == (stale, new)
    assert got["stale_stage_hashes"] == sorted({x for x in hashes if x != current})
    assert got["current_stage_hash"] == current
