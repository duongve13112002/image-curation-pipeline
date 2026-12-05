"""F-013: R-005 and R-031 count each content once in a centroid across S2 shards."""

from __future__ import annotations

import copy
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pyarrow as pa
import pytest
from jsonschema import Draft202012Validator, ValidationError
from probe_values import decision_probe_values, probe_values, router_probe_values

import curation.router.artifact as router_artifact
import curation.router.run as router_run
from curation.probe import run, stage, tables
from curation.probe.calibrator import build_doc, parse_doc
from curation.probe.errors import ProbeCalibratorError
from curation.probe.settings import ProbeSettings, RouterProbe

REPO = Path(__file__).resolve().parents[2]
SEARCH = {
    "method": "faiss",
    "exact_below_concepts": 4,
    "block_rows": 2,
    "index": {"factory": "IVF1,Flat", "nprobe": 1, "train_rows": 10},
}


def _hard_probe_values(count: int = 1, neighbors: int = 1) -> dict[str, Any]:
    return {
        "concepts": {
            "probe": probe_values(
                enabled=True,
                folds=2,
                negatives_per_concept=1,
                seed=1,
                concept_block=1,
                hard_negatives={"count": count, "neighbors": neighbors},
            ),
            "tree": {"search": copy.deepcopy(SEARCH)},
        },
        "router": {"probe": router_probe_values()},
        "decision": {"probe": decision_probe_values()},
    }


def _duplicate_scenario(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, Any, Any, Any, ProbeSettings]:
    shards = {
        "z": (["x", "y", "a"], [[1, 0], [0, 1], [2, 1]]),
        "a": (["x", "b"], [[1, 0], [1, 1]]),
    }
    members = {0: {"x", "y"}, 1: {"a"}, 2: {"b"}}
    refs = (
        SimpleNamespace(job=SimpleNamespace(shard_id="z"), gpu_attempt_id="att-z"),
        SimpleNamespace(job=SimpleNamespace(shard_id="a"), gpu_attempt_id="att-a"),
    )
    source = stage.SourceInputs("folder", cast(Any, refs), (("x", 0), ("a", 1), ("b", 2)), "s3", "s4", "s2")
    store = cast(
        Any,
        SimpleNamespace(
            map_reads=lambda fn, jobs: list(map(fn, jobs)),
            read_state=lambda _stg, sid: SimpleNamespace(attempt_id=f"att-{sid}"),
        ),
    )  # test double
    monkeypatch.setattr(
        stage,
        "read_embeddings",
        lambda _st, ref, _dim: (shards[ref.job.shard_id][0], np.asarray(shards[ref.job.shard_id][1])),
    )

    def exact_test_neighbors(cents: Any, _probe: Any) -> dict[int, list[int]]:
        ordinals = sorted(cents)
        return {
            o: sorted((v for v in ordinals if v != o), key=lambda v: -float(cents[o] @ cents[v]))[
                : _probe.hard_neighbors
            ]
            for o in ordinals
        }

    monkeypatch.setattr(stage, "nearest_concepts", exact_test_neighbors)
    monkeypatch.setattr(run, "nearest_concepts", exact_test_neighbors)
    probe = ProbeSettings.from_values(_hard_probe_values())
    return shards, members, source, store, probe


def test_duplicate_shard_content_counts_once(monkeypatch: pytest.MonkeyPatch) -> None:
    # test double: isolate the centroid caller from storage while simulating real S2 shard rows.
    shards = {0: (["x", "y"], [[1, 0], [0, 1]]), 1: (["x"], [[1, 0]])}
    monkeypatch.setattr(stage, "read_embeddings", lambda store, ref, dim: shards[ref])
    monkeypatch.setattr(stage, "_embedded_ids", lambda store, ref: set(shards[ref][0]))
    store = cast(Any, SimpleNamespace(map_reads=lambda fn, refs: list(map(fn, refs))))  # test double
    src = cast(Any, SimpleNamespace(refs=(0, 1)))  # test double
    result = stage.centroids(store, src, {0: {"x", "y"}}, 2)
    np.testing.assert_allclose(result[0], np.array([1, 1]) / np.sqrt(2))


