"""T-ROOTFREE (decision 307) in S6, over the labelled `S6Inputs` double: a representative directly in a folder-mode root
takes exactly the free-style row (member folders only, R-005), and a folder-mode source without a concept is routed as a
free-style source (no calibrator needed). Differential columns that may differ: `source_id` and `relative_path` only."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from s6_helpers import (
    FREE,
    SRC,
    S6Inputs,
    s6_calibrator_doc,
    s6_rep,
    s6_score_row,
    s6_settings,
    s6_store,
    s6_write_json,
)

from curation.router import read_routing, run_router
from curation.router.run import CODE_VERSION, stage_hash
from curation.storage import Storage


@pytest.fixture
def store(root: Path) -> Iterator[Storage]:
    s = s6_store(root)
    yield s
    s.close()


def _route(store: Storage, inputs: S6Inputs, **overrides: Any) -> Any:
    s = s6_settings(**overrides)
    s6_write_json(store, s.artifact, s6_calibrator_doc(s, kind=s.kind))
    return run_router(store, s, inputs, relations=None)


def _rows(store: Storage, sources: list[str] | None = None) -> dict[str, dict[str, Any]]:
    tables, _ = read_routing(store, [SRC, FREE] if sources is None else sources)
    return {r["cluster_id"]: r for t in tables for r in t.to_pylist()}


def _reps(source: str) -> list[dict[str, Any]]:
    """Three root representatives: one alone, one with a member in concept `cat`, one with a member in the root."""
    return [
        s6_rep("r1", "c1", "", source=source, path="r1.jpg"),
        s6_rep("r2", "c2", "", source=source, path="r2.jpg", members=[(source, ""), (SRC, "cat")]),
        s6_rep("r3", "c3", "", source=source, path="r3.jpg", members=[(source, ""), (SRC, "")]),
    ]


def _without(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k not in ("source_id", "relative_path")}


def test_a_root_representative_gets_exactly_the_free_style_row(root: Path, tmp_path_factory: Any) -> None:
    # a stray S3 row with a strong own score and a top-K candidate for a root content must change nothing
    stray = [s6_score_row("c1", own={0: (9.0, 0.9)}, topk=[(1, 0.9, 9.0)])]
    in_root = S6Inputs(_reps(SRC), stray)
    as_free = S6Inputs(_reps(FREE), [])
    a = s6_store(root)
    other = tmp_path_factory.mktemp("r") / "p"
    other.mkdir()
    b = s6_store(other)
    try:
        sa, sb = _route(a, in_root), _route(b, as_free)
        ra, rb = _rows(a), _rows(b)
    finally:
        a.close()
        b.close()
    assert set(ra) == set(rb) == {"r1", "r2", "r3"}
    for k in ra:
        assert _without(ra[k]) == _without(rb[k])
        assert ra[k]["source_id"] == SRC and rb[k]["source_id"] == FREE
    assert (
        ra["r1"]["band"] == "general_only"
        and ra["r1"]["concept_ordinal"] is None
        and ra["r1"]["candidates"] == []
    )
    assert [(c["folder"], c["via"], c["p_present"]) for c in ra["r2"]["candidates"]] == [
        ("cat", "member_folder", None)
    ]
    assert ra["r2"]["band"] == "uncertain"
    assert ra["r3"]["candidates"] == [] and ra["r3"]["band"] == "general_only"  # a root member is no concept
    assert sa.band_counts() == sb.band_counts() == {"general_only": 2, "uncertain": 1}


class NoConceptInputs(S6Inputs):
    """TEST DOUBLE: source `e` is folder mode but all its images sit in its root, so S3 holds an empty chain."""

    def concepts(self, source_id: str) -> pa.Table:
        assert source_id == "e"
        return pa.table(
            {"concept_ordinal": pa.array([], pa.int32()), "folder": pa.array([], pa.string()), "keywords": []}
        )

    def folder_health(self, source_id: str) -> pa.Table:
        return pa.table({"concept_ordinal": pa.array([], pa.int32()), "healthy": pa.array([], pa.bool_())})

    def model_id(self) -> str:
        raise AssertionError("no calibrator is loaded for a source without a concept")


def test_a_folder_source_without_a_concept_is_routed_as_free_style_without_a_calibrator(
    store: Storage,
) -> None:
    reps = [
        s6_rep("e1", "c1", "", source="e", path="e1.jpg"),
        s6_rep("e2", "c2", "", source="e", path="e2.jpg"),
    ]
    s = s6_settings(**{"input.sources": [{"id": "e", "mode": "folder"}]})
    summary = run_router(store, s, NoConceptInputs(reps, []), relations=None)  # no calibrator file written
    rows = _rows(store, ["e"])
    assert {k: r["band"] for k, r in rows.items()} == {"e1": "general_only", "e2": "general_only"}
    assert summary.band_counts() == {"general_only": 2} and "REPRESENTATIVE_UNROUTED" not in summary.warnings


def test_the_decision_307_router_code_version_changes_the_stage_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    """A `router.v2` shard (root reps routed with the root concept) never resumes under `router.v3`."""
    import curation.router.run as router_run

    assert CODE_VERSION == "router.v4"  # T-SCANFIX keeps parent-child candidates for S7
    s = s6_settings()
    now = stage_hash(s, None)
    monkeypatch.setattr(router_run, "CODE_VERSION", "router.v3")
    assert router_run.stage_hash(s, None) != now
