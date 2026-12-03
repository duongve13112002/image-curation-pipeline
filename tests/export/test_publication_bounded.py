"""F-012, R-037: publication validation must stream manifest bytes instead of reading a whole file at once."""

import hashlib
import json
from types import SimpleNamespace

import pytest

from curation.export.errors import ExportPublishError
from curation.export.run import LATEST_KEY, MAX_EXPORT_REPORT_BYTES, _current_latest, _report_of
from curation.storage import StorageError


def test_publication_verification_uses_bounded_reads(tmp_path):
    manifest = tmp_path / "manifest.parquet"
    manifest.write_bytes(b"synthetic" * 300000)
    key = "exports/run/source/manifest.parquet"
    want = {
        "files": {
            key: {
                "size": manifest.stat().st_size,
                "sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
            }
        }
    }

    # test double: expose the caller's unbounded backend read while using a real file for content.
    class Backend:
        def read(self, name):
            raise AssertionError("verification used an unbounded read")

        def read_range(self, name, offset, length):
            assert length <= 2 * 1024 * 1024
            if name == LATEST_KEY:
                pointer = (json.dumps(want, sort_keys=True, ensure_ascii=False, indent=1) + "\n").encode()
                return pointer[offset : offset + length]
            assert name == key
            with manifest.open("rb") as stream:
                stream.seek(offset)
                return stream.read(length)

    # test double: only stat and backend are needed by the production publication validator.
    class Store:
        backend = Backend()
        settings = SimpleNamespace(read=SimpleNamespace(range_read_mb=2))

        def stat(self, name):
            if name == LATEST_KEY:
                pointer = (json.dumps(want, sort_keys=True, ensure_ascii=False, indent=1) + "\n").encode()
                return SimpleNamespace(size=len(pointer))
            return SimpleNamespace(size=manifest.stat().st_size)

    assert _current_latest(Store(), None, want) == want


def test_oversize_report_is_refused_before_read():
    entry = SimpleNamespace(key="shards/export/all/attempt/report.json", size=MAX_EXPORT_REPORT_BYTES + 1)
    state = SimpleNamespace(attempt_id="attempt", files=[entry])

    class Store:
        def stat(self, key):
            raise AssertionError("oversize report was read")

    with pytest.raises(ExportPublishError, match="report exceeds"):
        _report_of(Store(), state)


@pytest.mark.parametrize("damage", ["none", "size", "short", "checksum"])
def test_report_reads_follow_range_setting_and_refuse_corruption(damage):
    raw = b'{"value":"' + b"x" * (2 * 1024 * 1024) + b'"}'
    entry = SimpleNamespace(
        key="shards/export/all/attempt/report.json", size=len(raw), sha256=hashlib.sha256(raw).hexdigest()
    )
    state = SimpleNamespace(attempt_id="attempt", files=[entry])
    calls = []

    class Backend:
        def read_range(self, key, offset, length):
            calls.append(length)
            chunk = raw[offset : offset + length]
            if damage == "short":
                return chunk[:-1]
            if damage == "checksum" and offset == 0:
                return b"!" + chunk[1:]
            return chunk

    class Store:
        backend = Backend()
        settings = SimpleNamespace(read=SimpleNamespace(range_read_mb=2))

        def stat(self, key):
            return SimpleNamespace(size=len(raw) + (damage == "size"))

    if damage == "none":
        assert _report_of(Store(), state)["value"] == "x" * (2 * 1024 * 1024)
        assert calls == [2 * 1024 * 1024, len(raw) - 2 * 1024 * 1024]
    else:
        with pytest.raises(StorageError, match="size|short|checksum"):
            _report_of(Store(), state)
