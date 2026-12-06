"""The spawned fit workers stop before errors escape, and preserve serial result bytes."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from functools import partial
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from typing import Any

import pytest
from cal_helpers import cal_settings
from cv_helpers import SerialPool, cv_settings
from test_fit_calibration_only import router_inputs
from test_fit_run import world

from curation import cancel
from curation.bounded_pool import PoolDeadline, ProcessPool
from curation.cli import outcome
from curation.cli.main import main as curate_main
from curation.fit import __main__ as fit_cli
from curation.fit import cv, run
from curation.fit.settings import FitSettings
from curation.gpu_pass import stdio
from curation.storage import Storage, StorageSettings
from curation.storage.keys import shard_id_for
from curation.storage.state import state_key
from fit_helpers import fit_open_store, fit_settings


def _hold(marker: Path, *_args: Any) -> None:
    """A labelled double that records its PID before blocking."""
    pid = os.getpid()
    ready = marker.with_suffix(f".{pid}")
    ready.write_text(str(pid), encoding="ascii")
    ready.replace(marker)
    Event().wait(30)
    raise AssertionError("the test worker was never stopped")


@pytest.fixture
def children(monkeypatch: pytest.MonkeyPatch) -> list[cancel.Child]:
    owned: list[cancel.Child] = []
    start = stdio.start

    def track(*args: Any) -> stdio.Process:
        owned.append(args[-1].record)
        return start(*args)

    monkeypatch.setattr(stdio, "start", track)
    return owned


@pytest.mark.parametrize("job", ["technical", "router"])
def test_stuck_fit_leaves_no_worker_or_partial_shard(
    project: Path, monkeypatch: pytest.MonkeyPatch, job: str, children: list[cancel.Child]
) -> None:
    store = fit_open_store(project)
    marker = project / "pid"
    nested = job == "router"
    if nested:
        monkeypatch.setattr(cv, "_fold_run", partial(_hold, marker))
    else:
        monkeypatch.setattr(run, "fit_technical", partial(_hold, marker))
    # Three fresh interpreters also have to load their fit dependencies on a busy CI machine.
    settings = fit_settings(**{"fit.timeout_s": 20.0, "runtime.teardown_timeout_s": 0.5})
    options: dict[str, Any] = (
        {"cal_settings": cal_settings(vlm=False), "cv_settings": replace(cv_settings(), limits=(60, 5))}
        if nested
        else {}
    )
    try:
        stage, name = ("fit router folds", "0") if nested else ("fit experiments", job)
        with pytest.raises(TimeoutError, match=rf"{stage} timed out; unfinished: {name}"):
            run.run_experiments(store, settings, router_inputs() if nested else world(), **options)
        assert int(marker.read_text(encoding="ascii")) in {child.pid for child in children}
        assert all(child.code is not None and not child.handle.is_alive() for child in children)
        assert store._leases == 0 and store.read_state(run.STAGE, shard_id_for(job)) is None
    finally:
        store.close()


def _raise_error() -> None:
    raise ValueError("labelled worker failure")


@pytest.mark.parametrize("mode", ["success", "error", "interrupt"])
def test_pool_reaps_owned_pids_on_every_exit(children: list[cancel.Child], tmp_path: Path, mode: str) -> None:
    clock = PoolDeadline.start(10, 0.5)
    marker = tmp_path / "pid"
    if mode == "interrupt":
        with pytest.raises(KeyboardInterrupt), ProcessPool("test pool", clock, 1) as pool:
            pool.submit("blocked", _hold, marker)
            while not marker.exists():
                clock.check("test pool", "worker startup")
                sleep(0.02)
            raise KeyboardInterrupt
    elif mode == "error":
        with (
            pytest.raises(ValueError, match="labelled worker failure"),
            ProcessPool("test pool", clock, 1) as pool,
        ):
            pool.collect([("error", pool.submit("error", _raise_error))])
    else:
        with ProcessPool("test pool", clock, 1) as pool:
            assert pool.collect([("pid", pool.submit("pid", os.getpid))]) != [os.getpid()]
    assert len(children) == 1
    child = children[0]
    assert child.code is not None and not child.handle.is_alive()
    if mode == "interrupt":
        assert child.pid == int(marker.read_text(encoding="ascii"))


def test_pool_reaps_child_even_when_adoption_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[stdio.Process] = []

    def refuse(_slot: cancel.Slot, process: stdio.Process) -> None:
        started.append(process)
        raise OSError("labelled adoption failure")

    monkeypatch.setattr(cancel.Slot, "adopt", refuse)
    with (
        pytest.raises(OSError, match="labelled adoption failure"),
        ProcessPool("test pool", PoolDeadline.start(10, 0.5), 1) as pool,
    ):
        pool.collect([("pid", pool.submit("pid", os.getpid))])
    assert len(started) == 1
    process = started[0]
    exit_code = process.exitcode
    process.join(5)  # the test also reaps safely when a mutation removed the launcher's wait
    assert exit_code is not None and not process.is_alive()


@contextmanager
def _slow_worker_close() -> Iterator[None]:
    """Labelled worker resource that blocks once its input pipe closes."""
    yield None
    Event().wait(30)


def _worker_pid(_state: None) -> int:
    return os.getpid()


@pytest.mark.parametrize("budget", [0.5, 1e-15])
def test_pool_uses_configured_teardown_budget_before_forcing_child_exit(
    children: list[cancel.Child], budget: float
) -> None:
    settings = fit_settings(**{"runtime.teardown_timeout_s": budget})
    clock = PoolDeadline.start(settings.timeout_s, settings.teardown_timeout_s)
    with (
        pytest.raises(TimeoutError, match="exceeded the teardown budget; stopped worker PIDs"),
        ProcessPool("test pool", clock, 1, _slow_worker_close) as pool,
    ):
        pid = pool.collect([("pid", pool.submit("pid", _worker_pid))])[0]
        entered = monotonic()
    child = children[0]
    assert child.pid == pid and child.code is not None and not child.handle.is_alive()
    assert child.issued is not None and child.issued >= entered + settings.teardown_timeout_s


@pytest.mark.parametrize("folds", [False, True])
def test_fit_process_results_equal_serial_bytes(
    project: Path, monkeypatch: pytest.MonkeyPatch, folds: bool, children: list[cancel.Child]
) -> None:
    store = fit_open_store(project)
    settings = fit_settings(**{"runtime.cpu_workers": 2})
    inputs = router_inputs() if folds else world()
    calibration = cal_settings(vlm=False) if folds else None
    confirmation = cv_settings() if folds else None
    names = ("router",) if folds else ("technical", "health", "dedup")

    def results_bytes() -> tuple[list[bytes], bytes]:
        results, resumed = run.run_experiments(
            store, settings, inputs, cal_settings=calibration, cv_settings=confirmation
        )
        assert not resumed
        payloads = []
        for name in names:
            state = store.read_state(run.STAGE, shard_id_for(name))
            assert state is not None
            payloads.append(store.read_listed(state, state.files[0].key))
            store.backend.delete(state_key(run.STAGE, shard_id_for(name)))
        return payloads, json.dumps([r.to_json(full=True) for r in results], sort_keys=True).encode()

    try:
        pooled = results_bytes()
        assert len(children) == (3 if folds else settings.workers)
        monkeypatch.setattr(run, "ProcessPool", SerialPool)
        monkeypatch.setattr(cv, "ProcessPool", SerialPool)
        assert results_bytes() == pooled
    finally:
        store.close()


def test_fit_cli_reports_pool_timeout_as_stage_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    closed: list[str] = []

    def run_failing_pool(*_args: Any, **_kwargs: Any) -> None:
        raise TimeoutError("fit experiments timed out; unfinished: probe")

    monkeypatch.setattr(fit_cli, "load_profile", lambda *_a, **_kw: {"purpose": "smoke"})
    monkeypatch.setattr(FitSettings, "from_config", lambda _config: object())
    monkeypatch.setattr(StorageSettings, "from_config", lambda _config: object())
    monkeypatch.setattr(Storage, "open", lambda *_a: SimpleNamespace(close=closed.append))
    monkeypatch.setattr(fit_cli, "run_fit", run_failing_pool)
    status = curate_main(
        [
            "fit",
            "--profile",
            str(tmp_path / "p.yaml"),
            "--project-root",
            str(tmp_path),
            "--run-id",
            "probe",
            "--overlay",
            str(tmp_path / "o.yaml"),
            "--scenario",
            "s",
        ]
    )
    assert closed == ["probe"]
    assert (status, capsys.readouterr().err.strip()) == (
        outcome.EXIT_FAILED,
        "failed: fit experiments timed out; unfinished: probe",
    )
