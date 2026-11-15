"""T-S7RESUME: the S7 run counts what truly left the client (`n_sent`) apart from what was handed to it (`n_asked`), and
reports originals it could not read (`n_unreadable`, `unreadable_sources`) instead of ending `done` (R-001, R-006, R-031).
The backend is the loopback TEST DOUBLE of `doubles.Double`; a double is never live evidence."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from s7s_helpers import OK, SRC, S7Inputs, calls, settings_for, uncertain

from curation.cli.outcome import DONE, NOT_RUN, from_adjudication
from curation.storage import Storage
from curation.vlm.stage import ChunkResult, StageSummary, run_adjudication
from doubles import Double, Reply
from vlm_helpers import image_bytes


def test_s7r_n_sent_counts_what_left_the_client_not_what_was_handed_to_it(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    inputs = S7Inputs(uncertain(5))
    tight = settings_for(root, posix_store, d, budget=2, over={"vlm.stage.chunk_requests": 3})
    first = run_adjudication(posix_store, tight, inputs)
    assert first.stopped == "BUDGET_EXHAUSTED"
    # three requests reached the client, the third was refused by the ledger and never sent
    assert (first.n_asked, first.n_sent, d.count) == (3, 2, 2)
    roomy = settings_for(root, posix_store, d, budget=50, over={"vlm.stage.chunk_requests": 3})
    second = run_adjudication(posix_store, roomy, inputs)
    assert (second.n_asked, second.n_sent) == (3, 3) and d.count == 5  # every handed request left


def test_s7r_unreadable_originals_are_counted_with_their_source_ids_and_asked_again_on_a_resume(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d)
    inputs = S7Inputs(uncertain(3), {"c00.png": image_bytes()})  # c01 and c02 cannot be read
    first = run_adjudication(posix_store, s, inputs)
    assert (first.n_asked, first.n_sent, first.n_unreadable) == (1, 1, 2)
    assert first.unreadable_sources == (SRC,)  # source ids only, never a path
    assert all("png" not in x for x in first.unreadable_sources)
    assert {r["reason"] for r in calls(posix_store) if r["status"] == "unadjudicated"} == {
        "IMAGE_READ_FAILED"
    }
    inputs.images.update({"c01.png": image_bytes(), "c02.png": image_bytes()})  # the root is readable now
    again = run_adjudication(posix_store, s, inputs)
    assert (again.n_asked, again.n_sent, again.n_unreadable, again.unreadable_sources) == (2, 2, 0, ())
    assert {r["status"] for r in calls(posix_store)} == {"ok"}


def test_s7r_a_run_that_wrote_unreadable_rows_is_not_run_and_says_so() -> None:
    chunks = [ChunkResult("vlm/0", "done", 3)]
    bad = StageSummary(
        "h", chunks, 3, None, 0, {}, 3, n_sent=0, n_unreadable=3, unreadable_sources=("a", "b")
    )
    out = from_adjudication(bad)
    assert out.status == NOT_RUN
    assert (
        "3 original(s) unreadable" in out.detail
        and "a, b" in out.detail
        and "0 request(s) sent" in out.detail
    )
    good = StageSummary(
        "h", chunks, 3, None, 0, {}, 4, n_sent=3
    )  # asked 4, sent 3: the sent number is printed
    done = from_adjudication(good)
    assert done.status == DONE and "3 request(s) sent" in done.detail and "unreadable" not in done.detail
    stopped = StageSummary("h", chunks, 9, "BUDGET_EXHAUSTED", 2, {}, 51, n_sent=50)
    assert "50 request(s) sent" in from_adjudication(stopped).detail


def test_s7r_a_retried_request_counts_every_attempt_that_left_the_client(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    d.script.append(
        Reply(503, {"error": {"message": "busy"}})
    )  # one transient failure, then the default answer
    s = settings_for(root, posix_store, d)
    summary = run_adjudication(posix_store, s, S7Inputs(uncertain(3)))
    assert summary.n_asked == 3 and summary.n_sent == d.count == 4  # the retry is a send the server saw
