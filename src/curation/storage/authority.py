"""Write-ahead admission records under the backend root. Each claimant only removes its own unique key."""

from __future__ import annotations

import hashlib
import json
import math
import mmap
import os
import re
import socket
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from curation import cancel, fspath

from .base import StorageBackend, write_bytes
from .errors import CommitError, ObjectNotFound
from .keys import ATTEMPT_ID
from .pool import borrow, check_publication
from .posix import PosixBackend
from .state import MAX_STATE_BYTES

DIRECTORY = "registry/custody"
REVOKED = "registry/custody-revoked"  # one exclusive marker per recovered claim: the fencing record
HOST_ID = re.compile(r"[0-9a-f]{64}")
BOOT_ID_MAX = 128  # protocol-bound: longest boot identity a claim may record
GATE_HEADER_BYTES = 5  # protocol-bound: fence byte and uint32 holder PID
GATE_TOKEN_BYTES = 16  # protocol-bound: UUID bytes


def new_gate_record() -> bytes:
    return bytes(1) + os.getpid().to_bytes(4, "little") + uuid.uuid4().bytes


def _read(name: str, reader: Callable[[], str]) -> str:
    """Host identity inputs fail closed: a guessed or partial identity could make two hosts look alike, and the
    recovery rules compare identities, so an unreadable input refuses the data root with the input named."""
    try:
        return reader()
    except (OSError, UnicodeError) as exc:
        raise CommitError(
            f"cannot read {name} ({exc}); writer custody needs a stable host identity, data root refused"
        ) from exc


def _text(path: str) -> str:
    return Path(path).read_text("ascii")


def _pid_namespace() -> str:
    return _read("/proc/self/ns/pid", lambda: os.readlink("/proc/self/ns/pid"))


def _machine_id() -> str:
    """The Linux machine id (`/etc/machine-id`, else the D-Bus copy), or "" when neither is readable. Without
    it two machines with the same hostname in the root PID namespace share one host identity, so a reboot
    of one would look like a prior boot of the other: a deployment must keep a machine id on shared stores."""
    for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            found = _text(path).strip()
        except (OSError, UnicodeError):
            continue
        if found:
            return found
    return ""


def _linux_identity() -> str:
    """Hostname, PID namespace (a container has its own PIDs) and the machine id when readable."""
    parts = [socket.gethostname(), _pid_namespace()]
    machine = _machine_id()
    if machine:
        parts.append(machine)
    return "\n".join(parts)


def _node() -> str:
    if sys.platform == "win32":
        identity = _read("the MachineGuid registry value", _machine_guid)
    else:
        identity = _read("/proc/sys/kernel/random/boot_id", lambda: _text("/proc/sys/kernel/random/boot_id"))
        identity += _pid_namespace()
    return hashlib.sha256(identity.encode()).hexdigest()


def _host() -> str:
    """Host identity without the boot: a PID is comparable only between processes that share it. Linux folds in
    the hostname, the PID namespace and the machine id; Windows uses the machine GUID. The digest format is
    unchanged (64 hex), so a claim written before this input set looks foreign and waits for the lease."""
    if sys.platform == "win32":
        identity = _read("the MachineGuid registry value", _machine_guid)
    else:
        identity = _linux_identity()
    return hashlib.sha256(("host\n" + identity).encode()).hexdigest()


def _boot() -> str:
    """Identity of the current boot, or "" when the platform offers none (recovery then needs a dead PID or the
    lease). Linux: the kernel boot id. Windows: the Prefetch `BootId` counter (read on the dev machine, not a
    documented contract), so an unreadable value gives "" and never a guess."""
    if sys.platform == "win32":
        import winreg

        path = r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management\PrefetchParameters"
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
                return str(winreg.QueryValueEx(key, "BootId")[0])
        except (OSError, UnicodeError):
            return ""
    try:
        return _text("/proc/sys/kernel/random/boot_id").strip()
    except (OSError, UnicodeError):
        return ""


if sys.platform == "win32":
    import _winapi
    import winreg

    def _machine_guid() -> str:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
            return str(winreg.QueryValueEx(key, "MachineGuid")[0])

    def _gone(pid: int) -> bool:
        if not 0 < pid < 2**32:
            return False
        try:
            handle = _winapi.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE, wait only
        except OSError as exc:
            # Only ERROR_INVALID_PARAMETER confirms absence. Access denied (5) leaves custody in place.
            return exc.winerror == 87
        try:
            return _winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_OBJECT_0
        finally:
            _winapi.CloseHandle(handle)

