from __future__ import annotations

import importlib
import shutil
import struct
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from curation import cancel, exit_record
from curation.gpu_pass import devices


class PipeDouble:
    def __init__(self, reader: Callable[[], str] = lambda: "") -> None:
        self.reader = reader
        self.closed = threading.Event()

    def read(self) -> str:
        return self.reader()

    def close(self) -> None:
        self.closed.set()


@pytest.mark.parametrize("route", ["discovery", "query"])
def test_baseline_stop_signals_its_live_probe(monkeypatch: pytest.MonkeyPatch, route: str) -> None:
    waiting, killed, released, returned = (threading.Event() for _ in range(4))
    errors: list[BaseException] = []
    times: dict[str, float] = {}

    def wait() -> int:
        waiting.set()
        assert released.wait(5)
        return 0

    def kill() -> None:
        times["kill"] = time.monotonic()
        killed.set()

    proc = SimpleNamespace(
        pid=97,
        stdout=PipeDouble(lambda: "0,1,2"),
        stderr=PipeDouble(),
        wait=wait,
        kill=kill,
        poll=lambda: 0 if released.is_set() else None,
    )
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **opts: proc)
    settings = SimpleNamespace(
        gpus=None, teardown_timeout_s=0.1, vram_check=SimpleNamespace(before=False, query_timeout_s=1.2)
    )
    probe = devices.NvidiaSmiProbe(1.2, executable="cpu-fixture", teardown_s=0.1)

    def caller() -> None:
        try:
            if route == "discovery":
                devices.device_baseline(cast(Any, settings), probe, sleep=time.sleep, clock=time.monotonic)
            else:
                probe.read()
        except BaseException as error:
            errors.append(error)
        finally:
            times["return"] = time.monotonic()
            returned.set()

    thread = threading.Thread(target=caller)
    with cancel.scope():
        thread.start()
        try:
            assert waiting.wait(2)
            cancel.request("held real probe path, labelled Popen")
            assert returned.wait(0.5)
            assert killed.is_set() and not released.is_set()
            assert times["kill"] <= times["return"] and errors
        finally:
            released.set()
            thread.join(2)
    assert proc.stdout.closed.wait(2) and proc.stderr.closed.wait(2)


@pytest.mark.parametrize("failed", [False, True])
def test_status_wait_never_reenters_abandoned_handle(monkeypatch: pytest.MonkeyPatch, failed: bool) -> None:
    # The fault double intentionally returns no proof of exit. Keep that unknown record private to the fixture.
    monkeypatch.setattr(devices, "_owned", [])
    waiting, release, retry = (threading.Event() for _ in range(3))
    timestamps: list[float] = []

    def wait() -> int | None:
        waiting.set()
        assert release.wait(5)
        if failed:
            raise OSError("held native wait returned an error")
        return None

    def poll() -> int:
        timestamps.append(time.monotonic())
        retry.set()
        return 0

    proc = SimpleNamespace(
        pid=97,
        stdout=PipeDouble(lambda: "0,1,2"),
        stderr=PipeDouble(),
        wait=wait,
        kill=lambda: None,
        poll=poll,
    )
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **opts: proc)
    observed: list[cancel.Child] = []
    capture = cancel.Child.capture

    def adopt(child: cancel.Child, handle: Any) -> None:
        observed.append(child)
        capture(child, handle)

    monkeypatch.setattr(cancel.Child, "capture", adopt)
    try:
        with pytest.raises(subprocess.TimeoutExpired) as caught:
            devices._run(["cpu-fixture"], 0.25)
        assert waiting.is_set() and not retry.is_set()
        notes = " ".join(caught.value.__notes__)
        assert "pid 97" in notes and "exit unknown" in notes
        release.set()
        assert observed[0].observed.wait(2)
        assert timestamps == []
    finally:
        release.set()


