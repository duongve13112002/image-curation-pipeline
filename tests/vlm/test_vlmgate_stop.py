"""T-VLMGATE (decision 466): the cooperative stop (`curation.cancel`) at every S7 spend boundary, through the REAL
`run_adjudication` with the client it owns, against the loopback OpenAI-compatible double of `tests/vlm/doubles.py` (a
LABELLED TEST DOUBLE, never live evidence of a model). A stop admits no further request, the requests in flight finish
and their answers are stored, the owned client is closed, and a rerun buys only the requests never sent."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from inproc_transport import install
from s7s_helpers import OK, S7Inputs, settings_for, uncertain

from curation import cancel
from curation.cli import compose
from curation.cli import outcome as oc
from curation.storage import Storage
from curation.vlm.client import VlmClient
from curation.vlm.stage import run_adjudication
from curation.vlm.stage_answers import AnswerStore
from doubles import Double, Reply

N = 6  # requests in the queue: a full run sends all of them
OVER = {"vlm.stage.chunk_requests": 3, "vlm.backends.main.max_concurrency": 1}


@pytest.fixture
def closes(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Counts `VlmClient.close` calls (the real close still runs)."""
    seen: list[int] = []
    real = VlmClient.close

    def close(self: VlmClient) -> None:
        seen.append(1)
        real(self)

    monkeypatch.setattr(VlmClient, "close", close)
    return seen


def _answers(store: Storage) -> int:
    a = AnswerStore(store)
    a.load()
    return len(a.answers)


def test_a_stop_recorded_while_a_request_is_answered_admits_no_further_request(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], closes: list[int]
) -> None:
    """V2: the stop is recorded while the first request is answered. The dispatcher would submit its buffered requests
    on the next pull; the stage reads the stop after every outcome, so nothing more is sent."""

    def stop_then_ok(r: Any) -> Reply:
        cancel.request("test: Ctrl-C while the first request is answered")
        return OK(r)

    d = make_double(stop_then_ok)
    s = settings_for(root, posix_store, d, over=OVER)
    with cancel.scope():
        with pytest.raises(cancel.Cancelled):
            run_adjudication(posix_store, s, S7Inputs(uncertain(N)))
    assert (d.count, closes, _answers(posix_store)) == (1, [1], 1)  # the paid answer is stored
    d.default = OK
    again = run_adjudication(posix_store, s, S7Inputs(uncertain(N)))
    assert again.stopped is None and d.count == N and again.n_asked == N - 1  # none bought twice


def test_a_stop_recorded_before_the_first_request_is_admitted_sends_nothing(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], closes: list[int]
) -> None:
    """V1: the stop is recorded while the feeder reads the first image (before any request is admitted): the feeder
    reads the stop before it yields a request, so no request reaches the backend."""
    d = make_double(OK)
    s = settings_for(root, posix_store, d, over=OVER)
    inputs = S7Inputs(uncertain(N))
    real_read = inputs.read_image

    def read_then_stop(source: str, path: str) -> bytes:
        cancel.request("test: Ctrl-C during the first image read")
        return real_read(source, path)

    inputs.read_image = read_then_stop  # type: ignore[method-assign, assignment]
    with cancel.scope():
        with pytest.raises(cancel.Cancelled):
            run_adjudication(posix_store, s, inputs)
    assert (d.count, closes, _answers(posix_store)) == (0, [1], 0)


def test_a_stop_during_the_routing_reads_of_an_empty_queue_is_the_interruption(
    root: Path, posix_store: Storage, monkeypatch: pytest.MonkeyPatch, closes: list[int]
) -> None:
    """Fix round 1, review F2: an empty queue has no request, so neither dispatch safe point is passed; a stop
    recorded while the routing is read must still make the S7 step `failed: interrupted`, not `done`. In-process
    transport double (`inproc_transport`, no socket)."""
    double = install(monkeypatch, OK)
    s = settings_for(root, posix_store, double)  # type: ignore[arg-type]
    inputs = S7Inputs(uncertain(0))
    real_routing = inputs.routing

    def routing_then_stop() -> Any:
        cancel.request("test: Ctrl-C during the routing read")
        return real_routing()

    monkeypatch.setattr(inputs, "routing", routing_then_stop)
    step = compose.Step("S7 vlm", lambda: [oc.from_adjudication(run_adjudication(posix_store, s, inputs))])
    with cancel.scope():
        by_name = compose.run_steps([step], parallel=False, teardown_s=5.0)
    (out,) = by_name["S7 vlm"]
    assert out.status == oc.FAILED and out.detail.startswith(compose.INTERRUPTED)
    # T-VLMCAL fix round 2 (P3-3): an empty queue sends nothing, so S7 builds no client and none is left to close
    assert (double.count, closes) == (0, [])
