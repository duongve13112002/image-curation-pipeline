"""Fetching ONE pinned model file (decision 122, docs/model-storage.md).

Standard library only (`http.client`), no model library: the libraries stay offline. The rules, each tested against a
loopback fake hub (`tests/gpu_pass/fake_hub.py`):

- the source is the registry's: `{hub_endpoint}/{repository}/resolve/{revision}/{file}` for a Hugging Face model (the
  revision must be a full commit hash, a branch name is not a pin) or the pinned file URL; nothing else is ever asked;
- the Hugging Face token goes only to the host of the first request, only over https (or to a loopback host), and is
  dropped on a redirect to another host (the hub's CDN), as `huggingface_hub` does
  ([N133](../../../docs/note/N133-hub-file-download-protocol.md)); a scheme downgrade is refused;
- bytes go to `<file>.part-<token>`. Before the part gets its final name its size and SHA-256 are read back FROM DISK
  and must equal the registry's, and after the rename the installed file is checked again: the installed bytes are the
  bytes that were hashed, not the stream that was received. A file that fails is deleted, never installed; a file
  that is already there is never downloaded again and never overwritten;
- several processes or machines (decision 92): correctness never depends on a lock, because only a file that passed
  the disk check is installed. A `<file>.claim` (created with `O_EXCL`, holding the owner's token) only avoids
  duplicate work. The owner refreshes the claim and its part from a heartbeat THREAD for the whole of its work
  (connect, reads, backoff, hashing), so a slow live transfer stays fresh; a claim not refreshed for `claim.stale_s`
  belongs to a dead owner. A waiter takes it over by renaming it to a name only it knows and checking the renamed
  file (never "check the path, then delete the path"), and adopts only the part that the taken-over claim names
  (`<file>.part-<token in that claim>`), resuming it with an HTTP `Range` request. At worst two owners download the
  same bytes;
- the token is read only here, from the key file the profile names, and never appears in a message or log line."""

from __future__ import annotations

import http.client
import logging
import os
import re
import secrets
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

from curation import fspath, teardown
from curation.profile.paths import secret_may_travel

from .artifacts import inspect_file, sha256_of_open_file
from .errors import ArtifactError
from .settings import ArtifactFile, DownloadSettings, ModelSpec

LOG = logging.getLogger("curation.gpu_pass.modelstore")
PART_INFIX = ".part-"  # protocol-bound: `<file>.part-<owner token>`
CLAIM_SUFFIX = ".claim"  # protocol-bound: `<file>.claim`
SEIZED_INFIX = ".seized-"  # protocol-bound: a claim renamed to a name only the seizing process knows
MAX_REDIRECTS = 8  # protocol-bound: a bound on redirect chains
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})  # protocol-bound: HTTP statuses that say "try again"
REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})  # protocol-bound
HEARTBEAT_FRACTION = 4  # safety-bound: the heartbeat period is `claim.stale_s` over this, so a waiter sees at least 3 missed beats
_REPO_ID = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*"
)  # protocol-bound: `owner/name`
_COMMIT = re.compile(r"[0-9a-f]{40}")  # protocol-bound: a Hugging Face commit hash
_OWNER_TOKEN = re.compile(
    r"[0-9a-f]{16}"
)  # protocol-bound: the shape of `secrets.token_hex(8)`, checked before a
# token read from a claim file is used to build a path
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
    """GET with redirects. The token is sent only while the request stays on the first request's origin, and only
    where a secret may travel (https, or a loopback host)."""
    first, current = url, url
    for _ in range(MAX_REDIRECTS + 1):
        conn, target = _connect(current, cfg)
        headers = {"Accept-Encoding": "identity", "User-Agent": "image-curation-pipeline"}
        if start > 0:
            headers["Range"] = f"bytes={start}-"
        if token is not None and _same_origin(first, current) and secret_may_travel(current):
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


