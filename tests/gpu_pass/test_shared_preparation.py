"""CPU-only labelled model doubles: shared prepared inputs, admission and failure/resume."""

from __future__ import annotations

import dataclasses
import io
import threading
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from curation.gpu_pass import GpuPassError, GpuPassSettings
from curation.gpu_pass import shard as module
from curation.gpu_pass.host import ModelHost, pack_groups
from curation.gpu_pass.plan import plan_jobs
from curation.gpu_pass.preprocess import decode_thumbnail, prepare
from curation.gpu_pass.shard import MIB, ShardProcessor, ThumbRef, prepared_buffer_bytes
from curation.gpu_pass.stagehash import stage_hash_of
from gp_doubles import FaultPlan, factory_for, read_events, reset_counters
from gp_helpers import build_decoded, deleted, gp_values, settings_of
from stage_helpers import MAX_IMAGE_PIXELS


def _settings(root: Path, budget: float = 2) -> GpuPassSettings:
    original = settings_of(root)
    return dataclasses.replace(
        original,
        vram_budget_gb=budget,
        slots=tuple(
            dataclasses.replace(slot, model=dataclasses.replace(slot.model, vram_gb=1, batch_size=2 + i % 2))
            for i, slot in enumerate(original.slots)
        ),
    )


def _host(root: Path, settings: GpuPassSettings, plan: FaultPlan | None = None) -> ModelHost:
    events = root / "events"
    events.mkdir(exist_ok=True)
    return ModelHost(factory_for(plan or FaultPlan(str(events))), root, settings.models_dir, "cpu")


def _bytes(store: Any, shard: str) -> dict[str, bytes]:
    state = store.read_state("gpu_pass", shard)
    assert state is not None
    result = {}
    for file in state.files:
        with store.open_listed(state, file.key) as handle:
            result[file.key.rpartition("/")[2]] = handle.read()
    return result


@pytest.mark.parametrize("corrupt", [False, True])
@pytest.mark.parametrize("count", [3, 4])
def test_group_counts_preserve_bytes_and_decode_prepare_once(
    root: Path, monkeypatch: Any, corrupt: bool, count: int
) -> None:
    original_read = module.read_thumbnails
    original_decode, original_prepare = decode_thumbnail, prepare
    counts: Counter[str] = Counter()
    lock = threading.Lock()

    def read(store: Any, job: Any) -> list[ThumbRef]:
        refs = original_read(store, job)
        if corrupt:
            refs[0] = ThumbRef(refs[0].content_id, b"damaged", None)
            refs[1] = ThumbRef(refs[1].content_id, None, "member_unreadable: ValueError")
        return refs

    def decode(data: bytes | Image.Image) -> Image.Image:
        with lock:
            counts["decode"] += 1
        return original_decode(data)

    def prep(image: Image.Image, spec: Any) -> np.ndarray:
        with lock:
            counts["prepare"] += 1
        return original_prepare(image, spec)

    monkeypatch.setattr(module, "read_thumbnails", read)
    monkeypatch.setattr(module, "decode_thumbnail", decode)
    monkeypatch.setattr(module, "prepare", prep)
    reference: dict[str, bytes] | None = None
    statuses = None
    for budget, group_count in ((8, 1), (3, 2), (2, 3)):
        arm = root / str(budget)
        arm.mkdir()
        store, _, _ = build_decoded(arm, count)
        settings = _settings(arm, budget)
        groups = pack_groups(settings.models(), budget)
        assert len(groups) == group_count
        host = _host(arm, settings)
        job = plan_jobs(store, settings)[0]
        counts.clear()
        try:
            result = ShardProcessor(store, settings, stage_hash_of(settings), host, groups, "cpu").run(job)
        finally:
            host.close()
        assert counts == {
            "decode": count - 2 * int(corrupt),
            "prepare": (count - 2 * int(corrupt)) * len(settings.models()),
        }
        payload = _bytes(store, job.shard_id)
        if reference is None:
            reference, statuses = payload, result.statuses
        else:
            assert payload == reference
            assert result.statuses == statuses
        assert not any(t.name.startswith("gpu-pass-") for t in threading.enumerate())


