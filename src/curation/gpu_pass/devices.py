"""Device discovery and the VRAM discipline of AGENTS.md section 8 (standing rule S07, decision 85).

The parent reads per-device memory with `nvidia-smi` (a subprocess: no CUDA context, no torch import), waits while a
GPU has less free VRAM than the budget, and after the pass compares used VRAM with the baseline. A busy or missing GPU
is never answered with a CPU run."""

from __future__ import annotations

import shutil
import subprocess
import time
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from functools import partial
from typing import IO, Protocol, TypeVar

from curation import cancel
from curation.external import ExternalCommand, ExternalSnapshot
from curation.teardown import (
    OperationCutoff,
    add_note,
    detached_describe,
    is_genuine,
    observe_preflight,
    rank,
)

from .errors import DeviceBusy, DeviceUnavailable, VramNotReturned
from .settings import GpuPassSettings

MIB_PER_GIB = 1024  # protocol-bound: the unit nvidia-smi reports in (MiB) against the profile's GiB budget

_QUERY_FIELDS = "index,memory.used,memory.total"  # protocol-bound: nvidia-smi --query-gpu field names


@dataclass(frozen=True, slots=True)
class VramReading:
    index: int
    used_mb: float
    total_mb: float

    @property
    def free_mb(self) -> float:
        return self.total_mb - self.used_mb


class VramProbe(Protocol):
    def read(self) -> dict[int, VramReading]:
        """Per-device used and total memory, by the ids `runtime.gpus` uses."""
        ...

    @property
    def allowance_s(self) -> float:
        """How long one read may run once started (D2-2; code fix round 1 R2-P3-3: a protocol member, so a typed
        probe cannot leave it out and get no budget for its read at the poll deadline)."""
        ...


def parse_nvidia_smi_csv(text: str) -> dict[int, VramReading]:
    """Parse `--query-gpu=index,memory.used,memory.total --format=csv,noheader,nounits`. Any malformed line raises
    `DeviceUnavailable`: a guess about memory would defeat the check."""
    out: dict[int, VramReading] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 3:
            raise DeviceUnavailable(f"nvidia-smi line has {len(parts)} fields, expected 3: {line!r}")
        try:
            index, used, total = int(parts[0]), float(parts[1]), float(parts[2])
        except ValueError:
            raise DeviceUnavailable(f"nvidia-smi line is not numeric: {line!r}") from None
        if index < 0 or used < 0 or total <= 0 or used > total or index in out:
            raise DeviceUnavailable(f"nvidia-smi line is not a valid reading: {line!r}")
        out[index] = VramReading(index, used, total)
    if not out:
        raise DeviceUnavailable("nvidia-smi listed no GPU")
    return out


Runner = Callable[[list[str], float], str]


def _read_text(stream: IO[str]) -> str:
    return stream.read()


@dataclass
class _ProbeObservation:
    deadline: float
    interval: float
    cleanup: bool
    closed: bool = False
    current: ExternalCommand | None = None


_observation: ContextVar[_ProbeObservation | None] = ContextVar("probe_observation", default=None)
T = TypeVar("T")


def observe_probe(
    stage: str,
    operation: str,
    interval: float,
    action: Callable[[], T],
    *,
    operation_deadline: float | None = None,
    close_deadline: float | None = None,
) -> T:
    """Fence the actual native start as well as the outer discovery or return-check lane."""
    deadline = operation_deadline if close_deadline is None else close_deadline
    assert deadline is not None
    scope = _ProbeObservation(deadline, interval, close_deadline is not None)

    def work() -> T:
        token = _observation.set(scope)
        try:
            return action()
        finally:
            _observation.reset(token)

    try:
        return observe_preflight(
            stage,
            operation,
            interval,
            work,
            operation_deadline=operation_deadline,
            close_deadline=close_deadline,
        )
    except (OperationCutoff, cancel.Cancelled) as observed_error:
        with cancel.publications:
            if scope.current is not None:
                failures = scope.current.failures()
                for failure in failures:
                    if is_genuine(failure):
                        raise failure from None
                if isinstance(observed_error, OperationCutoff):
                    for failure in failures:
                        if isinstance(failure, cancel.Cancelled):
                            raise failure from None
        raise
    finally:
        with cancel.publications:
            scope.closed = True
            command = scope.current
            if command is not None and not command.settled:
                command.kill()
                cutoff = min(deadline, command.deadline) if command.deadline is not None else deadline
                stop = cancel.first_stop()
                if stop is not None and not scope.cleanup:
                    cutoff = min(cutoff, stop + interval)
                _record_probe(command, cutoff)


def _record_probe(command: ExternalCommand, deadline: float) -> ExternalSnapshot:
    with cancel.publications:
        for prior, row in _owned:
            if prior is command:
                return row
        snapshot = command.seal(deadline)
        if not command.settled:
            _owned.append((command, snapshot))
        return snapshot


