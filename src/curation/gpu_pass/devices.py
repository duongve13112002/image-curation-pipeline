"""Device discovery and the VRAM discipline of AGENTS.md section 8 (standing rule S07, decision 85).

The parent reads per-device memory with `nvidia-smi` (a subprocess: no CUDA context, no torch import), waits while a
GPU has less free VRAM than the budget, and after the pass compares used VRAM with the baseline. A busy or missing GPU
is never answered with a CPU run."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from curation import cancel
from curation.teardown import ProcessEnd, Unsettled, rank

from .errors import DeviceBusy, DeviceUnavailable, VramNotReturned
from .settings import GpuPassSettings

MIB_PER_GIB = 1024  # protocol-bound: the unit nvidia-smi reports in (MiB) against the profile's GiB budget
PROBE_REAP_S = cancel.FORCED_STEP_S  # safety-bound: wait for the exit code of a probe this code killed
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


def _run(argv: list[str], timeout_s: float) -> str:
    """Run the probe as a registered child (`curation.cancel`): announced before its start, adopted when the start
    returns, and killed by handle by the forced exit of a third Ctrl-C. An external executable has no parent watch:
    where a hard exit could leave it behind, `external_argv` gives it one or refuses the launch before a child
    exists. Whatever ends the exchange early (the timeout, a pipe error, an interrupt), the child is ended through
    its settlement record (`ProcessEnd`: kill, a bounded wait for the exit code, the pipes closed only once the exit
    is known and under their own bound) before the cause propagates (R6-4, R7-2). Every error of that cleanup is
    ranked with the cause (`rank`: the first genuine terminal is raised, the others are its notes). A probe not
    seen to exit, or whose pipes are not closed, stays owned (`unsettled`): the raised error names its PID, and the
    next probe tries again to end it."""
    _settle_owned()
    with cancel.children.starting("VRAM probe", argv[0]) as slot:
        proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            cancel.external_argv(argv), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        slot.adopt(proc)
    failure: BaseException | None = None
    # in flight before the probe (the check runs in a teardown): never mistaken for ours
    outer = sys.exception()
    try:
        out, err = proc.communicate(timeout=timeout_s)
    except BaseException as exc:  # noqa: BLE001 - re-raised below, after the child is ended
        end = ProcessEnd(proc, (proc.stdin, proc.stdout, proc.stderr))
        errors = _PROBES.attempt(end, PROBE_REAP_S)
        failure = rank([exc, *errors], what=f"ending the VRAM probe pid {proc.pid} failed", outer=outer)
        if not end.settled:
            failure.add_note(_unsettled_note(end))
    if failure is not None:
        raise failure
    if proc.returncode != 0:
        raise DeviceUnavailable(f"nvidia-smi exited with {proc.returncode}: {err.strip()[:200]}")
    return out


# probes this process started and could not settle: still its to end, whatever pass ran them
_PROBES = Unsettled()
_owned = _PROBES.records


def unsettled() -> list[ProcessEnd]:
    """The probes not seen to exit, or whose pipes are not closed: owned until their record reads settled."""
    return _PROBES.snapshot()


def unsettled_notes() -> list[str]:
    """One line per probe still owned, with its PID: every VRAM read result names them while they are owned, the
    failed ones in their message (`NvidiaSmiProbe.read`) and the others in the pass report (`check_vram_returned`),
    not only the read that left the probe behind."""
    return [_unsettled_note(end) for end in unsettled()]


def _unsettled_note(end: ProcessEnd) -> str:
    """Why a probe stays owned, with its PID: the text the VRAM report carries (R7-2)."""
    if end.code is None:
        return (
            f"the VRAM probe pid {end.pid} was not seen to exit after the kill: the process and its pipes stay "
            "owned"
        )
    return f"the VRAM probe pid {end.pid} exited ({end.code}) but its pipes are not closed: they stay owned"


def _settle_owned() -> None:
    """Before a new probe: one more attempt on every probe still owned (`Unsettled.retry`), with no wait for an
    exit code and one poll interval for a pipe close. An ordinary error leaves the probe owned and the new probe
    runs; a terminal one the attempt itself raised propagates, also with the probe still owned."""
    _PROBES.retry(0.0, cancel.SWEEP_POLL_S, "ending the VRAM probe")


class NvidiaSmiProbe:
    """The real probe. `runner` is for tests (a labelled double that returns canned output)."""

    def __init__(self, timeout_s: float, runner: Runner | None = None, executable: str | None = None) -> None:
        self._timeout = timeout_s
        self._runner = runner or _run
        self._exe = executable

    def read(self) -> dict[int, VramReading]:
        # every failed read leaves through `_evidence`: its message names each probe still owned (`unsettled`), the
        # one this read left and the ones earlier reads left, for as long as they are owned
        exe = self._exe or shutil.which("nvidia-smi")
        try:
            if exe is None:
                raise DeviceUnavailable(
                    "nvidia-smi is not on PATH: the GPU cannot be checked (compute is gpu)"
                )
            argv = [exe, f"--query-gpu={_QUERY_FIELDS}", "--format=csv,noheader,nounits"]
            return parse_nvidia_smi_csv(self._runner(argv, self._timeout))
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


def wait_for_free(
    probe: VramProbe,
    devices: tuple[int, ...],
    budget_gb: float,
    timeout_s: float,
    poll_s: float,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict[int, VramReading]:
    """Wait until every device has at least `budget_gb` free, then return the readings (the baseline). Another
    session's process means wait and look again (S07), never kill; on timeout `DeviceBusy`. Every failed outcome
    is a VRAM read result: its text names each probe still owned (`with_unsettled`; review 1, R5)."""
    need_mb = budget_gb * MIB_PER_GIB
    deadline = clock() + timeout_s
    while True:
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
        if clock() >= deadline:
            detail = ", ".join(f"GPU {d}: {free:.0f} MiB free" for d, free in sorted(busy.items()))
            raise DeviceBusy(
                with_unsettled(f"{detail}; the budget is {need_mb:.0f} MiB (waited {timeout_s} s)")
            )
        sleep(poll_s)


def check_returned(
    probe: VramProbe, baseline: Mapping[int, VramReading], tolerance_mb: float
) -> dict[int, VramReading]:
    """After the pass: used VRAM may exceed the baseline by at most `tolerance_mb`, else `VramNotReturned`. Less
    than the baseline is fine (another session may have freed memory). Returns the readings."""
    after = probe.read()
    grown = {
        d: after[d].used_mb - base.used_mb
        for d, base in baseline.items()
        if d in after and after[d].used_mb - base.used_mb > tolerance_mb
    }
    gone = [d for d in baseline if d not in after]
    if gone:
        raise VramNotReturned(f"device(s) {gone} are no longer listed by nvidia-smi after the pass")
    if grown:
        detail = ", ".join(f"GPU {d}: +{g:.0f} MiB" for d, g in sorted(grown.items()))
        raise VramNotReturned(
            f"VRAM is above the baseline after the pass ({detail}; tolerance {tolerance_mb} MiB)"
        )
    return {d: after[d] for d in baseline}
