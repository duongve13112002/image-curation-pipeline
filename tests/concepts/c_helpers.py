"""Helpers of the S3 tests: a tiny multi-language folder tree decoded by the real S0/S1 pass and embedded by the S2 pass
with LABELLED DOUBLES (never live evidence of a model), explicit profile values (no test relies on a default), a text
tower double, and a thread launcher with the shape of the real one. Every value here is a test value."""

from __future__ import annotations

import copy
import functools
import hashlib
import io
import queue
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from curation.concepts.settings import ConceptsSettings
from curation.concepts.worker import ConceptsWorkerArgs, worker_main
from curation.decode import DecodeSettings
from curation.gpu_pass import GpuPassSettings
from curation.gpu_pass.adapters import AdapterFactory, ModelAdapter
from curation.gpu_pass.launch import WorkerHandle
from curation.gpu_pass.settings import ModelSpec
from curation.profile.sentinels import Sentinel
from curation.storage import Storage
from gp_doubles import DoubleAdapter, FaultPlan
from gp_helpers import IDLE_GPU, MODELS_DIR, SIGLIP_DIM, FixedProbe, gp_values, run_pass
from stage_helpers import open_store, profile_values, run_inline, write_tree

DIM = SIGLIP_DIM  # test-only width of the image and text vectors (16)
TEXT_LIMIT = 40  # test-only: a text longer than this many characters counts as truncated by the text double
_PROJECTION = np.random.default_rng(7).normal(size=(DIM, 3))

# test-only colours: one tint per folder so that the image double separates the folders
COLORS = {
    "cats": (220, 40, 40),
    "dogs": (40, 200, 60),
    "a/owl": (40, 60, 220),
    "b/owl": (50, 70, 210),
    "single": (150, 40, 180),
    "Áo bà ba": (230, 210, 40),
    "猫": (220, 50, 200),
    "": (40, 210, 210),
}
COUNTS = {"cats": 6, "dogs": 5, "a/owl": 4, "b/owl": 3, "single": 1, "Áo bà ba": 4, "猫": 3, "": 2}


