"""F-060, R-037: obtaining a probe digest must not load the whole cross-source clusters table."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from curation.probe import reader


def test_digest_does_not_materialize_cluster_map(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    loads: list[bool] = []
    score: reader.ProbeScores

    def fake_cluster_map(*_a: object) -> tuple[dict[str, str], str]:
        loads.append(True)
        return {}, "attempt"

    # test double: record the expensive table dependency while the real reader builds its digest.
    monkeypatch.setattr(reader, "cluster_map", fake_cluster_map, raising=False)
    # fixture fix: reader now calls current_clusters directly; stub it so the SimpleNamespace store/dedup runs.
    monkeypatch.setattr(reader, "current_clusters", lambda *a: SimpleNamespace(attempt_id="attempt"))
    src = SimpleNamespace(plan_digest=lambda: "input", ordinals=())
    monkeypatch.setattr(reader, "source_inputs", lambda *a: src)
    concepts = cast(Any, SimpleNamespace(main=SimpleNamespace(identity=lambda: {})))  # test double
    probe = cast(Any, SimpleNamespace(stage_view=lambda: {}, concept_block=1))  # test double
    store = cast(
        Any,
        SimpleNamespace(
            read_state=lambda *a: SimpleNamespace(
                stage_hash=score.stage_hash, input_digest="input", attempt_id="p"
            )
        ),
    )  # test double
    score = reader.ProbeScores(store, concepts, probe, cast(Any, None))
    assert score.digest("source")
    assert not loads, "digest loaded the complete clusters mapping"


def test_concurrent_digest_reads_clusters_attempt_once_and_empty_logits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    score: reader.ProbeScores

    def fake_clusters(*_args: object) -> SimpleNamespace:
        nonlocal calls
        calls += 1
        return SimpleNamespace(attempt_id="attempt-1")

    monkeypatch.setattr(reader, "current_clusters", fake_clusters)
    monkeypatch.setattr(
        reader, "source_inputs", lambda *a: SimpleNamespace(plan_digest=lambda: "in", ordinals=())
    )
    concepts = cast(Any, SimpleNamespace(main=SimpleNamespace(identity=lambda: {})))  # test double
    probe = cast(Any, SimpleNamespace(stage_view=lambda: {}, concept_block=1))  # test double
    store = cast(
        Any,
        SimpleNamespace(
            read_state=lambda *a: SimpleNamespace(
                stage_hash=score.stage_hash, input_digest="in", attempt_id="p"
            )
        ),
    )  # test double
    score = reader.ProbeScores(store, concepts, probe, cast(Any, None))
    with ThreadPoolExecutor(max_workers=4) as pool:
        digests = list(pool.map(score.digest, ["s1", "s2", "s3", "s4"]))
    assert len(set(digests)) == 1
    assert calls == 1
    assert dict(score.logits("s1")) == {}
