"""T-032 fix round 1 (Codex review of `ed655e82`): RV2-3, an eager S7/S8 read the S6 index of a probe-on routing after
the probe was turned off; RV2-5, S6 read every probe block of a source once per routing shard. The index here has no
routing shard (the probe identity is checked before any entry); the probe blocks are a counted read double."""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest
from s6_helpers import s6_settings

import curation.probe.reader as reader_mod
from curation.router import RouterInputError
from curation.router.run import (
    RoutingProbe,
    RoutingReader,
    probe_artifact_identity,
    probe_identity,
    read_routing,
    write_index,
)
from curation.router.tables import INDEX_SHARD, INDEX_STAGE
from curation.storage import Storage
from stage_helpers import open_store

ON = {"concepts.probe.enabled": True}
A_ON = {**ON, "router.probe.absent.healthy.p_own_max": 0.3, "router.probe.absent.healthy.p_probe_max": 0.2}


def artifact_of(store: Storage, ident: RoutingProbe | None) -> str | None:
    # what S6 planning records (RR2-1: the writer is given the snapshot, it never reads the file itself)
    return None if ident is None else probe_artifact_identity(store, ident.stage)


def test_probe_identity_is_none_while_off_and_moves_with_every_probe_setting() -> None:
    assert probe_identity(s6_settings()) is None
    off_cut = {"router.probe.absent.healthy.p_own_max": 0.3}
    assert probe_identity(s6_settings(**off_cut)) is None  # off: ignored
    on = probe_identity(s6_settings(**ON))
    assert on is not None and on.settings.startswith("sha256:")
    assert probe_identity(s6_settings(**A_ON)) != on
    assert probe_identity(s6_settings(**ON, **{"concepts.probe.seed": 9})) != on


@pytest.mark.parametrize(
    ("made", "profile"),
    [("on", None), (None, "on"), ("on", "a")],
    ids=["on-to-off", "off-to-on", "other-cuts"],
)
def test_a_routing_index_of_other_probe_settings_is_refused(
    root: Path, made: str | None, profile: str | None
) -> None:
    ids = {"on": probe_identity(s6_settings(**ON)), "a": probe_identity(s6_settings(**A_ON)), None: None}
    store = open_store(root / f"{made}-{profile}")
    write_index(store, "sha256:" + "0" * 64, [], ids[made], artifact_of(store, ids[made]))
    with pytest.raises(RouterInputError, match=r"other concepts\.probe / router\.probe settings"):
        RoutingReader(store, (), ids[profile])()
    with pytest.raises(RouterInputError, match="probe"):
        read_routing(store, (), ids[profile])


@pytest.mark.parametrize("made", [None, "on"], ids=["off", "on"])
def test_a_routing_index_of_the_same_probe_settings_is_read(root: Path, made: str | None) -> None:
    ident = None if made is None else probe_identity(s6_settings(**ON))
    store = open_store(root / f"same-{made}")
    write_index(store, "sha256:" + "0" * 64, [], ident, artifact_of(store, ident))
    tables, digest = RoutingReader(store, (), ident)()
    assert tables == [] and digest
    state = store.read_state(INDEX_STAGE, INDEX_SHARD)
    # off: the index state carries no hash part, so a probe-off index keeps its pre-T-032 bytes
    assert state is not None and (state.hash_parts is None) == (made is None)


def test_the_probe_pairs_of_a_source_are_read_once_and_shared(monkeypatch: pytest.MonkeyPatch) -> None:
    """RV2-5: four routing shards of one source on four S6 threads read the source's blocks once."""
    reads: list[str] = []
    table = pa.table({"concept_ordinal": [0, 1], "content_id": ["c0", "c1"], "logit": [1.5, None]})

    def counted(store: Any, state: Any, name: str, columns: Any = None) -> pa.Table:
        reads.append(state.shard)
        return table

    monkeypatch.setattr(reader_mod, "read_listed_table", counted)
    scores = reader_mod.ProbeScores.__new__(reader_mod.ProbeScores)  # a labelled double: no store behind it
    scores._store = SimpleNamespace(  # type: ignore[assignment]
        read_state=lambda stage, shard: SimpleNamespace(shard=shard, attempt_id="b1")
    )
    scores._states = {"s": [("plan", "p1"), ("blk", "b1")]}
    scores._logits, scores._locks, scores._lock = {}, {}, threading.Lock()
    got: list[Any] = []
    workers = [threading.Thread(target=lambda: got.append(scores.logits("s"))) for _ in range(4)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    assert reads == ["blk"]
    assert len({id(m) for m in got}) == 1 and dict(got[0]) == {("c0", 0): 1.5, ("c1", 1): None}
    with pytest.raises(TypeError):
        got[0][("c2", 2)] = 0.0