else:

    def _gone(pid: int) -> bool:
        if pid <= 0:
            return False
        try:
            os.getpgid(pid)  # POSIX query only, sends no signal
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        return False


@dataclass(frozen=True)
class Claim:
    node: str
    pid: int
    session: str
    kind: str
    target: str
    attempt: str
    gate: str
    deadline: float
    turn: int = 0
    version: str = "2"
    fence_root: str = ""
    gate_holder: int = 0
    gate_token: str = ""
    # Version 4 (F-068): the owner's host and boot, the creation wall time (the lease counts from it) and the
    # fencing epoch issued with the claim. Versions 1-3 carry none of it and stay legacy.
    host: str = ""
    boot: str = ""
    created: float = 0.0
    epoch: int = 0

    def encode(self) -> bytes:
        fields: tuple[str, ...] = (
            self.version,
            self.node,
            str(self.pid),
            self.session,
            self.kind,
            self.target,
            self.attempt,
            self.gate,
            repr(self.deadline),
            str(self.turn),
        )
        if self.version in ("3", "4"):
            fields += (json.dumps(self.fence_root), str(self.gate_holder), self.gate_token)
        if self.version == "4":
            fields += (self.host, self.boot, repr(self.created), str(self.epoch))
        return "\n".join(fields).encode()

    @classmethod
    def decode(cls, raw: bytes) -> Claim:
        try:
            fields = raw.decode().split("\n")
            version, node, pid, session, kind, target, attempt, gate, limit, ticket = fields[:10]
            if len(fields) != {"1": 10, "2": 10, "3": 13, "4": 17}.get(version):
                raise ValueError
            gated = version in ("3", "4")
            fence_root = json.loads(fields[10]) if gated else ""
            holder = int(fields[11]) if gated else 0
            token = fields[12] if gated else ""
            host, boot = (fields[13], fields[14]) if version == "4" else ("", "")
            created, epoch = (float(fields[15]), int(fields[16])) if version == "4" else (0.0, 0)
            number = int(pid)
            deadline, turn = float(limit), int(ticket)
            if (
                not math.isfinite(deadline)
                or deadline < 0
                or turn < 0
                or not ATTEMPT_ID.fullmatch(gate)
                or not isinstance(fence_root, str)
                or (
                    version == "4"
                    and (
                        not HOST_ID.fullmatch(host)
                        or len(boot) > BOOT_ID_MAX
                        or not math.isfinite(created)
                        or created <= 0
                        or epoch < 1
                    )
                )
                or (
                    gated
                    and (
                        "\x00" in fence_root
                        or not Path(fence_root).is_absolute()
                        or Path(fence_root).name != "writer-fences"
                        or not 0 < holder < 2**32
                        or not ATTEMPT_ID.fullmatch(token)
                    )
                )
                or not 0 < number < 2**32
                or not ATTEMPT_ID.fullmatch(session)
                or kind not in ("worker", "prepare", "publish", "sweep")
                or not target
                or not attempt
            ):
                raise ValueError
        except (ValueError, UnicodeError):
            raise CommitError("invalid writer custody record; data root admission refused") from None
        return cls(
            node,
            number,
            session,
            kind,
            target,
            attempt,
            gate,
            deadline,
            turn,
            version,
            fence_root,
            holder,
            token,
            host,
            boot,
            created,
            epoch,
        )


def fence_directory(scratch: Path) -> Path:
    base = fspath.resolve(scratch)
    folder = fspath.resolve(base / "writer-fences")
    if folder.parent != base:
        raise CommitError("writer fence directory escapes the configured scratch root")
    return folder


