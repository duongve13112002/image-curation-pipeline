"""The worker lifecycle with REAL spawned processes (`ProcessLauncher`): normal end, environment seen by the child, a hard
crash and the resume after it, a hung worker killed by `gpu_pass.shard_timeout_s`, a worker that ignores `stop`, a launcher
whose second start fails, and pickling of the worker arguments. The models are the labelled doubles of `gp_doubles.py` and
the GPU is a scripted probe, so nothing here needs a GPU or a GPU library.

Platform note (Linux and Python 3.11): both systems use `spawn` here (fork is never used), the child re-imports `gp_doubles`
and `curation` from the sys.path the parent passes, the factory is a `functools.partial` of a module-level function, and
"killed" is asserted through the exit code being non-zero (Linux reports a negative signal number, Windows 1)."""

from __future__ import annotations

import pickle
import time
from pathlib import Path
from typing import Any

import pytest

from curation.gpu_pass import GpuPassError, check_current, run_gpu_pass
from curation.gpu_pass.launch import ProcessLauncher, WorkerHandle
from curation.gpu_pass.worker import WorkerArgs
from gp_doubles import HANG_S, FaultPlan, factory_for, read_events
from gp_helpers import IDLE_GPU, FixedProbe, build_decoded, settings_of


class RecordingLauncher(ProcessLauncher):
    """The real launcher that remembers every handle (test-only), optionally failing the n-th start."""

    def __init__(self, fail_start: int | None = None) -> None:
        super().__init__()
        self.handles: list[Any] = []
        self.args: list[WorkerArgs] = []
        self._fail_start = fail_start

    def start(self, args: WorkerArgs, jobs: Any, results: Any) -> WorkerHandle:
        assert args.module_cache is not None and Path(args.module_cache).is_dir()
        marker = Path(args.module_cache) / "live-marker"
        if marker.exists():
            assert marker.read_text(encoding="utf-8") == "live"
        else:
            marker.write_text("live", encoding="utf-8")
        if self._fail_start is not None and len(self.handles) == self._fail_start:
            raise OSError("injected start failure")
        handle = super().start(args, jobs, results)
        self.handles.append(handle)
        self.args.append(args)
        return handle


def _run(
    store: Any, settings: Any, plan: FaultPlan, launcher: ProcessLauncher, probe: Any = None, **extra: Any
) -> Any:
    return run_gpu_pass(
        store,
        settings,
        run_id="run-s",
        adapter_factory=factory_for(plan),
        launcher=launcher,
        probe=probe or FixedProbe(IDLE_GPU),
        **extra,
    )


def _log(root: Path) -> Path:
    path = root / "events"
    path.mkdir()
    return path


def test_a_normal_pass_ends_with_every_process_gone_and_exit_code_zero(root: Path) -> None:
    store, _, _ = build_decoded(root, 6)
    settings = settings_of(root)
    launcher = RecordingLauncher()
    report = _run(store, settings, FaultPlan(str(_log(root))), launcher)
    assert len(report.shards) == 2 and report.worker_close_errors == []
    assert len(launcher.handles) == 1 and report.pids == [h.pid for h in launcher.handles]
    assert all(not h.is_alive() and h.exitcode == 0 for h in launcher.handles)
    assert all(not Path(str(args.module_cache)).exists() for args in launcher.args), (
        report.secondary,
        report.unsettled,
    )
    check_current(store, settings, "main")


def test_the_child_sees_one_gpu_and_project_local_caches_before_it_loads_a_model(root: Path) -> None:
    store, _, _ = build_decoded(root, 4)
    settings = settings_of(root, **{"runtime.gpus": [1]})
    log = _log(root)
    probe = FixedProbe({0: (0.0, 8192.0), 1: (0.0, 8192.0)})
    _run(store, settings, FaultPlan(str(log)), RecordingLauncher(), probe)
    loads = [e for e in read_events(log) if e.startswith("load ")]
    assert len(loads) == 5
    for line in loads:
        assert "device=cuda:0" in line and "CUDA_VISIBLE_DEVICES=1" in line
        cache = line.split("HF_HOME=")[1].split(" ")[0]
        assert Path(cache).resolve().is_relative_to((root / ".cache").resolve()), cache


def test_two_spawned_workers_take_shards_from_one_queue(root: Path) -> None:
    store, _, _ = build_decoded(root, 16)
    settings = settings_of(root, **{"runtime.gpus": [0, 1]})
    launcher = RecordingLauncher()
    probe = FixedProbe({0: (0.0, 8192.0), 1: (0.0, 8192.0)})
    report = _run(store, settings, FaultPlan(str(_log(root))), launcher, probe)
    assert len(report.shards) == 4 and len(launcher.handles) == 2
    assert launcher.args[0].module_cache == launcher.args[1].module_cache
    assert not Path(str(launcher.args[0].module_cache)).exists()
    assert all(h.exitcode == 0 for h in launcher.handles)
    check_current(store, settings, "main")


