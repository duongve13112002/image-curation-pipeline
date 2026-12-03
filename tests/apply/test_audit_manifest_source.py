"""F-015, R-002: an explicitly selected source with identical manifest bytes must be accepted."""

import hashlib

import pytest

from curation.apply.currency import _select
from curation.apply.errors import ApplyRefused


def test_equal_manifests_select_requested_source(tmp_path):
    data = b"identical manifest bytes"
    digest = hashlib.sha256(data).hexdigest()

    # test double: selection only needs to validate the configured source id.
    class Settings:
        def source(self, source_id):
            assert source_id in ("A", "B")

    assert _select(
        {"A": "a", "B": "b"}, {"a": {"sha256": digest}, "b": {"sha256": digest}}, Settings(), ["B"], data
    ) == ["B"]


def test_manifest_refuses_unrelated_requested_source():
    class Settings:
        def source(self, source_id):
            return source_id

    digest = hashlib.sha256(b"bytes").hexdigest()
    with pytest.raises(ApplyRefused, match="not to"):
        _select({"A": "a"}, {"a": {"sha256": digest}}, Settings(), ["B"], b"bytes")
    with pytest.raises(ApplyRefused, match="not to"):
        _select({"A": "a"}, {"a": {"sha256": digest}}, Settings(), ["A", "B"], b"bytes")
