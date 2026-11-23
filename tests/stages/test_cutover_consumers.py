"""Held dependencies at the consumer entry points. No model or provider is involved."""

from __future__ import annotations

import gc
import threading
import weakref
from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import stage_helpers as h
from curation import cancel
from curation.decode import InlinePool, run_decode_pass
from curation.decode.reading import read_and_hash
from curation.ground_truth import build
from curation.storage import Storage, StorageSettings
from curation.storage.pool import Unsettled
from curation.vlm.stage import _Feeder


@pytest.mark.parametrize("route", ["ground_truth", "vlm"])
def test_held_single_item_read_returns_before_release(
    root: Path, route: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = StorageSettings.from_values(h.storage_block(root), resume=False, teardown_timeout_s=0.2)
    store = Storage.open(replace(cfg, map_timeout_s=0.3), root, "held")
    entered, release = threading.Event(), threading.Event()

    def read(*args: Any) -> bytes:
        entered.set()
        assert release.wait(4), "public consumer waited for the held read"
        return b"read"

    try:
        with pytest.raises(Unsettled):
            if route == "ground_truth":
                entry = SimpleNamespace(data=None, source="fixture")
                plan: Any = SimpleNamespace(entries=[entry])
                monkeypatch.setattr(build, "read_verified", read)
                build._realise(store, plan, None)
            else:
                settings: Any = SimpleNamespace(prefetch_requests=1)
                inputs: Any = SimpleNamespace(read_image=read)
                item: Any = SimpleNamespace(source_id="s", relative_path="p")
                feeder = _Feeder(store, settings, inputs, {}, [("id", item)])
                try:
                    next(iter(feeder))
                finally:
                    feeder.close()
        assert entered.is_set() and not release.is_set()
    finally:
        release.set()
        store.close()


@pytest.mark.parametrize("hold", ["read", "decode"])
def test_stop_returns_while_shard_dependency_is_held(
    root: Path, inp: Path, hold: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.decode import shard

    store = h.open_store(root)
    cfg = replace(h.settings_of(h.profile_values(root, inp)), teardown_timeout_s=0.3)
    h.write_tree(inp, {"one.png": h.png()})
    entered, release, done = (threading.Event() for _ in range(3))
    shard_ended = threading.Event()
    run_shard = shard.ShardRunner.run

    def tracked(runner: Any, plan: Any) -> Any:
        try:
            return run_shard(runner, plan)
        finally:
            shard_ended.set()

    monkeypatch.setattr(shard.ShardRunner, "run", tracked)
    read = read_and_hash
    future: Future[Any] = Future()
    errors: list[BaseException] = []

    class Pending:
        def submit(self, data: bytes) -> Future[Any]:
            entered.set()
            return future

        def close(self) -> None:
            raise AssertionError("only the owner closes an injected backend")

    def held(*args: Any) -> Any:
        entered.set()
        assert release.wait(6)
        return read(*args)

    def run() -> None:
        try:
            run_decode_pass(store, cfg, pool=Pending())
        except BaseException as exc:
            errors.append(exc)
        finally:
            done.set()

    if hold == "read":
        monkeypatch.setattr(shard, "read_and_hash", held)
    with cancel.scope():
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        try:
            assert entered.wait(10), errors
            cancel.request("fixture")
            assert done.wait(1.5) and errors and not release.is_set()
            assert shard_ended.wait(0.5), "the shard consumer still owns the writer"
        finally:
            release.set()
            future.cancel()
            thread.join(5)
            store.close()


def test_failed_listing_cannot_keep_storage_through_error_payload(
    root: Path, inp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.decode import run

    cfg = h.settings_of(h.profile_values(root, inp))
    store = h.open_store(root)
    ref = weakref.ref(store)

    def listing(*args: Any) -> Any:
        error = RuntimeError("failed listing")
        error.borrower = ref()  # type: ignore[attr-defined]
        raise error

    monkeypatch.setattr(run, "list_source", listing)
    pool = InlinePool(cfg)
    try:
        with pytest.raises(RuntimeError, match="failed listing") as caught:
            run_decode_pass(store, cfg, pool=pool)
    finally:
        pool.close()
        store.close()
    assert caught.value.args == ("failed listing",)
    del store
    gc.collect()
    assert ref() is None


def test_coordinator_needs_no_thread_start_handshake(
    root: Path, inp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = threading.Thread.start

    def guard(thread: threading.Thread) -> None:
        assert not thread.name.startswith(("decode-list-", "decode-shard-"))
        original(thread)

    monkeypatch.setattr(threading.Thread, "start", guard)
    cfg = h.settings_of(h.profile_values(root, inp))
    store = h.open_store(root)
    try:
        assert h.run_inline(store, cfg).indexes
    finally:
        store.close()
