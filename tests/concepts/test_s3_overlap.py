"""T-RESOPT-CONCEPTS (decision 296, S43): the S3 graph scheduler. Every phase of every source is a node on one worker
pool; `concepts.run.overlap` true starts a node once what it reads is done, false runs one node at a time. Run on a tiny
two-source tree with references, decoded by the real S0/S1 pass and embedded by S2 with LABELLED DOUBLES (thread
launcher, numpy backend, fixed VRAM probe): never live evidence of a model or a GPU. Names stay short (Windows path
limit of the store keys)."""

from __future__ import annotations

import json
import queue
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from c_helpers import ThreadLauncher, build_project, factory_for, idle_probe, tinted_jpeg
from curation.concepts import run as run_mod
from curation.concepts import schedule as sched_mod
from curation.concepts import worker as worker_mod
from curation.concepts.errors import ConceptsError
from curation.concepts.run import ConceptsReport, run_concepts
from curation.concepts.schedule import Snapshot
from curation.concepts.tables import STAGE_HEALTH, STAGE_REF_SCORES
from curation.gpu_pass.bounds import WorkerBounds
from curation.gpu_pass.launch import WorkerHandle
from curation.timing import collect
from gp_doubles import FaultPlan
from gp_helpers import FixedProbe

pytestmark = pytest.mark.usefixtures("temp_cwd")
S3 = (
    "concept_text",
    "concepts",
    "concept_stats",
    "concept_scores",
    "concept_health",
    "concept_references",
    "reference_nearest",
    "reference_stats",
    "reference_scores",
)
TOP1: dict[str, Any] = {"concepts.top_k": 1}
# test-only headroom of `test_resume`'s close and stop bounds over a loaded runner (T-CIFIX-1205B)
STOP_S = 60
RED, GREEN, BLUE, GREY = (220, 40, 40), (40, 200, 60), (40, 60, 220), (128, 128, 128)


def _tree(seed: int) -> dict[str, bytes]:
    return {
        "A/a1.jpg": tinted_jpeg(RED, seed + 1),
        "A/a2.jpg": tinted_jpeg(RED, seed + 2),
        "A/x.jpg": tinted_jpeg(GREEN, seed + 3),
        "B/b1.jpg": tinted_jpeg(GREEN, seed + 4),
        "C/c1.jpg": tinted_jpeg(BLUE, seed + 5),
        "D/d1.jpg": tinted_jpeg(GREY, seed + 6),
        "A/reference/r1.jpg": tinted_jpeg(RED, seed + 11),
        "A/reference/r2.jpg": tinted_jpeg(RED, seed + 12),
        "B/reference/r1.jpg": tinted_jpeg(GREEN, seed + 21),
        "C/reference/r1.jpg": tinted_jpeg(BLUE, seed + 31),
    }


class _Recording(ThreadLauncher):
    """TEST DOUBLE: the thread launcher, keeping every handle so a test can see that no worker is left running."""

    def __init__(self) -> None:
        super().__init__()
        self.handles: list[WorkerHandle] = []

    def start(self, args: Any, jobs: Any, results: Any) -> WorkerHandle:
        handle = super().start(args, jobs, results)
        self.handles.append(handle)
        return handle


class _FaultyHandle:
    """TEST DOUBLE handle of a fake first worker: alive until its thread ends (`die`) or it is terminated (`hang`)."""

    def __init__(self, thread: threading.Thread, release: threading.Event) -> None:
        self._thread, self._release, self.pid = (
            thread,
            release,
            thread.ident,
        )  # identity of this labelled double

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    def join(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)

    def terminate(self) -> None:
        self._release.set()

    def kill(self) -> None:
        self._release.set()


class _Faulty(_Recording):
    """TEST DOUBLE: the first worker is fake; it says ready, takes one task, then dies without a message (`die`) or
    never answers until killed (`hang`). Every later worker is the real thread worker."""

    def __init__(self, mode: str) -> None:
        super().__init__()
        self.mode = mode
        self.taken: list[str] = []

    def start(self, args: Any, jobs: Any, results: Any) -> WorkerHandle:
        if self.started:
            return super().start(args, jobs, results)
        self.started.append(args)
        release = threading.Event()

        def fake() -> None:
            results.put(("ready", args.worker_id))
            self.taken.append(jobs.get()[1].shard_id)
            if self.mode == "hang":
                release.wait(60)  # bounded: the scheduler's timeout releases it long before

        thread = threading.Thread(target=fake, daemon=True)
        thread.start()
        handle = _FaultyHandle(thread, release)
        self.handles.append(handle)
        return handle


