"""Errors of the GPU pass. Each names what to do; none is retried silently."""

from __future__ import annotations


class GpuPassError(RuntimeError):
    """The pass ended with shards undone, or a worker pool that could not finish."""


class GpuPassInputError(GpuPassError):
    """The decode pass index of a source is missing or stale: run the decode pass first."""


class GpuPassStale(LookupError):
    """A reader met a shard that is missing, or was written under another stage hash than the one asked for."""


class DeviceUnavailable(GpuPassError):
    """A configured GPU is not there (or `nvidia-smi` is missing). Never answered with a silent CPU run."""


class DeviceBusy(GpuPassError):
    """A configured GPU kept less free VRAM than `runtime.vram_budget_gb` for the whole wait (standing rule S07)."""


class VramNotReturned(GpuPassError):
    """After every process of the pass stopped, a device holds more VRAM than the baseline plus the tolerance."""


class VramBudgetExceeded(GpuPassError):
    """A shard's measured peak VRAM is above `runtime.vram_budget_gb`: the declared `vram_gb` values are wrong."""


class ArtifactError(GpuPassError):
    """A model file is missing, outside `paths.models_dir`, or does not match the registry's size or SHA-256."""


class ModelLoadError(GpuPassError):
    """An adapter could not load its model. Fatal for the worker: the same load would fail for every shard."""


class ModelContractError(GpuPassError):
    """A model answered with something the slot cannot use (wrong width, missing label, wrong device)."""
