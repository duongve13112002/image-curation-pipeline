"""The `object` backend: any S3-compatible store through `boto3`.

The client is built only from profile values and the one key file the profile names. It never reads the machine's
AWS configuration: the shared config and credentials files are pointed at the null device, explicit credentials
make the credential chain (environment, profile, instance metadata) unreachable, environment proxies and endpoint
overrides are switched off, and every request setting comes from the profile (no botocore default timeout, retry
count or pool size is relied on). Retries are this layer's own bounded loop, counted in the run record.

Key file format (docs/storage-backends.md): a UTF-8 JSON object with `access_key_id` and `secret_access_key`
strings and an optional `session_token`; unknown fields are refused. Nothing from the file is logged or stored.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import boto3
import boto3.session
import botocore.session
from boto3.s3.transfer import TransferConfig
from botocore.config import Config as BotoConfig
from botocore.configprovider import BOTOCORE_DEFAUT_SESSION_VARIABLES
from botocore.exceptions import ClientError, HTTPClientError
from botocore.exceptions import ConnectionError as BotoConnectionError
from botocore.loaders import Loader

from .base import AtomicWriter, ObjectInfo, Page
from .errors import ObjectNotFound, ReadOnlyError, StorageConfigError, StorageError
from .keys import validate_key
from .pool import Counters, RetryPolicy, call_with_retries
from .scratch import ScratchCache, StagedFile
from .settings import ObjectSettings

MIB = 1024 * 1024
# HTTP statuses a store uses to ask for a later retry (RFC 9110 semantics; 503 is S3's "Slow Down").
_RETRY_STATUS = frozenset({408, 429, 500, 502, 503, 504})
_NOT_FOUND_CODES = frozenset({"NoSuchKey", "404", "NotFound"})
_KEY_FIELDS = frozenset({"access_key_id", "secret_access_key", "session_token"})


def read_key_file(path: Path) -> tuple[str, str, str | None]:
    """(access key id, secret, session token or None) from the profile's key file. Errors never echo content."""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        raise StorageConfigError(f"the object-store key file {path.name!r} does not exist") from None
    except (OSError, ValueError):
        raise StorageConfigError(
            f"the object-store key file {path.name!r} is not readable JSON text"
        ) from None
    if not isinstance(doc, dict) or not {"access_key_id", "secret_access_key"} <= set(doc) <= _KEY_FIELDS:
        raise StorageConfigError(
            "the object-store key file must be a JSON object with access_key_id, secret_access_key "
            "and optionally session_token"
        )
    token = doc.get("session_token")
    values = (doc["access_key_id"], doc["secret_access_key"], token)
    if not all(isinstance(v, str) and v for v in values[:2]) or not (token is None or isinstance(token, str)):
        raise StorageConfigError("the object-store key file fields must be non-empty strings")
    return values[0], values[1], token if token else None


def isolated_session() -> boto3.session.Session:
    """A boto3 session that reads nothing from the machine.

    Every entry of botocore's session-variable table (37 in 1.44.0, `BOTOCORE_DEFAUT_SESSION_VARIABLES`) loses its
    environment name and its config-file name, keeping its default and converter; a variable added by a later
    version is covered by the same loop. The profile is `None`, the two AWS files are the null device. The data
    loader searches only the libraries' own `data` folders (no `~/.aws/models`, no `AWS_DATA_PATH`), so a model
    file on the machine cannot replace the S3 service model. Each entry is
    (instance name, environment variables, default, converter)."""
    table = {
        name: (None, None, default, converter)
        for name, (
            _config_name,
            _environment,
            default,
            converter,
        ) in BOTOCORE_DEFAUT_SESSION_VARIABLES.items()
    }
    table["config_file"] = (None, None, os.devnull, None)
    table["credentials_file"] = (None, None, os.devnull, None)
    table["profile"] = (None, None, None, None)
    core = botocore.session.Session(session_vars=table)
    core.register_component(
        "data_loader",
        Loader(extra_search_paths=[Loader.BUILTIN_DATA_PATH], include_default_search_paths=False),
    )
    return boto3.session.Session(botocore_session=core)


