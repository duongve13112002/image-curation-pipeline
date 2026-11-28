"""T-KWHOLD (decision 563): `vlm.stage.request_kinds` limits a collection run to the listed kinds (so a call cap covers
those requests only), and the free pre-count says how many requests a run would send without any network call."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest
from s7s_helpers import S7Inputs, s7s_config, s7s_row, s7s_settings, s7s_tables

from curation.vlm import VlmConfigError
from curation.vlm import precount as precount_mod
from curation.vlm.precount import count_requests
from curation.vlm.stage import _stage_hash, build_queue
from curation.vlm.stage_settings import StageSettings

ALL = ["own", "candidate", "keyword"]


def rows() -> list[Any]:
    """One uncertain cluster (own + candidates) and two partial clusters (keywords + candidates)."""
    return [
        s7s_row("c00", "uncertain", 0.9, ordinal=0, candidates=[(1, 0.5)]),
        s7s_row(
            "c01",
            "partial",
            0.8,
            ordinal=1,
            keyword_p=[(0, 0.4, False)],
            candidates=[(0, 0.2)],
        ),
        s7s_row("c02", "partial", 0.7, ordinal=1, keyword_p=[(0, 0.6, False)]),
    ]


def collect(root: Path, kinds: list[str]) -> StageSettings:
    return s7s_settings(root, **{"vlm.stage.calibration_use": "collect", "vlm.stage.request_kinds": kinds})


def test_the_ready_profile_sends_every_kind(root: Path) -> None:
    s = s7s_settings(root)
    assert s.request_kinds == ("own", "candidate", "keyword") and not s.kinds_filtered


def test_a_keyword_only_collection_keeps_exactly_the_full_queues_keyword_requests(root: Path) -> None:
    full = build_queue(collect(root, ALL), s7s_tables(rows()))
    kw = build_queue(collect(root, ["keyword"]), s7s_tables(rows()))
    assert {i.kind for i in full} == {"own", "candidate", "keyword"}
    assert [i.call_id for i in kw] == [i.call_id for i in full if i.kind == "keyword"] and len(kw) == 2
    # any order of the full set is the production setting, kept in `REQUEST_KINDS` order
    assert collect(root, ["keyword", "own", "candidate"]).request_kinds == ("own", "candidate", "keyword")


def test_the_stage_hash_moves_only_for_a_subset(root: Path) -> None:
    full, kw = collect(root, ALL), collect(root, ["keyword"])
    reordered = collect(root, ["candidate", "keyword", "own"])
    assert _stage_hash(full, "sha256:" + "0" * 64) == _stage_hash(reordered, "sha256:" + "0" * 64)
    assert _stage_hash(full, "sha256:" + "0" * 64) != _stage_hash(kw, "sha256:" + "0" * 64)
    same = dataclasses.replace(kw, request_kinds=full.request_kinds)
    assert _stage_hash(same, "sha256:" + "0" * 64) == _stage_hash(full, "sha256:" + "0" * 64)


@pytest.mark.parametrize(
    "value", [[], ["own", "own"], ["other"], "keyword", None, ["keyword", "keyword", "own"]]
)
def test_a_bad_value_is_refused(root: Path, value: Any) -> None:
    with pytest.raises(VlmConfigError, match="request_kinds"):
        collect(root, value)


def test_the_key_left_out_is_refused(root: Path) -> None:
    cfg = s7s_config(root)
    del cfg.values["vlm"]["stage"]["request_kinds"]
    with pytest.raises(VlmConfigError, match="vlm.stage.request_kinds: missing"):
        StageSettings.from_config(cfg, root)


def test_a_subset_is_refused_for_a_deciding_run(root: Path) -> None:
    with pytest.raises(VlmConfigError, match="only under"):
        s7s_settings(root, **{"vlm.stage.request_kinds": ["keyword"]})


class _Answered:
    """TEST DOUBLE of `AnswerStore`: the first ask key of the queue is already answered."""

    first: str | None = None

    def __init__(self, store: Any) -> None:
        self.store = store

    def load(self) -> None:
        return None

    def get(self, key: str) -> object | None:
        if _Answered.first is None:
            _Answered.first = key
        return object() if key == _Answered.first else None


def test_the_pre_count_counts_the_queue_and_skips_stored_answers(
    root: Path, posix_store: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    s, inputs = collect(root, ["keyword"]), S7Inputs(rows())
    got = count_requests(posix_store, s, inputs)
    assert got["queue_requests"] == 2 and got["queue_by_kind"] == {"keyword": 2}
    assert got["distinct_questions"] == 2 and got["already_answered"] == 0 and got["would_send"] == 2
    assert got["request_kinds"] == ["keyword"] and inputs.reads == []  # no image read, no client built
    full = count_requests(posix_store, collect(root, ALL), S7Inputs(rows()))
    assert full["queue_by_kind"]["keyword"] == 2 and full["would_send"] > got["would_send"]
    _Answered.first = None
    monkeypatch.setattr(precount_mod, "AnswerStore", _Answered)
    stored = count_requests(posix_store, s, S7Inputs(rows()))
    assert (
        stored["already_answered"] == 1
        and stored["would_send"] == 1
        and stored["would_send_by_kind"] == {"keyword": 1}
    )


def test_precount_reports_each_kind_when_ask_keys_collide_and_retry_bound(
    root: Path, posix_store: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(precount_mod, "ask_key_of", lambda *a: "same")
    settings = collect(root, ALL)
    got = count_requests(posix_store, settings, S7Inputs(rows()))
    assert got["would_send"] == 1
    assert set(got["would_send_by_kind"]) == {"own", "candidate", "keyword"}
    assert got["max_attempts_upper_bound"] >= got["would_send"]
    assert got["retries_max_by_backend"] == {k: b.retries_max for k, b in settings.vlm.backends.items()}


@pytest.mark.parametrize("kinds", [ALL, ["keyword", "candidate", "own"]])
def test_every_kind_leaves_every_profile_hash_and_a_subset_enters_it(kinds: list[str]) -> None:
    """The default chain's bytes: a profile with every kind hashes like one without the key (the shipped pins hold)."""
    from curation.profile.config import hashed_values

    base = {"vlm": {"stage": {"chunk_requests": 4}}}
    assert hashed_values({"vlm": {"stage": {"chunk_requests": 4, "request_kinds": kinds}}}) == base
    sub = {"vlm": {"stage": {"chunk_requests": 4, "request_kinds": ["keyword"]}}}
    assert hashed_values(sub) == sub
