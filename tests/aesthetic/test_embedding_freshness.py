"""F-037, R-031: the aesthetic head must refuse embeddings computed from a superseded decode shard."""

import importlib
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pytest

import stage_helpers as h
from curation.aesthetic import head
from curation.aesthetic.head import AestheticConfigError, embedding_states
from curation.decision.inputs import ShardRef
from curation.decode.digest import projected_digest
from curation.gpu_pass.plan import input_digest_of
from curation.storage import StorageError


def gpu_digest(store, state):
    projection = projected_digest(
        store, state, "features.parquet", ("content_id", "thumb_shard", "thumb_offset"), thumbnails=True
    )
    return input_digest_of(state.shard, projection)


def test_stale(tmp_path, monkeypatch):
    root = tmp_path / "project"
    inp = root / "input"
    inp.mkdir(parents=True)
    h.write_tree(inp, {"cat/image.png": h.png(1, size=(30, 30))})
    store = h.open_store(root)
    settings = h.settings_of(h.profile_values(root, inp))
    # test double: InlinePool replaces worker scheduling while the decode and storage are real.
    first = h.run_inline(store, settings)
    shard = first.shards[0].shard_id
    old = store.read_state("decode", shard)
    with store.shard_writer("gpu_pass", shard, "sha256:old", gpu_digest(store, old)) as w:
        w.write_parquet("embedding.parquet", pa.table({"content_id": ["old"], "vector": [[1.0]]}))
    h.write_tree(inp, {"cat/image.png": h.png(2, size=(32, 32))})
    second = h.run_inline(store, settings)
    current = store.read_state("decode", second.shards[0].shard_id)
    assert current.attempt_id != old.attempt_id
    monkeypatch.setattr(head, "stage_hash_of", lambda _settings: "sha256:old")
    monkeypatch.setattr(head, "adoption_of", lambda _settings: None)
    shards = [(ShardRef("main", shard, current.attempt_id), current)]
    with pytest.raises(AestheticConfigError, match="stale"):
        embedding_states(store, shards, object())
    with store.shard_writer("gpu_pass", shard, "sha256:other", gpu_digest(store, current)) as w:
        w.write_parquet("embedding.parquet", pa.table({"content_id": ["current"], "vector": [[1.0]]}))
    with pytest.raises(AestheticConfigError, match="stale"):
        embedding_states(store, shards, object())
    monkeypatch.setattr(head, "stage_hash_of", lambda _settings: "sha256:other")
    assert embedding_states(store, shards, object())[0].input_digest == gpu_digest(store, current)


def test_adopted_s2_shards_and_unlisted_stale_refusal(root, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "gpu_pass"))
    s2 = importlib.import_module("test_s2_adopt_pass")
    store, base, before = s2.first_run(root)
    gated = s2.settings(root, **{"gpu_pass.heads.nudenet.run_on": s2.GATE, s2.ADOPT: ["gpu_pass"]})
    s2.second(root, store, gated)
    s2.check_current(store, gated, "main")
    shards = [
        (ShardRef("main", sid, store.read_state("decode", sid).attempt_id), state)
        for sid, state in before.items()
    ]
    assert embedding_states(store, shards, gated) == list(before.values())
    # adoption excuses only a config-only stage hash change: a changed decode attempt or S2 input digest is still
    # refused under the listed stage (R-031, delta review P3)
    moved = [(ShardRef(ref.source_id, ref.shard_id, "other-attempt"), st) for ref, st in shards]
    with pytest.raises(AestheticConfigError, match="changed"):
        embedding_states(store, moved, gated)
    with monkeypatch.context() as m:
        m.setattr(head, "input_digest_of", lambda shard_id, projection: "sha256:other-input")
        with pytest.raises(AestheticConfigError, match="stale"):
            embedding_states(store, shards, gated)
    plain = s2.settings(root, **{"gpu_pass.heads.nudenet.run_on": s2.GATE})
    with pytest.raises(AestheticConfigError, match="stale"):
        embedding_states(store, shards, plain)


def test_projection_storage_error_is_actionable(monkeypatch):
    decode = SimpleNamespace(attempt_id="attempt")
    store = SimpleNamespace(read_state=lambda *args: decode)
    monkeypatch.setattr(head, "stage_hash_of", lambda _: "hash")
    monkeypatch.setattr(head, "adoption_of", lambda _: None)

    def fail(*args, **kwargs):
        raise StorageError("missing features")

    monkeypatch.setattr(head, "projected_digest", fail)
    with pytest.raises(AestheticConfigError, match="check storage and rerun upstream stages") as error:
        embedding_states(store, [(ShardRef("main", "shard", "attempt"), decode)], object())
    assert isinstance(error.value.__cause__, StorageError)