def _transfer(
    url: str, token: str | None, entry: ArtifactFile, part: Path, cfg: DownloadSettings
) -> tuple[int, int]:
    """One attempt: resume `part` if it has bytes, receive the rest. Returns (bytes received, resumed from). The
    bytes are verified by the caller, from disk. Raises `_Retry` for a failure that the partial file survives,
    `ArtifactError` for everything else."""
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
                pass  # the whole file is already there: only the verification of the caller remains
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
                    received += len(block)
        if total < entry.size_bytes:
            raise _Retry(f"the body ended after {total} of {entry.size_bytes} bytes")
        return received, resumed_from
    finally:
        conn.close()


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="ascii")
    except (OSError, UnicodeError):
        return None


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


def _seize(claim: Path) -> Path | None:
    """Move the claim to a name only this process knows. On POSIX the rename is atomic, so of several processes that
    act on the same path one gets the file and the others get None. Windows can report success to two renames that
    started together (the second one moves the already moved file by handle): the check that the target still exists
    lets the loser back off, but a window remains, which is harmless because a claim only avoids duplicate work;
    exclusive ownership of a download is decided by `_try_claim` (`O_EXCL`), never by a seize. What was seized is
    looked at AFTER the move, never assumed from an earlier look at the path."""
    target = claim.with_name(f"{claim.name}{SEIZED_INFIX}{secrets.token_hex(8)}")
    try:
        os.rename(claim, target)
    except OSError:  # gone already, or (Windows) open in another process this instant: not ours to act on
        return None
    return target if target.exists() else None


def _put_back(seized: Path, claim: Path) -> None:
    """Return a claim that turned out to be somebody else's live one. `os.link` fails when a newer claim exists, so
    it never replaces one. If linking or the identity check fails, preserve the seized name as well. A seized file
    that is already gone was moved on by another seizer: there is nothing to put back and nothing to report."""
    if not seized.exists():
        return
    try:
        os.link(seized, claim)
        if not os.path.samefile(seized, claim):
            LOG.warning("a live claim changed during restoration: %s", claim.name)
            return
        seized.unlink()
    except OSError:
        LOG.warning("a live claim of another owner could not be put back: %s", claim.name)


def _release_claim(claim: Path, token: str, poll_s: float, sleep: Callable[[float], None]) -> None:
    """Remove our own claim. Seize first, then compare the token of what was seized: a slow owner never removes a
    newer owner's claim. A claim that is still there but could not be seized is being looked at by a taker right now
    (it is put back a moment later): one more try after `poll_s`, so that our claim is not left behind."""
    seized = _seize(claim)
    if seized is None and claim.exists():
        sleep(poll_s)
        seized = _seize(claim)
    if seized is None:
        return
    if _read_text(seized) == token:
        try:
            seized.unlink()
        except OSError:
            pass
    else:
        _put_back(seized, claim)


def _take_over_if_stale(
    claim: Path, cfg: DownloadSettings, wall: Callable[[], float]
) -> tuple[bool, str | None]:
    """Take over a claim that nobody has refreshed for `claim.stale_s`. Returns (taken, token of the dead owner or
    None). The age is judged on the SEIZED file: if another waiter already replaced the claim with a fresh one, that
    fresh claim is put back and nothing is taken."""
    seized = _seize(claim)
    if seized is None:
        return False, None
    try:
        age = wall() - seized.stat().st_mtime
    except OSError:  # moved on by another seizer (Windows): it is theirs to judge, not ours
        return False, None
    text = _read_text(seized)
    if age > cfg.claim_stale_s:
        LOG.warning(
            "taking over a stale claim of %s (untouched for %.0f s)", claim.name[: -len(CLAIM_SUFFIX)], age
        )
        try:
            seized.unlink()
        except OSError:
            pass
        return True, text if text is not None and _OWNER_TOKEN.fullmatch(text) else None
    _put_back(seized, claim)
    return False, None


def _touch(*paths: Path) -> None:
    for path in paths:
        try:
            os.utime(path, None)
        except OSError:
            pass