def tinted_jpeg(color: tuple[int, int, int], seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    arr = np.clip(np.asarray(color, dtype=np.float64) + rng.normal(0, 10, (48, 48, 3)), 0, 255).astype(
        "uint8"
    )
    out = io.BytesIO()
    Image.fromarray(arr).save(out, "JPEG", quality=92)
    return out.getvalue()


def tree_files() -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    seed = 1
    for folder, count in COUNTS.items():
        for i in range(count):
            name = f"img{i:02d}.jpg"
            files[f"{folder}/{name}" if folder else name] = tinted_jpeg(COLORS[folder], seed)
            seed += 1
    files["cats/img00_copy.jpg"] = files[
        "cats/img00.jpg"
    ]  # an identical file in one folder: one distinct content
    files["cats/info.txt"] = "﻿Cats | Kittens | cats\r\nSmall domestic cats.\r\n".encode()
    files["Áo bà ba/info.txt"] = "Áo bà ba | Nón lá | | Khăn rằn\nTrang phục truyền thống miền Nam".encode()
    files["mapping.csv"] = (
        "folder,name,description\n猫,猫 | 子猫,かわいい猫の写真\ndogs,Dogs | Puppies,Friendly dogs\nowl,Owl,A bird\n"
    ).encode()
    return files


def multi_files() -> dict[str, bytes]:
    """A second, tiny tree for QA round 1: one identical file in two folders (`a/p2.jpg` and `b/p1.jpg`, which sort next
    to each other, so the decode pass of 4 files puts both in one shard), keywords of two concepts from the mapping CSV
    (`Alpha` is shared by folders a and b, so one keyword text has two homes) and two folders named by their folder name.
    Four concepts, eight files, seven distinct contents."""
    shared = tinted_jpeg((200, 60, 60), 201)
    return {
        "a/p1.jpg": tinted_jpeg((30, 60, 220), 202),
        "a/p2.jpg": shared,
        "b/p1.jpg": shared,
        "b/p2.jpg": tinted_jpeg((220, 200, 40), 203),
        "c/p1.jpg": tinted_jpeg((40, 200, 60), 204),
        "c/p2.jpg": tinted_jpeg((60, 220, 80), 205),
        "d/p1.jpg": tinted_jpeg((150, 40, 180), 206),
        "d/p2.jpg": tinted_jpeg((170, 60, 160), 207),
        "mapping.csv": b"folder,name,description\na,Alpha | Beta,first folder\nb,Gamma | Delta | Alpha,\n",
    }


# ---- model doubles -------------------------------------------------------------------------------------------
class ClusterVision:
    """S2 double of the image tower: a fixed projection of the image's mean colour, so images of one folder agree."""

    labels: tuple[str, ...] | None = None

    def __init__(self, spec: ModelSpec) -> None:
        self._spec = spec

    def load(self, files: Mapping[str, Path], device: str) -> None:
        return None

    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        out = np.stack([_PROJECTION @ np.asarray(a, dtype=np.float64).mean(axis=(1, 2)) for a in batch])
        return np.asarray(out, dtype=np.float32)

    def peak_vram_mb(self) -> float | None:
        return None

    def unload(self) -> None:
        return None


class TextDouble:
    """S3 double of the text tower: a vector table by text, else a deterministic unit vector from the text's hash.
    `calls` is the list of every batch it was asked to encode (per instance)."""

    labels: tuple[str, ...] | None = None

    def __init__(
        self, spec: ModelSpec, table: tuple[tuple[str, tuple[float, ...]], ...], peak_mb: float | None = None
    ) -> None:
        self._spec = spec
        self._table = dict(table)
        self._peak_mb = peak_mb  # what `peak_vram_mb` reports (None: a CPU-like adapter)
        self.calls: list[list[str]] = []

    def load(self, files: Mapping[str, Path], device: str) -> None:
        missing = [p for p in files.values() if not p.is_file()]
        assert not missing, missing

    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        raise AssertionError("the text double is driven by encode()")

    def encode(self, texts: Sequence[str]) -> tuple[np.ndarray, np.ndarray]:
        self.calls.append(list(texts))
        rows = []
        for t in texts:
            if t in self._table:
                v = np.asarray(self._table[t], dtype=np.float64)
            else:
                seed = int.from_bytes(hashlib.sha256(t.encode("utf-8")).digest()[:8], "big")
                v = np.random.default_rng(seed).normal(size=DIM)
            rows.append(v / np.linalg.norm(v))
        return np.asarray(rows, dtype=np.float32), np.asarray([len(t) > TEXT_LIMIT for t in texts])

    def peak_vram_mb(self) -> float | None:
        return self._peak_mb

    def unload(self) -> None:
        return None


def make_adapter(
    plan: FaultPlan,
    table: tuple[tuple[str, tuple[float, ...]], ...],
    text_peak_mb: float | None,
    spec: ModelSpec,
) -> ModelAdapter:
    if spec.adapter == "siglip2_vision":
        return ClusterVision(spec)
    if spec.adapter == "siglip2_text":
        return TextDouble(spec, table, text_peak_mb)
    return DoubleAdapter(spec, plan)


def factory_for(
    plan: FaultPlan, table: Mapping[str, Sequence[float]] | None = None, text_peak_mb: float | None = None
) -> AdapterFactory:
    """Picklable (a `functools.partial` of a module-level function and frozen values). `text_peak_mb` is the peak VRAM
    the text double reports."""
    frozen = tuple(sorted((k, tuple(v)) for k, v in (table or {}).items()))
    return functools.partial(make_adapter, plan, frozen, text_peak_mb)


# ---- the labelled thread launcher ------------------------------------------------------------------------------
class _Handle:
    def __init__(self, thread: threading.Thread) -> None:
        self._thread = thread
        self.pid = None

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    def join(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)

    def terminate(self) -> None:
        return None

    def kill(self) -> None:
        return None


class ThreadLauncher:
    """TEST DOUBLE of `ProcessLauncher`: workers are threads running the real S3 `worker_main`."""

    def __init__(self) -> None:
        self.started: list[ConceptsWorkerArgs] = []

    def new_queue(self) -> Any:
        return queue.Queue()

    def start(self, args: ConceptsWorkerArgs, jobs: Any, results: Any) -> WorkerHandle:
        self.started.append(args)
        thread = threading.Thread(target=worker_main, args=(args, jobs, results), daemon=True)
        thread.start()
        return _Handle(thread)

    def close_queue(self, q: Any) -> None:
        return None


# ---- profile values -------------------------------------------------------------------------------------------
FOLDER_MODE: dict[str, Any] = {
    "concept_text_file": {"enabled": True, "names": ["info.txt"], "encoding": "utf-8"},
    "reference_folder": {"enabled": True, "name": "reference", "max_images": None, "order": "natural"},
    "concept_csv": {
        "auto_name": "mapping.csv",
        "encoding": "utf-8",
        "header": True,
        "folder_column": 1,
        "name_column": 2,
        "description_column": 3,
        "name_column_enabled": True,
    },
    "keyword_separator": "|",
    "folder_name_format": "spaces",
    "keyword_compare": {"unicode_normalization": "NFC", "case_fold": True},
    "csv_match": {"by": ["relative_folder_path", "leaf_name"], "unicode_normalization": "NFC", "trim": True},
    "precedence": ["text_file", "csv", "folder_name"],
}
CONCEPTS: dict[str, Any] = {
    "top_k": 3,
    "text_model": "siglip2-so400m-text",
    "query_text": {"keyword_join": ", ", "description_join": ". ", "lowercase": True},
    "stats": {"mad_scale": 1.4826, "concept_block": "auto", "host_memory_gb": 1.0},
    "run": {
        "compute": "cpu",
        "cpu_processes": 2,
        "score_block": 4,
        "shard_timeout_s": 60,
        "worker_stop_s": 10,
        "worker_start_timeout_s": 10,  # test-only (T-GPUSTART)
        "worker_exit_timeout_s": 10,  # test-only
        "overlap": True,
        "parent_threads": 2,
    },
    "health": {"coherence_rank_fraction": 0.5, "min_coherence": 0.5},
    "references": {
        "outlier_z": Sentinel("fit_from_reference_outliers"),  # T-REFINFO B3: unfitted, no `far`
        "top_m": 2,  # T-REFINFO B4 test values (arbitrary valid ones)
        "ann": {
            "neighbors": 3,
            "exact_below_references": 1000,
            "index": {"factory": "IVF2,Flat", "nprobe": 2, "train_rows": 1000},
        },
    },
}


def s3_values(root: Path, **overrides: Any) -> dict[str, Any]:
    """Every block `ConceptsSettings.from_values` reads. `overrides` are dotted paths."""
    values = gp_values(root)
    registry = values["models"]
    main = registry["siglip2-so400m"]
    registry["siglip2-so400m-text"] = {
        **copy.deepcopy(main),
        "adapter": "siglip2_text",
        "path": f"{MODELS_DIR}/siglip2-so400m",
        "input": {"resize": "none", "size": None, "resample": "BILINEAR", "mean": None, "std": None},
    }
    values["input"]["folder_mode"] = copy.deepcopy(FOLDER_MODE)
    values["embedding"]["concept_queries"] = ["name", "name_and_description"]
    values["embedding"]["query_pooling"] = "mean"
    values["embedding"]["query_instruction"] = None  # T-020a: null = the model's default prompt
    values["concepts"] = copy.deepcopy(CONCEPTS)
    values["runtime"]["resume"] = True
    for dotted, value in overrides.items():
        cur: Any = values
        parts = dotted.split(".")
        for part in parts[:-1]:
            cur = cur[part]
        cur[parts[-1]] = value
    return values


def s3_settings(root: Path, **overrides: Any) -> ConceptsSettings:
    return ConceptsSettings.from_values(s3_values(root, **overrides))


@dataclass
class Project:
    root: Path
    store: Storage
    gpu: GpuPassSettings
    log_dir: Path
    sources: tuple[dict[str, Any], ...] = ()  # every source in order when the project has more than `main`

    def settings(self, **overrides: Any) -> ConceptsSettings:
        if self.sources:
            overrides.setdefault("input.sources", [dict(s) for s in self.sources])
        return s3_settings(self.root, **overrides)


def pair_files() -> dict[str, bytes]:
    """A tree of two folders, `x` and `y`, so a source of exactly two concepts and one concept pair (test-only)."""
    return {
        "x/p1.jpg": tinted_jpeg((90, 90, 200), 301),
        "x/p2.jpg": tinted_jpeg((100, 100, 210), 302),
        "y/p1.jpg": tinted_jpeg((200, 150, 60), 303),
        "y/p2.jpg": tinted_jpeg((210, 160, 70), 304),
    }


def build_project(
    root: Path,
    files: Mapping[str, bytes] | None = None,
    extra_sources: Mapping[str, Mapping[str, bytes]] | None = None,
    *,
    mode: str = "folder",
    storage_teardown_s: float = 5,
    **overrides: Any,
) -> Project:
    """Decode a tree (S0/S1, the real pass) and embed it (S2, with the labelled doubles, image and reference jobs);
    returns the project. `extra_sources` (id -> files) adds more folder-mode sources after `main`, each with its own
    input root; `mode` is the mode of `main` (`free_style` builds the free-style twin of a tree); `storage_teardown_s`
    is the store's close cutoff (`runtime.teardown_timeout_s`), which S3 workers inherit; `overrides` (dotted S3
    profile paths) set the folder-mode values S0 and S2 read."""
    write_tree(root / "in", dict(files if files is not None else tree_files()))
    decode_values = profile_values(root, root / "in")
    for dotted, value in overrides.items():
        if dotted.startswith("input.folder_mode."):
            cur: Any = decode_values
            parts = dotted.split(".")
            for part in parts[:-1]:
                cur = cur[part]
            cur[parts[-1]] = value
    gpu_values = gp_values(root)
    for values in (decode_values, gpu_values):
        values["input"]["sources"][0]["mode"] = mode
    sources = list(gpu_values["input"]["sources"])
    for source_id, tree in (extra_sources or {}).items():
        write_tree(root / f"in-{source_id}", dict(tree))
        spec = {
            "id": source_id,
            "root": str(root / f"in-{source_id}"),
            "mode": "folder",
            "concept_csv": "auto",
            "info_root": None,
        }
        decode_values["input"]["sources"].append(dict(spec))
        gpu_values["input"]["sources"].append(dict(spec))
        sources.append(spec)
    decode_settings = DecodeSettings.from_values(decode_values)
    store = open_store(root, teardown_timeout_s=storage_teardown_s)
    report = run_inline(store, decode_settings)
    assert report.shards and all(
        not s.skipped for s in report.shards
    )  # a fresh store: every shard really ran
    log_dir = root / "logs"
    log_dir.mkdir()
    gpu = GpuPassSettings.from_values(gpu_values)
    plan = FaultPlan(str(log_dir))
    project = Project(root, store, gpu, log_dir, tuple(sources) if extra_sources or mode != "folder" else ())
    # S2 reads the same profile as S0 (the CLI): a decode pass made with the reference folder disabled plans no
    # reference job (a split-profile test then meets S3's own refusal)
    enabled = decode_values["input"]["folder_mode"]["reference_folder"]["enabled"]
    rules = project.settings(**overrides).rules if enabled else None
    run_pass(store, gpu, plan, factory=factory_for(plan), reference_rules=rules)
    return project


def idle_probe() -> FixedProbe:
    return FixedProbe(IDLE_GPU)
