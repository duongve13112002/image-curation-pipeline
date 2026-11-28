"""Lifecycle bounds of the GPU worker processes of one stage (S2 `gpu_pass`, S3 `concepts.run`; T-GPUSTART,
decision 520). A GPU worker start, its graceful exit, its reap and the VRAM return are bounded by the stage's own keys,
never by the CPU command clock `runtime.teardown_timeout_s`, which keeps only the stop-relative waits: after a
recorded stop a still-starting or still-running worker is killed at stop + `teardown_s` (a start at its start cutoff),
then reaped within `exit_s` of that kill. The third press still forces at `cancel.forced_deadline()` (decision 470)."""

from __future__ import annotations

from dataclasses import dataclass

from curation import cancel


@dataclass(frozen=True, slots=True)
class WorkerBounds:
    start_s: float  # `worker_start_timeout_s`: admission of one worker to its adoption (custody start)
    stop_s: float  # `worker_stop_s`: the graceful-exit window after the stop message at a normal close
    exit_s: float  # `worker_exit_timeout_s`: kill or exit to reaped, relay drained, VRAM back
    teardown_s: float  # `runtime.teardown_timeout_s`: the stop-relative CPU clock

    def start_cutoff(self, admitted: float) -> float:
        """Admission + `start_s`, shortened by a recorded stop to stop + `teardown_s`. Recompute after every wake."""
        cutoff = cancel.earliest(admitted + self.start_s, cancel.stop_cutoff(self.teardown_s))
        assert cutoff is not None
        return cutoff

    def graceful_cutoff(self, now: float) -> float:
        """When a worker still alive after its stop message is killed: now + `stop_s`, or stop + `teardown_s` after a
        recorded stop when that is earlier."""
        cutoff = cancel.earliest(now + self.stop_s, cancel.stop_cutoff(self.teardown_s))
        assert cutoff is not None
        return cutoff

    def settle_after_stop(self, query_s: float) -> float:
        """The stage's whole settle after a recorded stop (T-GPUSTART fix round 1, section 4c), the one formula the
        stage and the compose wave share: C to the graceful kill, E to reaped, E of VRAM polling, then the last VRAM
        read in flight (`query_s`, `runtime.vram_check.query_timeout_s`) and its reap after a kill (C), and the CPU tail
        (C): 3C + 2E + Q. A healthy settle ends far earlier; the wave stops waiting as soon as the stage ended."""
        return 3 * self.teardown_s + 2 * self.exit_s + query_s