def build_client(settings: ObjectSettings, project_root: Path, *, pool_connections: int) -> Any:
    """The boto3 S3 client for the profile. See the module docstring for what it refuses to read."""
    keylog = os.environ.get("SSLKEYLOGFILE")
    if keylog and not sys.flags.ignore_environment:  # botocore 1.44.0 honours it (httpsession.py 183 to 188)
        raise StorageConfigError(
            "the environment variable SSLKEYLOGFILE is set: botocore would write the TLS session keys of "
            "every connection to that file; unset it for a run of the object backend"
        )
    key_path = Path(settings.key_file)
    key_id, secret, token = read_key_file(key_path if key_path.is_absolute() else project_root / key_path)
    session = isolated_session()
    if not settings.tls_verify:
        verify: bool | str = False
    elif settings.ca_bundle is not None:
        bundle = Path(settings.ca_bundle)
        verify = str(bundle if bundle.is_absolute() else project_root / bundle)
    else:
        verify = True  # the trust bundle shipped with botocore (certifi), not the operating system store
    config = BotoConfig(
        s3={"addressing_style": settings.url_style},
        # One attempt, and the mode set explicitly: botocore's "adaptive" mode (from AWS_RETRY_MODE) would add a
        # client-side rate limiter whose delays `request_retries` does not govern. Classified safety-bound.
        retries={"total_max_attempts": 1, "mode": "standard"},
        defaults_mode="legacy",  # no AWS_DEFAULTS_MODE: no smart defaults that change timeouts or retries
        connect_timeout=settings.connect_timeout_s,
        read_timeout=settings.read_timeout_s,
        max_pool_connections=pool_connections,
        proxies={},
        ignore_configured_endpoint_urls=True,
        use_dualstack_endpoint=False,
        use_fips_endpoint=False,
        # The sha256 recorded in the state file is the integrity check; S3 trailing checksums are not relied on
        # (several S3-compatible stores reject them).
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
    )
    return session.client(
        "s3",
        region_name=settings.region,
        endpoint_url=settings.endpoint_url,
        aws_access_key_id=key_id,
        aws_secret_access_key=secret,
        aws_session_token=token,
        verify=verify,
        config=config,
    )


def _status(exc: BaseException) -> int | None:
    if isinstance(exc, ClientError):
        return int(exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)) or None
    return None


def _chain(exc: BaseException) -> Iterator[BaseException]:
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        yield cur
        cur = cur.__cause__ or cur.__context__


class _ObjectWriter(AtomicWriter):
    def __init__(self, backend: ObjectBackend, key: str, staged: StagedFile) -> None:
        super().__init__(key)
        self._backend = backend
        self._staged = staged

    def _sink(self, data: memoryview) -> None:
        self._staged.write(data)

    def _commit(self) -> None:
        try:
            path = self._staged.finish()
            # No conditional put through `upload_file` (s3transfer `ALLOWED_UPLOAD_ARGS` has no If-Match or
            # If-None-Match): this check narrows the window but cannot close it; see T-AF-02 limits.
            self._verify()
            self._backend.upload_file(path, self.key)
        finally:
            self._staged.discard()

    def _abort(self) -> None:
        self._staged.discard()


