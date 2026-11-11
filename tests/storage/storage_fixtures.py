"""Fixtures for the storage tests: derandomized Hypothesis profile, a temporary project root, both backends.

`conftest.py` re-exports these names (a second `conftest` module would collide with tests/profile for mypy).
The object backend runs against `moto`'s threaded server: a TEST DOUBLE of an S3-compatible store, bound to
loopback on a port the operating system chooses, started and stopped by the session fixture below.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, settings

from curation.storage import Storage
from storage_helpers import settings_of, storage_values, write_key_file

settings.register_profile(
    "ci",
    derandomize=True,
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
settings.register_profile(
    "explore",
    derandomize=False,
    max_examples=500,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
settings.load_profile("ci")


def stop_moto(server: Any) -> None:
    """Stop a ThreadedMotoServer and close its listening socket (its own `stop` leaves the socket open)."""
    server.stop()
    inner = getattr(server, "_server", None)
    if inner is not None:
        inner.server_close()


def start_moto() -> tuple[Any, str]:
    """TEST DOUBLE: an S3-compatible server in this process, loopback only, OS-chosen port (port 0)."""
    from moto.server import ThreadedMotoServer

    server = ThreadedMotoServer(ip_address="127.0.0.1", port=0, verbose=False)
    server.start()
    host, port = server.get_host_and_port()
    return server, f"http://{host}:{port}"


@pytest.fixture(scope="session")
def moto_endpoint() -> Iterator[str]:
    server, endpoint = start_moto()
    try:
        yield endpoint
    finally:
        stop_moto(server)
        assert not any(t.name.startswith("storage-") and t.is_alive() for t in threading.enumerate())


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary project root with a short path: Windows refuses keys whose full path passes 259 characters."""
    project = tmp_path_factory.mktemp("r") / "p"
    project.mkdir()
    return project


@pytest.fixture
def posix_values(root: Path) -> dict[str, Any]:
    return storage_values(root, backend="posix")


@pytest.fixture
def object_values(root: Path, moto_endpoint: str) -> dict[str, Any]:
    """Object settings with a unique bucket per test, and the dummy key file under the temporary root."""
    write_key_file(root)
    bucket = f"bucket-{uuid.uuid4().hex[:12]}"
    values = storage_values(root, backend="object", endpoint=moto_endpoint)
    values["data_root"] = f"s3://{bucket}/run"
    from curation.storage.object_store import build_client

    obj = settings_of(values).object
    assert obj is not None
    client = build_client(obj, root, pool_connections=2)
    client.create_bucket(Bucket=bucket)
    client.close()
    return values


@pytest.fixture
def posix_store(root: Path, posix_values: dict[str, Any]) -> Iterator[Storage]:
    store = Storage.open(settings_of(posix_values), root, "run-1", sleep=lambda s: None)
    try:
        yield store
    finally:
        store.close()


@pytest.fixture
def object_store(root: Path, object_values: dict[str, Any]) -> Iterator[Storage]:
    store = Storage.open(settings_of(object_values), root, "run-1", sleep=lambda s: None)
    try:
        yield store
    finally:
        store.close()


@pytest.fixture(params=["posix", "object"])
def store(request: pytest.FixtureRequest) -> Storage:
    """The same test body on both backends."""
    found: Storage = request.getfixturevalue(f"{request.param}_store")
    return found
