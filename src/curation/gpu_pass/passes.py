"""The two passes S2 can run and the one record that tells them apart (T-030 Part 3, decision 425).

`gpu_pass.schedule.mode: eager` has one pass: every enabled slot over every shard, state stage `gpu_pass`. `lazy` has
two: the early pass (the early slots, the same stage name, its own hash) and the late pass, which runs the deferred
heads on the contents of the elected representatives only and commits under the stage `gpu_pass_late`.

Parent, worker and shard writer share one body. What differs travels in a `PassSpec` built once by the parent: the
state stage, its hash and hash parts, the adoption rule, the slot view and the safe-point name. Nothing in the body
names a stage constant, so the late pass can never write a `gpu_pass` state and the early pass never a late one."""

from __future__ import annotations

import dataclasses
import hashlib
from dataclasses import dataclass

from curation.profile.enums import SCHEDULE_LAZY
from curation.storage import StageAdoption

from . import stagehash
from .adopt import adoption_of, hash_parts
from .plan import LATE_STAGE, STAGE
from .settings import GpuPassConfigError, GpuPassSettings

# bump when a late table layout, a score formula or a row rule changes: it enters the late stage hash
LATE_CODE_VERSION = "gpu_pass_late.v1"
EARLY_SAFE_POINT = "S2 gpu_pass"  # protocol-bound: the stage named by a cooperative stop
LATE_SAFE_POINT = "S2 gpu_pass_late"  # protocol-bound: the same, for the late pass


@dataclass(frozen=True)
class PassSpec:
    stage: str  # the state stage: `registry/state/<stage>/<shard>.json`
    stage_hash: str
    parts: dict[str, str]  # the hash components written with every shard state (`storage/adopt.py`)
    adopt: StageAdoption | None  # None: a committed shard is kept only under the exact hash
    settings: GpuPassSettings  # the slot view: `settings.slots` are exactly the slots this pass runs
    safe_point: str
    # the late pass: every job must name its contents, so a whole-shard image job can never reach it
    selected_only: bool = False
    # the code version written in a shard's meta; None: the early pass's, as before the field existed
    code_version: str | None = None


def early_spec(settings: GpuPassSettings) -> PassSpec:
    """The pass that writes `gpu_pass`: every slot in eager, the early slots in lazy. Built from the same functions
    the readers use (`stage_hash_of`, `adoption_of`), so runner and readers hold one identity."""
    return PassSpec(
        STAGE,
        stagehash.stage_hash_of(settings),
        hash_parts(settings),
        adoption_of(settings),
        settings,
        EARLY_SAFE_POINT,
    )


def late_view(settings: GpuPassSettings) -> GpuPassSettings:
    """The settings as the late pass sees them: `slots` are the deferred heads. Refused outside lazy mode."""
    if settings.schedule_mode != SCHEDULE_LAZY:
        raise GpuPassConfigError("the late pass exists only under gpu_pass.schedule.mode: lazy")
    for slot in settings.late:
        if slot.detector is not None and slot.detector.min_nsfw_level is not None:
            # rule R4 of `curation.schedule` keeps a gated slot early: its gate reads rows of the same pass
            raise GpuPassConfigError(f"slot {slot.slot} is gated by another slot's score and cannot run late")
    return dataclasses.replace(settings, slots=settings.late, late=())


def late_stage_hash(view: GpuPassSettings, versions: dict[str, str] | None = None) -> str:
    """Hash of the late stage: the late slots' full view (model, identity, label, detector), the libraries of their
    adapters and the late code version. `view` is `late_view(settings)`."""
    body = stagehash.canonical(
        {
            "stage": LATE_STAGE,
            "keys": view.hash_view(),
            "libraries": versions if versions is not None else stagehash.library_versions(view),
            "code_version": LATE_CODE_VERSION,
        }
    )
    return "sha256:" + hashlib.sha256(body).hexdigest()


def late_spec(settings: GpuPassSettings) -> PassSpec:
    """The pass that writes `gpu_pass_late`. No adoption: a late shard is current only under the exact hash, and
    `runtime.adopt_stale_config` cannot list the stage."""
    view = late_view(settings)
    return PassSpec(
        LATE_STAGE,
        late_stage_hash(view),
        hash_parts(view, code=LATE_CODE_VERSION),
        None,
        view,
        LATE_SAFE_POINT,
        selected_only=True,
        code_version=LATE_CODE_VERSION,
    )
