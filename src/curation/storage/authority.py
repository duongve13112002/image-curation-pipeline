"""Write-ahead admission records under the backend root. Each claimant only removes its own unique key."""

from __future__ import annotations

import hashlib
import json
import math
import mmap
import os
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
GATE_HEADER_BYTES = 5  # protocol-bound: fence byte and uint32 holder PID
GATE_TOKEN_BYTES = 16  # protocol-bound: UUID bytes


def new_gate_record() -> bytes:
    return bytes(1) + os.getpid().to_bytes(4, "little") + uuid.uuid4().bytes


def _node() -> str:
    if sys.platform == "win32":
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
            identity = str(winreg.QueryValueEx(key, "MachineGuid")[0])
    else:
        identity = Path("/proc/sys/kernel/random/boot_id").read_text("ascii") + os.readlink(
            "/proc/self/ns/pid"
        )
    return hashlib.sha256(identity.encode()).hexdigest()


if sys.platform == "win32":
    import _winapi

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

    def encode(self) -> bytes:
        fields = (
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
        return "\n".join(
            (*fields, json.dumps(self.fence_root), str(self.gate_holder), self.gate_token)
            if self.version == "3"
            else fields
        ).encode()

    @classmethod
    def decode(cls, raw: bytes) -> Claim:
        try:
            fields = raw.decode().split("\n")
            version, node, pid, session, kind, target, attempt, gate, limit, ticket = fields[:10]
            if len(fields) != (13 if version == "3" else 10):
                raise ValueError
            fence_root = json.loads(fields[10]) if version == "3" else ""
            holder = int(fields[11]) if version == "3" else 0
            token = fields[12] if version == "3" else ""
            number = int(pid)
            deadline, turn = float(limit), int(ticket)
            if (
                not math.isfinite(deadline)
                or deadline < 0
                or turn < 0
                or not ATTEMPT_ID.fullmatch(gate)
                or version not in ("1", "2", "3")
                or not isinstance(fence_root, str)
                or (
                    version == "3"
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
        )


def fence_directory(scratch: Path) -> Path:
    base = fspath.resolve(scratch)
    folder = fspath.resolve(base / "writer-fences")
    if folder.parent != base:
        raise CommitError("writer fence directory escapes the configured scratch root")
    return folder


class CustodyRegistry:
    """Admission inspects durable claims without opening a writer gate."""

    def __init__(self, backend: StorageBackend, session: str, project: Path, scratch: Path) -> None:
        self.backend = backend
        self.session = session
        self.node = _node()
        self.project = fspath.resolve(project)
        self.folder = fence_directory(scratch)

    def _release(self, key: str) -> None:
        if os.name == "nt" and isinstance(self.backend, PosixBackend):
            self.backend.retire_record(key)
        else:
            self.backend.delete(key)

    def _healthy(self, row: Claim) -> bool:
        if row.node != self.node or _gone(row.pid) or (row.deadline and time.monotonic() >= row.deadline):
            return False
        base = self.folder
        if row.version == "3":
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
                size = GATE_HEADER_BYTES + (GATE_TOKEN_BYTES if row.version == "3" else 0)
                if os.fstat(stream.fileno()).st_size != size:
                    return False
                with mmap.mmap(stream.fileno(), size, access=mmap.ACCESS_READ) as view:
                    holder = int.from_bytes(view[1:GATE_HEADER_BYTES], "little")
                    return (
                        view[0] == 0
                        and not _gone(holder)
                        and (
                            row.version != "3"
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
                if (
                    row.node == self.node
                    and _gone(row.pid)
                    and (self.backend.name == "posix" or row.kind == "worker")
                ):
                    # This unique transaction can never be taken over by another issuer. A recorded
                    # local filesystem operation cannot still execute in an exited issuer.
                    if reclaim:
                        self._release(info.key)
                    continue
                if row.kind == "worker" and self._healthy(row):
                    continue
                yield info.key, row

    def admit(self, *, reclaim: bool = True) -> None:
        for key, row in self.claims(reclaim=reclaim):
            if not self._healthy(row) or (
                row.session != self.session and self.backend.name == "object" and row.kind == "publish"
            ):
                raise CommitError(
                    f"unsettled writer pid {row.pid}, {row.kind} {row.target} ({key}); data root refused"
                )


class WriteAuthority(CustodyRegistry):
    def __init__(
        self,
        backend: StorageBackend,
        session: str,
        project: Path,
        scratch: Path,
        interval: float,
        gate: str | None = None,
    ) -> None:
        super().__init__(backend, session, project, scratch)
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
            row = Claim(
                self.node,
                os.getpid(),
                self.session,
                "worker",
                self.gate_id,
                self.session,
                self.gate_id,
                0.0,
                version="3",
                fence_root=str(self.folder),
                gate_holder=self.gate_holder,
                gate_token=self.gate_token,
            )
            write_bytes(self.backend, self.worker_key, row.encode())
            self.check()

    def check(self) -> None:
        check_publication()
        if self.fenced or (self.gate is not None and self.gate[0]):
            raise CommitError("writer admission was fenced")

    @contextmanager
    def claim(
        self, kind: str, target: str, attempt: str, *, confirmed: Callable[[], bool] | None = None
    ) -> Iterator[None]:
        self.check()
        key = f"{DIRECTORY}/{uuid.uuid4().hex}"
        scope = borrow.get()
        limit = scope.deadline if scope is not None else 0.0
        owner = Claim(
            self.node,
            os.getpid(),
            self.session,
            kind,
            target,
            attempt,
            self.gate_id,
            limit,
            version="3",
            fence_root=str(self.folder),
            gate_holder=self.gate_holder,
            gate_token=self.gate_token,
        )
        admission = min(limit or math.inf, time.monotonic() + self.interval)
        write_bytes(self.backend, key, owner.encode())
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
                    if not self._healthy(row):
                        raise CommitError(f"unsettled writer pid {row.pid} holds {row.kind} of {row.target}")
                    if row.target != target:
                        continue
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
