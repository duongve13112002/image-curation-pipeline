"""The member-to-medoid cosines of labelled groups (`dedup/groups.py`, input of the chaining-guard fits, T-022b).

The committed centering comes from a real S4 run on the labelled in-memory provider (`dd_helpers.MemoryInputs`, a test
double); the reader is pointed at the same double instead of `StorageInputs` (the real readers are tested in
`test_storage_inputs.py`)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from curation.dedup import DedupStale, run_dedup
from curation.dedup import groups as groups_module
from curation.dedup.groups import group_cosine_reader
from curation.storage import Storage
from dd_helpers import MemoryInputs, corpus_with_groups, fresh_store, make_raw, settings_of

Items = list[tuple[str, np.ndarray, np.ndarray | None, int]]


def committed_world(
    root: Path, monkeypatch: pytest.MonkeyPatch, items: Items | None = None
) -> tuple[Storage, Any]:
    items = items if items is not None else corpus_with_groups()[0]
    store = fresh_store(root)
    settings = settings_of(root)
    run_dedup(store, settings, provider=MemoryInputs(make_raw(items)))
    monkeypatch.setattr(groups_module, "StorageInputs", lambda s, cfg: MemoryInputs(make_raw(items)))
    return store, settings


def test_a_near_pair_answers_one_cosine_per_member_and_one_is_the_medoid(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, settings = committed_world(root, monkeypatch)
    read = group_cosine_reader(store, settings)
    got = read(["sha256:g0a", "sha256:g0b"])
    assert set(got) == {"sha256:g0a", "sha256:g0b"}
    assert max(got.values()) == pytest.approx(1.0, abs=1e-5)  # a member is its own medoid
    assert all(-1.0 - 1e-5 <= c <= 1.0 + 1e-5 for c in got.values())


def test_a_member_without_a_descriptor_or_outside_the_corpus_is_left_out(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, settings = committed_world(root, monkeypatch)
    read = group_cosine_reader(store, settings)
    got = read(["sha256:g0a", "sha256:g0b", "sha256:g4", "sha256:not-in-the-corpus"])  # g4: no descriptor
    assert set(got) == {"sha256:g0a", "sha256:g0b"}


def test_a_group_left_with_fewer_than_two_usable_members_answers_nothing(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, settings = committed_world(root, monkeypatch)
    read = group_cosine_reader(store, settings)
    assert read(["sha256:g0a", "sha256:g4"]) == {}  # one usable member: a medoid of one is itself
    assert read(["sha256:g4"]) == {} and read([]) == {}


def test_a_nan_descriptor_is_left_out_not_averaged_in(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    items = corpus_with_groups()[0]
    store, settings = committed_world(root, monkeypatch, items)
    poisoned = copy.deepcopy(items)
    cid, code_bytes, vec, occ = next(i for i in poisoned if i[0] == "sha256:g0b")
    poisoned[poisoned.index((cid, code_bytes, vec, occ))] = (cid, code_bytes, np.full_like(vec, np.nan), occ)
    monkeypatch.setattr(groups_module, "StorageInputs", lambda s, cfg: MemoryInputs(make_raw(poisoned)))
    read = group_cosine_reader(store, settings)
    # the corrupt member is dropped, so the pair is left with one usable member
    assert read(["sha256:g0a", "sha256:g0b"]) == {}


def test_a_corpus_that_changed_since_the_centering_is_refused(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    items = corpus_with_groups()[0]
    store, settings = committed_world(root, monkeypatch, items)
    monkeypatch.setattr(groups_module, "StorageInputs", lambda s, cfg: MemoryInputs(make_raw(items[::-1])))
    with pytest.raises(DedupStale, match="differs from the committed dedup_center"):
        group_cosine_reader(store, settings)


def test_no_committed_center_is_refused(root: Path) -> None:
    with pytest.raises(DedupStale, match="no committed dedup_center"):
        group_cosine_reader(fresh_store(root), settings_of(root))
