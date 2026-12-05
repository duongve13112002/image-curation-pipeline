"""The worker of the GPU pass: one process per configured GPU (or per `gpu_pass.cpu_processes` on the CPU).

It opens its own `Storage` (processes of one run never share a probe prefix), loads models on demand through the
`ModelHost`, processes the shards the parent sends one at a time, and on `stop` (or any failure) unloads and exits.
Messages to the parent (tuples): ("ready", worker), ("done", worker, ShardResult),
("error", worker, shard or None, text, fatal), ("exit", worker, close error or None)."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from curation.storage import Storage, StorageSettings
from curation.storage.pool import converted_text

from .adapters import AdapterFactory
from .environment import CUDA_ORDER as CUDA_ORDER
from .environment import pin_caches, set_cuda_device_order
from .errors import ArtifactError, ModelContractError, ModelLoadError, VramBudgetExceeded
from .host import ModelHost, pack_groups
from .passes import PassSpec
from .plan import ShardJob
from .settings import GpuPassSettings
from .shard import ShardProcessor

# errors that every later shard would hit again: the worker reports them as fatal and exits
FATAL_ERRORS = (ModelLoadError, ArtifactError, VramBudgetExceeded, ModelContractError)


@dataclass(frozen=True)
class WorkerArgs:
    worker_id: int
    compute: str  # "gpu" or "cpu"
    device_index: int | None  # the `runtime.gpus` id for a GPU worker
    project_root: str
    run_id: str
    storage_settings: StorageSettings
    settings: GpuPassSettings
    stage_hash: str
    adapter_factory: AdapterFactory
    # None: the early pass of `settings` under `stage_hash`, as before the field existed (`gpu_pass/passes.py`)
    spec: PassSpec | None = None
    writer_session: str | None = None
    writer_fence: str | None = None
    module_cache: str | None = None


def device_string(args: WorkerArgs) -> str:
    """The device the adapters get. A GPU worker sees exactly one GPU (`CUDA_VISIBLE_DEVICES`), so it is `cuda:0`."""
    return "cuda:0" if args.compute == "gpu" else "cpu"


def pin_worker_caches(root: Path, cache_dir: str, module_cache: str | None) -> None:
    if module_cache is None:
        raise RuntimeError("run module cache was not provided")
    pin_caches(root, cache_dir, modules=Path(module_cache))
    os.environ["CURATION_MODULE_CACHE"] = module_cache
    sys.dont_write_bytecode = True


def process_entry(args: WorkerArgs, jobs: Any, results: Any) -> None:
    """Entry of a spawned process: pin the caches and the visible GPU BEFORE any library import, then work."""
    root = Path(args.project_root)
    pin_worker_caches(root, args.settings.cache_dir, args.module_cache)
    if args.compute == "gpu" and args.device_index is not None:
        set_cuda_device_order()
        os.environ["CUDA_VISIBLE_DEVICES"] = str(args.device_index)
    worker_main(args, jobs, results)


def _text(exc: BaseException) -> str:
    # total (decision 523): a raising `__class__` or `__str__` must not turn a retryable job failure into a fatal one
    return converted_text(exc)


def worker_main(args: WorkerArgs, jobs: Any, results: Any) -> None:
    wid = args.worker_id
    store: Storage | None = None
    host: ModelHost | None = None
    processor: ShardProcessor | None = None
    close_error: str | None = None
    try:
        root = Path(args.project_root)
        store = Storage.open(
            args.storage_settings,
            root,
            args.run_id,
            worker_session=args.writer_session,
            worker_fence=args.writer_fence,
        )
        settings = args.settings
        host = ModelHost(args.adapter_factory, root, settings.models_dir, device_string(args))
        budget = settings.vram_budget_gb if args.compute == "gpu" else float("inf")
        groups = pack_groups(settings.models(), budget)
        label = f"{args.compute}:{args.device_index}" if args.device_index is not None else args.compute
        processor = ShardProcessor(store, settings, args.stage_hash, host, groups, label, args.spec)
        results.put(("ready", wid))
        while True:
            message = jobs.get()
            if message[0] == "stop":
                break
            job: ShardJob = message[1]
            try:
                result = processor.run(job)
                result.worker_id = wid
                result.process_loads = host.loads
                # T-030: `result.timing` carries the shard's timing numbers; the parent writes the timing file
                results.put(("done", wid, result))
            except FATAL_ERRORS as exc:
                results.put(("error", wid, job.shard_id, _text(exc), True))
                break
            except Exception as exc:  # noqa: BLE001 - reported, the parent decides about a retry
                if processor.unsettled_heads:
                    # T-S2OVERLAP R1-1: a CPU head still runs in its adapter after the teardown cutoff; reusing or
                    # unloading that adapter would enter it from a second thread. Fatal: the parent stops sending
                    # this worker shards and its pass teardown stops and reaps the process (as a timed-out shard's)
                    heads = ", ".join(sorted(processor.unsettled_heads))
                    text = f"{_text(exc)}; worker retired: CPU head {heads} still running after the teardown cutoff"
                    results.put(("error", wid, job.shard_id, text, True))
                    break
                results.put(("error", wid, job.shard_id, _text(exc), False))
            except BaseException as exc:  # KeyboardInterrupt, SystemExit: report and leave
                results.put(("error", wid, job.shard_id, _text(exc), True))
                break
    except BaseException as exc:  # noqa: BLE001 - a failed start is fatal for this worker
        results.put(("error", wid, None, _text(exc), True))
    finally:
        retain = processor.unsettled_heads if processor is not None else set()
        closers = (
            (lambda: host.close(retain)) if host else None,  # never unload an adapter a head still runs in
            (lambda: store.close(args.run_id)) if store else None,
        )
        for closer in closers:
            if closer is None:
                continue
            try:
                closer()
            except BaseException as exc:  # noqa: BLE001 - both are tried; the first failure is reported
                close_error = close_error or _text(exc)
        results.put(("exit", wid, close_error))
