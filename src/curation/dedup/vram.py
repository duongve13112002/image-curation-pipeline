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

from curation.gpu_pass import devices
from curation.gpu_pass.devices import VramProbe, VramReading
from curation.gpu_pass.errors import GpuPassError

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
    try:
        configured = devices.resolve_devices(gpu, the_probe.read())
        record.baseline = devices.wait_for_free(
            the_probe,
            configured,
            gpu.vram_budget_gb,
            check.wait_timeout_s,
            check.poll_s,
            sleep=sleep,
            clock=clock,
        )
    except GpuPassError as problem:
        raise DedupError(f"before the GPU search: {problem}") from problem
    primary: BaseException | None = None
    try:
        yield record
    except BaseException as exc:
        primary = exc
        raise
    finally:
        if check.after_must_match_baseline:
            gc.collect()  # a searcher in a reference cycle would otherwise still hold its device memory
            try:
                record.after = devices.check_returned(the_probe, record.baseline, check.tolerance_mb)
            except GpuPassError as problem:
                record.error = str(problem)
                if primary is None:
                    raise DedupError(f"after the GPU search: {problem}") from problem
