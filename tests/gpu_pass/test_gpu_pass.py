"""The GPU pass end to end over a tiny synthetic tree decoded by the real S0/S1 pass, with the labelled doubles of the
model interface (`gp_doubles.py`) and thread workers (`gp_helpers.ThreadLauncher`): tables, normalisation, batching,
resume, failure paths, devices.

Platform note (Linux and Python 3.11): the storage layer and the decode pass are the ones CI window 8 ran on Linux; the
workers here are threads, so no spawn, signal or temp behaviour differs; nothing uses `itertools.batched` or another
3.12-only call; file names inside shards are plain ASCII."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from curation.decode import read_current_rows, read_index, read_thumbnail
from curation.gpu_pass import (
    GpuPassError,
    GpuPassSettings,
    GpuPassStale,
    VramNotReturned,
    check_current,
    read_tables,
    stage_hash_of,
)
from curation.gpu_pass import tables as T
from curation.gpu_pass.preprocess import decode_thumbnail, prepare
from curation.storage import Storage
from gp_doubles import (
    NSFW_LABELS,
    FaultPlan,
    labels_of,
    probs_of,
    read_events,
    reset_counters,
    vector_of,
)
from gp_helpers import (
    IDLE_GPU,
    SIGLIP_DIM,
    SSCD_DIM,
    FixedProbe,
    ThreadLauncher,
    build_decoded,
    rewrite_decode_column,
    run_pass,
    settings_of,
)
from stage_helpers import run_inline


def test_s2_input_digest_default_pin() -> None:
    from curation.gpu_pass.plan import input_digest_of

    assert input_digest_of("shard-a", "sha256:thumbnail") == (
        "sha256:80cc0b81427933acac9ce9d39244e7d409b3fb7ac6f786f1de551e0a130a22d3"
    )


def test_thumbnail_digest_binds_tar_hash_and_refuses_missing_tar(root: Path, monkeypatch: Any) -> None:
    from curation.decode.digest import projected_digest
    from curation.storage import StorageError

    store, _, _ = build_decoded(root, 4)
    shard = read_index(store, "main")[0].shard_id
    state = store.read_state("decode", shard)
    assert state is not None
    columns = ("content_id", "thumb_shard", "thumb_offset")
    baseline = projected_digest(store, state, "features.parquet", columns, thumbnails=True)
    tar = next(f for f in state.files if f.key.endswith(".tar"))
    changed = dataclasses.replace(
        state, files=tuple(dataclasses.replace(f, sha256="0" * 64) if f == tar else f for f in state.files)
    )
    monkeypatch.setattr(store, "read_state", lambda *_: changed)
    assert projected_digest(store, changed, "features.parquet", columns, thumbnails=True) != baseline
    missing = dataclasses.replace(state, files=tuple(f for f in state.files if f != tar))
    monkeypatch.setattr(store, "read_state", lambda *_: missing)
    with pytest.raises(StorageError, match="invalid thumbnail shard"):
        projected_digest(store, missing, "features.parquet", columns, thumbnails=True)


def test_projection_refuses_decode_state_replaced_during_read(root: Path, monkeypatch: Any) -> None:
    from curation.decode import IndexStale
    from curation.decode.digest import projected_digest

    store, _, _ = build_decoded(root, 4)
    shard = read_index(store, "main")[0].shard_id
    state = store.read_state("decode", shard)
    assert state is not None
    states = iter((state, dataclasses.replace(state, attempt_id="other")))
    monkeypatch.setattr(store, "read_state", lambda *_: next(states))
    with pytest.raises(IndexStale, match="changed while"):
        projected_digest(store, state, "files.parquet", ("content_id", "folder", "status"))


def test_min_side_change_redoes_decode_but_resumes_s2(root: Path) -> None:
    store, decode, _ = build_decoded(root, 6)
    settings = settings_of(root)
    log = root / "events"
    log.mkdir()
    first = run_pass(store, settings, FaultPlan(str(log)))
    again_decode = run_inline(store, dataclasses.replace(decode, min_side_px=987))
    assert all(not shard.skipped for shard in again_decode.shards)
    again = run_pass(store, settings, FaultPlan(str(log)))
    assert not again.shards and set(again.already_done) == {s.shard_id for s in first.shards}


def test_changed_thumbnail_mapping_invalidates_s2(root: Path) -> None:
    store, _, _ = build_decoded(root, 4)
    settings = settings_of(root)
    log = root / "events"
    log.mkdir()
    run_pass(store, settings, FaultPlan(str(log)))
    rewrite_decode_column(store, "features.parquet", "thumb_offset", lambda offset: offset + 512)
    with pytest.raises(GpuPassStale, match="input_digest_mismatch"):
        check_current(store, settings, "main")
    assert run_pass(store, settings, FaultPlan(str(log))).shards


def _features(store: Storage) -> list[dict[str, Any]]:
    return list(read_current_rows(store, "main", "features"))


def _all(store: Storage, settings: GpuPassSettings, file_name: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for _, table in read_tables(store, settings, "main", file_name):
        rows += table.to_pylist()
    return rows


def _expected_input(
    store: Storage, settings: GpuPassSettings, feature: dict[str, Any], model_id: str
) -> np.ndarray:
    _, data = read_thumbnail(store, feature["thumb_shard"], feature["thumb_offset"])
    spec = next(m for m in settings.models() if m.model_id == model_id)
    return prepare(decode_thumbnail(data), spec.input)


def store_shards(store: Storage) -> list[str]:
    return [e.shard_id for e in read_index(store, "main")]


def test_every_table_is_written_per_shard_with_the_doubles_values(root: Path) -> None:
    store, _, decode_report = build_decoded(root, 10)
    settings = settings_of(root)
    log = root / "events"
    log.mkdir()
    report = run_pass(store, settings, FaultPlan(str(log)))
    assert not report.failed and not report.already_done
    assert len(report.shards) == len(decode_report.shards) == 3  # 10 images, shards of 4
    feats = _features(store)
    cids = [f["content_id"] for f in feats]
    # index: one row per features row, all ok
    index = _all(store, settings, T.INDEX_FILE)
    assert [r["content_id"] for r in index] == cids
    assert {r["status"] for r in index} == {T.STATUS_OK} and {r["problem"] for r in index} == {None}
    # embedding and descriptor: L2-normalised, fp16, equal to the double's vector for the same preprocessed input
    for file_name, model_id, dim in (
        (T.EMBEDDING_FILE, "siglip2-so400m", SIGLIP_DIM),
        (T.DESCRIPTOR_FILE, "sscd-disc-mixup", SSCD_DIM),
    ):
        rows = _all(store, settings, file_name)
        assert [r["content_id"] for r in rows] == cids
        for r, f in zip(rows, feats, strict=True):
            raw = vector_of(_expected_input(store, settings, f, model_id), dim)
            want = (raw / np.linalg.norm(raw)).astype(np.float16)
            got = np.asarray(r["vector"], dtype=np.float16)
            assert got.shape == (dim,) and got.dtype == np.float16
            assert np.array_equal(got, want)
            assert abs(float(np.linalg.norm(got.astype(np.float32))) - 1.0) < 5e-3
    # scores: long table, one row per (image, signal)
    scores = _all(store, settings, T.SCORES_FILE)
    assert len(scores) == 3 * len(cids)
    by_key = {(r["content_id"], r["signal"]): r for r in scores}
    for f in feats:
        cid = f["content_id"]
        iqa_in = _expected_input(store, settings, f, "topiq-nr")
        assert by_key[(cid, "iqa")]["value"] == pytest.approx(float(np.mean(iqa_in)), abs=1e-6)
        assert json.loads(by_key[(cid, "iqa")]["extra"]) == {"metric": "metric-test"}
        p = probs_of(_expected_input(store, settings, f, "freepik-nsfw"), len(NSFW_LABELS))
        nsfw = by_key[(cid, "nsfw_level")]
        assert nsfw["value"] == pytest.approx(float(sum(i * x for i, x in enumerate(p))), abs=1e-5)
        extra = json.loads(nsfw["extra"])
        assert extra["labels"] == list(NSFW_LABELS) and extra["p"] == pytest.approx(
            [float(x) for x in p], abs=1e-6
        )
        w = probs_of(
            _expected_input(store, settings, f, "watermark-siglip2"), len(labels_of("watermark-siglip2"))
        )
        assert by_key[(cid, "watermark_p")]["value"] == pytest.approx(float(w[1]), abs=1e-6)
        assert by_key[(cid, "watermark_p")]["extra"] is None
    assert {r["model_id"] for r in scores} == {
        m.model_ref for m in settings.models() if m.adapter in ("pyiqa_metric", "hf_image_classifier")
    }
    assert {r["stage_hash"] for r in scores} == {stage_hash_of(settings)}
    # every model of the one group is loaded once and unloaded once by the one worker
    events = read_events(log)
    for model_id in ("siglip2-so400m", "sscd-disc-mixup", "topiq-nr", "freepik-nsfw", "watermark-siglip2"):
        assert sum(e.startswith(f"load {model_id} device=cuda:0") for e in events) == 1, events
        assert sum(e == f"unload {model_id}" for e in events) == 1
    # every shard's meta names the models; the data files are the ones the state file lists
    state = store.read_state("gpu_pass", report.shards[0].shard_id)
    assert state is not None
    names = {f.key.rpartition("/")[2] for f in state.files}
    assert names == {T.INDEX_FILE, T.EMBEDDING_FILE, T.DESCRIPTOR_FILE, T.SCORES_FILE, T.META_FILE}
    check_current(store, settings, "main")


def test_a_second_run_loads_no_model_and_starts_no_worker(root: Path) -> None:
    store, _, _ = build_decoded(root, 6)
    settings = settings_of(root)
    log = root / "events"
    log.mkdir()
    first = run_pass(store, settings, FaultPlan(str(log)))
    assert len(first.shards) == 2
    events_before = read_events(log)
    launcher = ThreadLauncher()
    probe = FixedProbe(IDLE_GPU)
    second = run_pass(store, settings, FaultPlan(str(log)), launcher=launcher, probe=probe)
    assert second.shards == [] and sorted(second.already_done) == sorted(s.shard_id for s in first.shards)
    assert launcher.started == [] and probe.calls == 0  # no process, no GPU read
    assert read_events(log) == events_before


def test_a_failed_pass_resumes_at_the_first_unfinished_shard_and_equals_an_uninterrupted_run(
    root: Path,
) -> None:
    store, _, _ = build_decoded(root, 10)
    settings = settings_of(root, **{"runtime.retry_limit": 0})
    log = root / "events"
    log.mkdir()
    # the second shard's run of the main model raises, with no retry: the pass fails, shards 1 stays committed
    with pytest.raises(GpuPassError, match="injected run failure"):
        run_pass(store, settings, FaultPlan(str(log), raise_on_run=(2,)))
    done = [s for s in store_shards(store) if store.read_state("gpu_pass", s) is not None]
    assert len(done) == 2  # one worker: shards 1 and 3 committed, shard 2 failed (the worker went on)
    resumed = run_pass(store, settings, FaultPlan(str(log)))
    assert len(resumed.shards) == 1 and len(resumed.already_done) == 2
    # the resumed result equals a pass that was never interrupted (another project root, same inputs)
    other = root.parent / "q"
    other.mkdir()
    store2, _, _ = build_decoded(other, 10)
    settings2 = settings_of(other, **{"runtime.retry_limit": 0})
    (other / "ev").mkdir()
    run_pass(store2, settings2, FaultPlan(str(other / "ev")))
    for name in (T.EMBEDDING_FILE, T.DESCRIPTOR_FILE, T.INDEX_FILE, T.SCORES_FILE):
        assert _all(store, settings, name) == _all(store2, settings2, name)


def test_resume_false_redoes_every_shard_and_the_tables_stay_readable(root: Path) -> None:
    store, _, _ = build_decoded(root, 6)
    settings = settings_of(root)
    log = root / "events"
    log.mkdir()
    run_pass(store, settings, FaultPlan(str(log)))
    fresh = Storage.open(dataclasses.replace(store.settings, resume=False), root, "run-r")
    try:
        again = run_pass(fresh, settings, FaultPlan(str(log)))
        assert len(again.shards) == 2 and again.already_done == []  # nothing is skipped
        check_current(fresh, settings, "main")  # a rerun policy does not make finished tables stale
        assert len(_all(fresh, settings, T.EMBEDDING_FILE)) == 6
    finally:
        fresh.close("run-r")


def test_a_retry_redoes_a_failed_shard_within_the_limit(root: Path) -> None:
    store, _, _ = build_decoded(root, 8)
    settings = settings_of(root, **{"runtime.retry_limit": 1})
    log = root / "events"
    log.mkdir()
    report = run_pass(store, settings, FaultPlan(str(log), raise_on_run=(1,)))
    assert len(report.shards) == 2 and not report.failed
    check_current(store, settings, "main")


def test_a_failed_model_load_commits_nothing_and_a_rerun_completes(root: Path) -> None:
    store, _, _ = build_decoded(root, 6)
    settings = settings_of(root)
    log = root / "events"
    log.mkdir()
    with pytest.raises(GpuPassError) as caught:
        run_pass(store, settings, FaultPlan(str(log), fail_load=("freepik-nsfw",)))
    assert "injected load failure" in str(caught.value) or "injected load failure" in str(
        getattr(caught.value, "report", None).failed  # type: ignore[union-attr]
    )
    assert all(store.read_state("gpu_pass", s) is None for s in store_shards(store))
    events = read_events(log)
    # the models that had loaded before the failing one were unloaded again (nothing stays on the device)
    loaded = {e.split()[1] for e in events if e.startswith("load ")}
    assert loaded <= {e.split()[1] for e in events if e.startswith("unload ")}
    ok = run_pass(store, settings, FaultPlan(str(log)))
    assert len(ok.shards) == 2


def test_a_changed_model_revision_redoes_every_shard_and_stale_tables_are_refused(root: Path) -> None:
    store, _, _ = build_decoded(root, 8)
    settings = settings_of(root)
    log = root / "events"
    log.mkdir()
    run_pass(store, settings, FaultPlan(str(log)))
    newer = settings_of(root, **{"models.siglip2-so400m.revision": "rev-b"})
    assert stage_hash_of(newer) != stage_hash_of(settings)
    with pytest.raises(GpuPassStale, match="stage_hash_mismatch"):
        check_current(store, newer, "main")
    report = run_pass(store, newer, FaultPlan(str(log)))
    assert len(report.shards) == 2 and report.already_done == []
    check_current(store, newer, "main")
    with pytest.raises(GpuPassStale):
        check_current(store, settings, "main")  # the old values no longer describe what is on storage


def test_a_pass_mixing_two_revisions_is_refused_by_the_reader(root: Path) -> None:
    store, _, _ = build_decoded(root, 8)
    settings = settings_of(root, **{"runtime.retry_limit": 0})
    newer = settings_of(root, **{"runtime.retry_limit": 0, "models.siglip2-so400m.revision": "rev-b"})
    log = root / "events"
    log.mkdir()
    run_pass(store, settings, FaultPlan(str(log)))
    reset_counters()  # the doubles count runs per process: the new pass starts at run 1
    # the second shard fails under the new revision: shard 1 is new, shard 2 old
    with pytest.raises(GpuPassError):
        run_pass(store, newer, FaultPlan(str(log), raise_on_run=(2,)))
    with pytest.raises(GpuPassStale):
        check_current(store, newer, "main")
    with pytest.raises(GpuPassStale):
        list(read_tables(store, newer, "main", T.EMBEDDING_FILE))


def test_a_non_finite_output_marks_the_image_and_drops_only_its_row(root: Path) -> None:
    store, _, _ = build_decoded(root, 4)
    settings = settings_of(root)
    log = root / "events"
    log.mkdir()
    run_pass(store, settings, FaultPlan(str(log), nan_on_run=1))
    index = _all(store, settings, T.INDEX_FILE)
    bad = [r for r in index if r["status"] == T.STATUS_BAD_OUTPUT]
    assert len(bad) == 1 and "main_embedding" in (bad[0]["problem"] or "")
    embedding = _all(store, settings, T.EMBEDDING_FILE)
    assert bad[0]["content_id"] not in {r["content_id"] for r in embedding} and len(embedding) == 3
    descriptor = _all(store, settings, T.DESCRIPTOR_FILE)
    assert len(descriptor) == 4  # only the slot that answered badly lost the row


def test_two_gpus_share_the_shards_through_one_queue(root: Path) -> None:
    store, _, _ = build_decoded(root, 12)
    settings = settings_of(root, **{"runtime.gpus": [0, 1]})
    log = root / "events"
    log.mkdir()
    launcher = ThreadLauncher()
    report = run_pass(
        store,
        settings,
        FaultPlan(str(log)),
        launcher=launcher,
        probe=FixedProbe({0: (0.0, 8192.0), 1: (0.0, 8192.0)}),
    )
    assert report.devices == [0, 1] and report.idle_devices == []
    assert sorted(a.device_index for a in launcher.started if a.device_index is not None) == [0, 1]
    assert len(report.shards) == 3 and {s.worker_id for s in report.shards} <= {0, 1}
    check_current(store, settings, "main")


def test_a_gpu_without_a_shard_to_take_is_reported_idle_never_dropped_silently(root: Path) -> None:
    store, _, _ = build_decoded(root, 4)  # one shard
    settings = settings_of(root, **{"runtime.gpus": [0, 1]})
    log = root / "events"
    log.mkdir()
    report = run_pass(
        store,
        settings,
        FaultPlan(str(log)),
        probe=FixedProbe({0: (0.0, 8192.0), 1: (0.0, 8192.0)}),
    )
    assert report.devices == [0] and report.idle_devices == [1]


def test_the_vram_growth_after_the_pass_is_a_defect(root: Path) -> None:
    store, _, _ = build_decoded(root, 4)
    settings = settings_of(root)
    log = root / "events"
    log.mkdir()
    # reads: resolve, baseline (budget 8 GiB of 8 GiB needs an idle GPU), after the pass
    probe = FixedProbe(IDLE_GPU, IDLE_GPU, {0: (3000.0, 8192.0)})
    with pytest.raises(VramNotReturned, match="above the baseline"):
        run_pass(store, settings, FaultPlan(str(log)), probe=probe)
    # the shards were written and stay: the defect is reported, the data is not thrown away
    assert all(store.read_state("gpu_pass", s) is not None for s in store_shards(store))


def test_cpu_compute_runs_workers_on_cpu_with_no_gpu_read(root: Path) -> None:
    store, _, _ = build_decoded(root, 8)
    settings = settings_of(root, **{"gpu_pass.compute": "cpu"})
    log = root / "events"
    log.mkdir()
    launcher = ThreadLauncher()
    probe = FixedProbe(IDLE_GPU)
    report = run_pass(store, settings, FaultPlan(str(log)), launcher=launcher, probe=probe)
    assert probe.calls == 0 and len(report.shards) == 2
    assert {a.compute for a in launcher.started} == {"cpu"} and len(launcher.started) == 2
    assert all(e.split()[2] == "device=cpu" for e in read_events(log) if e.startswith("load "))
