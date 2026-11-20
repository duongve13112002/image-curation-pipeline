"""T-P3BATCH9: the data-fixed monitoring sample (decision 394), the audit sample without a thumbnail (decision 395), the audit
judge never of a family that judged the row (R-007), one comparison of agent families, the one-cell sheet. Test-only values;
the thumbnail reader is a labelled test double (as in test_rvw_audit)."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest
from hypothesis import given
from hypothesis import strategies as st
from s8_helpers import jpeg, set_in, settings, values, world
from test_rvw_audit import audit_rows, avals, export_cfg, judged, put
from test_rvw_monitor import _bulk_world, _monitor_items, _vals
from test_rvw_run import agents, provider
from test_s8_stage import verdict

import curation.decode
import curation.review.export as rx
from curation.agent_family import barred, family_key
from curation.decision import run_decisions
from curation.decision.errors import DecisionConfigError, DecisionInputError
from curation.decision.verdicts import judge_of
from curation.review import ReviewSettings, export_review, import_verdicts
from curation.review.audit import plan_cells
from curation.review.export import BATCH_FILE, numbered, read_parquet
from curation.review.run import _Batch, _Runner
from stage_helpers import open_store


@pytest.fixture(autouse=True)
def thumbnails(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST DOUBLE of `curation.decode.read_thumbnail`."""
    monkeypatch.setattr(curation.decode, "read_thumbnail", lambda store, shard, offset: ("m.jpg", jpeg()))


# ---- item 1, decision 394: the monitoring sample is fixed by the data ----------------------------------------------------
def test_the_monitoring_sample_does_not_depend_on_the_review_run_id(root: Path) -> None:
    vals = set_in(_vals(3), "review.monitor_sample_seed", 5)
    d, rs_, w = settings(vals), ReviewSettings.from_values(vals), _bulk_world(12)
    samples = []
    for name, run in (("a", "run-a"), ("b", "run-b"), ("c", "run-c")):
        store = open_store(root / name)
        run_decisions(store, d, w, run_id="r1")
        export_review(store, d, rs_, w, run)
        samples.append(_monitor_items(store, run))
    assert len(samples[0]) == 3 and samples[0] == samples[1] == samples[2]


def test_a_new_run_id_never_asks_again_about_items_already_reviewed(root: Path) -> None:
    vals = set_in(_vals(3), "review.monitor_sample_seed", 5)
    d, rs_, w = settings(vals), ReviewSettings.from_values(vals), _bulk_world(12)
    store = open_store(root)
    run_decisions(store, d, w, run_id="r1")
    export_review(store, d, rs_, w, "run-a")
    first = _monitor_items(store, "run-a")
    assert len(first) == 3
    # the judges answered them (any run id): the data and the decisions are unchanged
    w.verdict_rows = [
        {**verdict(p, "keep", ["x"], content=c), "occurrence_id": {"source_id": "f", "relative_path": p}}
        for p, c in sorted(first)
    ]
    again = export_review(store, d, rs_, w, "run-b")
    assert again.monitor_items == 0 and again.monitor_reviewed == 3  # the same sample, none of it sent again
    assert _monitor_items(store, "run-b") == set()
    # their verdicts still count in the quality summary of the run
    assert sum(q["sent"] for k, q in again.monitor_quality.items() if k.startswith("queue:")) == 3


# ---- item 2, decision 395: a removed row with no thumbnail is not sampled ------------------------------------------------
def test_a_removed_row_without_a_thumbnail_is_not_sampled_and_the_report_lists_its_reason(root: Path) -> None:
    store, w = open_store(root), world()
    d = settings()
    run_decisions(store, d, w, run_id="r1")
    vals = avals(per_reason_max=5)
    export_review(store, d, ReviewSettings.from_values(vals), w, "run-a", export=export_cfg())
    assert {r["occurrence_id"]["relative_path"] for r in audit_rows(store)} == {"cats/3.jpg", "dogs/3.jpg"}
    table = read_parquet(store, "review/run-a/audit-unauditable.parquet").to_pylist()
    assert table == [
        {"reason": "NON_IMAGE", "removed": 1, "without_thumbnail": 1}
    ]  # notes.txt, status non_image
    # an answered audit batch reaches the report with the section and the count
    for n, key in numbered(store, "review/run-a", BATCH_FILE).items():
        rows = [r for r in read_parquet(store, key).to_pylist() if r["audit"] is not None]
        if rows:
            put(
                store,
                f"review/run-a/verdicts-{n}.parquet",
                [judged(r["occurrence_id"]["relative_path"], "reject", str(n)) for r in rows],
            )
    import_verdicts(store, d, ReviewSettings.from_values(vals), w, "run-a")
    text = store.backend.read("review/run-a/audit-report.md").decode("utf-8")
    assert "## Not auditable by image, decided by file checks" in text and "| NON_IMAGE | 1 | 1 |" in text


