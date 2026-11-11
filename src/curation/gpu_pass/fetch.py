"""Fetching ONE pinned model file (decision 122, docs/model-storage.md).

Standard library only (`http.client`), no model library: the libraries stay offline. The rules, each tested against a
loopback fake hub (`tests/gpu_pass/fake_hub.py`):

- the source is the registry's: `{hub_endpoint}/{repository}/resolve/{revision}/{file}` for a Hugging Face model (the
  revision must be a full commit hash, a branch name is not a pin) or the pinned file URL; nothing else is ever asked;
- the Hugging Face token goes only to the host of the first request and is dropped on a redirect to another host (the
  hub's CDN), as `huggingface_hub` does ([N133](../../../docs/note/N133-model-download-protocol.md)); a scheme downgrade is refused;
- bytes go to `<file>.part-<token>`; the file gets its final name by one atomic rename, and only after its size and
  SHA-256 equal the registry's. A file that fails is deleted, never installed; a file that is already there is never
  downloaded again and never overwritten;
- several processes or machines (decision 92): the final file appears only verified, so correctness never depends on a
  lock. A `<file>.claim` (created with `O_EXCL`) only avoids duplicate work; a claim or part file untouched for
  `claim.stale_s` belongs to a dead owner and is taken over (at worst two owners download the same bytes);
  a dead owner's partial file is adopted by rename and resumed with an HTTP `Range` request;
- the token is read only here, from the key file the profile names, and never appears in a message or log line."""

from __future__ import annotations

import hashlib
import http.client
import logging
import os
import re
import secrets
import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin, urlsplit

from curation import fspath

from .artifacts import HASH_BLOCK, inspect_file
from .errors import ArtifactError
from .settings import ArtifactFile, DownloadSettings, ModelSpec

LOG = logging.getLogger("curation.gpu_pass.modelstore")
PART_INFIX = ".part-"  # protocol-bound: `<file>.part-<owner token>`
CLAIM_SUFFIX = ".claim"  # protocol-bound: `<file>.claim`
MAX_REDIRECTS = 8  # protocol-bound: a bound on redirect chains
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})  # protocol-bound: HTTP statuses that say "try again"
REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})  # protocol-bound
HEARTBEAT_FRACTION = 4  # an owner refreshes its claim at least this many times per `claim.stale_s`
_REPO_ID = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*"
)  # protocol-bound: `owner/name`
_COMMIT = re.compile(r"[0-9a-f]{40}")  # protocol-bound: a Hugging Face commit hash
_CONTENT_RANGE = re.compile(r"bytes (\d+)-(\d+)/(\d+|\*)")  # protocol-bound: RFC 9110 Content-Range


@dataclass(frozen=True, slots=True)
class FetchResult:
    path: Path
    outcome: str  # "present" (found verified, nothing downloaded) or "downloaded"
    bytes_received: int = 0
    resumed_from: int = 0
    waited_s: float = 0.0


class _Retry(Exception):
    """A failure worth another attempt (network, HTTP 429 or 5xx, a short body); the partial file is kept."""


def source_url(spec: ModelSpec, entry: ArtifactFile, hub_endpoint: str) -> tuple[str, bool]:
    """(URL, whether the hub token may be sent to its host) of one registry file at its pinned source."""
    if spec.source == "url":
        return spec.repository, False
    if not _REPO_ID.fullmatch(spec.repository):
        raise ArtifactError(
            f"models.{spec.model_id}.repository {spec.repository!r} is not a hub repository id (owner/name)"
        )
    if not _COMMIT.fullmatch(spec.revision):
        raise ArtifactError(
            f"models.{spec.model_id}.revision {spec.revision!r} is not a full commit hash: an unpinned revision is never downloaded"
        )
    name = "/".join(quote(part, safe="") for part in entry.path.split("/"))
    return f"{hub_endpoint}/{spec.repository}/resolve/{spec.revision}/{name}", True


