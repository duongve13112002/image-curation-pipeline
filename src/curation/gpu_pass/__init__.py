"""The S2 GPU pass: main embedding, SSCD copy descriptor and baseline head scores over the S1 thumbnails, one read per
shard, on one or many GPUs (docs/stages/S2-gpu-pass.md). Entry point: `run_gpu_pass(store, settings, run_id=...)`.

Importing this package needs no GPU library: torch and the model libraries are imported inside the adapters, in the
worker processes."""

from .errors import (
    ArtifactError,
    DeviceBusy,
    DeviceUnavailable,
    GpuPassError,
    GpuPassInputError,
    GpuPassStale,
    ModelContractError,
    ModelLoadError,
    VramBudgetExceeded,
    VramNotReturned,
)
from .plan import STAGE, ShardJob, plan_jobs
from .reader import check_current, read_tables
from .run import PassReport, run_gpu_pass
from .settings import GpuPassConfigError, GpuPassSettings, ModelSpec, SlotSpec
from .shard import ShardResult
from .stagehash import stage_hash_of

__all__ = [
    "STAGE",
    "ArtifactError",
    "DeviceBusy",
    "DeviceUnavailable",
    "GpuPassConfigError",
    "GpuPassError",
    "GpuPassInputError",
    "GpuPassSettings",
    "GpuPassStale",
    "ModelContractError",
    "ModelLoadError",
    "ModelSpec",
    "PassReport",
    "ShardJob",
    "ShardResult",
    "SlotSpec",
    "VramBudgetExceeded",
    "VramNotReturned",
    "check_current",
    "plan_jobs",
    "read_tables",
    "run_gpu_pass",
    "stage_hash_of",
]
