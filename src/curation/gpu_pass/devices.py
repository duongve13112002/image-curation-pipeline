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
from curation.teardown import first_terminal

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
    exists. Whatever ends the exchange early (the timeout, a pipe error, an interrupt), the child is killed, its
    exit code is waited for and its pipes are closed before the cause propagates (R6-4), as `subprocess.run` did."""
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
        what = f"ending the VRAM probe pid {proc.pid} failed"
        failure = first_terminal(exc, _end(proc), what=what, outer=outer)
        if proc.poll() is None:
            failure.add_note(f"the VRAM probe pid {proc.pid} was not seen to exit after the kill")
    if failure is not None:
        raise failure
    if proc.returncode != 0:
        raise DeviceUnavailable(f"nvidia-smi exited with {proc.returncode}: {err.strip()[:200]}")
    return out


def _end(proc: subprocess.Popen[str]) -> BaseException | None:
    """Kill the probe by handle, wait `PROBE_REAP_S` for its exit code and close its pipes. Never raises: returns
    what went wrong (ranked by the caller below the error it cleans up after), or None."""
    late: BaseException | None = None
    try:
        proc.kill()  # a no-op on a child that has exited
    except BaseException as exc:  # noqa: BLE001 - returned
        late = exc
    try:
        proc.wait(timeout=PROBE_REAP_S)
    except BaseException as exc:  # noqa: BLE001 - returned
        late = late or exc
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass  # a broken pipe is closed as far as this process is concerned
    return late


class NvidiaSmiProbe:
    """The real probe. `runner` is for tests (a labelled double that returns canned output)."""

    def __init__(self, timeout_s: float, runner: Runner | None = None, executable: str | None = None) -> None:
        self._timeout = timeout_s
        self._runner = runner or _run
        self._exe = executable

    def read(self) -> dict[int, VramReading]:
        exe = self._exe or shutil.which("nvidia-smi")
        if exe is None:
            raise DeviceUnavailable("nvidia-smi is not on PATH: the GPU cannot be checked (compute is gpu)")
        argv = [exe, f"--query-gpu={_QUERY_FIELDS}", "--format=csv,noheader,nounits"]
        try:
            return parse_nvidia_smi_csv(self._runner(argv, self._timeout))
        except subprocess.TimeoutExpired:
            raise DeviceUnavailable(f"nvidia-smi did not answer within {self._timeout} s") from None
        except cancel.Uncontained as exc:  # refused before a child existed: the reason is the message
            raise DeviceUnavailable(f"nvidia-smi was not run: {exc}") from None
        except OSError as exc:
            raise DeviceUnavailable(f"nvidia-smi could not run: {exc.__class__.__name__}") from None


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
    session's process means wait and look again (S07), never kill; on timeout `DeviceBusy`."""
    need_mb = budget_gb * MIB_PER_GIB
    deadline = clock() + timeout_s
    while True:
        readings = probe.read()
        absent = [d for d in devices if d not in readings]
        if absent:
            raise DeviceUnavailable(f"device(s) {absent} disappeared from nvidia-smi")
        small = {d: readings[d].total_mb for d in devices if readings[d].total_mb < need_mb}
        if small:  # waiting cannot help: the budget is larger than the whole device
            detail = ", ".join(f"GPU {d}: {total:.0f} MiB in total" for d, total in sorted(small.items()))
            raise DeviceUnavailable(
                f"runtime.vram_budget_gb ({budget_gb}) is {need_mb:.0f} MiB, more than the device holds ({detail}); "
                "lower the budget in the profile"
            )
        busy = {d: readings[d].free_mb for d in devices if readings[d].free_mb < need_mb}
        if not busy:
            return {d: readings[d] for d in devices}
        if clock() >= deadline:
            detail = ", ".join(f"GPU {d}: {free:.0f} MiB free" for d, free in sorted(busy.items()))
            raise DeviceBusy(f"{detail}; the budget is {need_mb:.0f} MiB (waited {timeout_s} s)")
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
