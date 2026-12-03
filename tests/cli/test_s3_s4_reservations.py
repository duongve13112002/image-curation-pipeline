import threading
from functools import partial
from types import SimpleNamespace
from typing import Any, NoReturn, cast

import pytest

from curation.cli import compose
from curation.cli.outcome import DONE, Outcome
from curation.gpu_pass import devices
from curation.gpu_pass.wave_vram import WaveVram, current
from curation.teardown import Body


@pytest.mark.parametrize("windows,expected", [((2.25,), 2.25), ((0.75,), 0.75), ((2.25, 0.75), 2.25)])
def test_wave_uses_admitted_return_windows(
    monkeypatch: pytest.MonkeyPatch, windows: tuple[float, ...], expected: float
) -> None:
    deadlines = []
    check = SimpleNamespace(after_must_match_baseline=True, tolerance_mb=1, poll_s=0.01)
    gpu = SimpleNamespace(vram_check=check, worker_exit_timeout_s=0.1, teardown_timeout_s=1)
    owner = WaveVram(len(windows), windows)
    owner.gpu, owner.probe, owner.result = gpu, object(), ((0,), {0: object()})
    monkeypatch.setattr("curation.gpu_pass.wave_vram.time.monotonic", lambda: 100)
    monkeypatch.setattr(devices, "read_allowance", lambda _: 0)
    monkeypatch.setattr(devices, "observe_probe", lambda *args, **kwargs: args[3]())
    monkeypatch.setattr(
        devices, "check_returned", lambda *args, **kwargs: deadlines.append(kwargs["deadline"])
    )
    for _ in windows:
        owner.release()
    assert deadlines == [100 + expected]


def test_wave_exception_hands_off_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    released = []
    owner = SimpleNamespace(release=lambda: released.append(True))
    monkeypatch.setattr(compose, "_stage_result", lambda *args: (_ for _ in ()).throw(RuntimeError("format")))
    step = compose.Step("S3", lambda: [], gpu_reservation_gb=1, gpu_budget_gb=2)
    with pytest.raises(RuntimeError, match="format"):
        compose._wave_stage_result(step, {}, lambda _: None, owner)
    assert released == [True]


def test_unsettled_wave_reports_cutoff_return_check(monkeypatch: pytest.MonkeyPatch) -> None:
    entered, release = threading.Event(), threading.Event()
    events: list[str] = []
    bodies: list[Body] = []
    terminals: list[BaseException] = []
    check = SimpleNamespace(after_must_match_baseline=True, tolerance_mb=1, poll_s=0.01)
    gpu = SimpleNamespace(vram_check=check, worker_exit_timeout_s=0.1, teardown_timeout_s=0.1)
    monkeypatch.setattr(devices, "device_baseline", lambda *a, **k: ((0,), {0: object()}))
    monkeypatch.setattr(devices, "check_returned", lambda *a, **k: events.append("return"))
    monkeypatch.setattr(devices, "observe_probe", lambda *a, **k: a[3]())
    monkeypatch.setattr(devices, "read_allowance", lambda _: 0)

    def stuck() -> list[Outcome]:
        cast(WaveVram, current()).baseline(gpu, object(), sleep=lambda _: None, clock=lambda: 0)
        entered.set()
        release.wait(5)
        return [Outcome("S4", DONE)]

    def stop() -> NoReturn:
        assert entered.wait(5)
        raise SystemExit(1)

    steps = [
        compose.Step("S3", stop, gpu_reservation_gb=2, gpu_budget_gb=5),
        compose.Step("S4", stuck, gpu_reservation_gb=2, gpu_budget_gb=5),
    ]
    try:
        result = compose.run_steps(steps, parallel=True, teardown_s=0.1, terminals=terminals, bodies=bodies)
        assert events == ["return"]
        assert "VRAM return checked" in result[compose.RUN_KEY][0].detail
    finally:
        release.set()
        for body in bodies:
            assert body.ended.wait(5)


@pytest.mark.parametrize("reservation,budget", [(None, 5), (2, None)])
def test_incomplete_gpu_admission_is_refused(reservation: float | None, budget: float | None) -> None:
    step = compose.Step("invalid", lambda: [], gpu_reservation_gb=reservation, gpu_budget_gb=budget)
    with pytest.raises(ValueError, match="reservation and budget"):
        compose.run_steps([step], parallel=True)


def test_reservations_equal_budget_share_wave(monkeypatch: pytest.MonkeyPatch) -> None:
    waves = []

    def run_wave(group: Any, by_name: Any, *args: Any) -> bool:
        waves.append([step.name for step in group])
        by_name.update({step.name: [] for step in group})
        return False

    monkeypatch.setattr(compose, "_run_wave", run_wave)
    steps = [
        compose.Step("S3", lambda: [], gpu_reservation_gb=2, gpu_budget_gb=5),
        compose.Step("S4", lambda: [], gpu_reservation_gb=3, gpu_budget_gb=5),
    ]
    compose.run_steps(steps, parallel=True)
    assert waves == [["S3", "S4"]]


