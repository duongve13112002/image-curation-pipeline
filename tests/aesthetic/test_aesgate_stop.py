"""T-AESGATE (decision 471): the cooperative stop (`curation.cancel`) at the spend boundaries of the aesthetic VLM stage,
through the REAL `run_aesthetic_vlm` and answer store. `DoubleClient` (labelled TEST DOUBLE of `VlmClient.dispatch`, from
`test_aesthetic_sources_e2e`) sends nothing anywhere. A stop admits no further request, the requests in flight finish and
their answers are stored, and a resume sends 0 requests for the answered items."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from test_aesthetic_sources_e2e import (
    DoubleClient,
    _confidences,
    _decided,
    _ref,
    vlm_block,
    vlm_settings,
)

from curation import cancel
from curation.aesthetic import load_source
from curation.aesthetic import vlm as V
from curation.aesthetic.vlm_stage import decision_items, run_aesthetic_vlm
from curation.cli import compose
from curation.cli import outcome as oc


def _world(root: Path) -> tuple[Any, Any, Any, list[Any], dict[str, dict[str, float]]]:
    store, _w, shards = _decided(root)
    settings = vlm_settings(vlm_block(root))
    ref = _ref(settings)
    assets = load_source(root, settings.aesthetic)  # type: ignore[arg-type]
    assert isinstance(assets, V.VlmAssets)
    items = decision_items(store, shards)
    return store, ref, assets, items, _confidences(ref, [i.content_id for i in items])


def _run(store: Any, ref: Any, assets: Any, items: list[Any], client: Any, read: Any = None) -> Any:
    return run_aesthetic_vlm(
        store, ref, assets, items, client, role_mode="structured_answer",
        read_image=read or (lambda source, rel: b"img:" + rel.encode()), prefetch=2, commit=5,
    )  # fmt: skip


def _stored(store: Any) -> int:
    return len(V.read_answers(store, V.answer_states(store)))


class StopOnAnswer(DoubleClient):
    """TEST DOUBLE: records a stop while the `at`-th request is answered."""

    def __init__(self, answers: dict[str, dict[str, float]], at: int) -> None:
        super().__init__(answers)
        self.at = at

    def _outcome(self, request: Any) -> Any:
        out = super()._outcome(request)
        if self.sent == self.at:
            cancel.request("test: Ctrl-C while a request is answered")
        return out


class InFlightAtStop(DoubleClient):
    """TEST DOUBLE: two requests are sent; the stop is recorded while the first is answered, so the second is in flight
    when the stage reads the stop; `drain` returns its paid outcome (as `Dispatch.drain` waits for it)."""

    @contextmanager
    def dispatch(self, requests: Any, *, buffer: int) -> Iterator[Any]:
        client = self

        class _D:
            stopped = False
            in_flight = 1
            peak: dict[str, int] = {}
            held: list[tuple[int, Any]] = []

            def __iter__(self) -> Iterator[tuple[int, Any]]:
                it = iter(requests)
                outs = []
                for pos in (0, 1):
                    request = next(it)
                    client.asked.append(request)
                    outs.append((pos, client._outcome(request)))
                self.held = [outs[1]]
                cancel.request("test: Ctrl-C while the first request is answered")
                yield outs[0]
                for pos, request in enumerate(it, 2):
                    if self.stopped:
                        return
                    client.asked.append(request)
                    yield pos, client._outcome(request)

            def stop(self) -> None:
                self.stopped = True

            def drain(self) -> list[tuple[int, Any]]:
                out, self.held = self.held, []
                return out

        yield _D()


class BufferedAtStop(DoubleClient):
    """TEST DOUBLE of the read-ahead of `Dispatch`: the requests are pulled into the buffer (admitted, not sent) before
    the stop is recorded while the first is answered; the next pull would send one, `stop()` (via `drain`) drops them."""

    @contextmanager
    def dispatch(self, requests: Any, *, buffer: int) -> Iterator[Any]:
        client = self

        class _D:
            stopped = False
            in_flight = 0
            peak: dict[str, int] = {}

            def __iter__(self) -> Iterator[tuple[int, Any]]:
                buffered = list(requests)  # every request is pulled into the buffer before the stop
                for pos, request in enumerate(buffered):
                    if self.stopped:
                        return
                    client.asked.append(request)
                    out = client._outcome(request)
                    if pos == 0:
                        cancel.request("test: Ctrl-C while the first request is answered")
                    yield pos, out

            def stop(self) -> None:
                self.stopped = True

            def drain(self) -> list[tuple[int, Any]]:
                self.stopped = True
                return []

        yield _D()


def test_a_request_buffered_before_the_stop_is_not_sent_after_it(root: Path) -> None:
    store, ref, assets, items, answers = _world(root)
    client = BufferedAtStop(answers)
    with cancel.scope():
        with pytest.raises(cancel.Cancelled):
            _run(store, ref, assets, items, client)
    assert (client.sent, _stored(store)) == (1, 1)


def test_a_stop_recorded_while_a_request_is_answered_admits_no_further_request_and_resume_buys_none_twice(
    root: Path,
) -> None:
    store, ref, assets, items, answers = _world(root)
    first = StopOnAnswer(answers, at=1)
    with cancel.scope():
        with pytest.raises(cancel.Cancelled):
            _run(store, ref, assets, items, first)
    assert (first.sent, _stored(store)) == (1, 1)  # the paid answer is stored, nothing more was sent
    second = DoubleClient(answers)
    again = _run(store, ref, assets, items, second)
    assert (again.n_stored, second.sent, again.done) == (1, len(items) - 1, True)
    assert first.asked[0].request_id not in {r.request_id for r in second.asked}  # none bought twice
    third = DoubleClient(answers)
    assert _run(store, ref, assets, items, third).n_asked == 0 and third.sent == 0


def test_a_stop_recorded_during_the_first_image_read_sends_nothing(root: Path) -> None:
    store, ref, assets, items, answers = _world(root)
    client = DoubleClient(answers)

    def read_then_stop(source: str, rel: str) -> bytes:
        cancel.request("test: Ctrl-C during the first image read")
        return b"img:" + rel.encode()

    with cancel.scope():
        with pytest.raises(cancel.Cancelled):
            _run(store, ref, assets, items, client, read_then_stop)
    assert (client.sent, _stored(store)) == (0, 0)


def test_the_request_in_flight_at_the_stop_finishes_and_its_answer_is_stored(root: Path) -> None:
    store, ref, assets, items, answers = _world(root)
    client = InFlightAtStop(answers)
    with cancel.scope():
        with pytest.raises(cancel.Cancelled):
            _run(store, ref, assets, items, client)
    assert (client.sent, _stored(store)) == (2, 2)  # the answered one and the one in flight
    second = DoubleClient(answers)
    _run(store, ref, assets, items, second)
    assert second.sent == len(items) - 2


def test_a_stop_with_nothing_left_to_ask_makes_the_aesthetic_step_interrupted(root: Path) -> None:
    """No request is pending (every answer stored), so no loop safe point is passed: the step-level cutoff of
    `VLM_STEPS` still turns the step's `done` into `failed: interrupted` (decision 466, the S7 empty-queue case)."""
    store, ref, assets, items, answers = _world(root)
    assert _run(store, ref, assets, items, DoubleClient(answers)).done
    again = DoubleClient(answers)

    def body() -> list[Any]:
        cancel.request("test: Ctrl-C while the stored answers are read")
        summary = _run(store, ref, assets, items, again)
        status = oc.DONE if summary.done else oc.NOT_RUN
        return [oc.Outcome(compose.AESTHETIC_STEP, status, "", summary.lines())]

    step = compose.Step(compose.AESTHETIC_STEP, body)
    with cancel.scope():
        by_name = compose.run_steps([step], parallel=False, teardown_s=5.0)
    (out,) = by_name[compose.AESTHETIC_STEP]
    assert out.status == oc.FAILED and out.detail.startswith(compose.INTERRUPTED)
    assert again.sent == 0
