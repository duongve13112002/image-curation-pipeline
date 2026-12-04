"""F-025, decision 169: sampled batches must be judged independently by a second family."""

import json

import pytest
from s8_helpers import jpeg
from test_rvw_import import RS, stored
from test_rvw_run import D, go, prepared, provider

import curation.decode
from curation.review import ReviewRunError, import_verdicts
from curation.review.export import _put
from curation.review.run import CROSS_FAMILY_CHECK_PENDING


def test_cross_family_sample_is_judged_twice(root, monkeypatch):
    # test double: synthetic thumbnails and the existing CLI judge doubles; scheduling is real.
    monkeypatch.setattr(curation.decode, "read_thumbnail", lambda *args: ("m.jpg", jpeg()))
    store, world = prepared(root, review__cross_family_check_fraction=1.0)
    try:
        report = go(
            store,
            world,
            root,
            {
                "A": provider("A", "ok", root / "calls.log"),
                "B": provider("B", "ok", root / "calls.log"),
            },
        )
        assert CROSS_FAMILY_CHECK_PENDING not in report.not_run
        assert sum(report.calls.values()) == 4
        import_verdicts(store, D, RS, world, "run-a")
        rows = stored(store)
        for occurrence in ("dogs/2.jpg", "free/2.jpg"):
            assert {r["agent"] for r in rows if r["occurrence_id"]["relative_path"] == occurrence} == {
                "A",
                "B",
            }
        again = go(
            store,
            world,
            root,
            {
                "A": provider("A", "ok", root / "calls.log"),
                "B": provider("B", "ok", root / "calls.log"),
            },
        )
        assert not again.calls
    finally:
        store.close()


def test_crosscheck_recovers_reserved_and_truncated_clone(root, monkeypatch):
    monkeypatch.setattr(curation.decode, "read_thumbnail", lambda *args: ("m.jpg", jpeg()))
    store, world = prepared(root, review__cross_family_check_fraction=1.0)
    try:
        go(store, world, root, {"A": provider("A", "ok", root / "calls.log")})
        first, second = "review/run-a/batch-3.parquet", "review/run-a/batch-4.parquet"
        expected = store.backend.read(second)
        store.delete(first)
        _put(store, second, expected[:16])
        report = go(
            store,
            world,
            root,
            {"A": provider("A", "ok", root / "calls.log"), "B": provider("B", "ok", root / "calls.log")},
        )
        assert CROSS_FAMILY_CHECK_PENDING not in report.not_run
        assert store.backend.read(second) == expected
        import_verdicts(store, D, RS, world, "run-a")
        assert len(stored(store)) == 4
    finally:
        store.close()


@pytest.mark.parametrize("damage", ["missing", "reused", "damaged", "invalid", "bool"])
def test_crosscheck_refuses_inconsistent_evidence(root, monkeypatch, damage):
    monkeypatch.setattr(curation.decode, "read_thumbnail", lambda *args: ("m.jpg", jpeg()))
    store, world = prepared(root, review__cross_family_check_fraction=1.0)
    try:
        providers = {"A": provider("A", "ok", root / "calls.log")}
        go(store, world, root, providers)
        prefix = "review/run-a"
        marker = f"{prefix}/dispatch/crosscheck-1.json"
        record = json.loads(store.backend.read(marker))
        clone = f"{prefix}/batch-{record['batch']}.parquet"
        if damage == "missing":
            store.delete(f"{prefix}/batch-1.parquet")
        elif damage == "reused":
            _put(store, clone, store.backend.read(f"{prefix}/batch-2.parquet"))
        elif damage == "damaged":
            _put(store, clone, b"broken")
            _put(store, f"{prefix}/verdicts-{record['batch']}.parquet", b"evidence")
        elif damage == "invalid":
            record["barred"] = []
            _put(store, marker, json.dumps(record).encode())
        else:
            _put(store, f"{prefix}/batch-0.parquet", store.backend.read(f"{prefix}/batch-1.parquet"))
            _put(store, f"{prefix}/verdicts-0.parquet", store.backend.read(f"{prefix}/verdicts-1.parquet"))
            record["batch"] = True
            _put(store, f"{prefix}/dispatch/crosscheck-0.json", json.dumps(record).encode())
        with pytest.raises(
            ReviewRunError,
            match={
                "missing": "original batch is missing",
                "reused": "identity was reused",
                "damaged": "damaged batch has verdict evidence",
                "invalid": "invalid crosscheck identity",
                "bool": "invalid crosscheck identity",
            }[damage],
        ):
            go(store, world, root, providers)
    finally:
        store.close()