@pytest.mark.parametrize("route", ["probe", "discovery", "sampler", "channel", "stage"])
def test_probe_keeps_hidden_exit_while_diagnostic_is_held(
    monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    entered, release = (threading.Event() for _ in range(2))
    projection: list[int] = []

    class HeldError(OSError):
        def __str__(self) -> str:
            projection.append(threading.get_ident())
            entered.set()
            assert release.wait(5)
            return "held losing formatter"

    def read() -> str:
        try:
            raise SystemExit(7)
        except SystemExit as terminal:
            raise HeldError() from terminal

    proc = SimpleNamespace(
        pid=97,
        stdout=PipeDouble(read),
        stderr=PipeDouble(),
        wait=lambda: 0,
        kill=lambda: None,
        poll=lambda: 0,
    )
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **opts: proc)
    try:
        with pytest.raises(SystemExit) as caught:
            if route == "probe":
                devices._run(["cpu-fixture"], 0.25)
            elif route == "discovery":
                settings = SimpleNamespace(
                    gpus=None,
                    teardown_timeout_s=0.1,
                    vram_check=SimpleNamespace(before=False, query_timeout_s=0.25),
                )
                devices.device_baseline(
                    cast(Any, settings),
                    devices.NvidiaSmiProbe(0.25, executable="cpu-fixture", teardown_s=0.1),
                    sleep=time.sleep,
                    clock=time.monotonic,
                )
            elif route == "sampler":
                from curation.timing import UtilizationSampler

                sampler = UtilizationSampler(
                    "cpu-fixture", 0.1, [0], teardown_timeout_s=0.25, popen=lambda _: cast(Any, proc)
                )
                monkeypatch.setattr(type(sampler._samples), "read", lambda *args: read())
                sampler.start()
                assert entered.wait(2)
                sampler.stop()
            elif route == "channel":
                from curation.gpu_pass.channel import ResultChannel

                from curation.gpu_pass.bounds import WorkerBounds

                channel = ResultChannel(
                    SimpleNamespace(get_nowait=read), WorkerBounds(0.25, 0.1, 0.25, 0.25)
                )  # test-only bounds
                try:
                    channel.drain(time.monotonic() + 0.25)
                finally:
                    channel.retire()
            else:
                from curation.cli.compose import Step, run_steps

                with cancel.scope():
                    run_steps([Step("test", cast(Any, read))], parallel=False, teardown_s=0.25)
        assert caught.value.code == 7
        assert entered.is_set() and not release.is_set()
        assert len(projection) == 1 and projection[0] != threading.get_ident()
        if route in ("probe", "discovery"):
            assert proc.stderr.closed.is_set() and not proc.stdout.closed.is_set()

    finally:
        release.set()
    if route in ("probe", "discovery", "sampler"):
        assert proc.stdout.closed.wait(2)


@pytest.mark.parametrize("fault", ["write", "short write", "flush"])
def test_hard_exit_records_failed_notice_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    module = importlib.import_module("curation.cli.main")
    body_entered, body_released = threading.Event(), threading.Event()
    writes: list[str] = []
    reports: list[exit_record.ExitRecord] = []

    class HardExit(BaseException):
        pass

    class RejectingStderr:
        def write(self, message: str) -> int:
            writes.append(message)
            if fault == "write":
                raise OSError("injected stderr write failure")
            return 0 if fault == "short write" else len(message)

        def flush(self) -> None:
            raise OSError("injected stderr flush failure")

    def command() -> int:
        cancel.children.report = report = exit_record.ExitRecord(tmp_path, "notice")
        reports.append(report)
        cancel.bind_teardown(1)
        body_entered.set()
        assert body_released.wait(5)
        return 0

    def presses() -> None:
        assert body_entered.wait(2)
        if not cancel.presses():
            for _ in range(3):
                cancel._record(2, None)

    monkeypatch.setattr(module, "_pending", None)
    monkeypatch.setattr(module, "_notices", None)
    monkeypatch.setattr(module, "_poll_hook", presses)

    def hard_exit(code: int) -> None:
        raise HardExit(code)

    monkeypatch.setattr(module, "_exit", hard_exit)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(module.sys, "stderr", RejectingStderr())
            with pytest.raises(HardExit) as caught:
                module._supervise(command, hard=True)
        assert caught.value.args == (1,)
        (report,) = reports
        marker, forced, ended, delivered, status, *_ = exit_record.HEADER.unpack(
            Path(report.folder / "command.bin").read_bytes()
        )

        assert len(writes) == (2 if fault == "flush" else 1)
        assert (marker, forced, ended, delivered, status) == (1, 1, 0, 0, 1)
    finally:
        body_released.set()
        pending = module._pending
        if pending is not None:
            assert pending.ended.wait(2)
        cancel.end()
        for report in reports:
            report.header.close()