def _project(base: Path, name: str) -> Any:
    return build_project(base / name, _tree(0), {"second": _tree(100)}, **TOP1)


def _run(
    project: Any, launcher: ThreadLauncher, observe: Any = None, probe: Any = None, **over: Any
) -> ConceptsReport:
    return run_concepts(
        project.store,
        project.settings(**TOP1, **over),
        run_id="run-ov",
        adapter_factory=factory_for(FaultPlan(str(project.log_dir))),
        backend_name="numpy",
        launcher=launcher,
        probe=probe or idle_probe(),
        sleep=lambda s: None,
        observe=observe,
    )


def _digest(root: Path) -> dict[str, list[tuple[str, str]]]:
    """(file name, sha256) of every data file of every committed S3 shard; attempt ids and state records excluded."""
    out: dict[str, list[tuple[str, str]]] = {}
    for path in sorted((root / "data" / "registry" / "state").glob("*/*.json")):
        stage = path.parent.name
        if stage not in S3:
            continue
        doc = json.loads(path.read_text("utf-8"))
        out[f"{stage}/{doc['shard']}"] = sorted(
            (f["key"].rsplit("/", 1)[-1], f["checksum"]["hex"]) for f in doc["files"]
        )
    return out


@pytest.mark.parametrize("workers", [1, 2])
def test_equal(tmp_path: Path, workers: int) -> None:
    """Every committed S3 file is byte-identical with and without overlap, and the reports list the same stages."""
    results = []
    for name, overlap in (("o", True), ("s", False)):
        project = _project(tmp_path, name)
        try:
            launcher = _Recording()
            over = {"concepts.run.overlap": overlap, "concepts.run.cpu_processes": workers}
            report = _run(project, launcher, **over)
            # T-030: every committed scoring shard has its timing, in the one file the pass wrote at its end
            # (outside _digest)
            timed = [
                r for r in collect(project.store, "run-ov").to_pylist() if r["stage"] == "concept_scores"
            ]
            pages = project.store.list_pages("timings/run-ov/concept_scores")
            files = [e.key for p in pages for e in p.items]
        finally:
            project.store.close()
        assert timed and all(r["timing"] == "recorded" and r["wall_s"] > 0 for r in timed)
        assert len(report.executions) == 1  # one pool for the stage
        assert files == [report.executions[0].timing_key] and report.executions[0].timing_note == ""
        assert 1 <= len(launcher.started) <= workers
        assert not any(h.is_alive() for h in launcher.handles)
        ran = {sid: (rep.ran, rep.done_before) for sid, rep in report.sources.items()}
        results.append((_digest(project.root), ran))
    (over_digest, over_ran), (serial_digest, serial_ran) = results
    assert {k.split("/")[0] for k in over_digest} == set(S3)
    assert over_digest == serial_digest
    assert over_ran == serial_ran
    assert all(ran == list(run_mod._CANONICAL) and not done for ran, done in over_ran.values())


def test_idle(tmp_path: Path) -> None:
    """While a task waits, no worker is free and no configured device is left unstarted; both GPUs get a worker
    (the earlier per-phase pool left GPUs beyond a phase's task count idle)."""
    project = _project(tmp_path, "i")
    snaps: list[Snapshot] = []
    launcher = _Recording()
    try:
        report = _run(
            project,
            launcher,
            snaps.append,
            FixedProbe({0: (0.0, 8192.0), 1: (0.0, 8192.0)}),
            **{"concepts.run.compute": "gpu", "runtime.gpus": [0, 1]},
        )
    finally:
        project.store.close()
    assert snaps
    for s in snaps:
        assert not (s.queued and s.idle), s
        assert s.slots_left <= 0 or s.queued <= s.idle + s.starting, s
    (execution,) = report.executions
    assert sorted(execution.devices) == [0, 1] and execution.idle_devices == []
    assert execution.baseline and execution.after and not execution.vram_error
    assert max(s.in_flight for s in snaps) == 2  # both devices worked at the same time
    assert not any(h.is_alive() for h in launcher.handles)