def _run(argv: list[str], timeout_s: float, *, teardown_s: float | None = None) -> str:
    """Run the query with independent status, stdout, stderr and signal lanes."""
    end = ExternalCommand("VRAM probe", {"stdout": _read_text, "stderr": _read_text})
    deadline = time.monotonic() + timeout_s

    def spawn() -> subprocess.Popen[str]:
        return subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            cancel.external_argv(argv),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            creationflags=cancel.spawn_flags(),  # R2-3: no console Ctrl-C reaches the query
            start_new_session=cancel.new_session(),  # the same on POSIX (R2-P3-1)
        )

    scope = _observation.get()
    with cancel.publications:
        if scope is not None:
            if scope.closed or time.monotonic() >= scope.deadline:
                raise DeviceUnavailable("VRAM query was not started before the teardown cutoff")
            scope.current = end
            deadline = min(deadline, scope.deadline)
            if teardown_s is None and scope.interval > 0:
                teardown_s = scope.interval
        stop_interval = teardown_s
        stop = cancel.first_stop()
        if scope is not None and scope.cleanup and stop is not None:
            # A return check admitted during cleanup may read in its remaining absolute budget: the caller's close
            # deadline (the GPU exit key, T-GPUSTART decision 520), never shortened to stop + the CPU clock.
            if time.monotonic() >= deadline:
                raise DeviceUnavailable("VRAM query was not started before the teardown cutoff")
            stop_interval = None
        # the status lane is shrink-only: it keeps room for the post-kill reap below (W6, D2-4)
        end.limit_status(deadline if teardown_s is None else deadline + teardown_s)
        end.start(argv[0], spawn)
    if not end.wait(deadline, stop_interval=stop_interval):
        end.kill()
        # The query deadline bounds both pipe readers. Fix round 1 (W6, D2-4): a killed query is reaped within the
        # CPU clock from the kill, never from an expired stop + C; without a clock the expired query deadline holds.
        if teardown_s is not None:
            deadline = time.monotonic() + teardown_s
        end.limit_status(deadline)
        end.wait(deadline, finish_after_error=True)
        with cancel.publications:
            snapshot = _record_probe(end, end.deadline if end.deadline is not None else deadline)
            failures = end.failures()
        if not failures:
            failures.append(subprocess.TimeoutExpired(argv, timeout_s))
        # an owner (class b): the copies are ranked and described from records only
        failure = rank(failures, what="ending the VRAM probe failed", describe_error=detached_describe)
        add_note(failure, snapshot.text())
        try:
            raise failure
        finally:
            del failure, failures
    snapshot = end.snapshot(deadline)
    if snapshot.code != 0:
        raise DeviceUnavailable(
            f"nvidia-smi exited with {snapshot.code}: {end.output['stderr'].strip()[:200]}"
        )
    return end.output["stdout"]


_owned: list[tuple[ExternalCommand, ExternalSnapshot]] = []


def unsettled() -> list[ExternalSnapshot]:
    """Return the original cutoff observations while their private owners still hold resources."""
    with cancel.publications:
        _owned[:] = [(command, row) for command, row in _owned if not command.settled]
        return [row for _, row in _owned]


def unsettled_notes() -> list[str]:
    return [row.text() for row in unsettled()]


class NvidiaSmiProbe:
    """The real probe. `runner` is for tests (a labelled double that returns canned output)."""

    def __init__(
        self,
        timeout_s: float,
        runner: Runner | None = None,
        executable: str | None = None,
        *,
        teardown_s: float | None = None,
    ) -> None:
        self._timeout = timeout_s
        self._teardown = teardown_s
        self._runner = runner or partial(_run, teardown_s=teardown_s)
        self._exe = executable

    @property
    def allowance_s(self) -> float:
        """How long one read may take once started (D2-2): the query timeout, plus the reap after a kill (the CPU
        clock) when one is configured."""
        return self._timeout + (self._teardown or 0.0)

    def read(self) -> dict[int, VramReading]:
        return self.read_until(None)

    def read_until(self, deadline: float | None) -> dict[int, VramReading]:
        # every failed read leaves through `_evidence`: its message names each probe still owned (`unsettled`), the
        # one this read left and the ones earlier reads left, for as long as they are owned
        exe = self._exe or shutil.which("nvidia-smi")
        try:
            if exe is None:
                raise DeviceUnavailable(
                    "nvidia-smi is not on PATH: the GPU cannot be checked (compute is gpu)"
                )
            argv = [exe, f"--query-gpu={_QUERY_FIELDS}", "--format=csv,noheader,nounits"]
            budget = self._timeout if deadline is None else min(self._timeout, deadline - time.monotonic())
            if budget <= 0:
                raise DeviceUnavailable("VRAM query was not started before the teardown cutoff")
            return parse_nvidia_smi_csv(self._runner(argv, budget))
        except DeviceUnavailable as exc:  # no executable, the exit code or the parse
            raise DeviceUnavailable(_evidence(str(exc), exc)) from None
        except subprocess.TimeoutExpired as exc:
            problem = _evidence(f"nvidia-smi did not answer within {self._timeout} s", exc)
            raise DeviceUnavailable(problem) from None
        except cancel.Uncontained as exc:  # refused before a child existed: the reason is the message
            raise DeviceUnavailable(_evidence(f"nvidia-smi was not run: {exc}", exc)) from None
        except OSError as exc:
            problem = _evidence(f"nvidia-smi could not run: {exc.__class__.__name__}", exc)
            raise DeviceUnavailable(problem) from None