def test_mapped_hard_exit_seals_each_external_stream(tmp_path: Path) -> None:
    module = importlib.import_module("curation.cli.main")
    import json

    from curation.external import ExternalCommand

    entered, released, proc_exit = (threading.Event() for _ in range(3))

    def read(_: Any) -> str:
        entered.set()
        assert released.wait(5)
        return ""

    proc = SimpleNamespace(
        pid=97,
        stdout=PipeDouble(),
        stderr=PipeDouble(),
        wait=lambda: proc_exit.wait(5),
        kill=proc_exit.set,
        poll=lambda: 0 if proc_exit.is_set() else None,
    )
    external = ExternalCommand("VRAM probe", {"stdout": read, "stderr": lambda _: ""})
    with cancel.scope():
        report = cancel.children.report = exit_record.ExitRecord(tmp_path, "held-sink")
        try:
            external.start("cpu-fixture", lambda: proc)
            external.wait_started(1)
            assert entered.wait(2) and proc.stderr.closed.wait(2)
            deadline = time.monotonic() + 0.25
            cancel.children.close()
            cancel.children.sweep(deadline)
            notices = cancel.Notices()
            snap = external.snapshot(deadline)
            assert snap.code == 0
            assert [(name, phase) for name, _, phase in snap.streams] == [
                ("stdout", "reading"),
                ("stderr", "closed"),
            ]
            assert all(tid is not None for _, tid, _ in snap.streams)
            # Exercise the mapped publication path with notice delivery unavailable.
            module._publish_exit(1, notices, forced=True, ended=False, delivered=False, deadline=deadline)
            (row,) = [file.read_bytes() for file in report.folder.glob("start-*.bin")]
            meta = json.loads(row[exit_record.START.size :])

            assert meta["kind"] == "VRAM probe"

            def sealed_streams() -> dict[str, tuple[int, int, int]]:
                streams = {}
                for path in report.folder.glob("stream-*.bin"):
                    raw = path.read_bytes()
                    layout = struct.Struct("<BQQB")
                    marker, pid, tid, phase = layout.unpack_from(raw)
                    assert marker == 1
                    name = raw[layout.size :].decode()
                    streams[name] = (pid, tid, phase)
                return streams

            assert sealed_streams() == {
                name: (proc.pid, tid, {"reading": 1, "closed": 3}[phase]) for name, tid, phase in snap.streams
            }
            assert exit_record.START.unpack_from(row)[2] == proc.pid
            assert not released.is_set()
            initial = sealed_streams()
            released.set()
            assert proc.stdout.closed.wait(2)
            assert sealed_streams() == initial
        finally:
            released.set()
            proc_exit.set()
            assert proc.stdout.closed.wait(2)
            for child in cancel.children.snapshot():
                if child.backing is not None:
                    child.backing.close()
                for stream in child.streams.values():
                    if stream.backing is not None:
                        stream.backing.close()
            report.header.close()


def test_retired_native_retry_adapters_are_absent() -> None:
    from curation import teardown

    assert not any(hasattr(teardown, name) for name in ("JoinedProcess", "ProcessEnd", "Unsettled"))


@pytest.mark.parametrize("fault", ["held reader", "failed close"])
def test_repeated_stop_keeps_one_stream_release(fault: str) -> None:
    from curation.external import ExternalCommand

    entered, release, finished = (threading.Event() for _ in range(3))
    closes: list[int] = []

    class Stream:
        def close(self) -> None:
            closes.append(threading.get_ident())
            finished.set()
            if fault == "failed close":
                raise SystemExit(7)

    def read(_: Any) -> str:
        entered.set()
        if fault == "held reader":
            assert release.wait(3)
        return ""

    proc = SimpleNamespace(pid=97, stdout=Stream(), wait=lambda: 0, kill=lambda: None)
    end = ExternalCommand("fixture", {"stdout": read})
    end.start("fixture", lambda: proc)
    end.wait_started(1)
    try:
        assert entered.wait(1)
        assert end.child is not None and end.child.observed.wait(1)
        end.kill()
        deadline = time.monotonic() + 0.1
        assert not end.wait(deadline, finish_after_error=True)
        snapshot = end.seal(deadline)
        end.kill()
        assert snapshot.code == 0
        if fault == "held reader":
            assert closes == [] and snapshot.streams[0][2] == "reading"
        else:
            assert len(closes) == 1 and snapshot.streams[0][2] == "close failed"
            assert any(isinstance(e, SystemExit) and e.code == 7 for e in end.errors)
    finally:
        release.set()
    assert finished.wait(1) and len(closes) == 1


