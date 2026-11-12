"""The silver step on a real built scenario (synthetic gold tree, real storage) with a labelled client double, and the CLI
plan and refusals. No model is called."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from gt_world import World
from silver_helpers import ScriptedClient, answer, silver_settings

from curation.ground_truth.__main__ import main
from curation.ground_truth.errors import SilverError
from curation.ground_truth.silver import Teacher, planned_calls, read_silver, run_silver
from curation.ground_truth.silver_cli import candidates_of, image_reader

TEACHER = Teacher("teacher", "dev-backend", "local", "model-a", None, "generate", "fp-cli")


def test_candidates_come_from_the_gold_rows_of_a_finished_scenario(world: World) -> None:
    sc = world.one("gold_baseline")
    found, counts, roots = candidates_of(world.store, [sc.scenario_id], silver_settings())
    assert counts["asked"] == len(found) > 0 and counts["not_asked_cap"] == 0
    assert {c.source_id for c in found} == {sc.scenario_id} and roots == {sc.scenario_id: sc.root}
    read = image_reader(world.store, roots)
    crawl = world.crawl("gold_baseline")
    first = found[0]
    assert (
        read(first.source_id, first.relative_path) == crawl[first.relative_path]
    )  # the crawl copy, byte for byte
    capped, capped_counts, _ = candidates_of(
        world.store, [sc.scenario_id], silver_settings(**{"ground_truth.silver.max_images": 5})
    )
    assert capped == found[:5] and capped_counts["not_asked_cap"] == len(found) - 5


def test_an_unbuilt_scenario_is_refused_by_name(world: World) -> None:
    with pytest.raises(SilverError, match="not built"):
        candidates_of(world.store, ["no-such-scenario"], silver_settings())


def test_a_teacher_run_over_a_real_crawl_labels_every_asked_image(world: World) -> None:
    sc = world.one("gold_baseline")
    settings = silver_settings(**{"ground_truth.silver.max_images": 12})
    found, _, roots = candidates_of(world.store, [sc.scenario_id], settings)
    read = image_reader(world.store, roots)
    client = ScriptedClient(lambda path, order: answer(blur="severe" if path.endswith("1.png") else "none"))
    report = run_silver(
        world.store,
        client,
        TEACHER,
        settings,
        found,
        lambda c: read(c.source_id, c.relative_path),
        "silver-real",
        images_id=json.dumps(roots, sort_keys=True),
    )
    assert report.accepted and len(client.requests) == planned_calls(len(found))
    assert all(r.image for r in client.requests)  # every request carried the crawl copy's bytes
    labelled = {r["relative_path"] for r in read_silver(world.store, "silver-real").labels}
    assert labelled == {c.relative_path for c in found}


def test_the_cli_refuses_a_missing_profile_with_exit_code_2(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        [
            "silver",
            "--profile",
            str(project / "configs" / "missing.yaml"),
            "--project-root",
            str(project),
            "--run-id",
            "s1",
            "--scenario",
            "x",
            "--plan-only",
        ]
    )
    assert code == 2 and "refused" in capsys.readouterr().err


def test_the_cli_needs_a_scenario(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["silver", "--profile", "p.yaml", "--project-root", ".", "--run-id", "s1"])
    assert stop.value.code == 2 and "--scenario" in capsys.readouterr().err