def _expected_cuts(groups: Any, count: int) -> dict[str, list[int]]:
    """Per model, the batch sizes one group's streaming path hands the host: chunks of the group's largest batch size
    over the readable rows, each cut again at the model's own batch size (derived here, not read from the code)."""
    cuts: dict[str, list[int]] = {}
    for group in groups:
        chunk = max(m.batch_size for m in group)
        for model in group:
            sizes: list[int] = []
            for start in range(0, count, chunk):
                rows = min(chunk, count - start)
                sizes += [min(model.batch_size, rows - i) for i in range(0, rows, model.batch_size)]
            cuts[model.model_id] = sizes
    return cuts


def _host_cuts(
    arm: Path, count: int, budget: float, monkeypatch: Any, streaming: bool
) -> dict[str, list[int]]:
    arm.mkdir()
    store, _, _ = build_decoded(arm, count)
    settings = _settings(arm, budget)
    groups = pack_groups(settings.models(), budget)
    host = _host(arm, settings)
    job = plan_jobs(store, settings)[0]
    try:
        with monkeypatch.context() as patch:
            if streaming:  # reference arm: every group keeps the per-group Prefetcher (the pre-change path)
                patch.setattr(ShardProcessor, "_shared_inputs", lambda *args: None)
            ShardProcessor(store, settings, stage_hash_of(settings), host, groups, "cpu").run(job)
    finally:
        host.close()
    cuts: dict[str, list[int]] = {}
    for event in read_events(arm / "events"):
        if event.startswith("run "):
            _, model_id, _, rows = event.split()
            cuts.setdefault(model_id, []).append(int(rows.removeprefix("n=")))
    assert cuts == _expected_cuts(groups, count)
    return cuts


@pytest.mark.parametrize("count", [3, 4])
@pytest.mark.parametrize("budget", [3, 2])
def test_shared_path_keeps_the_group_batch_cuts(
    root: Path, monkeypatch: Any, budget: int, count: int
) -> None:
    shared = _host_cuts(root / "shared", count, budget, monkeypatch, streaming=False)
    streamed = _host_cuts(root / "streamed", count, budget, monkeypatch, streaming=True)
    assert shared == streamed
    assert any(
        len(sizes) > 1 and sizes[-1] < sizes[0] for sizes in shared.values()
    )  # an uneven tail is covered


def test_one_group_never_uses_the_shared_buffer(root: Path, monkeypatch: Any) -> None:
    store, _, _ = build_decoded(root, 4)
    settings = dataclasses.replace(_settings(root, 8), prepared_buffer_mb=1)
    host = _host(root, settings)
    groups = pack_groups(settings.models(), 8)

    def forbidden(*args: Any) -> Any:
        pytest.fail("single-group streaming must not estimate or build the shared buffer")

    monkeypatch.setattr(ShardProcessor, "_shared_inputs", forbidden)
    try:
        result = ShardProcessor(store, settings, stage_hash_of(settings), host, groups, "cpu").run(
            plan_jobs(store, settings)[0]
        )
        assert result.statuses["ok"] == 4
    finally:
        host.close()


def test_buffer_override_refuses_before_decode_or_load_then_admits(root: Path, monkeypatch: Any) -> None:
    store, _, _ = build_decoded(root, 4)
    settings = _settings(root)
    settings = dataclasses.replace(
        settings,
        slots=tuple(
            dataclasses.replace(
                s,
                model=dataclasses.replace(
                    s.model, input=dataclasses.replace(s.model.input, resize="squash", size=256)
                ),
            )
            for s in settings.slots
        ),
        prepared_buffer_mb=1,
    )
    job = plan_jobs(store, settings)[0]
    host = _host(root, settings)
    groups = pack_groups(settings.models(), settings.vram_budget_gb)
    original_decode = decode_thumbnail

    def forbidden(data: bytes) -> Image.Image:
        pytest.fail("refusal must precede pixel decode")

    monkeypatch.setattr(module, "decode_thumbnail", forbidden)
    processor = ShardProcessor(store, settings, stage_hash_of(settings), host, groups, "cpu")
    with pytest.raises(
        GpuPassError, match=rf"shard {job.shard_id}: prepared buffer needs .*MiB; .*configured 1 MiB"
    ):
        processor.run(job)
    assert host.loads == 0
    assert store.read_state("gpu_pass", job.shard_id) is None
    assert read_events(root / "events") == []
    monkeypatch.setattr(module, "decode_thumbnail", original_decode)
    larger = dataclasses.replace(settings, prepared_buffer_mb=64)
    assert stage_hash_of(larger) == stage_hash_of(settings)
    try:
        assert not ShardProcessor(store, larger, stage_hash_of(larger), host, groups, "cpu").run(job).skipped
    finally:
        host.close()


