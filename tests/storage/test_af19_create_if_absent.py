"""Atomic reservation on the real filesystem backend."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest
from botocore.exceptions import ClientError

from curation.storage.object_store import ObjectBackend
from curation.storage.pool import Counters
from curation.storage.posix import PosixBackend
from curation.storage.settings import PosixSettings
from storage_helpers import EXAMPLE_FILESYSTEMS


def test_create_if_absent_has_one_winner(tmp_path: Path) -> None:
    backend = PosixBackend(tmp_path, PosixSettings(0, 0.0, frozenset(EXAMPLE_FILESYSTEMS)), Counters())
    barrier = Barrier(2)

    def reserve() -> bool:
        barrier.wait()
        return backend.create_if_absent("registry/confirm/request", b"reserved")

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: reserve(), range(2)))
    assert sorted(results) == [False, True]
    assert backend.read("registry/confirm/request") == b"reserved"


def test_interrupted_publication_leaves_no_partial_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.storage import anchored

    backend = PosixBackend(tmp_path, PosixSettings(0, 0.0, frozenset(EXAMPLE_FILESYSTEMS)), Counters())
    original = anchored.PlatformDir.rename
    folder = tmp_path / "registry" / "confirm"

    # The publication is the anchored no-replace rename (T-ANCHORWRITE); interrupt it just before it acts.
    def interrupt(self: Any, src: str, destination: Any, dst: str, *, replace: bool) -> None:
        assert not replace
        assert (folder / src).read_bytes() == b"complete"
        assert not (folder / dst).exists()
        raise OSError("injected before publication")

    monkeypatch.setattr(anchored.PlatformDir, "rename", interrupt)
    with pytest.raises(OSError, match="injected"):
        backend.create_if_absent("registry/confirm/request", b"complete")
    assert not (tmp_path / "registry" / "confirm" / "request").exists()
    monkeypatch.setattr(anchored.PlatformDir, "rename", original)
    assert backend.create_if_absent("registry/confirm/request", b"complete")


def test_object_conditional_put_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    class Client:
        def __init__(self) -> None:
            self.arguments: list[dict[str, Any]] = []

        def put_object(self, **kwargs: Any) -> None:
            self.arguments.append(kwargs)
            if len(self.arguments) == 2:
                raise ClientError({"ResponseMetadata": {"HTTPStatusCode": 412}}, "PutObject")

    backend = object.__new__(ObjectBackend)
    backend.read_only = False
    backend.bucket = "bucket"
    backend.prefix = ""
    backend.client = Client()
    monkeypatch.setattr(backend, "_call", lambda name, call: call())
    assert backend.create_if_absent("registry/confirm/request", b"payload")
    assert not backend.create_if_absent("registry/confirm/request", b"payload")
    assert all(request["IfNoneMatch"] == "*" for request in backend.client.arguments)
