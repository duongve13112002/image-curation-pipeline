"""The durable answer store of S7 (fix round 1 of T-012 piece 2): a paid answer is never lost to a kill (F1) and never bought
twice because of a new S6 attempt, a refit or a policy change (F2). Loopback TEST DOUBLE backend; the identity calibration
double of `s7s_helpers` makes the calibrated probability equal the raw one, so a refit is a different map on the same raw
answers."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from s7s_helpers import (
    CONCEPTS,
    OK,
    RAW,
    S7Inputs,
    by_id,
    calls,
    s7s_bind,
    s7s_calibration_doc,
    s7s_row,
    s7s_write_calibration,
    settings_for,
    uncertain,
)

from curation.router.artifact import body_sha256
from curation.storage import Storage
from curation.vlm.chunk_sets import chunk_extent_shard
from curation.vlm.stage import run_adjudication
from curation.vlm.stage_answers import AnswerStore
from doubles import Double

TWO_PER_WAVE = {"vlm.backends.main.max_concurrency": 2}


class Killed(BaseException):
    """A process kill: not an `Exception`, so nothing in the stage may swallow it."""


@contextmanager
def kill_on_commit(stage: str, *, after: int = 0, spare: frozenset[str] = frozenset()) -> Iterator[None]:
    """TEST DOUBLE of a kill: the `after`+1-th commit of `stage` raises `Killed` instead of writing; a commit of a shard in
    `spare` is written and not counted (fix round 1: S7 commits its extent state before chunk 0)."""
    original = Storage.shard_writer
    seen = {"n": 0}

    def patched(self: Storage, st: str, shard: str, stage_hash: str, digest: str, *parts: Any) -> Any:
        if st == stage and shard not in spare:
            seen["n"] += 1
            if seen["n"] > after:
                raise Killed(stage)
        return original(self, st, shard, stage_hash, digest, *parts)  # T-VLMCAL: S7 chunks pass `hash_parts`

    Storage.shard_writer = patched  # type: ignore[method-assign,assignment]
    try:
        yield
    finally:
        Storage.shard_writer = original  # type: ignore[method-assign]


def test_s7s_a_kill_after_the_answers_arrive_and_before_the_chunk_commits_pays_nothing_again(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """F1: the answers of a wave are stored before the chunk view is committed."""
    d = make_double(OK)
    s = settings_for(root, posix_store, d, over={"vlm.stage.chunk_requests": 4})
    inputs = S7Inputs(uncertain(4))
    # the kill falls on the chunk commit, after the answers arrive (the extent state before chunk 0 is not the chunk)
    spare = frozenset({chunk_extent_shard(s.chunk_set)})
    with kill_on_commit("vlm_calls", spare=spare), pytest.raises(Killed):
        run_adjudication(posix_store, s, inputs)
    assert d.count == 4 and calls(posix_store) == []  # asked and paid, and no chunk was committed
    summary = run_adjudication(posix_store, s, inputs)
    assert d.count == 4 and summary.n_asked == 0  # nothing was bought again
    assert {r["status"] for r in calls(posix_store)} == {"ok"} and len(calls(posix_store)) == 4


def test_s7s_a_kill_between_waves_loses_at_most_the_wave_in_flight(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """The answers of every commit stored before the kill are kept; the commit being stored is the bound.
    T-RESOPT-VLM: no waves any more; `vlm.stage.commit_answers: 2` makes the same two-answer commits the old
    two-wide waves made, and the kill hits the second commit (its retry in the exit path is killed too)."""
    d = make_double(OK)
    s = settings_for(
        root,
        posix_store,
        d,
        over={"vlm.stage.chunk_requests": 4, "vlm.stage.commit_answers": 2, **TWO_PER_WAVE},
    )
    inputs = S7Inputs(uncertain(4))
    with kill_on_commit("vlm_answers", after=1), pytest.raises(Killed):  # commit 1 stored, commit 2 killed
        run_adjudication(posix_store, s, inputs)
    assert d.count == 4
    run_adjudication(posix_store, s, inputs)
    assert d.count == 6  # only the two requests of the killed wave were bought again, not the stored two
    assert {r["status"] for r in calls(posix_store)} == {"ok"}


def test_s7s_a_new_s6_attempt_that_adds_a_cluster_buys_only_the_new_request(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """F2: the queue shifts and the routing digest changes; the four answered requests stay answered."""
    d = make_double(OK)
    s = settings_for(root, posix_store, d, over={"vlm.stage.chunk_requests": 3})
    run_adjudication(posix_store, s, S7Inputs(uncertain(4, start=1)))  # c01..c04
    assert d.count == 4
    top = s7s_row("c00", "uncertain", 0.99)  # a new cluster at the head of the queue
    more = S7Inputs([top, *uncertain(4, start=1)], digest="routing-2")
    summary = run_adjudication(posix_store, s, more)
    assert d.count == 5 and summary.n_asked == 1
    assert len(calls(posix_store)) == 5 and {r["status"] for r in calls(posix_store)} == {"ok"}


def test_s7s_a_refit_a_new_keyword_limit_and_another_chunk_size_re_read_and_never_re_buy(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    rows = [
        s7s_row("c00", "uncertain", 0.9),
        s7s_row("c01", "partial", 0.8, ordinal=3, keyword_p=[(0, 0.1, False)]),
    ]
    s = settings_for(root, posix_store, d, over={"vlm.stage.chunk_requests": 4})
    run_adjudication(posix_store, s, S7Inputs(rows))
    assert d.count == 2
    first = by_id(calls(posix_store))
    assert (
        first["c00/ownNone"]["p_present"] == pytest.approx(RAW) and first["c01/keyword0"]["verified"] is True
    )
    # a refit: the same raw answers through another map (isotonic x to x / 2)
    doc = s7s_calibration_doc(s)
    for entry in doc["entries"]:
        entry["y"] = [0.0, 0.5]
    doc["identity"]["fit_id"] = "fit-2"
    doc["sha256"] = body_sha256(doc)
    s7s_write_calibration(posix_store, doc)
    # a stricter keyword limit and another chunk size
    s2 = s7s_bind(  # T-VLMCAL: the refit's overlay binds the new file's digest
        settings_for(
            root,
            posix_store,
            d,
            calibrate=False,
            over={"vlm.stage.chunk_requests": 1, "vlm.keyword_verification.p_min": 0.9},
        ),
        doc,
    )
    summary = run_adjudication(posix_store, s2, S7Inputs(rows))
    assert d.count == 2 and summary.n_asked == 0  # not one call
    again = by_id(calls(posix_store))
    assert again["c00/ownNone"]["p_present"] == pytest.approx(
        RAW / 2
    )  # the new calibration, applied to the stored answer
    assert again["c00/ownNone"]["raw_p_present"] == pytest.approx(RAW)
    assert again["c01/keyword0"]["verified"] is False


def test_s7s_a_calibration_fitted_after_the_run_gives_a_probability_without_a_call(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """The raw answer of a collection run is kept; the fitted file, adopted with its digest and `adjudicate`, gives the
    probability with no new request (T-VLMCAL: the collect -> adjudicate transition)."""
    from curation.vlm.stage_calibration import COLLECT_FIT_ID
    from doubles import STRUCTURED_OK, Reply, openai_reply

    d = make_double(lambda r: Reply(200, openai_reply(None, content=STRUCTURED_OK)))
    s = settings_for(root, posix_store, d, calibrate=False)
    collect = s7s_bind(
        settings_for(root, posix_store, d, calibrate=False, over={"vlm.stage.calibration_use": "collect"}), {}
    )
    identity = s7s_calibration_doc(s)
    identity["identity"]["fit_id"] = COLLECT_FIT_ID
    identity["sha256"] = body_sha256(identity)
    s7s_write_calibration(posix_store, identity)
    inputs = S7Inputs(uncertain(2))
    run_adjudication(posix_store, collect, inputs)
    assert {r["reason"] for r in calls(posix_store)} == {"CALIBRATION_COLLECT"}
    paid = d.count  # two requests and the client's own probe repeat of the first (a backend with no logprobs)
    s7s_write_calibration(posix_store, s7s_calibration_doc(s))
    run_adjudication(posix_store, s, inputs)
    assert d.count == paid
    assert {(r["status"], round(r["p_present"], 6)) for r in calls(posix_store)} == {("ok", RAW)}


def test_s7s_two_clusters_that_ask_the_same_thing_pay_once(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d)
    rows = [
        s7s_row("c00", "uncertain", 0.9, content="sha256:same"),
        s7s_row("c01", "uncertain", 0.8, content="sha256:same"),
    ]
    run_adjudication(posix_store, s, S7Inputs(rows))
    assert d.count == 1
    assert {r["status"] for r in calls(posix_store)} == {"ok"} and len(calls(posix_store)) == 2


def test_s7s_every_calls_row_stores_the_ask_key_of_its_answer(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """F1 (T-VLMKINDS): the row says which stored answer it is a view of, so a reader (the fit's merge of collection runs)
    identifies a question by the key the backend was paid for, never by a rebuilt part of it. Two requests that ask the
    same thing share one key; a different content has its own."""
    d = make_double(OK)
    s = settings_for(root, posix_store, d)
    rows = [
        s7s_row("c00", "uncertain", 0.9, content="sha256:same"),
        s7s_row("c01", "uncertain", 0.8, content="sha256:same"),
        s7s_row("c02", "uncertain", 0.7, content="sha256:other"),
    ]
    run_adjudication(posix_store, s, S7Inputs(rows))
    store = AnswerStore(posix_store)
    store.load()
    got = calls(posix_store)
    assert len(got) == 3 and all(r["ask_key"] in store.answers for r in got)
    assert set(store.answers) == {
        r["ask_key"] for r in got
    }  # no key that is not a row's, no row without its answer
    by_content = {
        r["content_id"]: {x["ask_key"] for x in got if x["content_id"] == r["content_id"]} for r in got
    }
    assert [len(v) for v in by_content.values()] == [1, 1] and len(
        {*by_content["sha256:same"], *by_content["sha256:other"]}
    ) == 2


@pytest.mark.parametrize(
    "change",
    [
        "image_max_side",
        "description",
        "model_revision",
        "sampling",
        "capability_probe",
        "logprobs",
        "structured_max_tokens",
        "image_resample",
        "accepted_image_formats",
    ],
)
def test_s7s_what_a_request_asks_is_part_of_the_answer_key(
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    """Anything that changes the prompt, the image or the model buys again."""
    d = make_double(OK)
    s = settings_for(root, posix_store, d)
    run_adjudication(posix_store, s, S7Inputs(uncertain(1)))
    assert d.count == 1
    over: dict[str, Any] = {}
    if change == "image_max_side":
        over = {"vlm.image_max_side": 1024}
    elif change == "model_revision":
        over = {"vlm.backends.main.model.revision": "rev-2"}
    elif change == "sampling":
        over = {"vlm.roles.scorer.max_tokens": 3}
    elif change == "capability_probe":
        # `probe` needs capability_probe true (T-LOGPROBFB), so the switch comes with the one value that allows it
        over = {"vlm.backends.main.capability_probe": False, "vlm.backends.main.logprobs": "supported"}
    elif change == "logprobs":
        over = {
            "vlm.backends.main.logprobs": "supported"
        }  # a different statement about the model: another key
    elif change == "structured_max_tokens":
        over = {
            "vlm.backends.main.structured_max_tokens": 129
        }  # the limit of a structured request (T-LOGPROBFB)
    elif change == "image_resample":
        over = {"vlm.image_resample": "BILINEAR"}
    elif change == "accepted_image_formats":
        over = {"vlm.backends.main.accepted_image_formats": ["jpeg", "png", "webp"]}
    else:
        folder, keywords, _ = CONCEPTS[0]
        monkeypatch.setitem(CONCEPTS, 0, (folder, keywords, "A tabby cat."))
    s2 = settings_for(root, posix_store, d, over=over or None)
    run_adjudication(posix_store, s2, S7Inputs(uncertain(1)))
    assert d.count == 2, change


def test_s7s_how_fast_or_how_much_never_buys_again(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """The control of the test above: concurrency, chunk size, the queue cut and the budget are not part of the key."""
    d = make_double(OK)
    s = settings_for(root, posix_store, d, budget=10)
    run_adjudication(posix_store, s, S7Inputs(uncertain(3)))
    assert d.count == 3
    over = {**TWO_PER_WAVE, "vlm.stage.chunk_requests": 1, "vlm.max_calls_per_cluster": 1}
    s2 = settings_for(root, posix_store, d, budget=5, over=over)
    run_adjudication(posix_store, s2, S7Inputs(uncertain(3), digest="routing-9"))
    assert d.count == 3
