"""S2 custody tests use labelled miniature table doubles, never live GPU evidence."""

from pathlib import Path

import pyarrow as pa
import pytest

from curation.embedding_eval.aigc_s2 import collect_s2_vectors, duplicate_deviations, require_fresh_s2


def test_duplicate_deviation_is_relative_to_first_vector() -> None:
    result = duplicate_deviations([("x", [1.0, 0.0]), ("x", [1.0, 0.1]), ("y", [0.0, 1.0])])
    assert result[0]["count"] == 2
    assert result[0]["max_absolute_difference"] == pytest.approx(0.1)
    assert result[0]["min_cosine"] == pytest.approx(1 / (1.01**0.5))
    assert result[0]["content_id"] == "x"


def install_shards(
    monkeypatch: pytest.MonkeyPatch, tables: list[pa.Table], files: list[list[dict]]
) -> object:
    from types import SimpleNamespace

    jobs = [SimpleNamespace(shard_id=str(i), decode_attempt_id=str(i)) for i in range(len(tables))]
    states = {
        str(i): SimpleNamespace(attempt_id=str(i), files=[SimpleNamespace(key="files.parquet")])
        for i in range(len(tables))
    }
    monkeypatch.setattr(
        "curation.embedding_eval.aigc_s2.read_tables", lambda *_: iter(zip(jobs, tables, strict=True))
    )

    class Store:
        def read_state(self, _stage: str, shard: str) -> object:
            return states[shard]

        def read_table(self, state: object, _key: str) -> pa.Table:
            return pa.Table.from_pylist(files[int(state.attempt_id)])

    return Store()