def read_token(project_root: Path, key_file: str | None) -> str | None:
    """The hub token: the first non-empty line of the key file the profile names, which must lie under `.secrets/`.
    Nothing of its content reaches an exception message."""
    if key_file is None:
        return None
    path = Path(key_file)
    path = path if path.is_absolute() else project_root / path
    secrets_dir = fspath.resolve(project_root / ".secrets")  # protocol-bound: AGENTS.md section 6
    if not fspath.is_under(fspath.resolve(path), secrets_dir):
        raise ArtifactError("model_store.download.token_key_file must be a file under .secrets/")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ArtifactError(
            f"model_store.download.token_key_file {key_file!r} cannot be read ({exc.__class__.__name__})"
        ) from None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or not lines[0].isascii() or not lines[0].isprintable() or " " in lines[0]:
        raise ArtifactError(
            f"model_store.download.token_key_file {key_file!r} does not hold a token on its first line"
        )
    return lines[0]


def _same_origin(first: str, other: str) -> bool:
    a, b = urlsplit(first), urlsplit(other)
    return (a.scheme, a.hostname, a.port or _default_port(a.scheme)) == (
        b.scheme,
        b.hostname,
        b.port or _default_port(b.scheme),
    )


def _default_port(scheme: str) -> int:
    return 443 if scheme == "https" else 80


def _connect(url: str, cfg: DownloadSettings) -> tuple[http.client.HTTPConnection, str]:
    parts = urlsplit(url)
    host = parts.hostname
    if parts.scheme not in ("http", "https") or not host:
        raise ArtifactError(f"{_shown(url)}: only http(s) sources are fetched")
    port = parts.port or _default_port(parts.scheme)
    conn: http.client.HTTPConnection
    if parts.scheme == "https":
        conn = http.client.HTTPSConnection(
            host, port, timeout=cfg.connect_s, context=ssl.create_default_context()
        )
    else:
        conn = http.client.HTTPConnection(host, port, timeout=cfg.connect_s)
    conn.connect()
    if conn.sock is not None:
        conn.sock.settimeout(cfg.read_s)  # one bound for the connection, another for every later wait
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return conn, target


def _shown(url: str) -> str:
    """The URL without query or credentials: a signed CDN link must not reach a log."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}{parts.path}"


def _open(
    url: str, token: str | None, start: int, cfg: DownloadSettings
) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
    """GET with redirects. The token is sent only while the request stays on the first request's origin."""
    first, current = url, url
    for _ in range(MAX_REDIRECTS + 1):
        conn, target = _connect(current, cfg)
        headers = {"Accept-Encoding": "identity", "User-Agent": "image-curation-pipeline"}
        if start > 0:
            headers["Range"] = f"bytes={start}-"
        if token is not None and _same_origin(first, current):
            headers["Authorization"] = f"Bearer {token}"
        try:
            conn.request("GET", target, headers=headers)
            response = conn.getresponse()
        except BaseException:
            conn.close()
            raise
        if response.status not in REDIRECT_STATUS:
            return conn, response
        location = response.getheader("Location")
        response.read()
        conn.close()
        if not location:
            raise ArtifactError(f"{_shown(first)}: a redirect without a location")
        nxt = urljoin(current, location)
        if urlsplit(current).scheme == "https" and urlsplit(nxt).scheme != "https":
            raise ArtifactError(
                f"{_shown(first)}: a redirect from https to {urlsplit(nxt).scheme or 'a bare path'} is refused"
            )
        current = nxt
    raise ArtifactError(f"{_shown(first)}: more than {MAX_REDIRECTS} redirects")


def _refuse_status(status: int, url: str, sent_token: bool) -> ArtifactError:
    shown = _shown(url)
    if status in (401, 403):
        hint = (
            "the token was sent and the hub still refused it: it lacks access to this model"
            if sent_token
            else "a gated or private model needs a token (model_store.download.token_key_file)"
        )
        return ArtifactError(f"{shown}: HTTP {status}: {hint}")
    if status == 404:
        return ArtifactError(f"{shown}: HTTP 404: nothing at the pinned repository, revision and file name")
    return ArtifactError(f"{shown}: unexpected HTTP {status}")


def _sha256_of_part(path: Path, upto: int) -> Any:
    digest = hashlib.sha256()
    remaining = upto
    with open(path, "rb") as handle:
        while remaining > 0 and (block := handle.read(min(HASH_BLOCK, remaining))):
            digest.update(block)
            remaining -= len(block)
    return digest