def test_failure_in_later_group_commits_nothing_then_resumes(root: Path) -> None:
    store, _, _ = build_decoded(root, 4)
    settings = _settings(root)
    groups = pack_groups(settings.models(), settings.vram_budget_gb)
    failing_model = groups[-1][-1].model_id
    plan = FaultPlan(str(root / "events"), raise_on_run=(1,), fail_model=failing_model)
    host = _host(root, settings, plan)
    job = plan_jobs(store, settings)[0]
    try:
        with pytest.raises(RuntimeError, match="injected run failure"):
            ShardProcessor(store, settings, stage_hash_of(settings), host, groups, "cpu").run(job)
    finally:
        host.close()
    assert store.read_state("gpu_pass", job.shard_id) is None
    assert any(e.startswith("run " + groups[0][0].model_id) for e in read_events(root / "events"))
    assert not any(t.name.startswith("gpu-pass-") for t in threading.enumerate())
    reset_counters()
    host = _host(root, settings)
    try:
        processor = ShardProcessor(store, settings, stage_hash_of(settings), host, groups, "cpu")
        assert not processor.run(job).skipped
        loads = host.loads
        assert processor.run(job).skipped
        assert host.loads == loads
    finally:
        host.close()


@given(
    st.one_of(
        st.none(),
        st.booleans(),
        st.integers(max_value=0),
        st.floats(allow_nan=True, allow_infinity=True),
        st.text(),
    )
)
def test_invalid_buffer_values_are_refused(value: Any) -> None:
    # The key validator itself is exercised without filesystem fixtures.
    from curation.gpu_pass.settings import GpuPassConfigError, _int

    with pytest.raises(GpuPassConfigError, match="prepared_buffer_mb"):
        _int({"prepared_buffer_mb": value}, "gpu_pass", "prepared_buffer_mb", 1)


def test_missing_buffer_is_refused(root: Path) -> None:
    with pytest.raises(ValueError, match="prepared_buffer_mb"):
        GpuPassSettings.from_values(deleted(gp_values(root), "gpu_pass.prepared_buffer_mb"))


@pytest.mark.parametrize("mode", ["squash", "pad", "short_side", "none", "multiple_of"])
@given(width=st.integers(1, 40), height=st.integers(1, 40))
def test_geometry_estimate_covers_prepared_payload(mode: str, width: int, height: int) -> None:
    from curation.gpu_pass.settings import InputSpec, ModelSpec

    spec = InputSpec(
        mode,
        12,
        "BILINEAR",
        None,
        None,
        multiple_of=4,
        limit_side_len=16,
        limit_type="min",
        max_side_limit=32,
    )
    image = Image.new("RGB", (width, height))
    data = io.BytesIO()
    image.save(data, "JPEG")
    model = ModelSpec("geometry", "test", "test", None, "test", "v1", (), "fp32", 1, 1, spec, None, None)
    needed = prepared_buffer_bytes([("id", data.getvalue())], [model], 2, MAX_IMAGE_PIXELS)
    assert needed >= prepare(image, spec).nbytes
    assert prepared_buffer_bytes([], [model], 2, MAX_IMAGE_PIXELS) == 0
    assert prepared_buffer_bytes([("bad", b"damaged")], [model], 2, MAX_IMAGE_PIXELS) == 0
    assert needed < MIB


