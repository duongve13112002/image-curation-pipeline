"""Object backend against the moto TEST DOUBLE: client isolation, key file, retries, multipart, TLS, ranges, paging.

Nothing here is live evidence for a real store. The command to run the same layer against a real S3-compatible
store is in docs/storage-backends.md (section Interface, "Running against a real store").
"""

from __future__ import annotations

import os
import socket
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import boto3
import botocore
import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from curation.storage import ObjectNotFound, Storage, StorageConfigError, StorageError, shard_id_for
from curation.storage.object_store import MIB, build_client, isolated_session, read_key_file
from storage_fixtures import start_moto, stop_moto
from storage_helpers import KEY_FILE, Children, override, settings_of, write_key_file


def open_store(root: Path, values: dict[str, Any], sleep: Any = lambda s: None) -> Storage:
    return Storage.open(settings_of(values), root, "run-o", sleep=sleep)


def client_error(status: int, code: str, op: str = "GetObject") -> ClientError:
    return ClientError(
        {"Error": {"Code": code, "Message": "test"}, "ResponseMetadata": {"HTTPStatusCode": status}}, op
    )


# ---- the client is built only from profile values and the one key file -------------------------------------------------
def test_the_client_ignores_the_machines_aws_environment_and_home(
    root: Path, object_values: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "decoy-home"
    (home / ".aws").mkdir(parents=True)
    (home / ".aws" / "credentials").write_text(
        "[default]\naws_access_key_id=DECOYFILEKEY\naws_secret_access_key=DECOYFILESECRET\n", encoding="utf-8"
    )
    (home / ".aws" / "config").write_text(
        "[default]\nregion=decoy-file-region\nmax_attempts=9\nendpoint_url=http://127.0.0.1:9\nparameter_validation=false\ns3 =\n  addressing_style = virtual\n",
        encoding="utf-8",
    )
    models = home / ".aws" / "models" / "s3" / "2006-03-01"  # a service model the loader would prefer
    models.mkdir(parents=True)
    (models / "service-2.json").write_text('{"metadata": {"serviceId": "DECOY"}}', encoding="utf-8")
    data_path = (
        tmp_path / "decoy-data-path"
    )  # AWS_DATA_PATH: another folder searched before the built-in data
    (data_path / "s3" / "2006-03-01").mkdir(parents=True)
    (data_path / "s3" / "2006-03-01" / "service-2.json").write_text(
        '{"metadata": {"serviceId": "DECOY"}}', encoding="utf-8"
    )
    decoys = {
        "AWS_DATA_PATH": str(data_path),
        "AWS_DEFAULTS_MODE": "cross-region",
        "AWS_METADATA_SERVICE_TIMEOUT": "77",
        "AWS_METADATA_SERVICE_NUM_ATTEMPTS": "9",
        "AWS_EC2_METADATA_V1_DISABLED": "true",
        "AWS_REQUEST_CHECKSUM_CALCULATION": "when_supported",
        "REQUESTS_CA_BUNDLE": str(tmp_path / "no-such-requests-bundle.pem"),
        "HOME": str(home),
        "USERPROFILE": str(home),
        "AWS_ACCESS_KEY_ID": "DECOYENVKEY",
        "AWS_SECRET_ACCESS_KEY": "DECOYENVSECRET",
        "AWS_SESSION_TOKEN": "DECOYTOKEN",
        "AWS_PROFILE": "decoy-profile",
        "AWS_CONFIG_FILE": str(home / ".aws" / "config"),
        "AWS_SHARED_CREDENTIALS_FILE": str(home / ".aws" / "credentials"),
        "AWS_REGION": "decoy-env-region",
        "AWS_DEFAULT_REGION": "decoy-default-region",
        "AWS_ENDPOINT_URL": "http://127.0.0.1:9",
        "AWS_ENDPOINT_URL_S3": "http://127.0.0.1:9",
        "AWS_CA_BUNDLE": str(tmp_path / "no-such-bundle.pem"),
        "AWS_USE_DUALSTACK_ENDPOINT": "true",
        "AWS_USE_FIPS_ENDPOINT": "true",
        "AWS_MAX_ATTEMPTS": "9",
        "AWS_RETRY_MODE": "adaptive",
        "AWS_EC2_METADATA_SERVICE_ENDPOINT": "http://127.0.0.1:9",
        "HTTP_PROXY": "http://127.0.0.1:9",
        "HTTPS_PROXY": "http://127.0.0.1:9",
        "http_proxy": "http://127.0.0.1:9",
        "https_proxy": "http://127.0.0.1:9",
        "ALL_PROXY": "http://127.0.0.1:9",
    }
    for name, value in decoys.items():
        monkeypatch.setenv(name, value)
    settings = settings_of(object_values)
    assert settings.object is not None
    client = build_client(settings.object, root, pool_connections=2)
    creds = client._get_credentials()
    assert (creds.access_key, creds.secret_key, creds.token) == ("dummy-access", "dummy-secret", None)
    assert client.meta.region_name == "us-east-1" and client.meta.endpoint_url == settings.object.endpoint_url
    assert client.meta.config.s3["addressing_style"] == "path"
    assert client.meta.config.retries == {
        "total_max_attempts": 1,
        "mode": "standard",
    }  # not the decoy "adaptive"
    assert client.meta.config.defaults_mode in (None, "legacy")  # not the decoy "cross-region"
    assert client.meta.service_model.metadata["serviceId"] == "S3"  # the built-in model, not a decoy file
    core = isolated_session()._session  # the lookups themselves: neither the variables nor the home files
    assert core.get_config_variable("config_file") == os.devnull
    assert core.get_config_variable("credentials_file") == os.devnull
    assert core.get_config_variable("profile") is None
    searched = [
        os.path.normcase(os.path.abspath(path)) for path in core.get_component("data_loader").search_paths
    ]
    allowed = {
        os.path.normcase(os.path.abspath(Path(botocore.__file__).parent / "data")),
        os.path.normcase(os.path.abspath(Path(boto3.__file__).parent / "data")),
    }
    assert set(searched) == allowed, (
        searched
    )  # only the libraries' own data: no ~/.aws/models, no AWS_DATA_PATH
    assert client._endpoint.http_session._proxy_config.proxy_url_for(settings.object.endpoint_url) is None
    client.close()
    # the whole layer works through the loopback double although every proxy and endpoint decoy is unreachable
    store = open_store(root, object_values)
    try:
        shard = shard_id_for("decoy")
        with store.shard_writer("s1", shard, "h", "d") as w:
            w.write_bytes("a", b"data")
        assert store.read_listed(w.result, w.result.files[0].key) == b"data"
    finally:
        store.close()


def test_a_missing_key_file_stops_the_run_and_never_falls_back_to_the_credential_chain(
    root: Path, object_values: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "DECOYENVKEY")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "DECOYENVSECRET")
    (root / KEY_FILE).unlink()
    with pytest.raises(StorageConfigError, match="does not exist"):
        open_store(root, object_values)