def test_duplicate_content_within_single_shard_counts_once(monkeypatch: pytest.MonkeyPatch) -> None:
    shards = {0: (["x", "x", "y"], [[1, 0], [1, 0], [0, 1]])}
    monkeypatch.setattr(stage, "read_embeddings", lambda store, ref, dim: shards[ref])
    store = cast(Any, SimpleNamespace(map_reads=lambda fn, refs: list(map(fn, refs))))  # test double
    src = cast(Any, SimpleNamespace(refs=(0,)))  # test double
    result = stage.centroids(store, src, {0: {"x", "y"}}, 2)
    np.testing.assert_allclose(result[0], np.array([1, 1]) / np.sqrt(2))


def test_centroids_first_shard_wins_and_empty_population(monkeypatch: pytest.MonkeyPatch) -> None:
    shards = {
        0: (["x"], [[1, 0]]),
        1: (["x", "y", "y"], [[0, 1], [0, 1], [0, 1]]),
    }
    monkeypatch.setattr(stage, "read_embeddings", lambda store, ref, dim: shards[ref])
    monkeypatch.setattr(stage, "_embedded_ids", lambda store, ref: set(shards[ref][0]))
    store = cast(Any, SimpleNamespace(map_reads=lambda fn, refs: list(map(fn, refs))))  # test double
    src = cast(Any, SimpleNamespace(refs=(0, 1)))  # test double
    result = stage.centroids(store, src, {0: {"x", "y"}}, 2)
    np.testing.assert_allclose(result[0], np.array([1, 1]) / np.sqrt(2))
    assert stage.centroids(store, src, {}, 2) == {}
    assert stage.centroids(store, cast(Any, SimpleNamespace(refs=())), {0: {"x"}}, 2) == {}  # test double


def test_old_duplicate_plan_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    shards, members, source, store, probe = _duplicate_scenario(monkeypatch)
    monkeypatch.setattr(
        stage,
        "read_listed_table",
        lambda _st, state, _name, cols=None: (
            pa.table({"content_id": ["x", "y", "a"]})
            if state.attempt_id == "att-z"
            else pa.table({"content_id": ["x", "b"]})
        ),
    )
    concepts = cast(
        Any, SimpleNamespace(main=SimpleNamespace(identity=lambda: {"model": "fixture"}))
    )  # test double
    old_cents = stage.centroids(store, source, members, 2)
    # Pre-change centroid summed every occurrence of x, yielding [2, 1] / sqrt(5) for concept 0.
    old_cents[0] = np.array([2, 1]) / np.sqrt(5)
    old_near = stage.nearest_concepts(old_cents, probe)
    new_near = stage.nearest_concepts(stage.centroids(store, source, members, 2), probe)
    assert old_near[0] == [1] and new_near[0] == [2]

    old_view = copy.deepcopy(probe.view())
    old_view["hard_negatives"].pop("centroid_revision", None)
    old_hash = (
        "sha256:"
        + sha256(
            tables.canonical(
                {
                    "stage": tables.STAGE_BLOCK,
                    "code_version": "probe.v1",
                    "main": concepts.main.identity(),
                    "probe": old_view,
                }
            )
        ).hexdigest()
    )
    old_table = stage.build_plan(members, source.folders, {}, probe, old_hash, old_near)
    new_table = stage.build_plan(members, source.folders, {}, probe, old_hash, new_near)
    assert old_table.to_pylist() != new_table.to_pylist()

    plan = SimpleNamespace(stage_hash=old_hash, input_digest=source.plan_digest(), attempt_id="old-plan")
    store.read_state = lambda stage_name, sid: (
        plan if stage_name == tables.STAGE_PLAN else SimpleNamespace(attempt_id=f"att-{sid}")
    )
    store.resume_check = lambda name, _shard, shash, digest: SimpleNamespace(
        done=name == tables.STAGE_PLAN and shash == plan.stage_hash and digest == plan.input_digest
    )
    counts: dict[str, int] = {}
    current_hash = tables.stage_hash(concepts.main.identity(), probe.stage_view())
    monkeypatch.setattr(
        run,
        "read_files_rows",
        lambda _store, ref: pa.table(
            {
                "content_id": shards[ref.job.shard_id][0],
                "folder": ["x", "x", "a"] if ref.job.shard_id == "z" else ["x", "b"],
                "status": ["ok"] * len(shards[ref.job.shard_id][0]),
            }
        ),
    )
    written: list[pa.Table] = []
    monkeypatch.setattr(run, "write_plan", lambda *args: written.append(args[-2]) or "new-plan")
    plan_node, _ = run._source_nodes(store, probe, source, 0, current_hash, {}, 2, None, counts)
    plan_node.start()
    assert counts.get("plan_written") == 1, (
        f"changed hard-negative plan resumed under the prior identity {current_hash}; counts={counts}"
    )
    assert written[0]["content_id"].to_pylist() == new_table["content_id"].to_pylist()

    off = ProbeSettings.from_values(_hard_probe_values(count=0))
    assert "hard_negatives" not in off.view()
    rp_on = router_run.routing_probe(RouterProbe.from_values(_hard_probe_values(count=1)), False)
    assert rp_on is not None
    old_rp = router_run.routing_probe(
        cast(
            Any,
            SimpleNamespace(
                stage=probe,
                view=lambda: {
                    "stage": old_view,
                    "artifact": probe.calibrator_artifact,
                    "absent": {
                        "healthy": {"p_own_max": None, "p_probe_max": None},
                        "unhealthy": {"p_own_max": None, "p_probe_max": None},
                    },
                },
            ),
        ),
        False,
    )
    assert old_rp is not None and rp_on.settings != old_rp.settings
    assert probe.view()["hard_negatives"]["centroid_revision"] == 2


