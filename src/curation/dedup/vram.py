"""The VRAM discipline of S4's GPU search (AGENTS.md section 8, standing rule S07; review T-011b, T-FUP-C).

Like S2 and S3, the search phase on `dedup.candidate_search.compute: gpu` reads the free VRAM of the devices and waits
for the budget before it builds anything (`runtime.vram_check.before`), and after the searcher is released compares the
used VRAM with that baseline (`after_must_match_baseline`, `tolerance_mb`). Unlike S2 and S3 the search runs in the
calling process (no worker to stop), so the CUDA context of this process stays resident after the searcher is gone and
counts against `tolerance_mb`: a difference beyond it is reported and raised, never ignored. Every value is a profile
value (`runtime.vram_check.*`, `runtime.gpus`, `runtime.vram_budget_gb`); nothing here imports torch or faiss."""

from __future__ import annotations

import gc
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from curation import cancel
from curation.gpu_pass import devices
from curation.gpu_pass.devices import VramProbe, VramReading
from curation.gpu_pass.errors import GpuPassError
from curation.gpu_pass.wave_vram import current as wave_vram_owner
from curation.teardown import OperationCutoff

from .errors import DedupError
from .settings import DedupSettings


@dataclass
class VramRecord:
    """What the guard read: per device used MiB before the search and after it (empty when nothing was read)."""

    baseline: dict[int, VramReading] = field(default_factory=dict)
    after: dict[int, VramReading] = field(default_factory=dict)
    error: str = ""

    def counts(self) -> dict[str, object]:
        """JSON-friendly form for the phase counts; empty when the check did not run."""
        if not self.baseline:
            return {}
        out: dict[str, object] = {
            "baseline_used_mb": {str(d): r.used_mb for d, r in sorted(self.baseline.items())}
        }
        if self.after:
            out["after_used_mb"] = {str(d): r.used_mb for d, r in sorted(self.after.items())}
        if self.error:
            out["error"] = self.error
        return out


def _exit_s(gpu: Any) -> float:
    """S4's VRAM return window, the S2 exit key; its sentinel is refused here, where S4 checks the GPU (R2-5)."""
    from curation.gpu_pass.settings import GpuPassConfigError, measured

    return measured(gpu.worker_exit_timeout_s, "gpu_pass.worker_exit_timeout_s", GpuPassConfigError)


def settle_after_stop(settings: DedupSettings) -> float:
    """S4's settle bound after a recorded stop (T-GPUSTART fix round 1, D2-6), read by the compose wave: the search
    work before the guard ends by stop + C, then, when the VRAM return is checked, one exit window of polling
    (`gpu_pass.worker_exit_timeout_s`), the last read in flight (`runtime.vram_check.query_timeout_s`) and its reap
    (C), then the CPU tail (C): 3C + E + Q. Without a GPU return check (CPU search or a check turned off): 2C."""
    gpu = settings.gpu_pass
    check = gpu.vram_check
    c = gpu.teardown_timeout_s
    if settings.compute == "gpu" and check.before and check.after_must_match_baseline:
        return 3 * c + _exit_s(gpu) + check.query_timeout_s
    return 2 * c


@contextmanager
def vram_guard(
    settings: DedupSettings,
    probe: VramProbe | None = None,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Iterator[VramRecord]:
    """Wrap the GPU search: baseline before (waiting for a free GPU), comparison after. A CPU search, or a profile with
    `runtime.vram_check.before: false`, runs unguarded and never starts `nvidia-smi`. `probe` is injectable (a labelled
    double in tests); the default is `nvidia-smi` with `runtime.vram_check.query_timeout_s`. The caller must have dropped
    its searcher before the block ends, or the after reading still includes it."""
    record = VramRecord()
    gpu = settings.gpu_pass
    check = gpu.vram_check
    if settings.compute != "gpu" or not check.before:
        yield record
        return
    the_probe = probe or devices.NvidiaSmiProbe(
        check.query_timeout_s, teardown_s=settings.gpu_pass.teardown_timeout_s
    )
    owner = wave_vram_owner()
    try:
        baseline = owner.baseline if owner is not None else devices.device_baseline
        _, record.baseline = baseline(gpu, the_probe, sleep=sleep, clock=clock)
    except GpuPassError as problem:
        raise DedupError(f"before the GPU search: {problem}") from problem
    primary: BaseException | None = None
    try:
        yield record
    except BaseException as exc:
        primary = exc
        raise
    finally:
        if check.after_must_match_baseline and owner is None:
            gc.collect()  # a searcher in a reference cycle would otherwise still hold its device memory
            try:
                # T-GPUSTART (decision 520): the VRAM return window is the GPU exit key, never the CPU clock
                deadline = time.monotonic() + _exit_s(gpu)
                record.after = devices.observe_probe(
                    "dedup",
                    "VRAM return query",
                    gpu.teardown_timeout_s,
                    lambda: devices.check_returned(
                        the_probe, record.baseline, check.tolerance_mb, deadline=deadline, poll_s=check.poll_s
                    ),
                    # D2-2: a read started by the poll deadline keeps the probe's query allowance
                    close_deadline=deadline + devices.read_allowance(the_probe),
                )
            except (GpuPassError, OperationCutoff) as problem:
                record.error = str(problem)
                if primary is None:
                    raise DedupError(f"after the GPU search: {problem}") from problem
            finally:
                # R2-P3-2: the bounded VRAM step ended (returned or raised); the reads after it observe from here,
                # as S2 and S3 do after theirs
                cancel.observe()