def test_the_key_file_named_by_the_profile_is_the_one_that_is_read(
    root: Path, object_values: dict[str, Any]
) -> None:
    write_key_file(root, "other-access", "other-secret").rename(root / ".secrets" / "second.json")
    write_key_file(root)  # recreate the first
    settings = settings_of(override(object_values, "object.credentials.key_file", ".secrets/second.json"))
    assert settings.object is not None
    client = build_client(settings.object, root, pool_connections=1)
    assert client._get_credentials().access_key == "other-access"
    client.close()


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[]",
        "{}",
        '{"access_key_id": "a"}',
        '{"access_key_id": "a", "secret_access_key": "TOPSECRET-VALUE", "extra": 1}',
        '{"access_key_id": "", "secret_access_key": "TOPSECRET-VALUE"}',
        '{"access_key_id": "a", "secret_access_key": 5}',
        '{"access_key_id": "a", "secret_access_key": "TOPSECRET-VALUE", "session_token": 5}',
    ],
)
def test_a_malformed_key_file_is_refused_without_echoing_its_content(tmp_path: Path, content: str) -> None:
    path = tmp_path / "key.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(StorageConfigError) as info:
        read_key_file(path)
    assert "TOPSECRET" not in str(info.value) and "TOPSECRET" not in repr(info.value)


def test_a_key_file_with_a_session_token_is_accepted(tmp_path: Path) -> None:
    path = tmp_path / "key.json"
    path.write_text(
        '{"access_key_id": "a", "secret_access_key": "b", "session_token": "t"}', encoding="utf-8"
    )
    assert read_key_file(path) == ("a", "b", "t")