class CustodyRegistry:
    """Admission inspects durable claims without opening a writer gate."""

    def __init__(
        self, backend: StorageBackend, session: str, project: Path, scratch: Path, *, lease: float
    ) -> None:
        if isinstance(lease, bool) or not isinstance(lease, (int, float)) or not 0 < lease < math.inf:
            raise CommitError(
                f"writer claim lease must be a positive finite number of seconds, got {lease!r}"
            )
        self.backend = backend
        self.session = session
        self.node = _node()
        self.host = _host()
        self.boot = _boot()
        self.lease = float(lease)
        self.project = fspath.resolve(project)
        self.folder = fence_directory(scratch)

    def _recoverable(self, row: Claim) -> bool:
        """Proven owner death, or the profile lease measured from the recorded creation time. A live owner on
        this host and a boot known and equal on both sides is never recoverable, whatever the lease says."""
        recoverable_dead = self.backend.name == "posix" or row.kind == "worker"
        if row.version != "4":
            # Legacy claims record no host, boot or creation time: only this node's dead PID proves anything.
            return row.node == self.node and _gone(row.pid) and recoverable_dead
        if row.host == self.host:
            known = bool(row.boot) and bool(self.boot)
            if (known and row.boot != self.boot) or _gone(row.pid):
                return recoverable_dead or self._expired(row)
            # A live PID proves the owner only when both boots are known and equal. With a boot unknown on either
            # side the number may belong to another process after an unseen reboot, so only the lease frees it.
            return False if known else self._expired(row)
        return self._expired(row)

    def _expired(self, row: Claim) -> bool:
        return time.time() - row.created >= self.lease

    def _floor(self) -> int:
        """The highest fencing epoch on record (live claims and recovery markers); the next token is one above.
        Only record names count (T-WINERR5): a retired claim (`retire_record`'s `<id>.<hex>.tmp`) is released, and on
        Windows it stays listed but delete-pending while any other handle is open, so opening it fails with
        ERROR_ACCESS_DENIED beyond any retry budget; a writer's temporary is not published yet."""
        highest = 0
        for page in self.backend.list_pages(DIRECTORY):
            for info in page.items:
                if not ATTEMPT_ID.fullmatch(info.key.removeprefix(DIRECTORY + "/")):
                    continue
                try:
                    highest = max(highest, Claim.decode(self.backend.read(info.key)).epoch)
                except (CommitError, ObjectNotFound):
                    continue
        for page in self.backend.list_pages(REVOKED):
            for info in page.items:
                if not ATTEMPT_ID.fullmatch(info.key.removeprefix(REVOKED + "/")):
                    continue  # `create_exclusive`'s temporary, unlinked (delete-pending) once published or lost
                try:
                    highest = max(highest, int(self.backend.read(info.key).split(b"\n", 1)[0]))
                except (ValueError, ObjectNotFound):
                    continue
        return highest

    def recover(self, key: str, row: Claim) -> bool:
        """Revoke and remove a recoverable claim; True when this call won the revocation. The marker is an
        exclusive create where the backend has one, so of two concurrent recoverers exactly one wins; both
        then remove the claim, which is idempotent. Without the primitive (object store) both may win: the
        residual is that two recoverers each carry a distinct, later epoch, and each still fences the old owner."""
        marker = f"{REVOKED}/{key.removeprefix(DIRECTORY + '/')}"
        payload = "\n".join(
            (
                str(self._floor() + 1),
                self.session,
                self.host,
                str(os.getpid()),
                repr(time.time()),
                str(row.epoch),
            )
        ).encode()
        create = getattr(self.backend, "create_exclusive", None)
        if create is not None:
            try:
                won = bool(create(marker, payload))
            except OSError as exc:  # e.g. a filesystem that refuses hard links: fail closed, never fall back
                raise CommitError(
                    f"cannot recover writer claim {key}: the exclusive revocation marker could not be created "
                    f"({exc}); once all writers have stopped, manually remove this claim before retrying"
                ) from exc
        else:
            write_bytes(self.backend, marker, payload)
            won = True
        self._release(key)
        return won

    def _release(self, key: str) -> None:
        if os.name == "nt" and isinstance(self.backend, PosixBackend):
            self.backend.retire_record(key)
        else:
            self.backend.delete(key)

    def _unsettled(self, key: str, row: Claim) -> CommitError:
        if row.version == "4" and row.host != self.host:
            return CommitError(
                f"unsettled writer claim {key} of another host (pid {row.pid}, {row.kind} {row.target}); "
                f"recoverable once {self.lease:g} s have passed since its creation; data root refused"
            )
        if row.node != self.node and row.version in ("1", "2", "3"):
            return CommitError(
                f"unsettled legacy writer claim {key} has no verifiable host or creation time; "
                "confirm all writers and pending operations have stopped, then manually remove this claim before retrying"
            )
        return CommitError(
            f"unsettled writer pid {row.pid}, {row.kind} {row.target} ({key}); data root refused: wait for "
            f"that process to exit, or once you have confirmed it has stopped, manually remove claim {key}"
        )

    def _healthy(self, row: Claim) -> bool:
        if row.node != self.node or _gone(row.pid) or (row.deadline and time.monotonic() >= row.deadline):
            return False
        base = self.folder
        if row.version in ("3", "4"):
            try:
                base = fspath.resolve(Path(row.fence_root))
            except (OSError, ValueError, RuntimeError):
                return False
            if base != Path(row.fence_root) or base.name != "writer-fences":
                return False
        if row.version == "1":
            base = fspath.resolve(self.project / ".tmp" / "writer-fences")
            if not base.is_relative_to(self.project):
                return False
        gate = fspath.resolve(base / row.gate)
        if gate.parent != base:
            return False
        try:
            with gate.open("rb") as stream:
                size = GATE_HEADER_BYTES + (GATE_TOKEN_BYTES if row.version in ("3", "4") else 0)
                if os.fstat(stream.fileno()).st_size != size:
                    return False
                with mmap.mmap(stream.fileno(), size, access=mmap.ACCESS_READ) as view:
                    holder = int.from_bytes(view[1:GATE_HEADER_BYTES], "little")
                    return (
                        view[0] == 0
                        and not _gone(holder)
                        and (
                            row.version not in ("3", "4")
                            or (
                                holder == row.gate_holder and view[GATE_HEADER_BYTES:].hex() == row.gate_token
                            )
                        )
                    )
        except OSError:
            return False

    def claims(self, *, reclaim: bool = True) -> Iterator[tuple[str, Claim]]:
        for page in self.backend.list_pages(DIRECTORY):
            for info in page.items:
                name = info.key.removeprefix(DIRECTORY + "/")
                if not ATTEMPT_ID.fullmatch(name):
                    parts = name.split(".")
                    if (
                        len(parts) == 3
                        and parts[-1] == "tmp"
                        and all(ATTEMPT_ID.fullmatch(p) for p in parts[:2])
                    ):
                        continue  # an atomic reservation still being prepared cannot authorize a mutation
                    raise CommitError(f"unrecognized writer custody key {info.key}")
                if info.size > MAX_STATE_BYTES:
                    raise CommitError(f"oversize writer custody record {info.key}")
                try:
                    row = Claim.decode(self.backend.read(info.key))
                except ObjectNotFound:
                    continue
                if self._recoverable(row):
                    # A dead local owner cannot still run a recorded filesystem operation; an owner past its
                    # lease is fenced by the revocation marker, which its publication re-reads.
                    if reclaim:
                        self.recover(info.key, row)
                    continue
                if row.kind == "worker" and not self._unsettled_now(info.key, row):
                    continue
                yield info.key, row

    def _recorded(self, key: str) -> bool:
        """A listed claim `key` is still recorded. Every contention rule acting on a listed row checks this last, so
        a claim its owner released after the listing never refuses, defers or delays this writer (T-S3RESUME)."""
        return self.backend.stat(key) is not None

    def _unsettled_now(self, key: str, row: Claim) -> bool:
        """`row`, read from `key`, is unhealthy and `key` still exists. Health first, existence after (T-S3RESUME):
        an owner removes its claim before it ends (a worker's store close, then its exit and its gate file's removal),
        so a claim that a clean end released after it was listed is never refused as unsettled."""
        return not self._healthy(row) and self._recorded(key)

    def admit(self, *, reclaim: bool = True) -> None:
        for key, row in self.claims(reclaim=reclaim):
            if self._unsettled_now(key, row) or (
                row.session != self.session
                and self.backend.name == "object"
                and row.kind == "publish"
                and self._recorded(key)
            ):
                raise self._unsettled(key, row)