@pytest.mark.parametrize("mode", ["die", "hang"])
def test_fault(tmp_path: Path, mode: str) -> None:
    """As `gpu_pass.run.drive`: a worker that dies with a task, or holds it past `concepts.run.shard_timeout_s` and is
    killed, loses the task to a retry on another worker, and the stage finishes."""
    project = _project(tmp_path, mode[0])
    launcher = _Faulty(mode)
    try:
        report = _run(
            project, launcher, **{"concepts.run.cpu_processes": 2, "concepts.run.shard_timeout_s": 3}
        )
    finally:
        project.store.close()
    assert len(launcher.taken) == 1 and len(launcher.started) == 2
    assert all(rep.ran == list(run_mod._CANONICAL) for rep in report.sources.values())
    assert not report.executions[0].failed and not report.executions[0].unfinished
    assert not any(h.is_alive() for h in launcher.handles)


def test_resume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A run cut by a failed worker task, then one cut by a failed parent step, then a clean rerun: the files equal an
    uninterrupted run's (R-031), and every cut run stopped its workers.

    T-S3RESUME: CI 47536016707 and 47554849679 raised "unsettled writer ... worker" here instead of the fatal worker
    error. Two mechanisms produce that message, and the CI logs do not show which interleaving each run took. One,
    reproduced and fixed: a parent step listed the failed worker's claim, the worker then released it cleanly and
    ended, and the parent's later health check refused the released claim (`CustodyRegistry._unsettled_now` now
    re-checks that the claim still exists; regression tests in `tests/storage/test_writer_authority.py`). The other,
    reproduced by T-CIFIX-1205B-2: a worker that overruns the store close cutoff or `worker_stop_s` is fenced and
    keeps its claim while its "process", this test, lives, and the parent rightly refuses it; T-CIFIX-1205B's headroom
    on both bounds stays (test-only, never reached by a healthy run). This test checks neither bound."""
    bounds = {"concepts.run.cpu_processes": 2, "concepts.run.worker_stop_s": STOP_S}
    whole = build_project(tmp_path / "w", _tree(0), {"second": _tree(100)}, storage_teardown_s=STOP_S, **TOP1)
    try:
        _run(whole, ThreadLauncher(), **bounds)
    finally:
        whole.store.close()
    cut = build_project(tmp_path / "c", _tree(0), {"second": _tree(100)}, storage_teardown_s=STOP_S, **TOP1)
    try:

        def no_memory(*a: Any, **k: Any) -> Any:
            raise MemoryError("test double: a fatal worker error")

        monkeypatch.setattr(worker_mod, "run_ref_stats_task", no_memory)
        launcher = _Recording()
        with pytest.raises(ConceptsError, match="a fatal worker error"):
            _run(cut, launcher, **bounds)
        assert not any(h.is_alive() for h in launcher.handles)
        monkeypatch.undo()

        def cut_parent(*a: Any, **k: Any) -> Any:
            raise RuntimeError("test double: a parent step fails")

        # the `reference_scores` node starts only after `reference_stats`, which the first cut left unfinished
        monkeypatch.setattr(run_mod, "_run_reference_evidence", cut_parent)
        launcher = _Recording()
        with pytest.raises(RuntimeError, match="a parent step fails"):
            _run(cut, launcher, **bounds)
        assert not any(h.is_alive() for h in launcher.handles)
        monkeypatch.undo()
        last = _run(cut, ThreadLauncher(), **bounds)
    finally:
        cut.store.close()
    for rep in last.sources.values():
        assert STAGE_REF_SCORES in rep.ran and STAGE_HEALTH in rep.ran + rep.done_before
    assert _digest(cut.root) == _digest(whole.root)


# ---- fix round 1, RC1: a cancelled run stops its workers before it waits for a running parent step ---------------
class _ClosableQueue(queue.Queue[Any]):
    """LABELLED DOUBLE of a launcher queue: counts puts after `close_queue` (a closed `multiprocessing.Queue` raises)."""

    def __init__(self) -> None:
        super().__init__()
        self.closed = False
        self.late = 0

    def put(self, item: Any, block: bool = True, timeout: float | None = None) -> None:
        if self.closed:
            self.late += 1
            return
        super().put(item, block, timeout)


class _StopHandle:
    """A registered synthetic worker. Observation never ends it; only its kill ticket does."""

    pid = 1  # test identity only; the double has no OS process

    def __init__(self) -> None:
        self.stopped = threading.Event()

    def is_alive(self) -> bool:
        return not self.stopped.is_set()

    def join(self, timeout: float | None = None) -> None:
        self.stopped.wait(timeout)

    def kill(self) -> None:
        self.stopped.set()

    terminate = kill


class _HoldingLauncher:
    """LABELLED DOUBLE launcher: one worker that reports ready and never answers its job."""

    def __init__(self) -> None:
        self.handle = _StopHandle()
        self.queues: list[_ClosableQueue] = []

    def new_queue(self) -> _ClosableQueue:
        self.queues.append(_ClosableQueue())
        return self.queues[-1]

    def start(self, args: Any, jobs: Any, results: Any) -> _StopHandle:
        results.put(("ready", args.worker_id))
        return self.handle

    def close_queue(self, q: _ClosableQueue) -> None:
        q.closed = True


def test_cancel_stops_workers_before_the_parent_settles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A KeyboardInterrupt while a parent step blocks and a task is in flight: the worker stops at once, the scheduler
    still waits for the running parent step (the store stays usable), the unstarted parent step never runs, and the
    late parent outcome is never posted on the closed results queue."""
    monkeypatch.setattr(sched_mod, "check_cache_dir", lambda *a: None)
    entered, release = threading.Event(), threading.Event()
    ran: list[str] = []

    def blocked() -> list[Any]:
        entered.set()
        release.wait(20)
        ran.append("blocked")
        return []

    def late() -> list[Any]:
        ran.append("late")
        return []

    def observe(s: Snapshot) -> None:
        if entered.is_set() and s.in_flight:
            raise KeyboardInterrupt("labelled cancellation")

    run = NS(
        overlap=True,
        parent_threads=1,
        compute="cpu",
        cpu_processes=1,
        worker_stop_s=0.01,
        shard_timeout_s=60,
        worker_start_timeout_s=5,  # T-GPUSTART test-only bounds
        worker_exit_timeout_s=5,
        # `RunSettings.bounds` (T-GPUSTART fix round 1 R2-5): start, stop, exit, then the CPU clock
        bounds=lambda teardown_s: WorkerBounds(5, 0.01, 5, teardown_s),
    )
    gpu = NS(
        cache_dir=".cache",
        teardown_timeout_s=5,
        retry_limit=0,
        vram_check=NS(after_must_match_baseline=False),
    )
    from stage_helpers import open_store

    launcher = _HoldingLauncher()
    store = open_store(tmp_path)
    ex = sched_mod.Execution(
        store,
        NS(run=run, gpu=gpu),  # type: ignore[arg-type]
        "rc1",
        None,  # type: ignore[arg-type]
        "numpy",
        launcher,
        None,
        time.sleep,
        time.monotonic,
        NS(executions=[]),
        observe,
    )
    nodes = [
        sched_mod.Node((0, 0), "work", lambda: [NS(shard_id="s")]),  # type: ignore[list-item]
        sched_mod.Node((0, 1), "blocked", blocked),
        sched_mod.Node((0, 2), "late", late),  # waits behind `blocked` on the one parent thread
    ]
    errors: list[BaseException] = []

    def drive() -> None:
        try:
            sched_mod.run_nodes(ex, nodes, needs_models=False)
        except BaseException as exc:  # noqa: BLE001 - the test reads it
            errors.append(exc)

    thread = threading.Thread(target=drive, daemon=True)
    thread.start()
    try:
        assert launcher.handle.stopped.wait(10), "the worker was not stopped while the parent step ran"
        assert thread.is_alive() and ran == []  # the running parent step still owns the store
    finally:
        release.set()
        thread.join(20)
        store.close()
    assert not thread.is_alive()
    assert [type(e) for e in errors] == [KeyboardInterrupt]
    assert ran == ["blocked"]  # `late` was cancelled before it started
    assert launcher.queues[0].late == 0
