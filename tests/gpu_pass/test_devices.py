"""Device discovery and the VRAM discipline: the `nvidia-smi` parser, device resolution, the wait while a GPU is busy
(standing rule S07), the comparison with the baseline (decision 85), and the refusals that stop a silent CPU run.

Platform note (Linux and Python 3.11): `nvidia-smi` is replaced by a labelled runner double that returns canned text;
no subprocess is started. The real tool prints the same CSV on both systems (field names are NVIDIA's documented query
names; the real call is exercised only by the dev-GPU smoke)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.gpu_pass import DeviceBusy, DeviceUnavailable, VramNotReturned
from curation.gpu_pass.devices import (
    NvidiaSmiProbe,
    VramReading,
    check_returned,
    parse_nvidia_smi_csv,
    resolve_devices,
    wait_for_free,
)
from gp_helpers import FixedProbe, settings_of

TWO = "0, 120, 8151\n1, 2400, 24576\n"


def test_the_csv_of_nvidia_smi_is_parsed_into_per_device_readings() -> None:
    got = parse_nvidia_smi_csv(TWO)
    assert got == {0: VramReading(0, 120.0, 8151.0), 1: VramReading(1, 2400.0, 24576.0)}
    assert got[1].free_mb == 24576.0 - 2400.0


@pytest.mark.parametrize(
    "text",
    [
        "",
        "\n",
        "0, 1\n",
        "0, 1, 2, 3\n",
        "x, 1, 2\n",
        "0, a, 2\n",
        "-1, 1, 2\n",
        "0, 5, 2\n",
        "0, 1, 0\n",
        "0, 1, 8\n0, 2, 8\n",
    ],
)
def test_a_malformed_reading_is_refused_never_guessed(text: str) -> None:
    with pytest.raises(DeviceUnavailable):
        parse_nvidia_smi_csv(text)


@given(
    st.lists(
        st.tuples(st.integers(0, 15), st.integers(0, 10**5), st.integers(1, 10**5)).filter(
            lambda t: t[1] <= t[2]
        ),
        min_size=1,
        max_size=6,
        unique_by=lambda t: t[0],
    )
)
def test_parser_round_trips_any_valid_listing(rows: list[tuple[int, int, int]]) -> None:
    text = "\n".join(f"{i}, {u}, {t}" for i, u, t in rows) + "\n"
    got = parse_nvidia_smi_csv(text)
    assert {i: (r.used_mb, r.total_mb) for i, r in got.items()} == {
        i: (float(u), float(t)) for i, u, t in rows
    }


@given(st.text(max_size=60))
def test_parser_raises_only_its_own_error_on_any_text(text: str) -> None:
    try:
        parse_nvidia_smi_csv(text)
    except DeviceUnavailable:
        pass


def test_the_probe_runs_the_documented_query_and_reports_failures_as_unavailable() -> None:
    calls: list[list[str]] = []

    def runner(argv: list[str], timeout: float) -> str:
        calls.append(argv)
        return TWO

    probe = NvidiaSmiProbe(7.0, runner, executable="smi")
    assert set(probe.read()) == {0, 1}
    assert calls == [["smi", "--query-gpu=index,memory.used,memory.total", "--format=csv,noheader,nounits"]]

    def slow(argv: list[str], timeout: float) -> str:
        raise subprocess.TimeoutExpired(argv, timeout)

    with pytest.raises(DeviceUnavailable, match="did not answer"):
        NvidiaSmiProbe(1.0, slow, executable="smi").read()

    def broken(argv: list[str], timeout: float) -> str:
        raise OSError("no such file")

    with pytest.raises(DeviceUnavailable, match="could not run"):
        NvidiaSmiProbe(1.0, broken, executable="smi").read()


def test_a_missing_tool_is_a_refusal_not_a_cpu_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: None)
    with pytest.raises(DeviceUnavailable, match="not on PATH"):
        NvidiaSmiProbe(1.0).read()


def test_devices_are_resolved_from_the_profile_and_a_missing_one_is_refused(root: Path) -> None:
    readings = parse_nvidia_smi_csv(TWO)
    assert resolve_devices(settings_of(root, **{"runtime.gpus": "auto"}), readings) == (0, 1)
    assert resolve_devices(settings_of(root, **{"runtime.gpus": [1]}), readings) == (1,)
    with pytest.raises(DeviceUnavailable, match=r"names \[2\]"):
        resolve_devices(settings_of(root, **{"runtime.gpus": [0, 2]}), readings)


def test_a_busy_gpu_is_waited_for_then_used() -> None:
    probe = FixedProbe({0: (7000.0, 8192.0)}, {0: (7000.0, 8192.0)}, {0: (100.0, 8192.0)})
    sleeps: list[float] = []
    got = wait_for_free(probe, (0,), 4.0, 100.0, 5.0, sleep=sleeps.append, clock=lambda: 0.0)
    assert sleeps == [5.0, 5.0] and got[0].used_mb == 100.0


def test_a_gpu_that_stays_busy_times_out_without_a_fallback() -> None:
    now = [0.0]

    def sleep(s: float) -> None:
        now[0] += s

    probe = FixedProbe({0: (7000.0, 8192.0)})
    with pytest.raises(DeviceBusy, match="GPU 0: 1192 MiB free") as caught:
        wait_for_free(probe, (0,), 4.0, 10.0, 5.0, sleep=sleep, clock=lambda: now[0])
    assert "4096 MiB" in str(caught.value)


def test_a_budget_larger_than_the_whole_device_is_refused_at_once_not_waited_for() -> None:
    sleeps: list[float] = []
    # the dev GPU reports 8151 MiB in total: a budget of 8 GiB (8192 MiB) can never be free
    with pytest.raises(DeviceUnavailable, match="more than the device holds"):
        wait_for_free(
            FixedProbe({0: (0.0, 8151.0)}), (0,), 8.0, 600.0, 10.0, sleep=sleeps.append, clock=lambda: 0.0
        )
    assert sleeps == []
    got = wait_for_free(FixedProbe({0: (0.0, 8151.0)}), (0,), 7.0, 600.0, 10.0, sleep=sleeps.append)
    assert got[0].total_mb == 8151.0


def test_a_device_that_vanishes_while_waiting_is_unavailable() -> None:
    with pytest.raises(DeviceUnavailable, match="disappeared"):
        wait_for_free(FixedProbe({1: (0.0, 8192.0)}), (0,), 1.0, 1.0, 1.0, sleep=lambda s: None)


def _base() -> dict[int, VramReading]:
    return {0: VramReading(0, 500.0, 8192.0)}


@pytest.mark.parametrize(
    ("after", "ok"),
    [(500.0, True), (516.0, True), (517.0, False), (100.0, True), (6000.0, False)],
)
def test_vram_must_return_to_the_baseline_within_the_tolerance(after: float, ok: bool) -> None:
    probe: Any = FixedProbe({0: (after, 8192.0)})
    if ok:
        assert check_returned(probe, _base(), 16.0)[0].used_mb == after
    else:
        with pytest.raises(VramNotReturned, match="above the baseline"):
            check_returned(probe, _base(), 16.0)


def test_a_device_gone_after_the_pass_is_reported() -> None:
    with pytest.raises(VramNotReturned, match="no longer listed"):
        check_returned(FixedProbe({1: (0.0, 8192.0)}), _base(), 16.0)