def test_join_observes_exit_property_once() -> None:
    reads: list[int] = []

    class Handle:
        pid = 97

        def join(self) -> None:
            pass

        @property
        def exitcode(self) -> int:
            reads.append(threading.get_ident())
            return 4

    with cancel.scope(), cancel.children.starting("fixture", "join") as slot:
        slot.adopt(Handle())
        assert slot.record is not None and slot.record.observed.wait(1)
        assert slot.record.code == 4 and len(reads) == 1
        assert reads[0] != threading.get_ident()


def test_late_probe_lookup_cannot_spawn_after_return(monkeypatch: pytest.MonkeyPatch) -> None:
    entered, release, left = (threading.Event() for _ in range(3))
    attempts: list[int] = []

    def lookup(_: str) -> str:
        entered.set()
        assert release.wait(3)
        return "cpu-fixture"

    def spawn(*args: Any, **kwargs: Any) -> None:
        attempts.append(threading.get_ident())
        raise AssertionError("spawn after cutoff")

    monkeypatch.setattr(shutil, "which", lookup)
    monkeypatch.setattr(subprocess, "Popen", spawn)
    native = devices.NvidiaSmiProbe(1.2, teardown_s=0.1)

    def read() -> None:
        try:
            native.read()
        finally:
            left.set()

    def stop() -> None:
        assert entered.wait(2)
        cancel.request("lookup held")

    with cancel.scope():
        trigger = threading.Thread(target=stop)
        trigger.start()
        try:
            with pytest.raises(cancel.Cancelled):
                devices.observe_probe("test", "lookup", 0.1, read, operation_deadline=time.monotonic() + 1.2)
            assert not left.is_set()
        finally:
            trigger.join(2)
            release.set()
    assert left.wait(2) and attempts == []


def test_return_check_can_confirm_after_a_recorded_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    from curation.gpu_pass.run import PassReport, check_vram_returned

    signals = []
    proc = SimpleNamespace(
        pid=97,
        stdout=PipeDouble(lambda: "0,1,2"),
        stderr=PipeDouble(),
        wait=lambda: 0,
        kill=lambda: signals.append(1),
    )
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: proc)
    with cancel.scope():
        cancel.request("clean up and verify")
        report = PassReport("fixture")
        probe = devices.NvidiaSmiProbe(1.2, executable="cpu-fixture", teardown_s=0.5)
        baseline = {0: devices.VramReading(0, 1, 2)}
        check_vram_returned(report, probe, baseline, 0, deadline=time.monotonic() + 0.5)
        assert signals == [] and report.after == baseline


@pytest.mark.parametrize("route", ["probe", "sampler"])
def test_abandoned_status_record_cannot_retain_failed_caller(
    monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    import weakref

    from curation import timing

    class CallerData:
        pass

    def fail_status() -> int:
        raise SystemExit(7)

    monkeypatch.setattr(devices, "_owned", [])
    monkeypatch.setattr(timing, "_abandoned", [])
    proc = SimpleNamespace(
        pid=97,
        stdout=PipeDouble(),
        stderr=PipeDouble(),
        wait=fail_status,
        poll=lambda: None,
        kill=lambda: None,
    )
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: proc)

    def caller(data: CallerData) -> None:
        if route == "probe":
            devices._run(["fixture"], 0.1)
        else:
            sampler = timing.UtilizationSampler(
                "fixture", 0.1, [0], teardown_timeout_s=0.1, popen=lambda _: cast(Any, proc)
            )
            monkeypatch.setattr(type(sampler._samples), "read", lambda *args: "")
            sampler.start()
            sampler.stop()

    data = CallerData()
    witness = weakref.ref(data)
    with pytest.raises(SystemExit) as caught:
        caller(data)
    assert caught.value.code == 7
    ((command, row),) = devices._owned if route == "probe" else timing._abandoned
    assert row.code is None and command.child is not None
    (recorded,) = command.child.status_failures
    assert recorded is not caught.value and recorded.__traceback__ is None
    del data, caught
    assert witness() is None
