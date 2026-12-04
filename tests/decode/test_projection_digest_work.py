"""PF-004, R-027 and R-031: bound serialization calls while preserving the digest."""

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from curation.decode.digest import _put, _put_many, projected_digest


def test_projection_digest_million_rows(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "files.parquet"
    pq.write_table(pa.table({"content_id": pa.array(["x"] * 1_000_000)}), path)
    state: Any = SimpleNamespace(stage="decode", shard="s", files=[SimpleNamespace(key="files.parquet")])

    # test double: only the storage boundary is replaced; the real Parquet reader feeds production hashing.
    class Store:
        def read_state(self, *args: Any) -> Any:
            return state

        @contextmanager
        def open_parquet(self, *args: Any) -> Iterator[Any]:
            yield pq.ParquetFile(path)

    calls: list[int] = []
    dumps = json.dumps

    def counted(*args: Any, **kwargs: Any) -> str:
        calls.append(1)
        return dumps(*args, **kwargs)

    monkeypatch.setattr(json, "dumps", counted)
    store: Any = Store()
    digest = projected_digest(store, state, "files.parquet", ["content_id"])
    expected = hashlib.sha256()
    for part in ("decode.projection.v1", "files.parquet", "content_id"):
        raw = dumps(part, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        expected.update(len(raw).to_bytes(8, "big") + raw)
    encoded = (3).to_bytes(8, "big") + b'"x"'
    for _ in range(1_000_000):
        expected.update(encoded)
    assert digest == "sha256:" + expected.hexdigest()
    assert len(calls) < 100


def test_batch_values_match_serial_encoding(monkeypatch: pytest.MonkeyPatch) -> None:
    values = [None, True, 1, False, 0, "é", b"x", -0.0, 0.0, 1.25, {"x": [1, 2]}] + [
        f"id-{i}" for i in range(1000)
    ]
    cached = hashlib.sha256()
    serial = hashlib.sha256()
    for value in values:
        _put(serial, value)
    calls: list[int] = []
    dumps = json.dumps

    def counted(*args: Any, **kwargs: Any) -> str:
        calls.append(1)
        return dumps(*args, **kwargs)

    monkeypatch.setattr(json, "dumps", counted)
    _put_many(cached, values)
    assert len(calls) == 1
    assert cached.digest() == serial.digest()