# ---- item 3, R-007: the audit judge of a removed row is never a family that judged the row --------------------------------
def test_an_audit_batch_excludes_the_families_that_judged_its_rows_and_never_mixes_them_with_others(
    root: Path,
) -> None:
    store, w = open_store(root), world()
    d = settings()
    run_decisions(store, d, w, run_id="r1")
    # dogs/3 (content c5) was judged by Gemini-1 in an earlier run; cats/3 by nobody
    w.verdict_rows = [{**verdict("dogs/3.jpg", "reject", content="c5"), "agent": "Gemini-1"}]
    vals = set_in(avals(per_reason_max=5), "review.contact_sheet.grid", [2, 2])
    export_review(store, d, ReviewSettings.from_values(vals), w, "run-a", export=export_cfg())
    by_path = {r["occurrence_id"]["relative_path"]: r for r in audit_rows(store)}
    assert by_path["dogs/3.jpg"]["exclude_agents"] == ["Gemini-1"]
    assert (
        by_path["cats/3.jpg"]["exclude_agents"] == []
    )  # a batch bars only families that judged ALL its rows
    assert by_path["dogs/3.jpg"]["batch_id"] != by_path["cats/3.jpg"]["batch_id"]
    # the import refuses that family under another spelling (one comparison everywhere)
    batch = by_path["dogs/3.jpg"]["batch_id"]
    put(
        store,
        f"review/run-a/verdicts-{batch}.parquet",
        [judged("dogs/3.jpg", "reject", batch, agent=" gemini-1")],
    )
    with pytest.raises(DecisionInputError, match="R-007"):
        import_verdicts(store, d, ReviewSettings.from_values(vals), w, "run-a")


# ---- item 4, T-R001 P3: one comparison of agent families ----------------------------------------------------------------
@given(st.text(max_size=12), st.text(max_size=12))
def test_family_key_is_the_comparison_the_two_judge_rule_uses(a: str, b: str) -> None:
    row = {"source": "agent", "agent": a}
    assert judge_of(row) == f"agent:{family_key(a)}"
    assert (family_key(a) == family_key(b)) == (judge_of(row) == judge_of({**row, "agent": b}))


def test_judge_of_counts_a_case_or_space_variant_as_the_one_family() -> None:
    row = {"source": "agent", "agent": " Gemini "}
    assert judge_of(row) == judge_of({**row, "agent": "gemini"}) == "agent:gemini"
    assert judge_of({"source": "agent", "agent": None}) == "agent:"


def test_barred_compares_families_not_verbatim_text() -> None:
    assert barred(["Claude-A", "alias"], [" claude-a "]) and barred([" ALIAS"], ["alias"])
    assert not barred(["claude-b"], ["claude-a"]) and not barred([], ["x"]) and not barred(["x"], [])
    assert family_key(None) == "" and family_key("  É ") == family_key("é")


def test_the_runner_never_gives_a_batch_to_a_provider_of_a_barred_family_in_any_spelling(
    tmp_path: Path,
) -> None:
    ags = agents(
        tmp_path, {"A": provider("Claude-A", "ok", tmp_path / "l.log", annotator_aliases=["Alias-1"])}
    )
    p = ags.providers[0]
    ns = SimpleNamespace(
        inflight=set(),
        stuck=set(),
        answered_by=defaultdict(set),
        failures=defaultdict(int),
        spent=defaultdict(int),
        _tag=lambda q: q.name,
    )
    table = pa.table({"x": [1]})
    for name, want in (("claude-a ", False), ("ALIAS-1", False), ("claude-b", True)):
        batch = _Batch(1, table, frozenset({name}))
        assert _Runner._may_take(ns, p, batch) is want, name  # type: ignore[arg-type]
        ns.batches = {1: batch}
        ns.ags = ags
        assert bool(_Runner._eligible(ns, 1)) is want, name  # type: ignore[arg-type]


# ---- item 5, T-024 P3: a sheet of fewer than two cells -----------------------------------------------------------------
def test_plan_cells_with_fewer_than_two_cells_gives_every_item_its_own_batch() -> None:
    assert plan_cells([True, False, True], 5, 1) == [[0], [1], [2]]
    assert plan_cells([True, True], 5, 0) == [[0], [1]]
    assert plan_cells([], 5, 1) == []


def test_a_one_cell_sheet_judges_a_duplicate_alone_and_never_resolves_its_representative(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved: list[int] = []
    real = rx._thumb_refs

    def spy(inputs: Any, rows: Any) -> Any:
        resolved.append(len(rows))
        return real(inputs, rows)

    monkeypatch.setattr(rx, "_thumb_refs", spy)
    store, w = open_store(root), world()
    d = settings()
    run_decisions(store, d, w, run_id="r1")
    vals = set_in(
        set_in(avals(per_reason_max=5), "review.contact_sheet.grid", [1, 1]), "review.batch_size", 1
    )
    export_review(store, d, ReviewSettings.from_values(vals), w, "run-a", export=export_cfg())
    rows = {r["occurrence_id"]["relative_path"]: r for r in audit_rows(store)}
    assert sorted(rows) == ["cats/3.jpg", "dogs/3.jpg"]
    dup = rows["cats/3.jpg"]["audit"]
    assert (dup["rep_content_id"], dup["rep_thumb_shard"], dup["rep_thumb_offset"]) == (None, None, None)
    assert len({r["batch_id"] for r in rows.values()}) == 2  # one cell: one item per sheet
    assert resolved == [2 + len(rows)]  # the doubt items and the audit rows: no representative row was added


@pytest.mark.parametrize("grid", [[0, 2], [2, 0], [0, 0], [1]])
def test_a_sheet_grid_with_no_cell_is_refused(grid: list[int]) -> None:
    with pytest.raises(DecisionConfigError, match="grid"):
        ReviewSettings.from_values(set_in(values(), "review.contact_sheet.grid", grid))