class _Heartbeat:
    """Refreshes the owner's claim and part every `period` seconds from a daemon thread until the `with` block ends.
    It does not wait for data, so a slow live transfer, a backoff and the hashing all stay fresh; liveness means "the
    owner process is running". The claim is touched only while it still holds our token."""

    def __init__(self, claim: Path, part: Path, token: str, period: float) -> None:
        self._claim, self._part, self._token, self._period = claim, part, token, period
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="model-fetch-heartbeat", daemon=True)

    def __enter__(self) -> _Heartbeat:
        self._thread.start()
        return self

    def __exit__(self, kind: object, value: BaseException | None, tb: object) -> None:
        self._stop.set()
        # a stalled mount can hold the touch: the join is bounded by the command clock (T-HANG G5)
        teardown.exit_settled(
            value, lambda: teardown.join_in_command(self._thread, "model fetch", "claim heartbeat")
        )

    def _run(self) -> None:
        while not self._stop.wait(self._period):
            if _read_text(self._claim) == self._token:
                _touch(self._claim)
            _touch(self._part)


def _adopt_dead_part(dest: Path, mine: Path, entry: ArtifactFile, dead_token: str | None) -> None:
    """Move the part named by the claim we took over (`<file>.part-<its token>`) to our own part name. Nothing else
    is adopted: a part that no taken-over claim names may belong to a live owner."""
    if dead_token is None or not _OWNER_TOKEN.fullmatch(dead_token):
        return
    dead = dest.with_name(f"{dest.name}{PART_INFIX}{dead_token}")
    try:
        size = dead.stat().st_size
    except OSError:
        return
    if size <= entry.size_bytes:
        try:
            if os.name == "nt":
                os.rename(dead, mine)
            else:
                os.link(dead, mine)
                try:
                    same = os.path.samefile(dead, mine)
                except OSError as exc:
                    raise ArtifactError(f"the adopted download part changed: {mine}") from exc
                if not same:
                    raise ArtifactError(f"the adopted download part changed: {mine}")
                dead.unlink()
            return
        except FileExistsError as exc:
            raise ArtifactError(f"the download part already exists: {mine}") from exc
        except OSError:
            return  # preserve the old part when adoption is unsupported
    try:
        dead.unlink()  # too large, or not renamable: no use to anybody
    except OSError:
        pass


def _sweep_dead_parts(dest: Path, cfg: DownloadSettings, wall: Callable[[], float]) -> None:
    """After an install: remove part files of this file that nobody has refreshed for `claim.stale_s` (a part is
    refreshed by its live owner every `stale_s / HEARTBEAT_FRACTION`). The installed file is already verified, so a
    wrong guess can cost only a re-download by an owner that was frozen for that long."""
    for path in dest.parent.glob(f"{dest.name}{PART_INFIX}*"):
        try:
            if wall() - path.stat().st_mtime > cfg.claim_stale_s:
                path.unlink()
        except OSError:
            continue


