"""Generation-private decode replies. The commit word advances only after the immutable frame is closed."""

from __future__ import annotations

import ctypes
import mmap
import pickle
import sys
import sysconfig
from dataclasses import astuple, dataclass
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any, cast

from .analyse import Analysis, FileFacts
from .features import FeatureValues


@dataclass(frozen=True, slots=True)
class StartFailure:
    text: str


class Sequence:
    def __init__(self, path: Path, *, create: bool) -> None:
        with path.open("x+b" if create else "r+b") as file:
            if create:
                file.write(bytes(ctypes.sizeof(ctypes.c_uint32)))
                file.flush()
            self.mapping = mmap.mmap(file.fileno(), 0)
        self.word = ctypes.c_uint32.from_buffer(self.mapping)
        self.address = ctypes.addressof(self.word)
        self.load: Any
        self.store: Any
        self.lib: Any = None
        if sys.platform == "linux":
            lib = ctypes.CDLL("libatomic.so.1")
            check = getattr(lib, "__atomic_is_lock_free")
            check.argtypes, check.restype = [ctypes.c_size_t, ctypes.c_void_p], ctypes.c_bool
            if not check(ctypes.sizeof(self.word), self.address):
                raise RuntimeError("decode sequence requires a lock-free aligned 32-bit atomic")
            self.load = getattr(lib, "__atomic_load_4")
            self.load.argtypes, self.load.restype = [ctypes.c_void_p, ctypes.c_int], ctypes.c_uint32
            self.store = getattr(lib, "__atomic_store_4")
            self.store.argtypes, self.store.restype = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int], None
            self.lib = lib
        elif sysconfig.get_platform() not in ("win32", "win-amd64"):
            raise RuntimeError("no verified decode sequence atomic for this architecture")

    def read(self) -> int:
        if self.lib is not None:
            return int(self.load(self.address, 2))  # __ATOMIC_ACQUIRE
        return self.word.value  # aligned DWORD load on x86/x64 (TSO)

    def publish(self, value: int) -> None:
        if value >= 2**32:
            raise OverflowError("decode generation exhausted its frame sequence")
        if self.lib is not None:
            self.store(self.address, value, 3)  # __ATOMIC_RELEASE
        else:
            self.word.value = value

    def close(self) -> None:
        del self.word
        self.mapping.close()


class _Values(pickle.Unpickler):
    def find_class(self, module: str, name: str) -> Any:
        raise ValueError("decode frames contain only value tuples")


def read_frame(folder: Path, number: int) -> StartFailure | Analysis | str:
    path = folder / str(number)
    with path.open("rb") as source:
        kind, data = _Values(source).load()
    path.unlink()
    if kind == "ready":
        return "ready"
    if kind == "failed" and type(data) is str:
        return StartFailure(data)
    if kind != "analysis" or type(data) is not tuple:
        raise ValueError("invalid decode reply")
    facts, features, thumb, calls = data
    return Analysis(FileFacts(*facts), None if features is None else FeatureValues(*features), thumb, calls)


class _Connection:
    def __init__(self, folder: Path, seq: Sequence, jobs: Any, hints: Any) -> None:
        self.folder, self.seq, self.jobs, self.hints = folder, seq, jobs, hints

    def recv_bytes(self) -> bytes:
        return cast(bytes, self.jobs.get())

    def send(self, value: Any) -> None:
        if type(value) is Analysis:
            frame: tuple[str, Any] = ("analysis", astuple(value))
        elif type(value) is StartFailure:
            frame = ("failed", value.text)
        elif type(value) is str and value == "ready":
            frame = ("ready", None)
        else:
            raise ValueError("invalid decode frame")
        number = self.seq.read() + 1
        with (self.folder / str(number)).open("xb") as output:
            pickle.dump(frame, output)
        self.seq.publish(number)
        self.hints.put(number)


def child(args: Any, jobs: Any, hints: Any) -> None:
    folder, target, settings = args
    seq = Sequence(folder / "seq", create=False)
    try:
        target(cast(Connection, _Connection(folder, seq, jobs, hints)), settings)
    finally:
        seq.close()