def test_the_client_follows_the_profile_settings(root: Path, object_values: dict[str, Any]) -> None:
    values = object_values
    for key, value in (
        ("object.url_style", "virtual"),
        ("object.region", "eu-test-1"),
        ("object.timeouts.connect_s", 2.5),
        ("object.timeouts.read_s", 7),
        ("read.parallel_reads", 3),
        ("write.parallel_writes", 6),
    ):
        values = override(values, key, value)
    settings = settings_of(values)
    assert settings.object is not None
    client = build_client(settings.object, root, pool_connections=6)
    cfg = client.meta.config
    assert cfg.s3["addressing_style"] == "virtual" and client.meta.region_name == "eu-test-1"
    assert (cfg.connect_timeout, cfg.read_timeout, cfg.max_pool_connections) == (2.5, 7, 6)
    client.close()
    # the layer sizes the connection pool from the two pool settings
    store = open_store(root, override(values, "object.url_style", "path"))
    try:
        assert store.backend.client.meta.config.max_pool_connections == 6  # type: ignore[attr-defined]
    finally:
        store.close()


def test_tls_settings_reach_the_client(root: Path, object_values: dict[str, Any], tmp_path: Path) -> None:
    bundle = tmp_path / "ca.pem"
    bundle.write_text("not a real bundle (test double)", encoding="utf-8")
    cases: list[tuple[dict[str, Any], Any]] = [
        ({"object.tls.verify": False}, False),
        ({"object.tls.verify": True, "object.tls.ca_bundle": str(bundle)}, str(bundle)),
        ({"object.tls.verify": True, "object.tls.ca_bundle": None}, True),
    ]
    for changes, expected in cases:
        values = object_values
        for key, value in changes.items():
            values = override(values, key, value)
        settings = settings_of(values)
        assert settings.object is not None
        client = build_client(settings.object, root, pool_connections=1)
        assert client._endpoint.http_session._verify == expected
        client.close()


# ---- retries ------------------------------------------------------------------------------------------------------------
def flaky(backend: Any, method: str, failures: int, error: Exception) -> list[int]:
    calls: list[int] = []
    original = getattr(backend.client, method)

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) <= failures:
            raise error
        return original(*args, **kwargs)

    setattr(backend.client, method, wrapper)
    return calls


def put_one(store: Storage, key: str = "x/one", data: bytes = b"payload") -> None:
    with store.backend.open_writer(key) as writer:
        writer.write(data)
        writer.commit()


def test_a_503_is_retried_with_backoff_and_counted(root: Path, object_values: dict[str, Any]) -> None:
    sleeps: list[float] = []
    values = override(
        override(object_values, "object.request_retries.backoff_s", 0.25), "object.request_retries.max", 2
    )
    store = open_store(root, values, sleep=sleeps.append)
    try:
        put_one(store)
        calls = flaky(store.backend, "get_object", 2, client_error(503, "SlowDown"))
        assert store.backend.read("x/one") == b"payload"
        assert len(calls) == 3 and sleeps == [0.25, 0.5]
        snap = store.counters.snapshot()
        assert snap["object.get.retries"] == 2 and snap["object.http_503"] == 2
    finally:
        store.close()


@pytest.mark.parametrize("limit", [0, 1, 4])
def test_the_retry_limit_is_the_profile_value(root: Path, object_values: dict[str, Any], limit: int) -> None:
    store = open_store(root, override(object_values, "object.request_retries.max", limit))
    try:
        put_one(store)
        calls = flaky(store.backend, "get_object", 99, client_error(503, "SlowDown"))
        with pytest.raises(ClientError):
            store.backend.read("x/one")
        assert len(calls) == limit + 1
        assert store.counters.snapshot()["object.get.retries_exhausted"] == 1
    finally:
        store.close()


def test_a_connection_error_is_retried_and_a_missing_key_is_not(
    root: Path, object_values: dict[str, Any]
) -> None:
    store = open_store(root, object_values)
    try:
        put_one(store)
        calls = flaky(
            store.backend, "head_object", 1, EndpointConnectionError(endpoint_url="http://127.0.0.1:1")
        )
        assert store.backend.stat("x/one") is not None and len(calls) == 2
        before = store.counters.snapshot().get("object.get.retries", 0)
        with pytest.raises(ObjectNotFound):
            store.backend.read("x/absent")
        assert store.counters.snapshot().get("object.get.retries", 0) == before
        assert store.backend.stat("x/absent") is None
        store.backend.delete("x/absent")  # deleting a missing key is not an error
    finally:
        store.close()


def test_a_403_is_not_retried(root: Path, object_values: dict[str, Any]) -> None:
    store = open_store(root, object_values)
    try:
        calls = flaky(store.backend, "get_object", 99, client_error(403, "AccessDenied"))
        with pytest.raises(ClientError):
            store.backend.read("x/one")
        assert len(calls) == 1
    finally:
        store.close()


