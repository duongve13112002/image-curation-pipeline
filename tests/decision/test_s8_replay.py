"""T-032 Part 3 (RV2-2): the read-only S8 replay shares `run_decisions`' bound context, writes nothing, and the C cohort
counts a row only when its final decision changes from queued to an unflagged keep. The `world()` fixture of S8;
`dogs/2.jpg` carries the probe value. Cuts are test values, never fitted ones."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
from s8_helpers import route_row, routing_table, world
from test_s8_probe_verdicts import DOG2, probe_settings, two_rejects
from test_s8_stage import rows_of

from curation.decision import run_decisions
from curation.decision.run import replay_decisions
from curation.decision.tables import DECISIONS_FILE
from curation.fit.probe_confirm import ELIGIBLE, SENTINEL, frozen_policies, transitions
from curation.probe.settings import ClassCuts, DecisionProbe
from stage_helpers import open_store

B = {"doubt_p_max.healthy": 0.2}


def _world(verdicts: list[dict[str, Any]], **dog2: Any) -> Any:
    w = world()
    rows = [r for r in w.routing_tables[0].to_pylist() if (r["source_id"], r["relative_path"]) != DOG2]
    band = dog2.pop("band")
    rows.append({**route_row("C4", "c4", *DOG2, band, 1, p=0.5, folder_review=False), **dog2})
    w.routing_tables = [routing_table(rows)]
    w.verdict_rows = verdicts
    return w


def _by_path(t: pa.Table) -> dict[tuple[str, str], dict[str, Any]]:
    keep = ("outcome", "tags", "flags", "reasons")
    return {
        (r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"]): {k: r[k] for k in keep}
        for r in t.to_pylist()
    }


def _files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file())


def test_the_replay_equals_s8_and_writes_nothing(root: Path) -> None:
    s = probe_settings(**B, **{"confirm_p_min.healthy": 0.9})
    store, w = open_store(root / "s8"), _world([], band="uncertain", probe_p=0.95)
    before = _files(root)
    out = replay_decisions(s, w, {"own": s.probe})
    assert _files(root) == before  # no shard, state or log
    run_decisions(store, s, w, run_id="r1")
    committed = rows_of(store, w, DECISIONS_FILE)
    replayed = _by_path(out["own"])
    assert replayed == {
        k: {f: v[f] for f in ("outcome", "tags", "flags", "reasons")} for k, v in committed.items()
    }
    assert "PROBE_CONFIRMED" in replayed[DOG2]["reasons"]


def test_a_cut_clears_exactly_the_eligible_rows_at_or_above_it() -> None:
    """The mix pin: the replay at a cut `c` equals the sentinel decision below `c` and the eligibility one at or above."""
    s = probe_settings(**B)
    for p, cleared in ((0.95, True), (0.5, False)):
        w = _world([], band="uncertain", probe_p=p)
        assert s.probe is not None
        at = DecisionProbe(s.probe.doubt_p_max, ClassCuts(0.9, 0.9))
        out = replay_decisions(s, w, {**frozen_policies(s.probe), "at": at})
        mix = _by_path(out[ELIGIBLE] if cleared else out[SENTINEL])
        assert _by_path(out["at"]) == mix
        got, marker = transitions(out[SENTINEL], out[ELIGIBLE])
        assert DOG2 in got and not marker  # a cut of 0 clears it whatever its p
        assert ("PROBE_CONFIRMED" in _by_path(out["at"])[DOG2]["reasons"]) is cleared


def test_a_stored_verdict_keeps_the_row_out_of_the_cohort() -> None:
    s = probe_settings(**B)
    out = replay_decisions(s, _world(two_rejects(), band="uncertain", probe_p=0.95), frozen_policies(s.probe))
    got, _ = transitions(out[SENTINEL], out[ELIGIBLE])
    assert DOG2 not in got
    assert _by_path(out[ELIGIBLE])[DOG2]["outcome"] == "reject"


def _table(rows: list[dict[str, Any]]) -> pa.Table:
    return pa.Table.from_pylist(
        [
            {
                "occurrence_id": {"source_id": "a", "relative_path": r["path"]},
                **{k: r[k] for k in ("outcome", "flags", "reasons")},
            }
            for r in rows
        ]
    )


def test_a_marker_whose_doubt_stays_is_never_a_clearance() -> None:
    """RV2-2's counterexample: outer filter doubt keeps `uncertain` while the inner C reason survives."""
    sentinel = _table(
        [
            {"path": "x.jpg", "outcome": "keep", "flags": ["uncertain"], "reasons": ["UNCERTAIN_CONCEPT"]},
            {"path": "y.jpg", "outcome": "keep", "flags": ["uncertain"], "reasons": ["UNCERTAIN_CONCEPT"]},
            {"path": "z.jpg", "outcome": "keep", "flags": [], "reasons": ["PRESENT"]},
        ]
    )
    eligible = _table(
        [
            {"path": "x.jpg", "outcome": "keep", "flags": ["uncertain"], "reasons": ["PROBE_CONFIRMED"]},
            {"path": "y.jpg", "outcome": "keep", "flags": [], "reasons": ["PROBE_CONFIRMED"]},
            {"path": "z.jpg", "outcome": "keep", "flags": [], "reasons": ["PROBE_CONFIRMED", "PRESENT"]},
        ]
    )
    cleared, marker = transitions(sentinel, eligible)
    assert cleared == {("a", "y.jpg")}
    assert marker == {("a", "x.jpg"), ("a", "z.jpg")}  # doubt stays; or nothing was queued
