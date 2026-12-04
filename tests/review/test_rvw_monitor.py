"""T-NOREVIEW: the monitoring sample of the occurrences S8 kept in doubt (review/monitor.py and review-export).
Test-only values; the thumbnail reader is a labelled test double, as in test_rvw_export."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from s8_helpers import jpeg, set_in, settings, values, world

import curation.decode
from curation.decision import run_decisions
from curation.decision.errors import DecisionConfigError
from curation.profile.enums import DOUBT_KINDS
from curation.review import ReviewSettings, export_review
from curation.review.export import read_parquet
from curation.review.monitor import Candidate, choose_sample, item_key, quality_summary, strata_of
from stage_helpers import open_store

REASONS = ("WATERMARK", "TEXT_HEAVY", "NSFW", "UNCERTAIN_CONCEPT", "FOLDER_UNHEALTHY")
QUEUES = ("filter", "uncertain_concept", "folder_unhealthy")


def pool(spec: list[tuple[int, str, tuple[str, ...]]], seed: int = 0) -> list[Candidate]:
    out = []
    for n, queue, reasons in spec:
        item = ("a", f"{n}.jpg", f"c{n}")
        out.append(Candidate(item_key(seed, item), item, strata_of(queue, reasons)))
    return out


SPEC = st.lists(
    st.tuples(
        st.integers(0, 10_000), st.sampled_from(QUEUES), st.sets(st.sampled_from(REASONS), max_size=2)
    ).map(lambda t: (t[0], t[1], tuple(sorted(t[2])))),
    max_size=60,
    unique_by=lambda t: t[0],
)


@given(SPEC, st.one_of(st.none(), st.integers(0, 30)), st.integers(0, 3))
def test_the_sample_respects_the_cap_is_deterministic_and_covers_every_stratum(
    spec: list[tuple[int, str, tuple[str, ...]]], cap: int | None, seed: int
) -> None:
    cands = pool(spec, seed)
    sample = choose_sample(cands, cap=cap)
    assert len(sample) == (len(cands) if cap is None else min(cap, len(cands)))
    assert len({c.item for c in sample}) == len(sample)
    assert [c.item for c in choose_sample(reversed(cands), cap=cap)] == [c.item for c in sample]  # order-free
    strata = {s for c in cands for s in c.strata}
    if cap is None or cap >= len(strata):
        assert {s for c in sample for s in c.strata} == strata
    # items already sent count against the cap
    if cap is not None:
        assert len(choose_sample(cands, cap=cap, sent=cap)) == 0


def test_a_stratum_earlier_batches_did_not_cover_is_served_first() -> None:
    a = Candidate("0" * 64, ("a", "1.jpg", "c1"), ("NSFW",))
    b = Candidate("f" * 64, ("a", "2.jpg", "c2"), ("WATERMARK",))
    assert [c.item for c in choose_sample([a, b], cap=1)] == [a.item]  # sorted strata: NSFW first
    assert [c.item for c in choose_sample([a, b], cap=1, covered=["NSFW"])] == [b.item]


def test_the_key_moves_with_the_seed_and_the_item_and_the_strata_name_the_queue() -> None:
    item = ("a", "x.jpg", None)
    assert item_key(1, item) != item_key(2, item) and item_key(1, item) != item_key(1, ("a", "x.jpg", "c"))
    assert strata_of("filter", ["NSFW"]) == ("NSFW", "queue:filter")


def test_quality_counts_verdicts_by_stratum() -> None:
    a, b = ("a", "1.jpg", "c1"), ("a", "2.jpg", "c2")
    sent = [(a, ["NSFW"]), (b, ["NSFW", "queue:filter"])]
    q = quality_summary(sent, {a: {"verdict": "keep"}, b: {"verdict": "reject"}})
    assert q["NSFW"] == {"sent": 2, "verdicts": {"keep": 1, "reject": 1}, "agreement": 0.5}
    assert q["queue:filter"]["agreement"] == 0.0


@pytest.fixture(autouse=True)
def thumbnails(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST DOUBLE of `curation.decode.read_thumbnail`."""
    monkeypatch.setattr(curation.decode, "read_thumbnail", lambda store, shard, offset: ("m.jpg", jpeg()))


def _vals(cap: Any) -> dict[str, Any]:
    v = set_in(values(), "decision.uncertain_action", dict.fromkeys(DOUBT_KINDS, "keep_flagged"))
    return set_in(v, "review.monitor_sample_max", cap)


def test_keep_flagged_sends_only_the_capped_sample_and_a_rerun_sends_nothing(root: Path) -> None:
    store, w = open_store(root), world()
    d = settings(_vals(1))
    summary = run_decisions(store, d, w, run_id="r1")
    assert summary.counts.get("outcome:review", 0) == 0 and summary.counts["doubt:uncertain"] == 2
    assert summary.uncertain_fraction is not None and summary.uncertain_fraction > 0
    report = export_review(store, d, ReviewSettings.from_values(_vals(1)), w, "run-a")
    assert (report.items, report.monitor_items, report.monitor_pool) == (1, 1, 2)
    rows = read_parquet(store, "review/run-a/batch-1.parquet").to_pylist()
    assert [r["monitor_sample"] for r in rows] == [True]
    again = export_review(store, d, ReviewSettings.from_values(_vals(1)), w, "run-a")
    assert (again.written, again.monitor_sent_before) == ([], 1)
    # a larger cap adds the rest, never an item twice
    more = export_review(store, d, ReviewSettings.from_values(_vals(2)), w, "run-a")
    assert more.monitor_items == 1


