"""T-GPUSTART kill-path round 2 (live smoke t07): a cooperative `Cancelled` raised by a storage operation on the
command body's thread after the stages ended (the facts read, the store close) must stay an orderly interruption:
the stage outcome lines, the skipped steps and `curate score: exit 3`, never "the command raised Cancelled".

The storage operations are labelled test doubles (`map_reads`, `close`) that raise the exact detached record the
storage layer builds (`cancel.Cancelled("storage operation cancelled")`) once a stop is recorded; the stop is one
recorded press inside S2 with the kill overlay's short teardown (`runtime.teardown_timeout_s: 0.3`)."""

from __future__ import annotations

import signal
import time
from pathlib import Path
from typing import Any

import pytest

from cli_doubles import Calls, make_runners
from cli_helpers import write_child
from curation import cancel, teardown
from curation.cli import main, pending
from curation.cli import outcome as oc
from curation.cli import rows as rows_mod
from curation.storage import Storage

# test-only: the detached record text of `storage.pool.detached_failure`
CANCELLED = "storage operation cancelled"


def argv(root: Path, profile: Path) -> list[str]:
    return ["score", "--project-root", str(root), "--profile", str(profile), "--run-id", "killpath2"]


@pytest.mark.parametrize("site", ["facts", "close", "both"])
def test_a_cancelled_storage_operation_after_the_stop_is_an_interruption_not_a_command_error(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, site: str
) -> None:
    profile = write_child(root, {"runtime.parallel_stages": True, "runtime.teardown_timeout_s": 0.3})
    calls = Calls()
    plain = make_runners(calls)
    raised: list[str] = []
    real_rows, real_close = rows_mod.committed_rows, Storage.close

    # labelled double: the facts footer read
    def committed_rows(store: Any, stages: Any, keep: Any = None) -> Any:
        if site in ("facts", "both") and cancel.requested():
            raised.append("facts")
            raise cancel.Cancelled(CANCELLED)
        return real_rows(store, stages, keep)

    def close(self: Storage, run_id: str | None = None) -> None:  # labelled double: the close after the stop
        real_close(self, run_id)
        if site in ("close", "both") and cancel.requested():
            raised.append("close")
            raise cancel.Cancelled(CANCELLED)

    monkeypatch.setattr(rows_mod, "committed_rows", committed_rows)
    monkeypatch.setattr(Storage, "close", close)

    def gpu_pass(*a: Any, **k: Any) -> Any:  # one press inside S2, which leaves through its safe point
        signal.raise_signal(signal.SIGINT)
        # test-only bound: the recorder counts the press and the supervisor acts on it
        limit = time.monotonic() + 30.0
        while not (cancel.presses() >= 1 and cancel.acted() >= 1):
            assert time.monotonic() < limit, "press not acted on"
            time.sleep(0.01)
        teardown.safe_point("S2 gpu_pass")
        return plain.gpu_pass(*a, **k)

    try:
        code = main(argv(root, profile), runners=make_runners(calls, gpu_pass=gpu_pass))
    except BaseException as exc:  # noqa: BLE001 - t07: the escape is the defect; never abort the session with it
        pytest.fail(f"the command raised {type(exc).__name__}: {exc}")
    out = capsys.readouterr().out
    assert code == oc.EXIT_FAILED, out
    assert raised and set(raised) <= {"facts", "close"}
    assert "S2 gpu_pass: failed: interrupted: KeyboardInterrupt" in out, out
    assert "S3 concepts: skipped" in out and "S5 flags: skipped" in out, out
    assert "curate score: exit 3 (" in out, out
    if "close" in raised:
        assert "storage close: failed: interrupted: KeyboardInterrupt" in out, out
    if "facts" in raised:
        assert "committed rows unavailable (Cancelled: storage operation cancelled)" in out, out
    assert pending() is None and not cancel.active()


def test_the_facts_line_lets_a_genuine_interrupt_leave(monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupt(*a: Any, **k: Any) -> Any:  # labelled double: a real Ctrl-C delivered inside the read
        raise KeyboardInterrupt

    monkeypatch.setattr(rows_mod, "committed_rows", interrupt)
    with pytest.raises(KeyboardInterrupt) as info:
        rows_mod.describe(object(), ["decode"])
    assert type(info.value) is KeyboardInterrupt


def test_a_genuine_interrupt_from_the_close_still_leaves_the_command(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = write_child(root, {"runtime.parallel_stages": True, "runtime.teardown_timeout_s": 0.3})
    real_close = Storage.close

    # labelled double: a real Ctrl-C in the close
    def close(self: Storage, run_id: str | None = None) -> None:
        real_close(self, run_id)
        raise KeyboardInterrupt

    monkeypatch.setattr(Storage, "close", close)
    with pytest.raises(KeyboardInterrupt) as info:
        main(argv(root, profile), runners=make_runners(Calls()))
    assert type(info.value) is KeyboardInterrupt
    assert pending() is None and not cancel.active()