def test_ready_gpu_stages_queue_when_reservations_exceed_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    waves = []

    def run_wave(group: Any, by_name: Any, *args: Any) -> bool:
        waves.append([step.name for step in group])
        by_name.update({step.name: [] for step in group})
        return False

    monkeypatch.setattr(compose, "_run_wave", run_wave)
    steps = [
        compose.Step("S3", lambda: [], gpu_reservation_gb=3, gpu_budget_gb=5),
        compose.Step("S4", lambda: [], gpu_reservation_gb=3, gpu_budget_gb=5),
    ]
    compose.run_steps(steps, parallel=True)
    assert waves == [["S3"], ["S4"]]
    waves.clear()
    compose.run_steps(steps[::-1], parallel=True)
    assert waves == [["S4"], ["S3"]]


def test_stage_outputs_equal_serial_when_reservations_fit() -> None:
    def execute(parallel: bool) -> tuple[dict[str, int], dict[str, list[Outcome]]]:
        results: dict[str, int] = {}

        def stage(name: str, value: int) -> list[Outcome]:
            results[name] = value
            return [Outcome(name, DONE, str(value))]

        steps = [
            compose.Step("S3", lambda: stage("S3", 17), gpu_reservation_gb=2, gpu_budget_gb=5),
            compose.Step("S4", lambda: stage("S4", 31), gpu_reservation_gb=3, gpu_budget_gb=5),
        ]
        return results, compose.run_steps(steps, parallel=parallel)

    assert execute(True) == execute(False)


@pytest.mark.parametrize("device_count", [1, 2])
@pytest.mark.parametrize(("second", "overlap"), [(2, True), (4, False)])
def test_reservations_fit_each_labelled_device(device_count: int, second: int, overlap: bool) -> None:
    # Device double: tracks declared reservations; it does not allocate GPU memory.
    used = [0] * device_count
    peak = [0] * device_count
    guard = threading.Lock()
    both_started = threading.Barrier(2) if overlap else None

    def stage(name: str, amount: int) -> list[Outcome]:
        with guard:
            for i in range(device_count):
                used[i] += amount
                peak[i] = max(peak[i], used[i])
        if both_started is not None:
            both_started.wait(timeout=5)
        with guard:
            for i in range(device_count):
                used[i] -= amount
        return [Outcome(name, DONE)]

    steps = [
        compose.Step("S3", lambda: stage("S3", 2), gpu_reservation_gb=2, gpu_budget_gb=5),
        compose.Step("S4", lambda: stage("S4", second), gpu_reservation_gb=second, gpu_budget_gb=5),
    ]
    result = compose.run_steps(steps, parallel=True)
    assert all(outcomes[0].status == DONE for outcomes in result.values())
    assert peak == [4] * device_count
    assert used == [0] * device_count


@pytest.mark.parametrize("fits", [True, False])
def test_wave_owns_one_baseline_until_all_admitted_stages_finish(
    monkeypatch: pytest.MonkeyPatch, fits: bool
) -> None:
    events = []
    lock = threading.Lock()
    barrier = threading.Barrier(2) if fits else None
    check = SimpleNamespace(after_must_match_baseline=True, tolerance_mb=1, poll_s=0.01)
    gpu = SimpleNamespace(vram_check=check, worker_exit_timeout_s=1.0, teardown_timeout_s=1.0)
    probe = object()

    def baseline(*args: Any, **kwargs: Any) -> Any:
        events.append("baseline")
        return (0,), {0: object()}

    def returned(*args: Any, **kwargs: Any) -> dict[Any, Any]:
        events.append("return")
        return {}

    monkeypatch.setattr(devices, "device_baseline", baseline)
    monkeypatch.setattr(devices, "check_returned", returned)
    monkeypatch.setattr(devices, "observe_probe", lambda *args, **kwargs: args[3]())
    monkeypatch.setattr(devices, "read_allowance", lambda probe: 0)

    def stage(name: str) -> list[Outcome]:
        owner = current()
        assert owner is not None
        owner.baseline(gpu, probe, sleep=lambda _: None, clock=lambda: 0)
        with lock:
            events.append(name)
        if barrier:
            barrier.wait(timeout=5)
        return [Outcome(name, DONE)]

    reservation = 2 if fits else 3
    steps = [
        compose.Step(name, partial(stage, name), gpu_reservation_gb=reservation, gpu_budget_gb=5)
        for name in ("S3", "S4")
    ]
    result = compose.run_steps(steps, parallel=True)
    assert all(outcomes[0].status == DONE for outcomes in result.values())
    if fits:
        assert events.count("baseline") == events.count("return") == 1
        assert events[0] == "baseline" and events[-1] == "return"
    else:
        assert events == ["baseline", "S3", "return", "baseline", "S4", "return"]