class ObjectBackend:
    name = "object"

    def __init__(
        self,
        client: Any,
        bucket: str,
        prefix: str,
        settings: ObjectSettings,
        counters: Counters,
        scratch: ScratchCache,
        sleep: Callable[[float], None] = time.sleep,
        key_check: Callable[[str], str] | None = None,
        *,
        read_only: bool = False,
    ) -> None:
        """`key_check` is the key rule of a read-only input root (`validate_input_key_object`); it applies to
        `read`, `read_range`, `stat` and the listing prefix only. Writes, deletes and copies always use the
        strict `validate_key`. `read_only` (`Storage.open_read_only`): every call that changes the bucket
        (`open_writer`, `upload_file`, `delete`, `copy`; `remove_empty_dir` for one rule on both backends)
        raises `ReadOnlyError` before it stages a byte or sends a request; fixed for the life of the backend."""
        self.read_only = read_only
        if not bucket:
            raise StorageConfigError("the object backend needs a bucket")
        self._read_check: Callable[[str], str] = key_check or validate_key
        self.client = client
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.settings = settings
        self.counters = counters
        self.scratch = scratch
        self._policy = RetryPolicy(settings.retries_max, settings.retries_backoff_s, sleep)
        self._transfer = TransferConfig(
            multipart_threshold=settings.multipart_threshold_mb * MIB,
            multipart_chunksize=settings.multipart_part_mb * MIB,
            use_threads=False,  # parallelism is across objects, through the bounded pool
        )

    # ---- helpers ---------------------------------------------------------------------------------------
    def _full(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def _retryable(self, exc: BaseException) -> bool:
        for link in _chain(exc):
            status = _status(link)
            if status == 503:
                self.counters.inc("object.http_503")
            if status in _RETRY_STATUS or isinstance(link, (BotoConnectionError, HTTPClientError)):
                return True
        return False

    def _call(self, name: str, fn: Callable[[], Any]) -> Any:
        return call_with_retries(fn, self._policy, self.counters, f"object.{name}", self._retryable)

    @staticmethod
    def _is_missing(exc: ClientError) -> bool:
        error = exc.response.get("Error", {})
        return error.get("Code") in _NOT_FOUND_CODES or _status(exc) == 404

    # ---- interface -------------------------------------------------------------------------------------
    def read(self, key: str) -> bytes:
        self._read_check(key)

        def get() -> bytes:
            body = self.client.get_object(Bucket=self.bucket, Key=self._full(key))["Body"]
            try:
                return bytes(body.read())
            finally:
                body.close()

        try:
            return bytes(self._call("get", get))
        except ClientError as exc:
            if self._is_missing(exc):
                raise ObjectNotFound(f"no object {key!r}") from None
            raise

    def read_range(self, key: str, offset: int, length: int) -> bytes:
        self._read_check(key)
        if offset < 0 or length < 0:
            raise StorageError("a ranged read needs a non-negative offset and length")
        if length == 0:
            return b""

        def get() -> bytes:
            resp = self.client.get_object(
                Bucket=self.bucket, Key=self._full(key), Range=f"bytes={offset}-{offset + length - 1}"
            )
            body = resp["Body"]
            try:
                if "ContentRange" not in resp:
                    raise StorageError(
                        f"the store ignored the Range header for {key!r}; range_get is unsupported"
                    )
                return bytes(body.read())
            finally:
                body.close()

        try:
            return bytes(self._call("get_range", get))
        except ClientError as exc:
            if self._is_missing(exc):
                raise ObjectNotFound(f"no object {key!r}") from None
            if exc.response.get("Error", {}).get("Code") == "InvalidRange":
                return b""  # offset at or after the end of the object
            raise

    def stat(self, key: str) -> ObjectInfo | None:
        self._read_check(key)
        try:
            head = self._call(
                "head", lambda: self.client.head_object(Bucket=self.bucket, Key=self._full(key))
            )
        except ClientError as exc:
            if self._is_missing(exc):
                return None
            raise
        return ObjectInfo(key, int(head["ContentLength"]), head["LastModified"].timestamp())

    def list_pages(self, prefix: str, *, shallow: bool = False) -> Iterator[Page]:
        """Pages of keys under `prefix/` (the whole root for ''), in full-key order (the store lists general-purpose
        buckets in UTF-8 binary key order; a directory bucket promises no order and is outside this layer's
        guarantee). `shallow` sends the delimiter `/` and returns the sub-folders as `prefixes`. A key ending in
        `/` is a console folder marker, not a file: it is dropped and counted
        (`object.list_folder_markers_skipped`)."""
        if prefix:
            self._read_check(prefix)
        full = self._full(prefix) + "/" if prefix else (self.prefix + "/" if self.prefix else "")
        strip = len(self.prefix) + 1 if self.prefix else 0
        token: str | None = None
        while True:
            args: dict[str, Any] = {"Bucket": self.bucket, "Prefix": full}
            if shallow:
                args["Delimiter"] = "/"
            if token:
                args["ContinuationToken"] = token

            def fetch(request: dict[str, Any] = args) -> Any:
                return self.client.list_objects_v2(**request)

            resp = self._call("list", fetch)
            contents = resp.get("Contents", [])
            items = tuple(
                ObjectInfo(o["Key"][strip:], int(o["Size"]), o["LastModified"].timestamp())
                for o in contents
                if not o["Key"].endswith("/")
            )
            skipped = len(contents) - len(items)
            if skipped:
                self.counters.inc("object.list_folder_markers_skipped", skipped)
            prefixes = tuple(p["Prefix"][strip:] for p in resp.get("CommonPrefixes", []))
            token = resp.get("NextContinuationToken") if resp.get("IsTruncated") else None
            yield Page(items, token, prefixes)
            if token is None:
                return

    def _writable(self, operation: str, key: str) -> None:
        """The read-only boundary of this backend: the first statement of every call that changes the bucket."""
        if self.read_only:
            raise ReadOnlyError(operation, key, self.name)

    def delete(self, key: str) -> None:
        self._writable("delete", key)
        validate_key(key)
        self._call("delete", lambda: self.client.delete_object(Bucket=self.bucket, Key=self._full(key)))

    def create_if_absent(self, key: str, data: bytes) -> bool:
        self._writable("create", key)
        validate_key(key)
        try:
            self._call(
                "conditional_put",
                lambda: self.client.put_object(
                    Bucket=self.bucket, Key=self._full(key), Body=data, IfNoneMatch="*"
                ),
            )
        except ClientError as exc:
            if _status(exc) == 412:
                return False
            raise
        return True

    def remove_empty_dir(self, key: str) -> None:
        """An object store has no directories: nothing to remove."""
        self._writable("remove", key)
        return None

    def open_writer(self, key: str) -> AtomicWriter:
        self._writable("write", key)
        validate_key(key)
        return _ObjectWriter(self, key, self.scratch.staging_file())

    def upload_file(self, path: Path, key: str) -> None:
        """One atomic PUT or multipart upload (threshold and part size from the profile); the object appears
        only when the upload completes. A killed process leaves an invisible incomplete upload: see the
        lifecycle note in docs/storage-backends.md."""
        self._writable("write", key)
        self._call(
            "put",
            lambda: self.client.upload_file(str(path), self.bucket, self._full(key), Config=self._transfer),
        )

    def copy(self, src: str, dst: str) -> None:
        """Server-side copy (managed multipart above the profile's threshold)."""
        self._writable("copy to", dst)
        validate_key(src)
        validate_key(dst)
        source = {"Bucket": self.bucket, "Key": self._full(src)}
        self._call(
            "copy", lambda: self.client.copy(source, self.bucket, self._full(dst), Config=self._transfer)
        )

    def close(self) -> None:
        self.client.close()