def _evidence(text: str, exc: BaseException) -> str:
    """`text` with the notes of the error it summarizes: what the cleanup of the probe left (a PID not seen to
    exit, a kill that failed) reaches the VRAM report instead of ending with the replaced exception (R7-2). Then
    every probe still owned, also one an earlier read left behind, each named once."""
    return with_unsettled("; ".join([text, *getattr(exc, "__notes__", ())]))


def with_unsettled(text: str) -> str:
    """`text`, then the line of every probe still owned that it does not carry yet."""
    return "; ".join([text, *(note for note in unsettled_notes() if note not in text)])


def resolve_devices(settings: GpuPassSettings, readings: Mapping[int, VramReading]) -> tuple[int, ...]:
    """The device ids to use: `runtime.gpus` as listed, or every GPU the probe sees. A configured id that is not
    there raises `DeviceUnavailable` (a configured GPU is never ignored)."""
    if settings.gpus is None:
        return tuple(sorted(readings))
    missing = [g for g in settings.gpus if g not in readings]
    if missing:
        raise DeviceUnavailable(f"runtime.gpus names {missing}, nvidia-smi sees {sorted(readings)}")
    return settings.gpus


def device_baseline(
    settings: GpuPassSettings, probe: VramProbe, *, sleep: Callable[[float], None], clock: Callable[[], float]
) -> tuple[tuple[int, ...], dict[int, VramReading]]:
    """Observe discovery and availability separately, with the profile's query, wait and stop clocks."""
    check = settings.vram_check
    configured = settings.gpus
    try:
        if configured is None or check.before:
            configured = observe_probe(
                "GPU",
                "device discovery",
                settings.teardown_timeout_s,
                lambda: resolve_devices(settings, probe.read()),
                operation_deadline=time.monotonic() + check.query_timeout_s,
            )
        if not check.before:
            return configured, {}
        devices = configured
        baseline = observe_probe(
            "GPU",
            "availability check",
            settings.teardown_timeout_s,
            lambda: wait_for_free(
                probe,
                devices,
                settings.vram_budget_gb,
                check.wait_timeout_s,
                check.poll_s,
                sleep=sleep,
                clock=clock,
                stop_s=settings.teardown_timeout_s,
            ),
            operation_deadline=time.monotonic() + (check.wait_timeout_s or check.query_timeout_s),
        )
        return configured, baseline
    except OperationCutoff as exc:
        raise DeviceUnavailable(with_unsettled(str(exc))) from None