def _transfer(
    url: str,
    token: str | None,
    entry: ArtifactFile,
    part: Path,
    cfg: DownloadSettings,
    beat: Callable[[], None],
) -> tuple[int, int]:
    """One attempt: resume `part` if it has bytes, receive the rest, verify. Returns (bytes received, resumed from).
    Raises `_Retry` for a failure that the partial file survives, `ArtifactError` for everything else."""
    try:
        start = part.stat().st_size
    except FileNotFoundError:
        start = 0
    if start > entry.size_bytes:
        part.unlink(missing_ok=True)
        start = 0
    resumed_from = start
    try:
        conn, response = _open(url, token, start, cfg)
    except ArtifactError:
        raise
    except (OSError, http.client.HTTPException) as exc:
        raise _Retry(f"{exc.__class__.__name__}") from exc
    try:
        status = response.status
        if status in RETRY_STATUS:
            raise _Retry(f"HTTP {status}")
        if status == 416:
            if start == entry.size_bytes:
                pass  # the whole file is already there: only the verification below remains
            else:
                part.unlink(missing_ok=True)
                raise _Retry("HTTP 416 for a partial file: restarting from zero")
        elif status == 206:
            match = _CONTENT_RANGE.fullmatch(response.getheader("Content-Range") or "")
            if (
                match is None
                or int(match.group(1)) != start
                or match.group(3) not in ("*", str(entry.size_bytes))
            ):
                raise ArtifactError(
                    f"{_shown(url)}: the server answered a range that is not the one asked for"
                )
        elif status == 200:
            if start > 0:  # the server ignored the range: begin again
                part.unlink(missing_ok=True)
                start = 0
        else:
            raise _refuse_status(status, url, token is not None)
        announced = response.getheader("Content-Length")
        if status != 416 and announced is not None and announced.isdigit():
            if int(announced) != entry.size_bytes - start:
                raise ArtifactError(
                    f"{_shown(url)}: the server announces {announced} bytes, the registry's size leaves {entry.size_bytes - start}"
                )
        digest = _sha256_of_part(part, start) if start > 0 else hashlib.sha256()
        received = 0
        total = start
        if status != 416:
            with open(part, "ab" if start > 0 else "wb") as out:
                while True:
                    try:
                        block = response.read(cfg.block_bytes)
                    except (OSError, http.client.HTTPException) as exc:
                        raise _Retry(f"{exc.__class__.__name__} while reading") from exc
                    if not block:
                        break
                    total += len(block)
                    if total > entry.size_bytes:
                        out.close()
                        part.unlink(missing_ok=True)
                        raise ArtifactError(
                            f"{_shown(url)}: more bytes than the registry's size ({entry.size_bytes})"
                        )
                    out.write(block)
                    digest.update(block)
                    received += len(block)
                    beat()
        if total < entry.size_bytes:
            raise _Retry(f"the body ended after {total} of {entry.size_bytes} bytes")
        if digest.hexdigest() != entry.sha256:
            part.unlink(missing_ok=True)
            raise ArtifactError(
                f"{_shown(url)}: the downloaded bytes do not match the registry's SHA-256 (the file was discarded, never installed)"
            )
        return received, resumed_from
    finally:
        conn.close()


def _try_claim(path: Path) -> str | None:
    token = secrets.token_hex(8)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return None
    try:
        os.write(fd, token.encode("ascii"))
    finally:
        os.close(fd)
    return token


def _release_claim(path: Path, token: str) -> None:
    try:
        if path.read_text(encoding="ascii") == token:
            path.unlink()
    except OSError:
        pass  # taken over or already gone: the owner's file is not ours any more


def _touch(*paths: Path) -> None:
    for path in paths:
        try:
            os.utime(path, None)
        except OSError:
            pass


