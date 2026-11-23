"""T-030 Part 3 (decision 425), item (b): the shared pass body and the late run of `gpu_pass.schedule.mode: lazy`.

The real parent logic (`run_gpu_pass`, `run_late_pass`) over a really decoded synthetic tree, with THREAD workers and
the LABELLED model doubles of `gp_doubles` (no GPU, no model file, no spawn).

Platform note (Linux and Python 3.11): no OS-specific call; the workers are threads of this process."""

from __future__ import annotations

import json
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from t030p3_fixture import early_pass, late_pass
from test_t030p3_late_plan import _settings

from curation import cancel
from curation.gpu_pass import GpuPassError, GpuPassSettings, plan_jobs
from curation.gpu_pass import run as gpu_run
from curation.gpu_pass.passes import LATE_CODE_VERSION, LATE_SAFE_POINT, early_spec, late_spec
from curation.gpu_pass.plan import LATE_STAGE, STAGE, plan_late_jobs
from curation.gpu_pass.shard import ShardProcessor, commit_empty
from curation.gpu_pass.tables import INDEX_FILE, META_FILE, SCORES_FILE
from gp_doubles import FaultPlan, read_events
from gp_helpers import ThreadLauncher, build_decoded

LATE_MODEL = "watermark-siglip2"  # the model of `watermark_p`, the one late slot of the shipped dev profile


def _lazy(root: Path) -> tuple[Any, GpuPassSettings, FaultPlan, list[list[str]]]:
    """Three decode shards (4, 4, 2 images), the early pass run, and the content ids each shard holds."""
    store, _, _ = build_decoded(root, count=10)
    lazy = _settings(root, "lazy")
    assert [s.slot for s in lazy.late] == ["watermark_p"]
    log = root / "ev"
    log.mkdir(exist_ok=True)
    plan = FaultPlan(str(log))
    early_pass(store, lazy, plan)
    held = []
    for job in plan_jobs(store, lazy):
        state = store.read_state("decode", job.shard_id)
        assert state is not None
        key = next(f.key for f in state.files if f.key.endswith("/features.parquet"))
        held.append(store.read_table(state, key).column("content_id").to_pylist())
    return store, lazy, plan, held


