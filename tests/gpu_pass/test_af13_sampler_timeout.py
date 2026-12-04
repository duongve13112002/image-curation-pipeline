"""F-049: a local sampler start timeout is not cancellation."""

import time

import pytest

from curation import cancel
from curation.external import ExternalCommand
from curation.gpu_pass.run import PassReport, _start_sampler


def test_optional_sampler_timeout() -> None:
    class Sampler:
        pid = None
        owned = False

        def start(self) -> None:
            ExternalCommand("sampler", {}).wait_started(1, start_s=0.001)

        def stop(self) -> None:
            pass

    report = PassReport("test")
    with cancel.scope():
        try:
            started = _start_sampler(Sampler(), report)  # type: ignore[arg-type]  # test double
        except cancel.Cancelled as exc:
            pytest.fail(f"local timeout escaped as cancellation: {exc}")
        assert not started
    assert "sampler did not start" in report.sampler_note


def test_start_cutoff_distinguishes_timeout_and_cancellation() -> None:
    with cancel.scope():
        with pytest.raises(TimeoutError):
            ExternalCommand("local", {}).wait_started(1, start_s=0.001)
    with cancel.scope():
        cancel.request(at=0)
        with pytest.raises(cancel.Cancelled):
            ExternalCommand("cancelled", {}).wait_started(0.001, start_s=1)


def test_cancellation_before_start_cutoff_outranks_timeout() -> None:
    with cancel.scope():
        cancel.request(at=time.monotonic())
        with pytest.raises(cancel.Cancelled):
            ExternalCommand("cancelled", {}).wait_started(100, start_s=0.001)
