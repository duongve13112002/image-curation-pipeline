"""Read-only pending handles and supervisor launch on a disposable lane."""

from __future__ import annotations

import importlib
import threading

import pytest

from curation.teardown import Body

cli = importlib.import_module("curation.cli.main")


def test_supervisor_starts_without_the_thread_bootstrap_handshake(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked_start(body: Body) -> None:
        pytest.fail("supervisor entered Thread.start")

    monkeypatch.setattr(Body, "start", blocked_start)
    assert cli._supervise(lambda: 0, hard=False) == 0


def test_pending_snapshot_cannot_finish_or_replace_the_command(monkeypatch: pytest.MonkeyPatch) -> None:
    body = Body("held command", lambda: None)
    monkeypatch.setattr(cli, "_pending", body)
    snapshot = cli.pending()
    assert snapshot is not None
    assert not hasattr(snapshot, "run")
    assert not hasattr(snapshot.ended, "set")
    assert not snapshot.ended.is_set()
    threading.Event.set(body.ended)
    assert snapshot.ended.wait(0)
    assert cli.pending() is None
