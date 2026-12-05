"""Model groups and the per-process model host.

`pack_groups` splits the models into groups whose declared `vram_gb` fit `runtime.vram_budget_gb`; a GPU that holds
every model runs one group, a smaller one runs the groups one after another. `ModelHost` loads a group on demand,
keeps it while the next request asks for the same group (so a process never loads a model twice for the shards of one
group), frees it when another group is requested and when the process ends."""

from __future__ import annotations

import logging
import sys
import time
from collections.abc import Collection, Sequence
from pathlib import Path

from curation.storage.pool import converted_text
from curation.teardown import _is, first_terminal, is_interrupt, rank

from .adapters import AdapterFactory, ModelAdapter
from .artifacts import VerifyCache, resolve_files, verify_files
from .errors import GpuPassError, ModelLoadError
from .settings import ModelSpec

LOG = logging.getLogger("curation.gpu_pass.host")
EPSILON_GB = 1e-9  # protocol-bound: float slack of the budget comparison


def _discard(adapter: ModelAdapter) -> BaseException | None:
    """Unload an adapter whose `load` raised; its own error is the one that matters, so this one is only logged."""
    try:
        adapter.unload()
    except BaseException as exc:  # noqa: BLE001 - rank the cleanup against the failed load
        LOG.warning("unloading an adapter after a failed load also failed: %s", converted_text(exc))
        return exc
    return None


def pack_groups(models: Sequence[ModelSpec], budget_gb: float) -> tuple[tuple[ModelSpec, ...], ...]:
    """Sequential first-fit in the given order: the group closes when the next model would exceed the budget.
    A model that alone exceeds the budget is a configuration error (the settings refuse it earlier)."""
    groups: list[list[ModelSpec]] = []
    used = 0.0
    for spec in models:
        if spec.vram_gb > budget_gb + EPSILON_GB:
            raise GpuPassError(
                f"models.{spec.model_id}.vram_gb ({spec.vram_gb}) exceeds the budget ({budget_gb})"
            )
        if not groups or used + spec.vram_gb > budget_gb + EPSILON_GB:
            groups.append([])
            used = 0.0
        groups[-1].append(spec)
        used += spec.vram_gb
    return tuple(tuple(g) for g in groups)


class ModelHost:
    """The models loaded in one worker process. Not shared between processes (each GPU has its own worker)."""

    def __init__(
        self,
        factory: AdapterFactory,
        project_root: Path,
        models_dir: str,
        device: str,
        *,
        verify: bool = True,
    ) -> None:
        self._factory = factory
        self._root = project_root
        self._models_dir = models_dir
        self._device = device
        self._verify = verify
        self._loaded: dict[str, ModelAdapter] = {}
        self._verified: VerifyCache = {}  # files whose SHA-256 this process already checked (artifacts.VerifyCache)
        self.loads = 0  # how many adapters this process loaded (reported; a test asserts it)
        self.last_load_s: dict[
            str, float
        ] = {}  # seconds per model loaded by the last `use` (none when reused)
        self.last_load_peak_mb: float | None = None

    @property
    def loaded_ids(self) -> tuple[str, ...]:
        return tuple(self._loaded)

    def use(self, group: Sequence[ModelSpec]) -> dict[str, ModelAdapter]:
        """The adapters of `group`, loaded. The same group asked again reuses what is loaded; another group frees the
        old one first."""
        wanted = [s.model_id for s in group]
        self.last_load_s = {}
        self.last_load_peak_mb = None
        if list(self._loaded) == wanted:
            return dict(self._loaded)
        self.close()
        try:
            for spec in group:
                started = time.perf_counter()
                files = resolve_files(self._root, self._models_dir, spec)
                if self._verify:
                    verify_files(spec, files, self._verified)
                adapter = self._factory(spec)
                try:
                    adapter.load(files, self._device)
                except BaseException as exc:
                    cleanup = _discard(adapter)  # a failed load may already hold device memory
                    if cleanup is not None:
                        selected = first_terminal(exc, cleanup)
                        if selected is not exc:
                            raise selected from exc
                        cleanup.__context__ = None
                        cleanup.__cause__ = exc.__cause__
                        exc.__cause__ = cleanup
                    # rank from the real type and text through the one total conversion (decision 523): `isinstance`
                    # and `__class__` read an overridable attribute, and `str` runs received code
                    if _is(type(exc), ModelLoadError) or is_interrupt(exc):
                        raise
                    raise ModelLoadError(
                        f"models.{spec.model_id}: load failed: {converted_text(exc)}"
                    ) from exc
                self._loaded[spec.model_id] = adapter
                peak = adapter.peak_vram_mb()
                if peak is not None:
                    self.last_load_peak_mb = max(self.last_load_peak_mb or peak, peak)
                self.loads += 1
                # file resolution, hash check (first load only) and load; evidence only (T-030)
                self.last_load_s[spec.model_id] = time.perf_counter() - started
        except BaseException as primary:
            try:
                self.close()
            except BaseException as cleanup:
                selected = first_terminal(primary, cleanup)
                if selected is not primary:
                    raise selected from primary
                cleanup.__context__ = None
                cleanup.__cause__ = primary.__cause__
                primary.__cause__ = cleanup
            raise
        return dict(self._loaded)

    def peak_vram_mb(self) -> float | None:
        peaks = [p for a in self._loaded.values() if (p := a.peak_vram_mb()) is not None]
        return max(peaks) if peaks else None

    def reset_job_peak(self) -> None:
        """Reset the selected device's counter when reusing a CUDA process for another shard."""
        torch = sys.modules.get("torch")
        if self._device.startswith("cuda") and torch is not None and torch.cuda.is_initialized():
            torch.cuda.reset_peak_memory_stats(torch.device(self._device))

    def close(self, retain: Collection[str] = ()) -> None:
        """Unload every adapter; the first error is raised after all were tried. `retain`: adapters a call abandoned
        at a teardown cutoff still runs in (`CpuHeads.unsettled`): they are dropped without `unload`, and their
        memory ends with the worker process the parent reaps (T-S2OVERLAP R1-1)."""
        for model_id in retain:
            self._loaded.pop(model_id, None)
        errors: list[BaseException] = []
        while self._loaded:
            _, adapter = self._loaded.popitem()
            try:
                adapter.unload()
            except BaseException as exc:  # noqa: BLE001 - keep unloading the others, report the first
                errors.append(exc)
        if errors:
            raise rank(errors)