def test_old_hard_negative_calibrator_is_refused() -> None:
    probe = ProbeSettings.from_values(_hard_probe_values(count=1, neighbors=1))
    old_view = copy.deepcopy(probe.view())
    old_view["hard_negatives"].pop("centroid_revision", None)
    old_doc: dict[str, Any] = {
        "schema": "probe_calibrator.v0",
        "kind": "platt",
        "a": 1.0,
        "b": 0.0,
        "model_id": "model",
        "probe": old_view,
        "evidence": {"run_id": "fixture"},
    }
    old_doc["sha256"] = router_artifact.body_sha256(old_doc)

    with pytest.raises(ProbeCalibratorError, match=r"centroid.*refit|refit"):
        parse_doc(old_doc, probe, model_id="model")

    old_route_doc = copy.deepcopy(old_doc)
    old_route_doc["probe"]["hard_negatives"]["centroid_revision"] = 2
    old_route_doc["probe"]["hard_negatives"]["search"]["method"] = "faiss"
    old_route_doc["sha256"] = router_artifact.body_sha256(old_route_doc)
    with pytest.raises(ProbeCalibratorError, match="refit"):
        parse_doc(old_route_doc, probe, model_id="model")

    new_doc = build_doc(1.0, 0.0, model_id="model", probe=probe, evidence={"run_id": "fixture"})
    assert parse_doc(new_doc, probe, model_id="model").p(0) == 0.5
    schema = json.loads((REPO / "contracts/schemas/probe_calibrator.v0.schema.json").read_text("utf-8"))
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(new_doc)
    with pytest.raises(ValidationError):
        Draft202012Validator(schema).validate(old_doc)


def test_centroids_vector_read_count(monkeypatch: pytest.MonkeyPatch) -> None:
    shards, members, source, store, probe = _duplicate_scenario(monkeypatch)
    reads: Counter[str] = Counter()
    col_reads: dict[str, list[str]] = {}
    read_original = stage.read_embeddings

    def counted_embed(storage: Any, ref: Any, dim: int) -> tuple[list[str], Any]:
        reads[ref.job.shard_id] += 1
        return read_original(storage, ref, dim)

    def counted_table(_storage: Any, state: Any, _name: str, columns: list[str] | None = None) -> pa.Table:
        sid = state.attempt_id.removeprefix("att-")
        col_reads[sid] = list(columns or [])
        return pa.table({"content_id": shards[sid][0]})

    monkeypatch.setattr(stage, "read_embeddings", counted_embed)
    monkeypatch.setattr(stage, "read_listed_table", counted_table)
    cents = stage.centroids(store, source, members, 2)
    assert reads == {"z": 1, "a": 1}
    assert col_reads == {"z": ["content_id"], "a": ["content_id"]}
    assert stage.nearest_concepts(cents, probe)[0] == [2]