def _verify_part(path: Path, entry: ArtifactFile) -> str | None:
    """What is wrong with the bytes ON DISK of `path` (read back through one open handle: its size, then its
    SHA-256), or None."""
    try:
        with open(path, "rb") as handle:
            digest, count = sha256_of_open_file(handle)
    except OSError as exc:
        return f"the part file cannot be read back ({exc.__class__.__name__})"
    if count != entry.size_bytes:
        return f"the part file holds {count} bytes, the registry says {entry.size_bytes}"
    if digest != entry.sha256:
        return "the part file's SHA-256 differs from the registry's value"
    return None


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
    dead_token: str | None = None  # the owner token of a claim this call took over, naming the part to adopt
    while True:
        problem = inspect_file(spec.model_id, entry, dest, deep=True)
        if problem is None:
            return FetchResult(dest, "present", waited_s=clock() - started)
        # `unreadable` is not final while another owner may be installing the file: on Windows a reader that meets the
        # `os.replace` of the owner's part gets `PermissionError` for a moment (T-FUP-C, the flaky same-file test). Only
        # the claim decides who may judge: the holder of the claim sees the file alone, and an unreadable file it still
        # sees then is refused; a waiter does what it does for a missing file and looks again after one poll.
        if problem.kind not in ("missing", "unreadable"):
            raise ArtifactError(
                f"{problem.line()}; the file is never overwritten, remove it to download again"
            )
        owner = _try_claim(claim)
        if owner is not None:
            try:
                alone = inspect_file(spec.model_id, entry, dest, deep=True)
                if alone is None:  # another process just finished
                    return FetchResult(dest, "present", waited_s=clock() - started)
                if alone.kind != "missing":
                    raise ArtifactError(
                        f"{alone.line()}; the file is never overwritten, remove it to download again"
                    )
                return _download(
                    spec, entry, dest, claim, owner, token, cfg, sleep, clock, wall, started, dead_token
                )
            finally:
                _release_claim(claim, owner, cfg.claim_poll_s, sleep)
        age: float | None
        try:
            age = wall() - claim.stat().st_mtime
        except FileNotFoundError:
            age = None  # released between our two looks: look again after one poll
        if age is not None and age > cfg.claim_stale_s:
            taken, found = _take_over_if_stale(claim, cfg, wall)
            if taken:  # the claim is gone: claim it ourselves on the next turn
                dead_token = found or dead_token
                continue
        # Every other path ends here: a claim that is fresh, vanished, or stale but could not be seized (a handle held
        # open on Windows, a read-only mount) must still reach the deadline, and a waiting turn must sleep.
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
    dead_token: str | None,
) -> FetchResult:
    url, hub = source_url(
        spec, entry, cfg.hub_endpoint
    )  # refuses an unpinned source before any byte is asked for
    token = token if hub else None  # the token goes to the hub only, never to a pinned file URL
    if token is not None and not secret_may_travel(url):
        raise ArtifactError(
            f"{_shown(url)}: the hub token is never sent over plain http (use an https hub_endpoint, or no token_key_file)"
        )
    mine = dest.with_name(f"{dest.name}{PART_INFIX}{owner}")
    with _Heartbeat(claim, mine, owner, cfg.claim_stale_s / HEARTBEAT_FRACTION):
        _adopt_dead_part(dest, mine, entry, dead_token)
        attempt = 0
        while True:
            try:
                received, resumed = _transfer(url, token, entry, mine, cfg)
                break
            except _Retry as exc:
                attempt += 1
                if attempt > cfg.retries:
                    raise ArtifactError(
                        f"{_shown(url)}: failed after {cfg.retries + 1} attempts ({exc}); the partial file is kept for a resume"
                    ) from None
                LOG.warning(
                    "download of %s: %s; attempt %d of %d", dest.name, exc, attempt + 1, cfg.retries + 1
                )
                sleep(cfg.backoff_s * 2 ** (attempt - 1))
        wrong = _verify_part(mine, entry)  # from disk: what is checked is what gets installed
        if wrong is not None:
            mine.unlink(missing_ok=True)
            if inspect_file(spec.model_id, entry, dest, deep=True) is None:
                # our part was swept or changed under us (a frozen owner), but another owner has installed the
                # verified file meanwhile: the goal of this call is met
                return FetchResult(dest, "present", waited_s=clock() - started)
            raise ArtifactError(f"{_shown(url)}: {wrong} (the file was discarded, never installed)")
        _install(spec, entry, mine, dest)
    _sweep_dead_parts(dest, cfg, wall)
    return FetchResult(dest, "downloaded", received, resumed, clock() - started)


def _install(spec: ModelSpec, entry: ArtifactFile, mine: Path, dest: Path) -> None:
    """The one atomic step, then a second check of the installed file."""
    try:
        if os.name == "nt":
            os.rename(mine, dest)
        else:
            os.link(mine, dest)
            if not os.path.samefile(mine, dest):
                raise OSError("published destination changed")
            mine.unlink()
    except OSError as exc:
        # our part vanished (an adopter took it) or the destination is busy: fine only if a verified file is there
        if inspect_file(spec.model_id, entry, dest, deep=True) is None:
            mine.unlink(missing_ok=True)
            return
        raise ArtifactError(
            f"models.{spec.model_id}.files[{entry.path!r}]: the verified part could not be installed ({exc.__class__.__name__})"
        ) from exc
    problem = inspect_file(spec.model_id, entry, dest, deep=True)
    if problem is not None:
        raise ArtifactError(
            f"{problem.line()}: the destination changed after publication; it was left untouched"
        )
