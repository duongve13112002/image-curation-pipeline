"""Private worker pipes. The child receives its bootstrap only after the parent adopts the process."""

from __future__ import annotations

import _thread
import os
import pickle
import queue
import signal
import subprocess
import sys
import threading
from typing import IO, Any

if __name__ == "__main__":
    # R2-3: a spawned worker ignores a console Ctrl-C before its first package import (on win32 its new process group
    # gets none); the parent decides when it stops
    signal.signal(signal.SIGINT, signal.SIG_IGN)

from curation import cancel  # noqa: E402 - after the worker's signal guard
from curation.teardown import rank  # noqa: E402 - after the worker's signal guard


class Channel(queue.Queue[Any]):
    """Results arrive in a local FIFO. Each job queue instead binds to its own child's input."""

    writer: IO[bytes] | None = None
    _write_failed = False

    def put(self, item: Any, block: bool = True, timeout: float | None = None) -> None:
        if self.writer is None:
            super().put(item, block, timeout)
        else:
            try:
                pickle.dump(item, self.writer)
                self.writer.flush()
            except OSError:
                self._write_failed = True
                raise

    def close(self) -> None:
        if self.writer is not None:
            primary = sys.exception()
            try:
                self.writer.close()
            except OSError as cleanup:
                if not self.writer.closed or (not self._write_failed and primary is None):
                    raise
                if primary is not None:
                    cleanup.__context__ = None
                    cleanup.__cause__ = primary.__cause__
                    primary.__cause__ = cleanup


class _Input:
    def get(self) -> Any:
        return pickle.load(sys.stdin.buffer)


class _Output:
    def __init__(self, stream: IO[bytes]) -> None:
        self.stream = stream

    def put(self, message: Any) -> None:
        pickle.dump(message, self.stream)
        self.stream.flush()


def worker(parent: int) -> None:
    cancel.ignore_interrupts()
    if sys.platform == "linux":
        import ctypes

        if ctypes.CDLL(None, use_errno=True).prctl(1, int(signal.SIGKILL), 0, 0, 0) or os.getppid() != parent:
            os._exit(cancel.PARENT_GONE_EXIT)
    if sys.platform == "win32":
        import _winapi

        def watch_parent() -> None:
            try:
                _winapi.WaitForSingleObject(parent, _winapi.INFINITE)
            finally:
                os._exit(cancel.PARENT_GONE_EXIT)

        _thread.start_new_thread(watch_parent, ())
    # Keep the protocol stream private even when a native library writes directly to stdout.
    with os.fdopen(os.dup(sys.stdout.fileno()), "wb") as output:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        paths = pickle.load(sys.stdin.buffer)
        sys.path[:] = paths
        entry, args = pickle.loads(pickle.load(sys.stdin.buffer))
        entry(args, _Input(), _Output(output))


class Process:
    def __init__(self, proc: subprocess.Popen[bytes]) -> None:
        self.proc = proc
        self.pid = proc.pid
        self.drained = threading.Event()

    @property
    def exitcode(self) -> int | None:
        return self.proc.returncode

    def is_alive(self) -> bool:
        return self.proc.poll() is None

    def join(self, timeout: float | None = None) -> None:
        try:
            self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            pass

    def wait(self) -> int:
        return self.proc.wait()

    def kill(self) -> None:
        self.proc.kill()

    terminate = kill


def start(entry: Any, args: Any, jobs: Channel, results: Channel, slot: cancel.Slot) -> Process:
    """Fresh interpreter, with inherited anonymous pipes and zero multiprocessing exit hooks."""
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(s for s in sys.path if s)
    argv = [sys.executable, "-B", os.path.abspath(__file__)]
    if sys.platform == "win32":
        import _winapi

        # CPython's Windows venv redirector starts a second process. Use the same
        # venv bootstrap as multiprocessing.popen_spawn_win32 so this PID owns the work.
        executable = sys._base_executable  # type: ignore[attr-defined]  # CPython's venv base interpreter
        if os.path.normcase(executable) != os.path.normcase(sys.executable):
            env["__PYVENV_LAUNCHER__"] = sys.executable
            argv[0] = executable
        # Inherit a wait-only capability for this exact parent, obtained before CreateProcess.
        parent = _winapi.OpenProcess(0x00100000, True, os.getpid())
        try:
            startup = subprocess.STARTUPINFO(lpAttributeList={"handle_list": [parent]})
            proc = subprocess.Popen(
                [*argv, str(parent)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                env=env,
                startupinfo=startup,
                creationflags=cancel.spawn_flags(),  # R2-3: no console Ctrl-C reaches the worker
                start_new_session=cancel.new_session(),  # False on win32; one call shape on every platform
            )
        finally:
            _winapi.CloseHandle(parent)
    else:
        proc = subprocess.Popen(
            [*argv, str(os.getpid())],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=env,
            start_new_session=cancel.new_session(),  # R2-P3-1: no console Ctrl-C, also during interpreter start
        )
    process = Process(proc)
    assert proc.stdin is not None and proc.stdout is not None
    writer, reader = proc.stdin, proc.stdout
    reader_started = False
    try:
        slot.adopt(process)
        jobs.writer = writer

        def receive() -> None:
            try:
                with reader:
                    while True:
                        results.put(pickle.load(reader))
            except EOFError:
                pass
            finally:
                with cancel.publications:
                    process.drained.set()
                    cancel.publications.notify_all()

        _thread.start_new_thread(receive, ())
        reader_started = True
        payload = pickle.dumps((entry, args))
        pickle.dump(list(sys.path), writer)
        pickle.dump(payload, writer)
        writer.flush()
    except BaseException as primary:

        def stop_child() -> None:
            if slot.record is not None and slot.record.handle is not None:
                slot.record.kill()
            else:
                try:
                    process.kill()
                finally:
                    # Adoption failed: no registry observer exists to reap this recorded child.
                    process.wait()

        cleanup_errors: list[BaseException] = []
        closers = [stop_child, writer.close]
        if not reader_started:
            closers.append(reader.close)
        for close in closers:
            try:
                close()
            except BaseException as cleanup:  # noqa: BLE001 - every owned handle must be attempted
                cleanup_errors.append(cleanup)
        if not reader_started:
            process.drained.set()
        if cleanup_errors:
            selected = rank([primary, *cleanup_errors])
            if selected is not primary:
                raise selected from primary
            cleanup_errors[0].__context__ = None
            cleanup_errors[0].__cause__ = primary.__cause__
            primary.__cause__ = cleanup_errors[0]
        raise
    return process


if __name__ == "__main__":
    worker(int(sys.argv[1]))
