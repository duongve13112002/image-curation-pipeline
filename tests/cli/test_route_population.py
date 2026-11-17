"""`python -m curation route` hands S6 the representative stage hash of THE PROFILE it runs for (T-S6POP): the router refuses
a representative table that S5 built for other sources or another S5 profile. The stage runners are labelled doubles
(`cli_doubles`); the profile loader and the settings are real."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from cli_doubles import Calls, make_runners
from cli_helpers import write_ready
from curation.cli import main
from curation.cli import outcome as oc
from curation.flags import FlagsSettings, rep_hash
from curation.profile import load_profile
from curation.router import RouterPopulationError, StorageInputs


def run(root: Path, profile: Path, calls: Calls, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    argv = ["route", "--profile", str(profile), "--project-root", str(root), "--run-id", "run-1"]
    code = main(argv, runners=make_runners(calls))
    return code, capsys.readouterr().out


def expected_hash(profile: Path, root: Path) -> str:
    return rep_hash(FlagsSettings.from_config(load_profile(profile, project_root=root)))


def router_inputs(calls: Calls) -> StorageInputs:
    inputs: Any = calls.args_of("router")[2]
    assert isinstance(inputs, StorageInputs)
    return inputs


def test_route_builds_the_router_reader_with_the_rep_hash_of_the_profile(
    ready: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    code, _ = run(root, ready, calls, capsys)
    assert code == 0 and router_inputs(calls).rep_stage_hash == expected_hash(ready, root)


def test_route_follows_a_non_default_representative_order(
    root: Path, ready: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Non-default override: another `dedup.representative_order` is another S5 table, so another expected hash."""
    other = write_ready(
        root, {"dedup.representative_order": ["resolution", "file_bytes", "iqa"]}, "order.yaml"
    )
    calls = Calls()
    run(root, other, calls, capsys)
    got = router_inputs(calls).rep_stage_hash
    assert got == expected_hash(other, root) and got != expected_hash(ready, root)


def test_a_population_refusal_is_a_failed_stage_that_skips_s7(
    ready: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The CLI's convention for a stage that refuses its inputs: S6 failed (exit 3), S7 skipped, nothing routed."""
    calls = Calls(
        raises={"router": RouterPopulationError("the representative table was not built for this profile")}
    )
    code, out = run(root, ready, calls, capsys)
    assert code == oc.EXIT_FAILED and "was not built for this profile" in out
    assert calls.names() == ["router"]