# ---- multipart, ranges, paging, copy ----------------------------------------------------------------------------------
def etag_of(store: Storage, key: str) -> str:
    backend: Any = store.backend
    return str(backend.client.head_object(Bucket=backend.bucket, Key=backend._full(key))["ETag"])


def test_the_multipart_threshold_and_part_size_come_from_the_profile(
    root: Path, object_values: dict[str, Any]
) -> None:
    data = os.urandom(11 * MIB)
    for threshold, part, expected_parts in ((5, 5, 3), (5, 6, 2), (100, 5, None)):
        values = override(
            override(object_values, "object.multipart.threshold_mb", threshold),
            "object.multipart.part_mb",
            part,
        )
        values = override(values, "scratch.path", str(root / f"scratch-{threshold}-{part}"))
        store = open_store(root, values)
        try:
            key = f"m/{threshold}-{part}"
            put_one(store, key, data)
            etag = etag_of(store, key)
            if expected_parts is None:
                assert "-" not in etag  # under the threshold: one PUT
            else:
                assert etag.strip('"').endswith(f"-{expected_parts}"), etag
            assert store.backend.read(key) == data
        finally:
            store.close()


def test_a_ranged_read_returns_the_slice_and_an_ignored_range_is_detected(
    root: Path, object_values: dict[str, Any]
) -> None:
    store = open_store(root, object_values)
    try:
        put_one(store, "r/k", bytes(range(100)))
        assert store.backend.read_range("r/k", 10, 5) == bytes(range(10, 15))
        assert store.backend.read_range("r/k", 98, 50) == bytes([98, 99])  # past the end: what exists
        assert store.backend.read_range("r/k", 500, 5) == b""  # at or after the end
        assert store.backend.read_range("r/k", 0, 0) == b""
        backend: Any = store.backend
        original = backend.client.get_object

        def ignores_range(**kwargs: Any) -> Any:
            kwargs.pop("Range", None)
            response = original(**kwargs)
            response.pop("ContentRange", None)
            return response

        backend.client.get_object = ignores_range
        with pytest.raises(StorageError, match="ignored the Range"):
            store.backend.read_range("r/k", 10, 5)
        with pytest.raises(StorageError, match="non-negative"):
            store.backend.read_range("r/k", -1, 5)
    finally:
        store.close()


def test_listing_pages_through_more_than_one_thousand_keys(object_store: Storage) -> None:
    keys = [f"many/{i:05d}" for i in range(1005)]

    def put(key: str) -> None:
        put_one(object_store, key, b"x")

    object_store.map_writes(put, keys)
    pages = list(object_store.backend.list_pages("many"))
    assert (
        len(pages) == 2
        and len(pages[0].items) == 1000
        and pages[0].token is not None
        and pages[1].token is None
    )
    assert sorted(i.key for p in pages for i in p.items) == keys


def test_server_side_copy_and_delete(object_store: Storage) -> None:
    put_one(object_store, "c/src", b"copy me")
    object_store.backend.copy("c/src", "c/dst")
    assert object_store.backend.read("c/dst") == b"copy me"
    object_store.backend.delete("c/src")
    assert object_store.backend.stat("c/src") is None and object_store.backend.stat("c/dst") is not None


def test_an_input_root_on_the_object_backend_is_read_only(
    root: Path, object_values: dict[str, Any], object_store: Storage
) -> None:
    other = f"inputs-{uuid.uuid4().hex[:10]}"
    backend: Any = object_store.backend
    backend.client.create_bucket(Bucket=other)
    backend.client.put_object(Bucket=other, Key="pics/a.jpg", Body=b"image bytes")
    view = object_store.input_view(f"s3://{other}/pics")
    assert view.read("a.jpg") == b"image bytes"
    assert [i.key for p in view.list_pages("") for i in p.items] == ["a.jpg"]
    assert not any(hasattr(view, n) for n in ("write", "open_writer", "delete", "copy", "upload_file"))
    with pytest.raises(StorageConfigError, match="s3://bucket/prefix"):
        object_store.input_view("plain/path")


def test_the_upload_staging_file_is_removed_after_every_outcome(object_store: Storage) -> None:
    put_one(object_store, "s/ok", b"fine")
    writer = object_store.backend.open_writer("s/aborted")
    writer.write(b"never uploaded")
    writer.abort()
    assert object_store.backend.stat("s/aborted") is None
    assert not list(object_store.scratch.staging_dir.iterdir())