def _bulk_world(n: int) -> Any:
    """world() plus `n` free-style files with a `review`-action filter flag of four kinds (test-only values)."""
    from s8_helpers import cluster_row, feature_row, file_row, flag_row

    w = world()
    paths = [(f"bulk/{i}.jpg", f"b{i}") for i in range(n)]
    w.add_shard(
        "f",
        "s3",
        [file_row("f", p, c) for p, c in paths],
        [feature_row(c, offset=200 + i) for i, (_, c) in enumerate(paths)],
    )
    kinds = ("text_heavy", "watermark_slight", "low_quality", "nsfw_suggestive")
    for i, (p, c) in enumerate(paths):
        w.cluster_rows.append(cluster_row("f", p, c, f"B{i}", ("f", p), True))
        w.flag_rows.append(flag_row(c, kinds[i % len(kinds)], "review"))
    return w


def _monitor_items(store: Any, run: str) -> set[Any]:
    from curation.review.export import BATCH_FILE, numbered

    out = set()
    for key in numbered(store, f"review/{run}", BATCH_FILE).values():
        for r in read_parquet(store, key).to_pylist():
            if r["monitor_sample"]:
                out.add((r["occurrence_id"]["relative_path"], r["content_id"]))
    return out


def test_partial_verdict_does_not_readd_a_batched_monitor_item(root: Path) -> None:
    import pyarrow as pa

    from curation.review.export import _put_table

    store, w = open_store(root), world()
    vals = set_in(_vals(2), "review.batch_size", 2)
    d, rs_ = settings(vals), ReviewSettings.from_values(vals)
    run_decisions(store, d, w, run_id="r1")
    export_review(store, d, rs_, w, "whole")
    export_review(store, d, rs_, w, "partial")
    rows = read_parquet(store, "review/partial/batch-1.parquet").to_pylist()
    assert len(rows) == 2 and all(row["monitor_sample"] for row in rows)
    _put_table(
        store,
        "review/partial/verdicts-1.parquet",
        pa.Table.from_pylist([{"occurrence_id": rows[0]["occurrence_id"]}]),
    )
    whole = export_review(store, d, rs_, w, "whole")
    partial = export_review(store, d, rs_, w, "partial")
    assert partial.monitor_pool == whole.monitor_pool
    assert _monitor_items(store, "partial") == _monitor_items(store, "whole")


@pytest.mark.parametrize(("cap", "seed"), [(3, 0), (5, 9), (6, 4)])
def test_an_interrupted_then_resumed_export_sends_the_uninterrupted_sample(
    root: Path, monkeypatch: pytest.MonkeyPatch, cap: int, seed: int
) -> None:
    """Fix round 1 F2 (R-031): whatever batch the export dies after, the resumed export completes the same sample."""
    import curation.review.export as rx

    tmp_path = root  # the suite's short root: object keys stay under the Windows path limit
    vals = set_in(set_in(_vals(cap), "review.monitor_sample_seed", seed), "review.batch_size", 1)
    d, rs_ = settings(vals), ReviewSettings.from_values(vals)
    whole = open_store(tmp_path / "w")
    w = _bulk_world(12)
    run_decisions(whole, d, w, run_id="r1")
    export_review(whole, d, rs_, w, "run-a")
    expected = _monitor_items(whole, "run-a")
    assert len(expected) == cap
    real = rx._put_table
    for k in range(1, cap):
        store = open_store(tmp_path / f"c{k}")
        run_decisions(store, d, w, run_id="r1")
        written: list[str] = []

        def dying(store_: Any, key: str, table: Any, written: list[str] = written, k: int = k) -> None:
            if len(written) == k:
                raise RuntimeError("test double: the export dies here")
            real(store_, key, table)
            written.append(key)

        monkeypatch.setattr(rx, "_put_table", dying)
        with pytest.raises(RuntimeError):
            export_review(store, d, rs_, w, "run-a")
        monkeypatch.setattr(rx, "_put_table", real)
        resumed = export_review(store, d, rs_, w, "run-a")
        assert resumed.monitor_sent_before == k
        assert _monitor_items(store, "run-a") == expected, k


def test_review_mode_sends_the_queue_as_before_with_no_monitoring_item(root: Path) -> None:
    store, w = open_store(root), world()
    run_decisions(store, settings(), w, run_id="r1")
    report = export_review(store, settings(), ReviewSettings.from_values(values()), w, "run-a")
    rows = read_parquet(store, "review/run-a/batch-1.parquet").to_pylist()
    assert report.items == 2 and report.monitor_pool == 0 and not any(r["monitor_sample"] for r in rows)


def test_review_settings_read_the_monitor_keys_and_refuse_bad_values() -> None:
    over = set_in(set_in(values(), "review.monitor_sample_max", 0), "review.monitor_sample_seed", 4)
    s = ReviewSettings.from_values(over)
    assert (s.monitor_sample_max, s.monitor_sample_seed) == (0, 4)
    for key, bad in [
        ("monitor_sample_max", None),
        ("monitor_sample_max", -1),
        ("monitor_sample_max", True),
        ("monitor_sample_seed", -2),
    ]:
        with pytest.raises(DecisionConfigError, match=key):
            ReviewSettings.from_values(set_in(values(), f"review.{key}", bad))
    missing = values()
    del missing["review"]["monitor_sample_max"]
    with pytest.raises(DecisionConfigError, match="monitor_sample_max is missing"):
        ReviewSettings.from_values(missing)