@pytest.mark.parametrize("operation", ["plan_late_jobs", "commit_empty"])
def test_late_cutoff_returns_while_dependency_is_held(
    root: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    from curation.storage.pool import Unsettled

    store, settings, plan, _ = _lazy(root)
    jobs = plan_jobs(store, settings)
    entered, release, left, returned = (threading.Event() for _ in range(4))
    errors: list[BaseException] = []
    original = getattr(gpu_run, operation)

    def held(*args: Any) -> Any:
        entered.set()
        try:
            assert release.wait(20)
            return original(*args)
        finally:
            left.set()

    def run() -> None:
        try:
            late_pass(store, replace(settings, teardown_timeout_s=0.1), (), plan)
        except BaseException as exc:
            errors.append(exc)
        finally:
            returned.set()

    monkeypatch.setattr(gpu_run, operation, held)
    try:
        with cancel.scope():
            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            try:
                assert entered.wait(10), errors
                cancel.request("held late pass")
                assert returned.wait(store.settings.teardown_timeout_s + 2)
                assert not left.is_set()
                assert len(errors) == 1
                assert isinstance(errors[0], cancel.Cancelled if operation == "plan_late_jobs" else Unsettled)
            finally:
                release.set()
                thread.join(20)
                assert left.wait(10) and not thread.is_alive()
        assert all(store.read_state(LATE_STAGE, job.shard_id) is None for job in jobs)
    finally:
        store.close()


def _attempts(store: Any, settings: GpuPassSettings, stage: str) -> dict[str, str | None]:
    out = {}
    for job in plan_jobs(store, settings):
        state = store.read_state(stage, job.shard_id)
        out[job.shard_id] = state.attempt_id if state is not None else None
    return out


def _table(store: Any, stage: str, shard: str, name: str) -> list[dict[str, Any]]:
    state = store.read_state(stage, shard)
    key = next(f.key for f in state.files if f.key.rpartition("/")[2] == name)
    rows: list[dict[str, Any]] = store.read_table(state, key).to_pylist()
    return rows


def _loads(root: Path) -> list[str]:
    return [e for e in read_events(root / "ev") if e.startswith("load ")]


def test_the_late_pass_writes_only_its_own_stage_under_the_late_identity(root: Path) -> None:
    store, lazy, plan, held = _lazy(root)
    before = _attempts(store, lazy, STAGE)
    assert None not in before.values() and len(before) == 3
    assert not any(LATE_MODEL in e for e in _loads(root))  # the early pass never loads the deferred head
    loads_before = len(_loads(root))
    wanted = {held[0][0], held[0][2], held[2][0]}  # nothing of the second shard: a mixed pass
    launcher = ThreadLauncher()
    report = late_pass(store, lazy, wanted, plan, launcher=launcher)
    spec = late_spec(lazy)
    jobs = plan_late_jobs(store, lazy, wanted)
    # every early state is the attempt it was: the late pass wrote no `gpu_pass` state
    assert _attempts(store, lazy, STAGE) == before
    assert (report.stage, report.stage_hash) == (LATE_STAGE, spec.stage_hash)
    assert report.empty == [jobs[1].shard_id]
    assert sorted(s.shard_id for s in report.shards) == sorted([jobs[0].shard_id, jobs[2].shard_id])
    # the worker got the late view and the spec; only the late model was loaded
    assert [a.spec for a in launcher.started] == [spec]
    assert [s.slot for s in launcher.started[0].settings.slots] == ["watermark_p"]
    new_loads = _loads(root)[loads_before:]
    assert len(new_loads) == 1 and LATE_MODEL in new_loads[0]
    for job in jobs:
        state = store.read_state(LATE_STAGE, job.shard_id)
        assert state is not None
        assert (state.stage_hash, state.input_digest) == (spec.stage_hash, job.input_digest)
        assert dict(state.hash_parts) == spec.parts
        names = sorted(f.key.rpartition("/")[2] for f in state.files)
        assert names == sorted([SCORES_FILE, INDEX_FILE, META_FILE])
        meta_key = next(f.key for f in state.files if f.key.endswith(META_FILE))
        meta = json.loads(store.read_listed(state, meta_key))
        assert meta["code_version"] == LATE_CODE_VERSION == "gpu_pass_late.v1"
        assert list(meta["slots"]) == ["watermark_p"] and meta["images"] == len(job.content_ids or ())
        scores = _table(store, LATE_STAGE, job.shard_id, SCORES_FILE)
        assert {r["signal"] for r in scores} <= {"watermark_p"}
        assert sorted({r["content_id"] for r in scores}) == list(job.content_ids or ())
        index = _table(store, LATE_STAGE, job.shard_id, INDEX_FILE)
        assert sorted(r["content_id"] for r in index) == list(job.content_ids or ())
    # the early scores hold no late signal
    for job in jobs:
        assert "watermark_p" not in {r["signal"] for r in _table(store, STAGE, job.shard_id, SCORES_FILE)}
    # a second late pass has nothing to do: no worker, every shard already done
    again = ThreadLauncher()
    second = late_pass(store, lazy, wanted, plan, launcher=again)
    assert again.started == [] and sorted(second.already_done) == sorted(j.shard_id for j in jobs)
    assert second.empty == [] and second.shards == []


def test_a_late_pass_with_no_wanted_content_loads_nothing_and_commits_one_state_per_image_shard(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, lazy, plan, _ = _lazy(root)
    loads_before = len(_loads(root))

    def never(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("an all-empty late pass must not check the cache or the models")

    monkeypatch.setattr(gpu_run, "check_cache_dir", never)
    monkeypatch.setattr(gpu_run, "ensure_models", never)
    points: list[str] = []
    monkeypatch.setattr(gpu_run, "safe_point", points.append)
    launcher = ThreadLauncher()
    report = late_pass(store, lazy, (), plan, launcher=launcher)
    jobs = plan_late_jobs(store, lazy, ())
    assert len(jobs) == 3 and report.empty == [j.shard_id for j in jobs]
    assert launcher.started == [] and report.pids == [] and report.devices == []
    assert len(_loads(root)) == loads_before  # 0 load events
    assert points == [LATE_SAFE_POINT] * 3  # one safe point before each parent commit
    for job in jobs:
        state = store.read_state(LATE_STAGE, job.shard_id)
        assert state is not None and state.input_digest == job.input_digest
        assert _table(store, LATE_STAGE, job.shard_id, SCORES_FILE) == []
        assert _table(store, LATE_STAGE, job.shard_id, INDEX_FILE) == []


def test_a_stop_between_two_late_commits_resumes_at_the_unfinished_shard(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, lazy, plan, _ = _lazy(root)
    calls: list[str] = []

    def stop_at_second(name: str) -> None:
        calls.append(name)
        if len(calls) == 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(gpu_run, "safe_point", stop_at_second)
    with pytest.raises(KeyboardInterrupt):
        late_pass(store, lazy, (), plan)
    jobs = plan_late_jobs(store, lazy, ())
    first = _attempts(store, lazy, LATE_STAGE)
    assert [first[j.shard_id] is not None for j in jobs] == [True, False, False]
    monkeypatch.setattr(gpu_run, "safe_point", lambda name: None)
    report = late_pass(store, lazy, (), plan)
    assert report.already_done == [jobs[0].shard_id]
    assert report.empty == [jobs[1].shard_id, jobs[2].shard_id]
    after = _attempts(store, lazy, LATE_STAGE)
    assert after[jobs[0].shard_id] == first[jobs[0].shard_id] and None not in after.values()


def test_a_moved_selection_reruns_only_the_shards_whose_list_changed(root: Path) -> None:
    store, lazy, plan, held = _lazy(root)
    late_pass(store, lazy, {held[0][0], held[2][0]}, plan)
    first = _attempts(store, lazy, LATE_STAGE)
    report = late_pass(store, lazy, {held[0][1], held[2][0]}, plan)  # the first shard's content moved
    jobs = plan_late_jobs(store, lazy, {held[0][1], held[2][0]})
    after = _attempts(store, lazy, LATE_STAGE)
    assert [s.shard_id for s in report.shards] == [jobs[0].shard_id]
    assert sorted(report.already_done) == sorted([jobs[1].shard_id, jobs[2].shard_id])
    assert after[jobs[0].shard_id] != first[jobs[0].shard_id]
    assert all(after[j.shard_id] == first[j.shard_id] for j in jobs[1:])


def test_a_whole_shard_job_is_refused_by_a_late_processor_and_by_the_parent_commit(root: Path) -> None:
    store, lazy, _, held = _lazy(root)
    spec = late_spec(lazy)
    image_job = plan_jobs(store, lazy)[0]
    assert image_job.content_ids is None
    # no host: the refusal comes before any read, model or write
    processor = ShardProcessor(store, spec.settings, spec.stage_hash, None, [], "cpu", spec)  # type: ignore[arg-type]
    with pytest.raises(GpuPassError, match="a whole-shard job cannot run in the gpu_pass_late pass"):
        processor.run(image_job)
    assert store.read_state(LATE_STAGE, image_job.shard_id) is None
    # the parent's empty commit takes an empty list only: never a whole shard, never a job with contents
    named = plan_late_jobs(store, lazy, {held[0][0]})[0]
    for job in (image_job, named):
        with pytest.raises(GpuPassError, match="only a job with an empty content list"):
            commit_empty(store, spec, job)
    assert store.read_state(LATE_STAGE, image_job.shard_id) is None


def test_a_processor_without_a_spec_is_the_early_pass_of_its_settings(root: Path) -> None:
    store, lazy, _, _ = _lazy(root)
    for settings in (lazy, _settings(root, "eager")):
        want = early_spec(settings)
        processor = ShardProcessor(store, settings, want.stage_hash, None, [], "cpu")  # type: ignore[arg-type]
        got = processor._spec
        assert (got.stage, got.stage_hash) == (STAGE, want.stage_hash)
        assert (got.parts, got.adopt) == (want.parts, want.adopt)
        assert got.settings is settings and not got.selected_only and got.code_version is None
        # the hash a caller gives is the one written, as before the spec existed
        given = ShardProcessor(store, settings, "sha256:given", None, [], "cpu")  # type: ignore[arg-type]
        assert given._spec.stage_hash == "sha256:given"