class WriteAuthority(CustodyRegistry):
    def __init__(
        self,
        backend: StorageBackend,
        session: str,
        project: Path,
        scratch: Path,
        interval: float,
        gate: str | None = None,
        *,
        lease: float,
    ) -> None:
        super().__init__(backend, session, project, scratch, lease=lease)
        self.held: dict[str, Claim] = {}  # claims this authority owns now, for the publication guard
        self.fenced = False
        self.abandoned = False
        self.interval = interval
        self.owns_gate = gate is None
        if gate is None:
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self.folder / uuid.uuid4().hex
            with path.open("xb") as out:
                out.write(new_gate_record())
            gate = str(path)
        self.path = fspath.resolve(Path(gate))
        if self.path.parent != self.folder or not ATTEMPT_ID.fullmatch(self.path.name):
            raise CommitError("invalid worker fence in configured scratch")
        self.worker_key: str | None = None
        self.gate_id = self.path.name
        with self.path.open("r+b") as src:
            header = src.read(GATE_HEADER_BYTES + GATE_TOKEN_BYTES + 1)
            if len(header) != GATE_HEADER_BYTES + GATE_TOKEN_BYTES:
                raise CommitError("invalid worker fence identity")
            self.gate_holder = int.from_bytes(header[1:GATE_HEADER_BYTES], "little")
            self.gate_token = header[GATE_HEADER_BYTES:].hex()
            if not 0 < self.gate_holder < 2**32:
                raise CommitError("invalid worker fence identity")
            self.gate = mmap.mmap(src.fileno(), 1)

    def close(self) -> None:
        if self.gate is not None:
            try:
                if self.worker_key is not None and not self.gate[0] and not self.abandoned:
                    self._release(self.worker_key)
            finally:
                self.gate.close()
                if self.owns_gate:
                    self.path.unlink(missing_ok=True)

    def abandon(self) -> None:
        self.abandoned = self.fenced = True
        if not self.gate.closed:
            self.gate[0] = 1

    def register_worker(self) -> None:
        if not self.owns_gate:
            self.check()
            self.worker_key = f"{DIRECTORY}/{uuid.uuid4().hex}"
            row = self._new_claim("worker", self.gate_id, self.session, 0.0)
            write_bytes(self.backend, self.worker_key, row.encode())
            self.check()

    def _new_claim(self, kind: str, target: str, attempt: str, limit: float) -> Claim:
        return Claim(
            self.node,
            os.getpid(),
            self.session,
            kind,
            target,
            attempt,
            self.gate_id,
            limit,
            version="4",
            fence_root=str(self.folder),
            gate_holder=self.gate_holder,
            gate_token=self.gate_token,
            host=self.host,
            boot=self.boot,
            created=time.time(),
            epoch=self._floor() + 1,
        )

    def check(self) -> None:
        check_publication()
        if self.fenced or (self.gate is not None and self.gate[0]):
            raise CommitError("writer admission was fenced")

    def verify(self, target: str) -> None:
        """The publication guard (F-068): run by the backend writer immediately before the object becomes visible.
        Refuses when this issuer was fenced locally or any claim it holds on `target` was revoked or removed by a
        recoverer. A conditional primitive on the claim object would close the remaining window; see T-AF-02."""
        self.check()
        for key, owned in tuple(self.held.items()):
            if owned.target != target:
                continue
            name = key.removeprefix(DIRECTORY + "/")
            if self.backend.stat(f"{REVOKED}/{name}") is not None:
                raise CommitError(f"writer claim {key} was recovered by another writer; publication refused")
            try:
                current = Claim.decode(self.backend.read(key))
            except ObjectNotFound:
                raise CommitError(f"writer claim {key} was removed; publication refused") from None
            if (current.epoch, current.session) != (owned.epoch, owned.session):
                raise CommitError(f"writer claim {key} changed owner; publication refused")

    @contextmanager
    def claim(
        self, kind: str, target: str, attempt: str, *, confirmed: Callable[[], bool] | None = None
    ) -> Iterator[None]:
        self.check()
        key = f"{DIRECTORY}/{uuid.uuid4().hex}"
        scope = borrow.get()
        limit = scope.deadline if scope is not None else 0.0
        owner = self._new_claim(kind, target, attempt, limit)
        admission = min(limit or math.inf, time.monotonic() + self.interval)
        write_bytes(self.backend, key, owner.encode())
        self.held[key] = owner
        issued = False
        completed = False
        try:
            if kind == "publish":
                # Announce choosing before reading peers. Equal numbers are ordered by unique record key.
                turn = (
                    max(
                        (r.turn for _, r in self.claims() if r.target == target and r.kind == kind), default=0
                    )
                    + 1
                )
                owner = replace(owner, turn=turn)
                write_bytes(self.backend, key, owner.encode())
            while True:
                for other, row in self.claims():
                    if other == key:
                        continue
                    if self._unsettled_now(other, row):
                        raise self._unsettled(other, row)
                    if row.target != target or not self._recorded(other):
                        continue  # a released row neither defers a sweep nor holds this claim in the wait below
                    if kind == "sweep":
                        raise CommitError(f"housekeeping deferred while {row.kind} owns {target}")
                    if row.kind == "sweep" or (
                        row.kind == kind == "publish" and (row.turn, other) < (owner.turn, key)
                    ):
                        with cancel.publications:
                            if not cancel.wait_due(cancel.publications, admission, heartbeat=cancel.POLL_S):
                                raise CommitError(f"unsettled {row.kind} of {target} at admission cutoff")
                        break
                else:
                    break
            self.check()
            issued = True
            yield
            completed = True
        finally:
            if (
                issued
                and not completed
                and confirmed is not None
                and self.backend.name == "object"
                and not self.fenced
            ):
                completed = confirmed()
            self.held.pop(key, None)
            scope = borrow.get()
            abandoned = (
                self.abandoned
                or bool(self.gate is not None and self.gate[0])
                or (scope is not None and (scope.revoked or time.monotonic() >= scope.deadline))
            )
            if not issued or (
                not abandoned and (completed or kind != "publish" or self.backend.name == "posix")
            ):
                self._release(key)
