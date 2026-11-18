"""T-POPCHECK2 (R-031): `route` (S7), `decide` (S8, S9) and the review modes hand their readers what the population checks
need, and a population refusal is a failed step with exit 3 (never a `not_run`), after which no dependant runs. The stage
runners are labelled doubles (`cli_doubles`); the profile loader, the settings and the readers' construction are real."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from cli_doubles import Calls, make_runners
from cli_helpers import write_ready
from curation.cli import main
from curation.cli import outcome as oc
from curation.concepts import ConceptsSettings
from curation.decision import DecisionPopulationError, StorageDecisionInputs
from curation.flags import FlagsSettings, rep_hash
from curation.profile import load_profile
from curation.router import RouterPopulationError, RoutingReader


def run(
    mode: str, root: Path, profile: Path, calls: Calls, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    argv = [mode, "--profile", str(profile), "--project-root", str(root), "--run-id", "run-1"]
    code = main(argv, runners=make_runners(calls))
    return code, capsys.readouterr().out


def expected_hash(profile: Path, root: Path) -> str:
    return rep_hash(FlagsSettings.from_config(load_profile(profile, project_root=root)))


def expected_sources(profile: Path, root: Path) -> list[str]:
    return list(ConceptsSettings.from_config(load_profile(profile, project_root=root)).gpu.source_ids)


def decision_inputs(calls: Calls, name: str = "decisions") -> StorageDecisionInputs:
    inputs: Any = calls.args_of(name)[2 if name == "decisions" else 3]
    assert isinstance(inputs, StorageDecisionInputs)
    return inputs


def test_route_gives_s7_one_routing_reader_for_the_profiles_sources(
    ready: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    code, _ = run("route", root, ready, calls, capsys)
    reader: Any = calls.args_of("adjudication")[2]._routing
    assert code == 0 and isinstance(reader, RoutingReader)
    assert list(reader.source_ids) == expected_sources(ready, root) and reader.source_ids


def test_route_with_other_sources_hands_s7_those_sources(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Non-default override: another `input.sources` list is another expected source set (override test)."""
    sources = [{"id": "other_id", "root": "in", "mode": "folder", "concept_csv": "auto", "info_root": None}]
    other = write_ready(root, {"input.sources": sources}, "other.yaml")
    calls = Calls()
    run("route", root, other, calls, capsys)
    reader: Any = calls.args_of("adjudication")[2]._routing
    assert list(reader.source_ids) == expected_sources(other, root)
    assert "other_id" in reader.source_ids


def test_an_index_refusal_in_s7_is_a_failed_step_with_exit_3(
    ready: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls(
        raises={"adjudication": RouterPopulationError("the router index was not built for this profile")}
    )
    code, out = run("route", root, ready, calls, capsys)
    assert code == oc.EXIT_FAILED and "the router index was not built for this profile" in out
    assert calls.names() == ["router", "adjudication"]


def test_decide_builds_the_reader_with_the_rep_hash_and_the_sources_of_the_profile(
    ready: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    code, _ = run("decide", root, ready, calls, capsys)
    inputs = decision_inputs(calls)
    assert code == 0 and inputs.rep_stage_hash == expected_hash(ready, root)
    assert list(inputs.source_ids) == expected_sources(ready, root)


def test_decide_follows_a_non_default_representative_order(
    ready: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = write_ready(
        root, {"dedup.representative_order": ["resolution", "file_bytes", "iqa"]}, "order.yaml"
    )
    calls = Calls()
    run("decide", root, other, calls, capsys)
    got = decision_inputs(calls).rep_stage_hash
    assert got == expected_hash(other, root) and got != expected_hash(ready, root)


def test_a_population_refusal_in_s8_is_a_failed_step_that_skips_s9(
    ready: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls(
        raises={
            "decisions": DecisionPopulationError("the representative table was not built for this profile")
        }
    )
    code, out = run("decide", root, ready, calls, capsys)
    assert code == oc.EXIT_FAILED and "was not built for this profile" in out
    assert calls.names() == ["decisions"]  # S9 export did not run


def test_review_export_builds_the_same_reader_and_a_population_refusal_fails(
    ready: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ok = Calls()
    run("review-export", root, ready, ok, capsys)
    inputs = decision_inputs(ok, "review_export")
    assert inputs.rep_stage_hash == expected_hash(ready, root)
    calls = Calls(
        raises={"review_export": DecisionPopulationError("the router index was not built for this profile")}
    )
    code, out = run("review-export", root, ready, calls, capsys)
    assert code == oc.EXIT_FAILED and "the router index was not built for this profile" in out
