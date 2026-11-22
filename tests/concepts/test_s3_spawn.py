"""Stage S3 with REAL spawned worker processes (`ProcessLauncher` with the S3 entry) on the CPU: the worker arguments
pickle, the child pins the project-local caches before it loads anything, every process ends with exit code 0, and the
result equals the one the thread workers write. The text tower is the labelled double of `c_helpers.py` and the image
tower of the S2 pass is a labelled double too, so nothing here needs a GPU or a GPU library.

Platform note (Linux and Python 3.11): `spawn` on both systems, the child re-imports `c_helpers` and `curation` from the
sys.path the parent passes, the adapter factory is a `functools.partial` of a module-level function."""

from __future__ import annotations

import pickle
from pathlib import Path
from typing import Any

import pytest
from gp_held_writer import check_held_job_writer

from c_helpers import Project, ThreadLauncher, build_project, factory_for, idle_probe
from curation.concepts import open_chain, read_concept_scores, read_concept_stats, run_concepts
from curation.concepts.worker import ConceptsWorkerArgs, process_entry
from curation.gpu_pass.launch import ProcessLauncher, WorkerHandle, WorkerLauncher
from gp_doubles import FaultPlan


class RecordingLauncher(ProcessLauncher):
    """The real launcher that remembers every handle and argument (test-only)."""

    def __init__(self) -> None:
        super().__init__(entry=process_entry)
        self.handles: list[Any] = []
        self.args: list[ConceptsWorkerArgs] = []

    def start(self, args: Any, jobs: Any, results: Any) -> WorkerHandle:
        handle = super().start(args, jobs, results)
        self.handles.append(handle)
        self.args.append(args)
        return handle


def _run(p: Project, launcher: WorkerLauncher, **overrides: Any) -> Any:
    # teardown kills a worker that has not left `worker_stop_s` after the stop message, and a killed worker has a
    # non-zero exit code: a generous value keeps "every process exited 0" true on a very slow runner (QA round 1)
    overrides.setdefault("concepts.run.worker_stop_s", 60)
    return run_concepts(
        p.store,
        p.settings(**overrides),
        run_id="run-spawn",
        adapter_factory=factory_for(FaultPlan(str(p.log_dir))),
        backend_name="numpy",
        launcher=launcher,
        probe=idle_probe(),
    )


def test_s3_returns_with_the_native_job_writer_still_blocked(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = build_project(root)
    try:
        check_held_job_writer(
            monkeypatch,
            lambda launcher: _run(
                project,
                launcher,
                **{
                    "concepts.run.cpu_processes": 1,
                    "concepts.run.worker_stop_s": 0.1,
                    "runtime.teardown_timeout_s": 5,
                },
            ),
        )
    finally:
        project.store.close("run-spawn")


def _snapshot(p: Project) -> tuple[list[Any], list[Any]]:
    chain = open_chain(p.store, p.settings(), "main")
    scores = [row for _ref, table in read_concept_scores(p.store, chain) for row in table.to_pylist()]
    return read_concept_stats(p.store, chain).to_pylist(), scores


def test_spawned_workers_end_cleanly_and_write_what_thread_workers_write(root: Path) -> None:
    p = build_project(root)
    launcher = RecordingLauncher()
    report = _run(p, launcher)
    assert report.sources["main"].ran[-1] == "concept_health"
    assert launcher.handles and all(not h.is_alive() and h.exitcode == 0 for h in launcher.handles)
    assert report.executions and all(not e.devices for e in report.executions)  # CPU: no GPU is named
    stats, scores = _snapshot(p)
    # the two root images are free-style, outside the population (decision 307)
    assert stats and len(scores) == 27
    # a second project, run with thread workers (the double of the launcher), must hold the same numbers
    (root.parent / "q").mkdir()
    other = build_project(root.parent / "q")
    _run(other, ThreadLauncher())
    stats2, scores2 = _snapshot(other)
    assert [(r["median"], r["mad"]) for r in stats] == [(r["median"], r["mad"]) for r in stats2]
    assert scores == scores2


def test_the_worker_arguments_survive_pickling_and_the_child_sees_project_caches(root: Path) -> None:
    p = build_project(root)
    launcher = RecordingLauncher()
    _run(p, launcher, **{"concepts.run.cpu_processes": 1})
    args = launcher.args[0]
    again = pickle.loads(pickle.dumps(args))  # noqa: S301 - our own object, in a test
    assert again.settings == args.settings and again.storage_settings == args.storage_settings
    assert (again.worker_id, again.compute, again.device_index) == (0, "cpu", None)
    assert Path(args.project_root).resolve() == root.resolve()