# ---- the moto double itself ---------------------------------------------------------------------------------------------
def test_the_double_binds_loopback_on_an_os_chosen_port_and_leaves_nothing_behind() -> None:
    before = {t.ident for t in threading.enumerate()}
    server, endpoint = start_moto()
    host, port = endpoint.removeprefix("http://").split(":")
    assert host == "127.0.0.1" and int(port) > 0
    with socket.create_connection((host, int(port)), timeout=5):
        pass  # it listens
    stop_moto(server)
    # the per-connection handler thread of the connection above ends when its socket closes: bounded drain
    deadline = time.monotonic() + 10
    while {t.ident for t in threading.enumerate()} - before and time.monotonic() < deadline:
        time.sleep(0.05)
    assert {t.ident for t in threading.enumerate()} <= before  # no thread of the double is left
    with pytest.raises(OSError), socket.create_connection((host, int(port)), timeout=2):
        pass  # no socket of the double is left listening


def _table_environment() -> dict[str, str]:
    """A decoy value for the environment name of every entry of botocore's session-variable table, parseable by
    the entry's converter."""
    from botocore.configprovider import BOTOCORE_DEFAUT_SESSION_VARIABLES

    values: dict[str, str] = {}
    for name, (_config_name, environment, _default, converter) in BOTOCORE_DEFAUT_SESSION_VARIABLES.items():
        names = [environment] if isinstance(environment, str) else list(environment or [])
        convert = getattr(converter, "__name__", "")
        for env_name in names:
            values[env_name] = (
                "7" if convert == "int" else "true" if convert == "ensure_boolean" else f"decoy-{name}"
            )
    return values


def test_no_entry_of_the_botocore_session_variable_table_reads_its_environment_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import botocore.session
    from botocore.configprovider import BOTOCORE_DEFAUT_SESSION_VARIABLES

    decoys = _table_environment()
    for env_name in decoys:
        monkeypatch.delenv(env_name, raising=False)
    names = list(BOTOCORE_DEFAUT_SESSION_VARIABLES)
    assert (
        len(names) >= 37
    )  # the table of 1.44.0; a later version only adds entries, which the loop also covers
    clean = {n: isolated_session()._session.get_config_variable(n) for n in names}
    for env_name, value in decoys.items():
        monkeypatch.setenv(env_name, value)
    decoyed = {n: isolated_session()._session.get_config_variable(n) for n in names}
    assert decoyed == clean
    # the test has teeth: a plain botocore session does pick the decoys up
    plain = botocore.session.get_session()
    assert any(plain.get_config_variable(n) != clean[n] for n in names)


def test_a_key_log_file_in_the_environment_is_refused_not_honoured(
    root: Path, object_values: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SSLKEYLOGFILE", str(tmp_path / "keys.log"))
    settings = settings_of(object_values)
    assert settings.object is not None
    with pytest.raises(StorageConfigError, match="SSLKEYLOGFILE"):
        build_client(settings.object, root, pool_connections=1)


def test_a_staged_upload_survives_a_reclaimer_in_another_process_through_the_retry_backoff(
    root: Path, object_values: dict[str, Any]
) -> None:
    """N2: between two upload attempts (backoff) the staged file is the only copy; a process whose clock says it is
    ancient must not reclaim it. A retry that finds the file gone would fail the commit."""
    reclaimer = Path(__file__).with_name("reclaim_child.py")
    verdicts: list[str] = []
    holder: dict[str, Any] = {}

    def backoff(seconds: float) -> None:
        scratch = holder["store"].scratch
        with Children() as children:
            children.start(reclaimer, scratch.root, scratch.settings.claim_stale_s, 100_000)
            ((out, _err),) = children.finish(timeout=60)
        verdicts.append(out.strip())

    values = override(
        override(object_values, "object.request_retries.max", 2), "object.request_retries.backoff_s", 0.01
    )
    store = open_store(root, values, sleep=backoff)
    holder["store"] = store
    try:
        calls = flaky(store.backend, "upload_file", 1, client_error(503, "SlowDown", "PutObject"))
        put_one(store, "x/retried", b"payload-after-retry")
        assert len(calls) == 2
        assert verdicts == ["reclaimed=False staged_left=1"], verdicts
        assert store.backend.read("x/retried") == b"payload-after-retry"
        assert not list(store.scratch.staging_dir.iterdir())  # discarded after the commit
    finally:
        store.close()
