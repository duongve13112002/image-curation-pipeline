"""F-035: R-031 fit's group cosine reader must reject a stale center after S2 changes."""

from types import SimpleNamespace

import pyarrow as pa
import pytest

from curation.dedup import groups
from curation.dedup.errors import DedupStale


def test_changed_s2_generation_is_refused(monkeypatch):
    ids = ["a", "b"]
    center = SimpleNamespace(input_digest="old-generation", stage_hash="center-hash")
    row = dict(nodes=2, ids_digest=groups.ids_digest(ids), mean=[0.0, 0.0])
    # test doubles: keep the real reader while supplying a committed old center and current changed S2 corpus.
    store = SimpleNamespace(read_state=lambda *a: center, read_table=lambda *a: pa.Table.from_pylist([row]))
    monkeypatch.setattr(groups, "key_of", lambda *a: "center")

    class CurrentInputs:
        def __init__(self, *args):
            pass

        def load(self, *args):
            return object()

        def digest(self, *args):
            return "new-generation"

    monkeypatch.setattr(groups, "StorageInputs", CurrentInputs)

    class CurrentCorpus:
        n = 2
        content_ids = ids

        def __init__(self, raw):
            pass

        def apply_mean(self, mean, block_rows):
            pass

    monkeypatch.setattr(groups, "Corpus", CurrentCorpus)
    settings = SimpleNamespace(max_resident_gb=1.0, block_rows=2)
    with pytest.raises(DedupStale):
        groups.group_cosine_reader(store, settings)


def test_foreign_center_stage_is_refused_before_loading(monkeypatch):
    center = SimpleNamespace(input_digest="current", stage_hash="foreign")
    store = SimpleNamespace(read_state=lambda *args: center)
    inputs = SimpleNamespace(digest=lambda: "current")
    monkeypatch.setattr(groups, "StorageInputs", lambda *args: inputs)
    monkeypatch.setattr(groups, "center_hash", lambda settings: "expected")
    with pytest.raises(DedupStale, match="different inputs or settings"):
        groups.group_cosine_reader(store, object())


def test_input_digest_changes_during_load(monkeypatch):
    center = SimpleNamespace(input_digest="before", stage_hash="expected")
    store = SimpleNamespace(
        read_state=lambda *args: center, read_table=lambda *args: pa.Table.from_pylist([{"nodes": 2}])
    )

    class ChangingInputs:  # labelled double: simulate a new S2 generation during load
        def __init__(self, *args):
            self.loaded = False

        def digest(self):
            return "after" if self.loaded else "before"

        def load(self, *args):
            self.loaded = True
            return object()

    monkeypatch.setattr(groups, "StorageInputs", ChangingInputs)
    monkeypatch.setattr(groups, "center_hash", lambda _: "expected")
    monkeypatch.setattr(groups, "key_of", lambda *args: "center")
    monkeypatch.setattr(groups, "Corpus", lambda raw: object())
    with pytest.raises(DedupStale, match="changed while loading"):
        groups.group_cosine_reader(store, SimpleNamespace(max_resident_gb=1.0))
