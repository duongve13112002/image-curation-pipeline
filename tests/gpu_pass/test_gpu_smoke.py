"""GPU SMOKE of the S2 pass with the real models, the real `nvidia-smi` and real spawned workers. OPT-IN and PM-authorised
(decision 85, `gpu-live-run` skill): it runs only with `-m gpu_smoke`, and it skips without `nvidia-smi`, without torch or
without the model files. It is a smoke, not a benchmark: no speed is claimed from it.

Run from the project root that holds `models/` (the main checkout after the merge) with the dev GPU idle:

    <venv python> -B tools/agent-workflow/test_slot.py -- <venv python> -B -m pytest tests/gpu_pass/test_gpu_smoke.py -m gpu_smoke -q -s -rs --basetemp=.tmp/gpu-smoke-bt -p no:cacheprovider

Before it: record `nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv` and
`nvidia-smi --query-compute-apps=pid,used_memory --format=csv`. The test records the same readings itself (the pass reads
them before and after, `runtime.vram_check`), writes them with the measured peak to `.tmp/gpu-smoke/report.json`, and
fails when VRAM is not back at the baseline, when a worker process is still alive, or when a pid of the run still holds a
GPU. Models: the dev profile's (`configs/curation.dev.example.yaml`, five models; `iqa` is on, decision 130), read from
`<project>/models/<id>/`. The smoke sets `model_store.download.enabled` to false: it never downloads, a missing file skips.
It also prints the SSCD descriptor norms and the cosine of two resizes of one picture against its best unrelated match
(the SSCD preprocessing is an assumption, N131; the check is relative, no threshold is typed, R-004).

Platform note (Linux and Python 3.11): the subprocesses are spawned by the same launcher as in `test_spawn.py`;
`nvidia-smi` is called with an argument list, never a shell; the work directory is under the project's `.tmp/`."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from numpy.typing import NDArray
from PIL import Image, ImageDraw
from test_spawn import RecordingLauncher

from curation.decode import DecodeSettings
from curation.gpu_pass import GpuPassSettings, check_current, read_tables, run_gpu_pass
from curation.gpu_pass import tables as T
from curation.gpu_pass.artifacts import inspect_files, resolve_files
from curation.gpu_pass.devices import NvidiaSmiProbe
from curation.profile import load_profile, thaw
from curation.storage import Storage, StorageSettings
from stage_helpers import profile_values, storage_block, write_tree

pytestmark = pytest.mark.gpu_smoke

REPO = Path(__file__).resolve().parents[2]
IMAGES = 12
PAIR = ("c1/pair_large.jpg", "c1/pair_small.jpg")  # the same picture at two sizes


def _structured(seed: int, size: tuple[int, int]) -> bytes:
    """A JPEG of seeded coloured rectangles and ellipses drawn on a fixed 480x360 canvas and resized to `size` (so two
    sizes of one seed are one picture; noise images would tell a descriptor nothing)."""
    rng = np.random.default_rng(seed)
    canvas = Image.new("RGB", (480, 360), tuple(int(v) for v in rng.integers(0, 255, 3)))
    draw = ImageDraw.Draw(canvas)
    for _ in range(14):
        x0, y0 = (int(v) for v in rng.integers(0, 400, 2))
        x1, y1 = x0 + int(rng.integers(30, 200)), y0 + int(rng.integers(30, 160))
        colour = tuple(int(v) for v in rng.integers(0, 255, 3))
        (draw.ellipse if rng.integers(0, 2) else draw.rectangle)((x0, y0, x1, y1), fill=colour)
    out = io.BytesIO()
    canvas.resize(size, Image.Resampling.LANCZOS).save(out, "JPEG", quality=90)
    return out.getvalue()


def _compute_apps() -> set[int]:
    """Pids that `nvidia-smi` lists as compute processes (the real tool, an argument list)."""
    done = subprocess.run(  # noqa: S603 - fixed argument list, no shell
        ["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader,nounits"],  # noqa: S607
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return {int(line) for line in done.stdout.split() if line.strip().isdigit()}


def test_the_real_pass_runs_on_the_gpu_and_the_vram_returns_to_the_baseline() -> None:
    if shutil.which("nvidia-smi") is None:
        pytest.skip("nvidia-smi is not on PATH: no NVIDIA GPU here")
    for name in (
        "torch",
        "transformers",
        "timm",
        "pyiqa",
        "facexlib",
        "onnxruntime",
    ):  # pyiqa and facexlib: iqa is on, decision 130; onnxruntime: the detector head is on (T-008c)
        if importlib.util.find_spec(name) is None:
            pytest.skip(f"{name} is not installed (GPU profile)")
    cfg = load_profile(REPO / "configs" / "curation.dev.example.yaml", project_root=REPO)
    values: dict[str, Any] = thaw(cfg.values)
    work = REPO / ".tmp" / "gpu-smoke"
    if work.exists():
        shutil.rmtree(work)
    tree = work / "in"
    files = {f"c1/img{i:02d}.jpg": _structured(i + 1, (512, 384)) for i in range(IMAGES - 2)}
    files[PAIR[0]] = _structured(99, (480, 360))  # one picture at two sizes: the self-similarity check
    files[PAIR[1]] = _structured(99, (288, 216))
    write_tree(tree, files)
    values["input"] = {
        "sources": [
            {"id": "main", "root": str(tree), "mode": "folder", "concept_csv": "auto", "info_root": None}
        ]
    }
    # the smoke never downloads (no network in a test, decision 122 / R-038): a missing file is a skip, not a fetch
    values["model_store"]["download"]["enabled"] = False
    settings = GpuPassSettings.from_values(values)
    missing = [
        p.line()
        for m in settings.models()
        for p in inspect_files(m, resolve_files(REPO, settings.models_dir, m), deep=False)
    ]
    if missing:
        pytest.skip(f"model files not found under {REPO / settings.models_dir}: {missing[:2]} ...")

    decode_values = profile_values(work, tree)
    decode_values["paths"]["thumb_long_side"] = 256  # larger than the unit-test thumbnails; still a smoke
    decode_values["runtime"]["shard_size"] = 4
    store: Storage = Storage.open(
        StorageSettings.from_values(storage_block(work), teardown_timeout_s=5, resume=True), REPO, "run-smoke"
    )
    try:
        from stage_helpers import run_inline

        run_inline(store, DecodeSettings.from_values(decode_values))
        probe = NvidiaSmiProbe(settings.vram_check.query_timeout_s)
        apps_before = _compute_apps()
        launcher = RecordingLauncher()
        started = time.monotonic()
        report = run_gpu_pass(store, settings, run_id="run-smoke", launcher=launcher, probe=probe)
        elapsed = time.monotonic() - started
        apps_after = _compute_apps()

        assert not report.failed and not report.unfinished and report.vram_error == ""
        assert report.devices == [0] and report.baseline and report.after
        assert all(not h.is_alive() for h in launcher.handles)  # no worker outlives the pass
        assert not set(report.pids) & apps_after  # no pid of this run holds a GPU
        for dev, base in report.baseline.items():  # decision 85: back to the baseline
            assert report.after[dev].used_mb <= base.used_mb + settings.vram_check.tolerance_mb, (
                base,
                report.after[dev],
            )
        check_current(store, settings, "main")
        index = [r for _, t in read_tables(store, settings, "main", T.INDEX_FILE) for r in t.to_pylist()]
        assert len(index) == IMAGES and {r["status"] for r in index} == {T.STATUS_OK}
        vectors: dict[str, dict[str, NDArray[np.float32]]] = {}
        for file_name, width in ((T.EMBEDDING_FILE, 1152), (T.DESCRIPTOR_FILE, 512)):
            rows = [r for _, t in read_tables(store, settings, "main", file_name) for r in t.to_pylist()]
            assert len(rows) == IMAGES and all(len(r["vector"]) == width for r in rows)
            vectors[file_name] = {r["content_id"]: np.asarray(r["vector"], dtype=np.float32) for r in rows}
        # The SSCD preprocessing of the registry (320 squash, ImageNet mean/std) is an ASSUMPTION (N131), so look at the
        # descriptor: its norm, and whether two resizes of one picture are closer than any unrelated picture. The check
        # is relative on purpose: no threshold is typed (R-004).
        desc = vectors[T.DESCRIPTOR_FILE]
        ids = ["sha256:" + hashlib.sha256((tree / name).read_bytes()).hexdigest() for name in sorted(files)]
        by_name = dict(zip(sorted(files), ids, strict=True))
        a, b = desc[by_name[PAIR[0]]], desc[by_name[PAIR[1]]]
        norms = {n: float(np.linalg.norm(desc[i])) for n, i in by_name.items()}
        others = [desc[i] for n, i in by_name.items() if n not in PAIR]
        self_similarity = float(a @ b)
        unrelated = [float(a @ o) for o in others]
        assert all(np.isfinite(v) for v in (*norms.values(), self_similarity, *unrelated))
        assert all(abs(v - 1.0) < 5e-3 for v in norms.values())  # stored descriptors are L2-normalised
        assert self_similarity > max(unrelated), (self_similarity, max(unrelated))
        scores = [r for _, t in read_tables(store, settings, "main", T.SCORES_FILE) for r in t.to_pylist()]
        assert {r["signal"] for r in scores} == {
            "iqa",
            "nsfw_level",
            "watermark_p",
            "nudenet_suggestive",
            "nudenet_explicit",
        }  # iqa is on in the dev profile (decision 130), the detector too (T-008c, cpu provider)
        assert all(0.0 <= r["value"] <= 3.0 for r in scores if r["signal"] != "iqa")
        iqa = [r["value"] for r in scores if r["signal"] == "iqa"]
        assert len(iqa) == IMAGES and all(
            np.isfinite(iqa)
        )  # a raw score: no range is asserted, no threshold (R-004)
        assert {json.loads(r["extra"])["metric"] for r in scores if r["signal"] == "iqa"} == {"topiq_nr"}
        peaks = [s.peak_vram_mb for s in report.shards if s.peak_vram_mb is not None]
        assert peaks and max(peaks) <= settings.vram_budget_gb * 1024
        evidence = {
            "images": IMAGES,
            "shards": len(report.shards),
            "seconds_wall (a smoke, not a measurement)": round(elapsed, 1),
            "baseline_mb": {d: [r.used_mb, r.total_mb] for d, r in report.baseline.items()},
            "after_mb": {d: [r.used_mb, r.total_mb] for d, r in report.after.items()},
            "compute_apps_before": sorted(apps_before),
            "compute_apps_after": sorted(apps_after),
            "sscd_descriptor_norm_min_max": [min(norms.values()), max(norms.values())],
            "sscd_self_similarity_two_resizes": self_similarity,
            "sscd_max_similarity_to_unrelated": max(unrelated),
            "iqa_topiq_nr_min_max_mean (raw scores, higher is better)": [
                min(iqa),
                max(iqa),
                float(np.mean(iqa)),
            ],
            "peak_reserved_mb_per_shard": peaks,
            "worker_pids": report.pids,
            "statuses": dict(report.statuses),
        }
        (work / "report.json").write_text(json.dumps(evidence, indent=1), encoding="utf-8")
        print(json.dumps(evidence, indent=1))
    finally:
        store.close("run-smoke")
