"""T-P3BATCH2 item 3: `s3_references` appends each shard's rows in place (linear), keeps the shard order, and returns
None for a source whose shards have no reference attempt. A labelled reader double stands in for `StorageInputs`."""

from typing import Any

import pytest

from curation.concepts import ConceptsSettings
from curation.fit import cal_inputs
from curation.router import inputs as router_inputs


class _Rows(list[dict[str, Any]]):
    """A shard's rows: a list subclass, so `accumulated + shard_rows` would call `__radd__` (the old quadratic
    concatenation); the in-place append never does."""

    def __radd__(self, other: list[Any]) -> list[Any]:
        raise AssertionError(
            "the accumulated rows were concatenated with a shard's rows (a copy of every row so far)"
        )


class _Table:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def to_pylist(self) -> list[dict[str, Any]]:
        return _Rows(self._rows)


def _reader(shards: dict[str, list[dict[str, Any]] | None]) -> Any:
    class Reader:
        def __init__(self, store: Any, settings: Any, rep_stage_hash: str | None) -> None:
            assert rep_stage_hash is None  # the collector never reads the representative table: unchecked

        def reference_contents(self, sid: str) -> frozenset[str]:
            return frozenset({"c"})

        def score_shards(self, sid: str) -> list[str]:
            return list(shards)

        def reference_attempt(self, sid: str, shard: str) -> str | None:
            return None if shards[shard] is None else "a"

        def reference_scores(self, sid: str, shard: str) -> _Table:
            rows = shards[shard]
            assert rows is not None
            return _Table(rows)

    return Reader


def _patch(monkeypatch: pytest.MonkeyPatch, shards: dict[str, list[dict[str, Any]] | None]) -> None:
    monkeypatch.setattr(router_inputs, "StorageInputs", _reader(shards))
    monkeypatch.setattr(ConceptsSettings, "from_config", lambda config: None)


def test_the_rows_of_many_shards_are_appended_in_shard_order(monkeypatch: pytest.MonkeyPatch) -> None:
    shards: dict[str, list[dict[str, Any]] | None] = {
        f"s{i}": [{"n": i * 10 + j} for j in range(3)] for i in range(40)
    }
    shards["s5"] = None  # a shard without a reference attempt is skipped
    _patch(monkeypatch, shards)
    got = cal_inputs.s3_references(None, None, "src")
    expected = [r for rows in shards.values() if rows is not None for r in rows]
    assert got.rows == expected and got.contents == frozenset({"c"})


def test_a_source_without_any_reference_attempt_has_no_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, {"s0": None, "s1": None})
    assert cal_inputs.s3_references(None, None, "src").rows is None


def test_a_shard_with_an_attempt_and_no_rows_gives_an_empty_list(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, {"s0": []})
    assert cal_inputs.s3_references(None, None, "src").rows == []
