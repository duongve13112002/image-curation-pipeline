"""Helpers of the GPU-pass tests: explicit profile values (no test relies on a default), tiny model files with real
sizes and hashes, a decoded synthetic tree, labelled launcher and probe doubles. Every value is a test value."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import queue
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pyarrow as pa

from checkout_guard import refuse_checkout_target
from curation.decode import DecodeSettings, PassReport
from curation.gpu_pass import GpuPassSettings, run_gpu_pass
from curation.gpu_pass import PassReport as GpuReport
from curation.gpu_pass.adapters import AdapterFactory
from curation.gpu_pass.devices import VramReading
from curation.gpu_pass.launch import WorkerHandle
from curation.gpu_pass.modelstore import ensure_models
from curation.gpu_pass.worker import WorkerArgs, worker_main
from curation.storage import Storage
from gp_doubles import FaultPlan, factory_for
from stage_helpers import MAX_IMAGE_PIXELS, jpeg, open_store, profile_values, run_inline, write_tree


def rewrite_decode_column(store: Storage, filename: str, column: str, value: Any) -> None:
    """Test-only: commit one changed decode row and publish its new index."""
    from curation.decode import read_index
    from curation.decode.index import index_shard_id, write_index

    entries = read_index(store, "main")
    entry = entries[0]
    state = store.read_state("decode", entry.shard_id)
    index = store.read_state("decode_index", index_shard_id("main"))
    assert state is not None and index is not None
    with store.shard_writer("decode", entry.shard_id, state.stage_hash, state.input_digest) as writer:
        for f in state.files:
            name = f.key.rpartition("/")[2]
            if name == filename:
                table = store.read_table(state, f.key)
                values = table[column].to_pylist()
                values[0] = value(values[0])
                writer.write_parquet(
                    name,
                    table.set_column(
                        table.schema.get_field_index(column),
                        column,
                        pa.array(values, type=table.schema.field(column).type),
                    ),
                )
            else:
                writer.write_bytes(name, store.read_listed(state, f.key))
    entries[0] = dataclasses.replace(entry, attempt_id=writer.result.attempt_id)
    write_index(store, index.stage_hash, "main", entries)


# test-only: the model folder of a temporary project root. Not `models`: `purge_tmp.py` refuses a tree that holds a
# directory of that name (AGENTS.md section 6), and `paths.models_dir` is any validated project directory.
MODELS_DIR = "model-store"
MODEL_IDS = ("siglip2-so400m", "sscd-disc-mixup", "topiq-nr", "freepik-nsfw", "watermark-siglip2")
SIGLIP_DIM = 16  # test-only widths of the double's vectors
SSCD_DIM = 8
_ADAPTER = {
    "siglip2-so400m": "siglip2_vision",
    "sscd-disc-mixup": "torchscript_descriptor",
    "topiq-nr": "pyiqa_metric",
    "freepik-nsfw": "hf_image_classifier",
    "watermark-siglip2": "hf_image_classifier",
}


def write_model_files(root: Path) -> dict[str, dict[str, Any]]:
    """One tiny weight file per model under `<root>/models/<id>/weights.bin`; returns the registry entries."""
    refuse_checkout_target(root)  # T-012e: never the repository's own `models/`
    registry: dict[str, dict[str, Any]] = {}
    for n, model_id in enumerate(MODEL_IDS):
        data = f"weights of {model_id}".encode() * (n + 1)
        path = root / MODELS_DIR / model_id / "weights.bin"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        adapter = _ADAPTER[model_id]
        entry: dict[str, Any] = {
            "adapter": adapter,
            "source": "huggingface",
            "path": None,
            "repository": f"repo/{model_id}",
            "revision": "rev-a",
            "files": [
                {
                    "path": "weights.bin",
                    "size_bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            ],
            "precision": "fp16",
            "batch_size": 4,
            "vram_gb": 1.0,
            "input": {
                "resize": "squash",
                "size": 12,
                "resample": "BILINEAR",
                "mean": [0.5, 0.5, 0.5],
                "std": [0.25, 0.25, 0.25],
            },
        }
        if adapter in ("siglip2_vision", "torchscript_descriptor"):
            entry["output_dim"] = SIGLIP_DIM if model_id == "siglip2-so400m" else SSCD_DIM
        if adapter == "pyiqa_metric":
            entry["metric"] = "metric-test"
            entry["input"] = {
                "resize": "none",
                "size": None,
                "resample": "BICUBIC",
                "mean": None,
                "std": None,
            }
        registry[model_id] = entry
    return registry


def ensure_child(root: str, settings: GpuPassSettings, out: Any) -> None:
    """Entry of a spawned process of the download tests: look for (and fetch) the models, report the outcome."""
    try:
        ensure_models(Path(root), settings, settings.models())
        out.put("ok")
    except BaseException as exc:  # noqa: BLE001 - the parent test shows whatever went wrong
        out.put(f"{exc.__class__.__name__}: {exc}")


def fetch_child(root: str, settings: GpuPassSettings, model_id: str, out: Any) -> None:
    """Entry of a spawned process: fetch ONE file of one model and report the outcome. A test kills this process."""
    from curation.gpu_pass.fetch import fetch_file

    try:
        spec = next(m for m in settings.models() if m.model_id == model_id)
        entry = spec.files[0]
        dest = Path(root) / settings.models_dir / model_id / entry.path
        out.put(fetch_file(spec, entry, dest, settings.download, None).outcome)
    except BaseException as exc:  # noqa: BLE001 - the parent test shows whatever went wrong
        out.put(f"{exc.__class__.__name__}: {exc}")


def download_values(**overrides: Any) -> dict[str, Any]:
    """`model_store.download` with test values (a loopback hub that a test starts replaces `hub_endpoint`)."""
    values: dict[str, Any] = {
        "enabled": True,
        "max_total_gb": 1,
        "hub_endpoint": "http://127.0.0.1:9",
        "token_key_file": None,
        "block_kb": 4,
        "parallel_files": 2,
        "timeouts": {"connect_s": 3, "read_s": 3},
        "retries": {"max": 2, "backoff_s": 0},
        # stale_s is large on purpose: a test that is not about staleness must not depend on a stall of a few seconds
        # on a loaded runner. The tests of staleness age the claim file with `os.utime` (or use a small value of their
        # own, with a claim that really is untouched).
        "claim": {"stale_s": 60, "poll_s": 0.05, "wait_timeout_s": 600},
    }
    values.update(overrides)
    return values


def gp_values(root: Path, **overrides: Any) -> dict[str, Any]:
    """Every block `GpuPassSettings.from_values` reads, with test values. `overrides` are dotted paths; `models=` passes a
    whole registry (then no tiny test files are written under `root`, which matters for the real project root)."""
    registry = overrides.pop("models", None)
    values: dict[str, Any] = {
        "integrity": {"max_image_pixels": MAX_IMAGE_PIXELS},
        "input": {
            "sources": [
                {
                    "id": "main",
                    "root": str(root / "in"),
                    "mode": "folder",
                    "concept_csv": "auto",
                    "info_root": None,
                }
            ]
        },
        "paths": {"models_dir": MODELS_DIR, "cache_dir": ".cache"},
        "model_store": {"download": download_values()},
        "runtime": {
            "gpus": [0],
            "vram_budget_gb": 8,
            "teardown_timeout_s": 5,
            "retry_limit": 1,
            "vram_check": {
                "before": True,
                "after_must_match_baseline": True,
                "tolerance_mb": 16,
                "wait_timeout_s": 5,
                "poll_s": 0.5,
                "query_timeout_s": 5,
            },
        },
        "models": registry if registry is not None else write_model_files(root),
        "embedding": {
            "main_model": {"candidates": ["siglip2-so400m"], "chosen": "siglip2-so400m"},
            "copy_descriptor": {"model": "sscd-disc-mixup"},
        },
        "gpu_pass": {
            "compute": "gpu",
            "cpu_processes": 2,
            "decode_threads": 2,
            "prefetch_batches": 2,
            "prepared_buffer_mb": 4096,
            "cpu_head_workers": 2,  # test-only: every helper-built pass exercises the overlapped order
            "profiling": {"sample_s": None},
            "schedule": {"mode": "eager"},
            "shard_timeout_s": 300,  # test-only: the clock includes a cold spawned worker's model load, 60 s flaked under load
            "worker_stop_s": 10,
            "worker_start_timeout_s": 10,  # test-only: generous, a loaded CI spawn stays inside it
            "worker_exit_timeout_s": 10,  # test-only
            "heads": {
                "iqa": {"enabled": True, "model": "topiq-nr"},
                "nsfw_level": {"enabled": True, "model": "freepik-nsfw"},
                "watermark_p": {"enabled": True, "model": "watermark-siglip2", "positive_label": "watermark"},
                "text_area_ratio": {
                    "enabled": False
                },  # T-008b: the tests of the text detector switch it on (test_t008b_*)
                "nudenet": {
                    "enabled": False
                },  # T-008c: the tests of the detector switch it on (test_t008c_*)
            },
        },
    }
    for dotted, value in overrides.items():
        set_in(values, dotted, value)
    return values


def set_in(data: dict[str, Any], dotted: str, value: Any) -> None:
    cur: Any = data
    parts = dotted.replace("[0]", ".0").split(".")
    for part in parts[:-1]:
        cur = cur[int(part)] if part.isdigit() else cur[part]
    if isinstance(cur, list):
        cur[int(parts[-1])] = value
    else:
        cur[parts[-1]] = value


def deleted(values: Mapping[str, Any], dotted: str) -> dict[str, Any]:
    out = copy.deepcopy(dict(values))
    cur: Any = out
    parts = dotted.split(".")
    for part in parts[:-1]:
        cur = cur[part]
    del cur[parts[-1]]
    return out


def settings_of(root: Path, **overrides: Any) -> GpuPassSettings:
    return GpuPassSettings.from_values(gp_values(root, **overrides))


def build_decoded(root: Path, count: int = 10) -> tuple[Storage, DecodeSettings, PassReport]:
    """A synthetic tree of `count` distinct JPEGs in one folder, decoded by the real S0/S1 pass (shards of 4)."""
    write_tree(root / "in", {f"c1/img{i:02d}.jpg": jpeg(seed=i + 1) for i in range(count)})
    decode_settings = DecodeSettings.from_values(profile_values(root, root / "in"))
    store = open_store(root)
    report = run_inline(store, decode_settings)
    return store, decode_settings, report


class FixedProbe:
    """TEST DOUBLE of `nvidia-smi`: a scripted sequence of readings (the last one repeats)."""

    # test-only: how long one read may run once started (`VramProbe.allowance_s`, D2-2). Without it a VRAM return that
    # never comes is read at its deadline with no budget and, under load, reported as an unsettled query instead of
    # `VramNotReturned` (code fix round 1: `test_the_vram_growth_after_the_pass_is_a_defect` failed once so)
    allowance_s = 1.0

    def __init__(self, *steps: Mapping[int, tuple[float, float]]) -> None:
        self._steps = list(steps)
        self.calls = 0

    def read(self) -> dict[int, VramReading]:
        step = self._steps[min(self.calls, len(self._steps) - 1)]
        self.calls += 1
        return {i: VramReading(i, used, total) for i, (used, total) in step.items()}


class _ThreadHandle:
    """TEST DOUBLE of a worker handle: the "process" is a thread of this test process."""

    def __init__(self, thread: threading.Thread) -> None:
        self._thread = thread
        self.pid = None

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    def join(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)

    def terminate(self) -> None:  # a thread cannot be killed; the tests that need a kill use real processes
        return

    def kill(self) -> None:
        return


class ThreadLauncher:
    """TEST DOUBLE of `ProcessLauncher`: workers are threads running the real `worker_main` (same queues, same
    messages). `started` records the arguments of every worker, `threads` the handles."""

    def __init__(self) -> None:
        self.started: list[WorkerArgs] = []
        self.handles: list[_ThreadHandle] = []
        self.job_queues: list[Any] = []

    def new_queue(self) -> Any:
        return queue.Queue()

    def release_workers(self, timeout_s: float = 10.0) -> None:
        """Tell every worker thread to stop and wait for it, so its store closes: a thread cannot be killed, and a worker
        whose parent stopped never receives its stop message (T-TESTHYG2: its open `Storage` kept eight pool threads)."""
        for jobs in self.job_queues:
            jobs.put(("stop",))
        for handle in self.handles:
            handle.join(timeout_s)

    def start(self, args: WorkerArgs, jobs: Any, results: Any) -> WorkerHandle:
        self.started.append(args)
        self.job_queues.append(jobs)
        thread = threading.Thread(target=worker_main, args=(args, jobs, results), daemon=True)
        thread.start()
        handle = _ThreadHandle(thread)
        self.handles.append(handle)
        return handle

    def close_queue(self, q: Any) -> None:
        return


IDLE_GPU = {0: (0.0, 8192.0)}  # test-only reading: one idle 8 GiB GPU


def run_pass(
    store: Storage,
    settings: GpuPassSettings,
    plan: FaultPlan,
    *,
    launcher: Any = None,
    probe: Any = None,
    factory: AdapterFactory | None = None,
    reference_rules: Any = None,
) -> GpuReport:
    """The real parent logic with thread workers and a scripted probe, unless the test passes its own.
    `reference_rules` (folder-mode rules) adds the reference jobs, as the CLI does."""
    return run_gpu_pass(
        store,
        settings,
        run_id="run-g",
        adapter_factory=factory or factory_for(plan),
        launcher=launcher if launcher is not None else ThreadLauncher(),
        probe=probe if probe is not None else FixedProbe(IDLE_GPU),
        sleep=lambda s: None,
        reference_rules=reference_rules,
    )
