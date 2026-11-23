"""T-CIFIX6 RV1: the first shard failure signals the stop before its exception is rendered, so a rendering that blocks
cannot hold the decode pass past its teardown bound. Real coordinator, shard runner and local store; `InlinePool`
(through `h.run_inline`) and the slow exception are labelled test doubles."""

from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import stage_helpers as h
from curation.storage import Storage
from curation.teardown import Body, describe

TEARDOWN_S = 0.5  # test-only: the profile's `runtime.teardown_timeout_s` for this pass
RETURN_S = 2.0  # test-only: the bound the pass must return in (four teardown intervals)
WAIT_S = 12.0  # test-only: the bound of every other wait of the test


def test_a_blocking_failure_rendering_never_holds_the_pass_past_its_teardown_bound(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    h.write_tree(inp, {"a/00.png": h.png(0, size=(40, 30))})
    settings = replace(h.settings_of(h.profile_values(root, inp)), teardown_timeout_s=TEARDOWN_S)
    render_entered, release_render = threading.Event(), threading.Event()

    class SlowRenderError(RuntimeError):  # TEST DOUBLE: an exception whose rendering blocks
        def __str__(self) -> str:
            render_entered.set()
            release_render.wait(WAIT_S)
            return "could not open shard"

    def fail_to_open(*args: Any, **kwargs: Any) -> Any:
        raise SlowRenderError()

    monkeypatch.setattr(Storage, "shard_writer", fail_to_open)
    body = Body("cifix6-decode-pass", lambda: h.run_inline(store, settings))
    body.start()
    try:
        assert render_entered.wait(WAIT_S), body.error
        returned = body.ended.wait(RETURN_S)  # c4f60a6: still running, the stop waited for the rendering
    finally:
        release_render.set()
        assert body.ended.wait(WAIT_S)
    assert returned
    assert body.error is not None and not isinstance(body.error, KeyboardInterrupt)
    assert "unsettled decode producers or shard writers at teardown cutoff" in describe(body.error)
