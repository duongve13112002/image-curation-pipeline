"""Interrupted review export reconstructs a truncated trailing batch."""

import pytest
from s8_helpers import jpeg
from test_rvw_run import D, prepared, rs

import curation.decode
from curation.decision.errors import DecisionInputError
from curation.review import export_review
from curation.review.export import _put, reserved_crosscheck_numbers


@pytest.fixture(autouse=True)
def thumbnails(monkeypatch):
    monkeypatch.setattr(curation.decode, "read_thumbnail", lambda *args: ("m.jpg", jpeg()))


def test_truncated_batch_is_reconstructed(root, monkeypatch):
    monkeypatch.setattr(curation.decode, "read_thumbnail", lambda *args: ("m.jpg", jpeg()))
    store, world = prepared(root, batch_size=2)
    try:
        key = "review/run-a/batch-1.parquet"
        original = store.backend.read(key)
        _put(store, key, original[:16])
        report = export_review(store, D, rs(2, review__cross_family_check_fraction=0.0), world, "run-a")
        assert report.items == 2
        assert store.backend.read(key) == original
    finally:
        store.close()


def test_damaged_export_batch_with_verdict_is_refused(root, monkeypatch):
    store, world = prepared(root, batch_size=2)
    try:
        key = "review/run-a/batch-1.parquet"
        _put(store, key, b"broken")
        _put(store, "review/run-a/verdicts-1.parquet", b"evidence")
        with pytest.raises(DecisionInputError, match="truncated batch has verdict evidence"):
            export_review(store, D, rs(2), world, "run-a")
    finally:
        store.close()


@pytest.mark.parametrize("marker", [b"{", b"{}", b'{"batch": true}', b'{"batch": 0}'])
def test_invalid_crosscheck_reservation_is_refused(root, marker):
    store, _ = prepared(root)
    try:
        _put(store, "review/run-a/dispatch/crosscheck-1.json", marker)
        with pytest.raises(DecisionInputError, match="invalid crosscheck"):
            reserved_crosscheck_numbers(store, "review/run-a")
    finally:
        store.close()


def test_reused_crosscheck_reservation_is_refused(root):
    store, _ = prepared(root)
    try:
        for n in (1, 2):
            _put(store, f"review/run-a/dispatch/crosscheck-{n}.json", b'{"batch": 3}')
        with pytest.raises(DecisionInputError, match="invalid crosscheck batch number"):
            reserved_crosscheck_numbers(store, "review/run-a")
    finally:
        store.close()