def test_prepared_buffer_bytes_exact_value() -> None:
    """Hand-derived sizes: every term (rows x per-model maximum, threads x workspace) moves the total."""
    from curation.gpu_pass.settings import InputSpec, ModelSpec

    def model(model_id: str, spec: InputSpec) -> ModelSpec:
        return ModelSpec(model_id, "test", "test", None, "test", "v1", (), "fp32", 1, 1, spec, None, None)

    def png(width: int, height: int) -> bytes:
        data = io.BytesIO()
        Image.new("RGB", (width, height)).save(data, "PNG")
        return data.getvalue()

    multiple_of = InputSpec(
        "multiple_of",
        None,
        "BILINEAR",
        None,
        None,
        multiple_of=4,
        limit_side_len=16,
        limit_type="min",
        max_side_limit=32,
    )
    specs = {
        "squash": InputSpec("squash", 12, "BILINEAR", None, None),
        "short": InputSpec("short_side", 8, "BILINEAR", None, None),
        "none": InputSpec("none", None, "BILINEAR", None, None),
        "mult": multiple_of,
    }
    sources = {"a": (30, 20), "b": (10, 40), "c": (24, 24)}
    # prepared (width, height) per model and image, worked out by hand from the resize rules
    prepared = {
        "squash": {"a": (12, 12), "b": (12, 12), "c": (12, 12)},
        "short": {"a": (12, 8), "b": (8, 32), "c": (8, 8)},
        "none": {"a": (30, 20), "b": (10, 40), "c": (24, 24)},
        "mult": {"a": (32, 20), "b": (8, 32), "c": (24, 24)},  # a: 30/4 = 7.5 rounds to 8 (ties to even)
    }
    for name, spec in specs.items():  # the hand table agrees with the real preparation
        for key, (w, h) in sources.items():
            pw, ph = prepared[name][key]
            assert prepare(Image.new("RGB", (w, h)), spec).shape == (3, ph, pw)
    float_bytes = 4
    largest = {n: max(3 * w * h * float_bytes for w, h in dims.values()) for n, dims in prepared.items()}
    assert largest == {"squash": 1728, "short": 3072, "none": 7200, "mult": 7680}
    models = [model(name, spec) for name, spec in specs.items()]
    items = [(key, png(*size)) for key, size in sources.items()]
    per_row = sum(largest.values())
    assert per_row == 19680
    # workspace: two source-sized float arrays plus four prepared-sized ones, worst image and model (mult on "a")
    workspace = 2 * (3 * 30 * 20 * float_bytes) + 4 * 7680
    assert workspace == 45120
    assert prepared_buffer_bytes(items, models, 2, MAX_IMAGE_PIXELS) == 3 * per_row + 2 * workspace == 149280
    assert prepared_buffer_bytes(items, models, 1, MAX_IMAGE_PIXELS) == 3 * per_row + workspace
    assert (
        prepared_buffer_bytes(items, models, 9, MAX_IMAGE_PIXELS) == 3 * per_row + 3 * workspace
    )  # threads cap at the row count
    # a damaged row adds no geometry but is still a row of the retained term
    assert (
        prepared_buffer_bytes([*items, ("bad", b"damaged")], models, 2, MAX_IMAGE_PIXELS)
        == 4 * per_row + 2 * workspace
    )


@pytest.mark.parametrize("fail", [False, True])
def test_multigroup_spawned_worker_cleanup_and_resume(root: Path, fail: bool) -> None:
    from test_spawn import RecordingLauncher

    from gp_helpers import run_pass

    store, _, _ = build_decoded(root, 4)
    settings = dataclasses.replace(_settings(root), retry_limit=0)
    groups = pack_groups(settings.models(), settings.vram_budget_gb)
    events = root / "events"
    events.mkdir()
    plan = FaultPlan(str(events), raise_on_run=(1,) if fail else (), fail_model=groups[-1][-1].model_id)
    launcher = RecordingLauncher()
    if fail:
        with pytest.raises(GpuPassError):
            run_pass(store, settings, plan, launcher=launcher)
        assert store.read_state("gpu_pass", plan_jobs(store, settings)[0].shard_id) is None
    else:
        assert len(run_pass(store, settings, plan, launcher=launcher).shards) == 1
    assert all(not handle.is_alive() and handle.exitcode == 0 for handle in launcher.handles)
    resumed_launcher = RecordingLauncher()
    report = run_pass(store, settings, FaultPlan(str(events)), launcher=resumed_launcher)
    assert len(report.shards if fail else report.already_done) == 1
    assert all(not handle.is_alive() for handle in resumed_launcher.handles)