def test_two_shards_bind_duplicate_content_to_its_own_vector(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    cid = "sha256:" + "e" * 64
    jobs = [SimpleNamespace(shard_id=str(i), decode_attempt_id=str(i)) for i in range(2)]
    tables = [
        pa.table({"content_id": [cid], "model_id": ["tower@rev"], "vector": [v]})
        for v in ([1.0, 0.0], [0.999, 0.003])
    ]
    monkeypatch.setattr(
        "curation.embedding_eval.aigc_s2.read_tables", lambda *_: iter(zip(jobs, tables, strict=True))
    )
    states = {
        str(i): SimpleNamespace(attempt_id=str(i), files=[SimpleNamespace(key="files.parquet")])
        for i in range(2)
    }

    class Store:
        def read_state(self, _stage: str, shard: str) -> object:
            return states[shard]

        def read_table(self, state: object, _key: str) -> pa.Table:
            return pa.Table.from_pylist(
                [{"relative_path": f"{state.attempt_id}.jpg", "content_id": cid, "status": "ok"}]
            )

    result = collect_s2_vectors(Store(), None, "source", "tower@rev").to_pylist()
    assert [row["vector"] for row in result] == [[1.0, 0.0], [0.999, 0.003]]


def test_two_committed_shards_use_their_own_vectors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from stages.stage_helpers import storage_block

    from curation.storage import Storage, StorageSettings

    root = tmp_path
    settings = StorageSettings.from_values(storage_block(root), teardown_timeout_s=5, resume=True)
    store = Storage.open(settings, root, "synthetic")
    cid = "sha256:" + "f" * 64
    jobs = []
    try:
        for i, vector in enumerate(([1.0, 0.0], [0.999, 0.003])):
            shard = f"shard-{i}"
            with store.shard_writer("decode", shard, "sha256:s", "sha256:d") as writer:
                writer.write_parquet(
                    "files.parquet",
                    pa.Table.from_pylist([{"relative_path": f"{i}.jpg", "content_id": cid, "status": "ok"}]),
                )
            attempt = writer.result.attempt_id
            with store.shard_writer("gpu_pass", shard, "sha256:g", "sha256:i") as writer:
                writer.write_parquet(
                    "embedding.parquet",
                    pa.table({"content_id": [cid], "model_id": ["tower@rev"], "vector": [vector]}),
                )
            jobs.append(SimpleNamespace(shard_id=shard, decode_attempt_id=attempt, input_digest="sha256:i"))
        monkeypatch.setattr("curation.gpu_pass.reader.plan_jobs", lambda *_: jobs)
        monkeypatch.setattr("curation.gpu_pass.reader.stage_hash_of", lambda *_: "sha256:g")
        monkeypatch.setattr("curation.gpu_pass.reader.adoption_of", lambda *_: None)
        rows = collect_s2_vectors(store, None, "source", "tower@rev").to_pylist()
        assert [row["vector"] for row in rows] == [[1.0, 0.0], [0.999, 0.003]]
    finally:
        store.close("synthetic")


def test_current_s2_content_id_and_model_travel_with_vector(monkeypatch: pytest.MonkeyPatch) -> None:
    content_id = "sha256:" + "a" * 64
    table = pa.table({"content_id": [content_id], "model_id": ["tower@rev"], "vector": [[1.0, 2.0]]})
    store = install_shards(
        monkeypatch, [table], [[{"relative_path": "image.jpg", "content_id": content_id, "status": "ok"}]]
    )
    result = collect_s2_vectors(store, None, "source", "tower@rev")
    assert result.to_pylist() == [
        {
            "source_id": "source",
            "relative_path": "image.jpg",
            "content_id": content_id,
            "model_id": "tower@rev",
            "vector": [1.0, 2.0],
        }
    ]
    with pytest.raises(ValueError, match="model"):
        collect_s2_vectors(store, None, "source", "other@rev")


def test_refuses_missing_vector(monkeypatch: pytest.MonkeyPatch) -> None:
    table = pa.table({"content_id": [], "model_id": [], "vector": []})
    store = install_shards(
        monkeypatch,
        [table],
        [[{"relative_path": "missing.jpg", "content_id": "sha256:" + "a" * 64, "status": "ok"}]],
    )
    with pytest.raises(ValueError, match="missing.jpg"):
        collect_s2_vectors(store, None, "source", "tower@rev")


def test_duplicate_content_across_shards_must_agree(monkeypatch: pytest.MonkeyPatch) -> None:
    cid = "sha256:" + "b" * 64
    table = pa.table({"content_id": [cid], "model_id": ["tower@rev"], "vector": [[1.0, 2.0]]})
    store = install_shards(
        monkeypatch,
        [table, table],
        [
            [{"relative_path": "a.jpg", "content_id": cid, "status": "ok"}],
            [{"relative_path": "b.jpg", "content_id": cid, "status": "ok"}],
        ],
    )
    assert collect_s2_vectors(store, None, "source", "tower@rev").num_rows == 2


def test_freshness_requires_this_run_current_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(
        "curation.embedding_eval.aigc_s2.plan_jobs", lambda *_a: [SimpleNamespace(shard_id="s")]
    )
    store = SimpleNamespace(read_state=lambda *_a: SimpleNamespace(attempt_id="current"))
    evidence = pa.Table.from_pylist(
        [{"stage": "gpu_pass", "shard_id": "s", "attempt_id": "current", "timing": "recorded"}]
    )
    monkeypatch.setattr("curation.embedding_eval.aigc_s2.read_evidence", lambda *_a, **_k: (evidence, []))
    require_fresh_s2(store, None, ["source"], "pilot-run")
    missing = pa.Table.from_pylist(
        [{"stage": "gpu_pass", "shard_id": "s", "attempt_id": "current", "timing": "missing"}]
    )
    monkeypatch.setattr("curation.embedding_eval.aigc_s2.read_evidence", lambda *_a, **_k: (missing, []))
    with pytest.raises(ValueError, match="fresh"):
        require_fresh_s2(store, None, ["source"], "pilot-run")


def test_s2_ignores_non_image_sidecars(monkeypatch: pytest.MonkeyPatch) -> None:
    cid = "sha256:" + "c" * 64
    table = pa.table({"content_id": [cid], "model_id": ["tower@rev"], "vector": [[1.0]]})
    store = install_shards(
        monkeypatch,
        [table],
        [
            [
                {"relative_path": "a.png", "content_id": cid, "status": "ok"},
                {"relative_path": "info.txt", "content_id": "sha256:" + "d" * 64, "status": "non_image"},
            ]
        ],
    )
    assert collect_s2_vectors(store, None, "source", "tower@rev").num_rows == 1