def wait_for_free(
    probe: VramProbe,
    devices: tuple[int, ...],
    budget_gb: float,
    timeout_s: float,
    poll_s: float,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    stop_s: float | None = None,
) -> dict[int, VramReading]:
    """Wait until every device has at least `budget_gb` free, then return the readings (the baseline). Another
    session's process means wait and look again (S07), never kill; on timeout `DeviceBusy`. Every failed outcome
    is a VRAM read result: its text names each probe still owned (`with_unsettled`; review 1, R5).

    `stop_s` is the command's stop clock (`runtime.teardown_timeout_s`, passed by `device_baseline`). With it, each
    pause is `cancel.wait_due` on `cancel.publications`, capped by the remaining availability budget and by
    `cancel.stop_cutoff(stop_s)` (design B07, class a): a recorded stop wakes the pause and ends the wait with
    `Cancelled` before another probe. This replaces `time.sleep`, the default of every production chain. An
    injected pacing double (tests) and a caller without `stop_s` keep `sleep(...)`; with `stop_s` the loop head
    still ends the wait at the first recorded stop."""
    need_mb = budget_gb * MIB_PER_GIB
    deadline = clock() + timeout_s
    while True:
        if stop_s is not None and cancel.first_stop() is not None:
            raise cancel.Cancelled("availability check: stopped while waiting for free VRAM")
        readings = probe.read()
        absent = [d for d in devices if d not in readings]
        if absent:
            raise DeviceUnavailable(with_unsettled(f"device(s) {absent} disappeared from nvidia-smi"))
        small = {d: readings[d].total_mb for d in devices if readings[d].total_mb < need_mb}
        if small:  # waiting cannot help: the budget is larger than the whole device
            detail = ", ".join(f"GPU {d}: {total:.0f} MiB in total" for d, total in sorted(small.items()))
            raise DeviceUnavailable(
                with_unsettled(
                    f"runtime.vram_budget_gb ({budget_gb}) is {need_mb:.0f} MiB, more than the device holds "
                    f"({detail}); lower the budget in the profile"
                )
            )
        busy = {d: readings[d].free_mb for d in devices if readings[d].free_mb < need_mb}
        if not busy:
            return {d: readings[d] for d in devices}
        remaining = deadline - clock()
        if remaining <= 0:
            detail = ", ".join(f"GPU {d}: {free:.0f} MiB free" for d, free in sorted(busy.items()))
            raise DeviceBusy(
                with_unsettled(f"{detail}; the budget is {need_mb:.0f} MiB (waited {timeout_s} s)")
            )
        if stop_s is None or sleep is not time.sleep:
            # an injected pacing double keeps its calls (the `poll_s` override oracle,
            # `tests/dedup/test_tfupc_vram_check.py:90`); the loop head still ends the wait at a recorded stop
            sleep(min(poll_s, remaining))
            continue
        with cancel.publications:
            pause = time.monotonic() + min(poll_s, remaining)
            # the loop head turns a recorded stop into `Cancelled`; until then wait for the pause or the stop
            while cancel.first_stop() is None and cancel.wait_due(
                cancel.publications,
                cancel.earliest(pause, cancel.stop_cutoff(stop_s)),
                heartbeat=cancel.POLL_S,  # a recorded signal press appends without a notification
            ):
                pass


def read_allowance(probe: object) -> float:
    """How long a probe's read may run once started (`VramProbe.allowance_s`). The 0.0 fallback is test-only: every
    production probe is an `NvidiaSmiProbe`, and the protocol requires the member; only an untyped labelled double that
    answers at once reaches it."""
    return float(getattr(probe, "allowance_s", 0.0))


def check_returned(
    probe: VramProbe,
    baseline: Mapping[int, VramReading],
    tolerance_mb: float,
    *,
    deadline: float | None = None,
    poll_s: float | None = None,
    close_deadline: float | None = None,
) -> dict[int, VramReading]:
    """After the pass: used VRAM may exceed the baseline by at most `tolerance_mb`, else `VramNotReturned`. Less
    than the baseline is fine (another session may have freed memory). Returns the readings.

    With `deadline` and `poll_s` (T-GPUSTART, decision 520: the window is `worker_exit_timeout_s`, the pause
    `runtime.vram_check.poll_s`) a reading above the baseline is read again after each pause until it is back within
    tolerance or the read at `deadline` still shows it; then the last excess is raised. The driver frees a CUDA
    context seconds after the process exit, so one read right after the exit is not evidence of a leak. A device that
    disappears is never waited for.

    Fix round 1 (F1, F2, D2-2): the last pause ends at `deadline` and one read starts there, so a window shorter than
    `poll_s` still reads at its exit and at its deadline; a read started by `deadline` may run to `close_deadline`
    (default `deadline` + the probe's `read_allowance`), never cut to a zero budget."""
    read_until = getattr(probe, "read_until", None)
    read_end = close_deadline
    if read_end is None and deadline is not None:
        read_end = deadline + read_allowance(probe)
    while True:
        after: dict[int, VramReading] = read_until(read_end) if read_until is not None else probe.read()
        gone = [d for d in baseline if d not in after]
        if gone:
            raise VramNotReturned(f"device(s) {gone} are no longer listed by nvidia-smi after the pass")
        grown = {
            d: after[d].used_mb - base.used_mb
            for d, base in baseline.items()
            if after[d].used_mb - base.used_mb > tolerance_mb
        }
        if not grown:
            return {d: after[d] for d in baseline}
        now = time.monotonic()
        if deadline is None or poll_s is None or now >= deadline:
            detail = ", ".join(f"GPU {d}: +{g:.0f} MiB" for d, g in sorted(grown.items()))
            raise VramNotReturned(
                f"VRAM is above the baseline after the pass ({detail}; tolerance {tolerance_mb} MiB)"
            )
        pause = min(now + poll_s, deadline)  # the last pause ends at the deadline, where one more read starts
        with cancel.publications:  # a bounded pause: every wake re-reads the clock, never past `pause`
            while cancel.wait_due(cancel.publications, pause):
                pass