def test_a_hard_crash_loses_only_the_shard_in_progress_and_a_rerun_resumes(root: Path) -> None:
    store, _, _ = build_decoded(root, 12)
    settings = settings_of(root, **{"runtime.retry_limit": 0})
    log = _log(root)
    launcher = RecordingLauncher()
    with pytest.raises(GpuPassError, match="died|not taken") as caught:
        _run(store, settings, FaultPlan(str(log), crash_on_run=2), launcher)
    report = caught.value.report  # type: ignore[attr-defined]
    assert any("died with the shard" in text for text in report.failed.values())
    assert len(report.shards) == 1 and report.unfinished  # one shard was committed before the crash
    assert all(not h.is_alive() and h.exitcode == 3 for h in launcher.handles)
    assert all(not Path(str(args.module_cache)).exists() for args in launcher.args), (
        report.secondary,
        report.unsettled,
    )
    resumed = _run(store, settings, FaultPlan(str(log)), RecordingLauncher())
    assert len(resumed.already_done) == 1 and len(resumed.shards) == 2
    check_current(store, settings, "main")


def test_a_hung_worker_is_killed_after_the_shard_timeout_and_the_pass_fails_cleanly(root: Path) -> None:
    store, _, _ = build_decoded(root, 4)
    settings = settings_of(
        root, **{"gpu_pass.shard_timeout_s": 4, "gpu_pass.worker_stop_s": 5, "runtime.retry_limit": 0}
    )
    launcher = RecordingLauncher()
    started = time.monotonic()
    with pytest.raises(GpuPassError, match="not taken|failed") as caught:
        _run(store, settings, FaultPlan(str(_log(root)), hang_on_run=1), launcher)
    # the injected hang lasts HANG_S: ending in under half of it shows that the kill ended it, on any machine speed
    assert time.monotonic() - started < HANG_S / 2
    # T-FUP-B: the shard's failure names the timeout, not a generic "worker died" (the kill is ours)
    failed = list(caught.value.report.failed.values())  # type: ignore[attr-defined]
    assert failed and all("gpu_pass.shard_timeout_s" in text and "killed" in text for text in failed)
    assert not any("died with the shard" in text for text in failed)
    assert all(not h.is_alive() and h.exitcode != 0 for h in launcher.handles)
    assert all(not Path(str(args.module_cache)).exists() for args in launcher.args)
    assert store.read_state("gpu_pass", next(iter(_shards(store)))) is None


def test_a_worker_that_ignores_stop_is_terminated_after_worker_stop_s(root: Path) -> None:
    store, _, _ = build_decoded(root, 4)
    settings = settings_of(root, **{"gpu_pass.shard_timeout_s": 3600, "gpu_pass.worker_stop_s": 1})
    launcher = RecordingLauncher()
    calls = {"n": 0}

    def clock() -> float:
        # the first call after a worker exists stamps the dispatch; the second is the parent's timeout check, which
        # fails the pass while the worker is stuck inside its shard and cannot read the stop message
        if launcher.handles:
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("parent failed while a worker is busy")
        return time.monotonic()

    started = time.monotonic()
    with pytest.raises(RuntimeError, match="parent failed"):
        _run(store, settings, FaultPlan(str(_log(root)), hang_on_run=1), launcher, clock=clock)
    assert time.monotonic() - started < HANG_S / 2  # terminated after worker_stop_s, not after the hang
    assert (
        len(launcher.handles) == 1
        and not launcher.handles[0].is_alive()
        and launcher.handles[0].exitcode != 0
    )


def test_when_the_second_worker_cannot_start_the_first_is_stopped(root: Path) -> None:
    store, _, _ = build_decoded(root, 8)
    settings = settings_of(root, **{"runtime.gpus": [0, 1]})
    launcher = RecordingLauncher(fail_start=1)
    probe = FixedProbe({0: (0.0, 8192.0), 1: (0.0, 8192.0)})
    with pytest.raises(OSError, match="injected start failure"):
        _run(store, settings, FaultPlan(str(_log(root))), launcher, probe)
    assert len(launcher.handles) == 1
    assert not launcher.handles[0].is_alive() and launcher.handles[0].exitcode == 0  # it read `stop` and left


def test_the_worker_arguments_and_storage_settings_survive_pickling(root: Path) -> None:
    store, _, _ = build_decoded(root, 4)
    settings = settings_of(root)
    launcher = RecordingLauncher()
    _run(store, settings, FaultPlan(str(_log(root))), launcher)
    args = launcher.args[0]
    again = pickle.loads(pickle.dumps(args))  # noqa: S301 - our own object, in a test
    assert again.settings == args.settings and again.storage_settings == args.storage_settings
    assert again.stage_hash == args.stage_hash and again.device_index == args.device_index


def _shards(store: Any) -> list[str]:
    from curation.decode import read_index

    return [e.shard_id for e in read_index(store, "main")]
