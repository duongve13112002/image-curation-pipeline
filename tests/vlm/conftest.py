"""Fixtures of the VLM tests: derandomized Hypothesis profile, a short project root, a posix and an object
(moto, a TEST DOUBLE of S3 on loopback) storage layer, and the loopback HTTP double of a model backend."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, settings

import vlm_helpers  # noqa: F401  (puts tests/profile and tests/storage on the import path first)
from curation.storage import Storage
from doubles import Double, Received, Reply
from storage_fixtures import start_moto, stop_moto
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


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A project root with a short path (Windows refuses keys whose full path passes 259 characters)."""
    return vlm_helpers.new_root(tmp_path_factory.mktemp("r"))


@pytest.fixture
def make_double() -> Iterator[Callable[..., Double]]:
    """Factory of started loopback doubles; every one is stopped, and its thread must be gone, after the test."""
    made: list[Double] = []

    def factory(default: Callable[[Received], Reply] | None = None) -> Double:
        d = Double(default).start()
        made.append(d)
        return d

    yield factory
    leaked: list[str] = []
    for d in made:  # every double is stopped even when an earlier one reports a leak
        try:
            d.stop()
        except RuntimeError as exc:
            leaked.append(str(exc))
    assert not leaked, leaked  # only this test's own doubles are checked, never the threads of other tests


@pytest.fixture
def double(make_double: Callable[..., Double]) -> Double:
    return make_double()


@pytest.fixture(scope="session")
def moto_endpoint() -> Iterator[str]:
    server, endpoint = start_moto()
    try:
        yield endpoint
    finally:
        stop_moto(server)


@pytest.fixture
def posix_store(root: Path) -> Iterator[Storage]:
    values = storage_values(root, backend="posix")
    store = Storage.open(settings_of(values), root, "run-1", sleep=lambda s: None)
    try:
        yield store
    finally:
        store.close()


@pytest.fixture
def object_store(root: Path, moto_endpoint: str) -> Iterator[Storage]:
    write_key_file(root)
    bucket = f"bucket-{uuid.uuid4().hex[:12]}"
    values: dict[str, Any] = storage_values(root, backend="object", endpoint=moto_endpoint)
    values["data_root"] = f"s3://{bucket}/run"
    from curation.storage.object_store import build_client

    obj = settings_of(values).object
    assert obj is not None
    client = build_client(obj, root, pool_connections=2)
    client.create_bucket(Bucket=bucket)
    client.close()
    store = Storage.open(settings_of(values), root, "run-1", sleep=lambda s: None)
    try:
        yield store
    finally:
        store.close()


@pytest.fixture(params=["posix", "object"])
def any_store(request: pytest.FixtureRequest) -> Storage:
    """The same test body on both storage backends."""
    found: Storage = request.getfixturevalue(f"{request.param}_store")
    return found