def _adopt_dead_part(
    dest: Path, mine: Path, entry: ArtifactFile, cfg: DownloadSettings, wall: Callable[[], float]
) -> None:
    """Rename the largest partial file of a dead owner (untouched for `claim.stale_s`) to our own part name."""
    candidates: list[tuple[int, Path]] = []
    for path in dest.parent.glob(f"{dest.name}{PART_INFIX}*"):
        if path == mine:
            continue
        try:
            info = path.stat()
        except OSError:
            continue
        if wall() - info.st_mtime > cfg.claim_stale_s:
            candidates.append((info.st_size, path))
    for size, path in sorted(candidates, key=lambda item: -item[0]):
        if size <= entry.size_bytes and not mine.exists():
            try:
                os.rename(path, mine)
                continue
            except OSError:
                pass
        try:
            path.unlink()  # a second dead part, or one that is too large: no use to anybody
        except OSError:
            pass


def fetch_file(
    spec: ModelSpec,
    entry: ArtifactFile,
    dest: Path,
    cfg: DownloadSettings,
    token: str | None,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    wall: Callable[[], float] = time.time,
) -> FetchResult:
    """Make `dest` exist and match the registry. A matching file is left alone; a wrong one is refused."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    claim = dest.with_name(dest.name + CLAIM_SUFFIX)
    started = clock()
    deadline = started + cfg.claim_wait_timeout_s
    while True:
        problem = inspect_file(spec.model_id, entry, dest, deep=True)
        if problem is None:
            return FetchResult(dest, "present", waited_s=clock() - started)
        if problem.kind != "missing":
            raise ArtifactError(
                f"{problem.line()}; the file is never overwritten, remove it to download again"
            )
        owner = _try_claim(claim)
        if owner is not None:
            try:
                if (
                    inspect_file(spec.model_id, entry, dest, deep=True) is None
                ):  # another process just finished
                    return FetchResult(dest, "present", waited_s=clock() - started)
                return _download(spec, entry, dest, claim, owner, token, cfg, sleep, clock, wall, started)
            finally:
                _release_claim(claim, owner)
        try:
            age = wall() - claim.stat().st_mtime
        except FileNotFoundError:
            continue  # released between our two looks
        if age > cfg.claim_stale_s:
            LOG.warning("taking over a stale claim of %s (untouched for %.0f s)", dest.name, age)
            try:
                claim.unlink()
            except OSError:
                pass
            continue
        if clock() > deadline:
            raise ArtifactError(
                f"models.{spec.model_id}.files[{entry.path!r}]: another process has been downloading it for more than "
                f"{cfg.claim_wait_timeout_s:g} s (model_store.download.claim.wait_timeout_s)"
            )
        sleep(cfg.claim_poll_s)


def _download(
    spec: ModelSpec,
    entry: ArtifactFile,
    dest: Path,
    claim: Path,
    owner: str,
    token: str | None,
    cfg: DownloadSettings,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    wall: Callable[[], float],
    started: float,
) -> FetchResult:
    url, hub = source_url(
        spec, entry, cfg.hub_endpoint
    )  # refuses an unpinned source before any byte is asked for
    token = token if hub else None  # the token goes to the hub only, never to a pinned file URL
    mine = dest.with_name(f"{dest.name}{PART_INFIX}{owner}")
    _adopt_dead_part(dest, mine, entry, cfg, wall)
    last_beat = [clock()]

    def beat() -> None:
        now = clock()
        if now - last_beat[0] >= cfg.claim_stale_s / HEARTBEAT_FRACTION:
            last_beat[0] = now
            _touch(claim, mine)

    attempt = 0
    while True:
        try:
            received, resumed = _transfer(url, token, entry, mine, cfg, beat)
            break
        except _Retry as exc:
            attempt += 1
            if attempt > cfg.retries:
                raise ArtifactError(
                    f"{_shown(url)}: failed after {cfg.retries + 1} attempts ({exc}); the partial file is kept for a resume"
                ) from None
            LOG.warning("download of %s: %s; attempt %d of %d", dest.name, exc, attempt + 1, cfg.retries + 1)
            sleep(cfg.backoff_s * 2 ** (attempt - 1))
            _touch(claim, mine)
    try:
        os.replace(mine, dest)  # the one atomic step: from here on the file is the verified one
    except OSError:
        if inspect_file(spec.model_id, entry, dest, deep=True) is not None:
            raise
        mine.unlink(missing_ok=True)  # another owner installed the same verified bytes first
    return FetchResult(dest, "downloaded", received, resumed, clock() - started)
