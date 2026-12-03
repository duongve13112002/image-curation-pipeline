"""The fit run end to end on labelled doubles: experiments, resume, evidence report, dev overlay, CLI refusals.

The stage readers are doubles (`load_inputs` is replaced by synthetic tables); the store, the shard state files, the
report files, the overlay rewrite and the profile reload are real.
"""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from curation.fit import FitError
from curation.fit import overlay as fit_overlay
from curation.fit import run as fit_run
from curation.fit.__main__ import main
from curation.fit.dedup import DupGroup
from curation.fit.evidence import REPORT_JSON, REPORT_MD, clear_owned, report_dir, write_report
from curation.fit.inputs import FitInputs
from curation.fit.overlay import MARKER, write_overlay
from curation.fit.result import FITTED, NOT_RUN
from curation.fit.run import run_experiments, run_fit
from curation.profile import load_profile, thaw
from curation.profile.rules import copy_descriptor_identity
from fit_helpers import fit_open_store
from fit_helpers import fit_settings as base_settings
from test_fit_dedup import data as dup_world
from test_fit_health import folders as health_world
from test_fit_technical import images as gold_world


def _dev_embedding() -> dict[str, str]:
    """T-020b: the main embedding of the dev example (the profiles these tests reload extend it): the identity the
    health fit's S3 tables would carry, so the fit record names the model the profile chooses."""
    repo = Path(__file__).resolve().parents[2]
    values = thaw(load_profile(repo / "configs" / "curation.dev.example.yaml", project_root=repo).values)
    chosen = values["embedding"]["main_model"]["chosen"]
    entry = values["models"][chosen]
    return {"model": chosen, "repository": entry["repository"], "revision": entry["revision"]}


DEV_EMBEDDING = _dev_embedding()
INFO = {
    "scenarios": {"sc-b": "gold_baseline", "sc-n": "near_duplicates"},
    "gold_fingerprints": ["fp-1"],
    "split_strategies": ["keyword_components"],
    "embedding_model": DEV_EMBEDDING,
}


ENVELOPE_COS = (
    0.86  # the real profiles' dedup.near_dup.start.sscd_cosine_min: the overlay is reloaded against it
)


def in_envelope(cos: float) -> float:
    """Map the dedup test world's cosines (0.5 to 1) into the real profiles' envelope (0.86 to 1), keeping the order."""
    return ENVELOPE_COS + (cos - 0.5) * (1 - ENVELOPE_COS) / 0.5


def fit_settings(**overrides: Any) -> Any:
    return base_settings(**{"dedup.near_dup.start.sscd_cosine_min": ENVELOPE_COS, **overrides})


def world() -> FitInputs:
    images = gold_world("dev", [300 + i for i in range(50)]) + gold_world(
        "test", [300 + i for i in range(50)]
    )
    items = health_world("dev", 10, 4) + health_world("test", 10, 4)
    d = dup_world()
    pairs = tuple(replace(p, cos=in_envelope(p.cos)) for p in d.pairs)
    return FitInputs(images, items, replace(d, pairs=pairs), dict(INFO))


class StubConfig:
    def config_hash(self) -> str:
        return "sha256:test"


# ---- experiments and resume -------------------------------------------------------------------------------------------
def test_experiments_return_the_documented_names_in_order(project: Path) -> None:
    store = fit_open_store(project)
    try:
        results, resumed = run_experiments(store, fit_settings(), world())
    finally:
        store.close("run-1")
    assert [r.name for r in results] == [
        "technical.min_side",
        "technical.aspect",
        "technical.file_bytes",
        "concepts.health",
        "dedup.near_dup",
        "dedup.possible_dup_band",
        "dedup.max_cluster_size",
        "dedup.medoid_cosine_min",
    ]
    assert resumed == []
    status = {r.name: r.status for r in results}
    assert status["concepts.health"] == FITTED and status["dedup.near_dup"] == FITTED
    assert status["dedup.max_cluster_size"] == NOT_RUN


def test_a_rerun_on_the_same_bytes_resumes_and_a_change_recomputes(project: Path) -> None:
    store = fit_open_store(project)
    try:
        first, _ = run_experiments(store, fit_settings(), world())
        again, resumed = run_experiments(store, fit_settings(), world())
        assert sorted(resumed) == ["dedup", "health", "technical"]
        assert [r.to_json(full=True) for r in again] == [
            r.to_json(full=True) for r in first
        ]  # exact round trip
        _, after_settings = run_experiments(store, fit_settings(**{"decision.recall_target": 0.8}), world())
        assert after_settings == []  # the profile's operating point is in the stage hash
        assert (
            run_experiments(store, fit_settings(), world())[1] == []
        )  # and back: the newest shard state is the 0.8 one
        changed = world()
        assert changed.gold_images is not None
        changed.gold_images.append(gold_world("dev", [999])[0])
        _, after_data = run_experiments(store, fit_settings(), changed)
        assert sorted(after_data) == [
            "dedup",
            "health",
        ]  # only the experiment whose data changed is recomputed
    finally:
        store.close("run-1")


def test_the_dedup_rule_revision_never_goes_back_below_the_guard_fits() -> None:
    # revision 2 = the two chaining-guard values are fitted from the legitimate groups (T-022b): a shard committed by
    # the sentinel-only rule (1) must never resume as if it held them
    assert fit_run.RULE_REVISIONS["dedup"] >= 2


def test_a_changed_group_member_or_cosine_recomputes_the_dedup_shard_and_nothing_else(project: Path) -> None:
    def with_groups(cosine: float, member: str = "m1") -> FitInputs:
        base = world()
        assert base.dup is not None
        groups = (
            DupGroup("dev", ("a", member), (cosine, 0.9)),
            DupGroup("test", ("c", "d"), (0.9, 0.9)),
        )
        return replace(base, dup=replace(base.dup, groups=groups))

    store = fit_open_store(project)
    try:
        run_experiments(store, fit_settings(), with_groups(0.95))
        _, same = run_experiments(store, fit_settings(), with_groups(0.95))
        assert sorted(same) == ["dedup", "health", "technical"]
        _, other_cosine = run_experiments(store, fit_settings(), with_groups(0.96))
        assert sorted(other_cosine) == ["health", "technical"]  # only the dedup experiment read the cosines
        _, other_member = run_experiments(store, fit_settings(), with_groups(0.96, member="m2"))
        assert sorted(other_member) == ["health", "technical"]
    finally:
        store.close("run-1")


def test_a_resumed_result_carries_the_current_data_not_the_earlier_runs(project: Path) -> None:
    store = fit_open_store(project)
    try:
        run_experiments(store, fit_settings(), world())
        later = world()
        later.info["ignored_scenarios"] = [
            "sc-new"
        ]  # not part of the extracted rows, so the shards still match
        results, resumed = run_experiments(store, fit_settings(), later)
        assert sorted(resumed) == ["dedup", "health", "technical"]
        assert all(r.data["ignored_scenarios"] == ["sc-new"] for r in results if r.data)
        assert any(r.data for r in results)
    finally:
        store.close("run-1")


def test_a_missing_scenario_kind_is_not_run_not_a_refusal(project: Path) -> None:
    store = fit_open_store(project)
    try:
        results, _ = run_experiments(store, fit_settings(), FitInputs(None, None, None, dict(INFO)))
    finally:
        store.close("run-1")
    assert len(results) == 8 and all(r.status == NOT_RUN and not r.values for r in results)
    assert (
        "no gold_baseline scenario" in results[0].reason
        and "no near_duplicates scenario" in results[-1].reason
    )


# ---- evidence report --------------------------------------------------------------------------------------------------
def test_the_report_states_data_metric_interval_and_chosen_value(project: Path) -> None:
    store = fit_open_store(project)
    try:
        results, _ = run_experiments(store, fit_settings(), world())
    finally:
        store.close("run-1")
    directory = report_dir(project, "evidence/fit", "r1")
    bulk = report_dir(project, "runs/fit", "r1")
    files = write_report(
        directory,
        bulk,
        results,
        run_id="r1",
        config_hash="sha256:abc",
        settings=fit_settings(),
        info=INFO,
        overlay="configs/o.yaml",
        bulk="runs/fit/r1",
    )
    md = (directory / REPORT_MD).read_text(encoding="utf-8")
    assert files[0] == directory / REPORT_MD and files[1] == directory / REPORT_JSON
    for needle in (
        "# Fit evidence, run r1",
        "sha256:abc",
        "`fp-1`",
        "keyword_components",
        "wilson 95% interval",
        "not contradicted by gold",
        "`dedup.near_dup.phash_hamming_max` = 8",
        "dedup.max_cluster_size",
        "sentinel stays",
        "## Limits",
    ):
        assert needle in md, needle
    summary = json.loads((directory / REPORT_JSON).read_text(encoding="utf-8"))
    assert summary["config_hash"] == "sha256:abc" and len(summary["results"]) == 8
    assert summary["origin"] == "dev" and summary["values"]["filters.min_side.flag_below"] == 256
    assert "overlay target: `configs/o.yaml`" in md and "overlay written" not in md
    near = next(r for r in summary["results"] if r["name"] == "dedup.near_dup")
    assert near["metrics"][0]["lower"] < near["metrics"][0]["rate"] < near["metrics"][0]["upper"]
    assert pq.read_table(bulk / "curve_technical.min_side.parquet").num_rows == 50
    assert pq.read_table(bulk / "dedup_unlabelled_pairs.parquet").num_rows > 0
    assert not list(directory.glob("*.part")) and not list(
        directory.glob("*.parquet")
    )  # evidence stays small
    assert sorted(p.name for p in directory.iterdir()) == sorted([REPORT_JSON, REPORT_MD])


def test_a_rerun_removes_the_stale_tables_it_owns_and_nothing_else(project: Path) -> None:
    results = fitted_results(project)
    directory = report_dir(project, "evidence/fit", "r1")
    bulk = report_dir(project, "runs/fit", "r1")
    kwargs: dict[str, Any] = {
        "run_id": "r1",
        "config_hash": "h",
        "settings": fit_settings(),
        "info": INFO,
        "overlay": "o",
        "bulk": "runs/fit/r1",
    }
    write_report(directory, bulk, results, **kwargs)
    (bulk / "old_table.parquet").write_bytes(b"stale")
    (bulk / "crashed.parquet.part").write_bytes(b"half")
    (bulk / "keep.txt").write_text("not mine", encoding="utf-8")
    (bulk / "sub").mkdir()
    (bulk / "sub" / "inner.parquet").write_bytes(b"inside a directory")
    only_tech = [r for r in results if r.name.startswith("technical")]
    write_report(directory, bulk, only_tech, **kwargs)
    names = sorted(p.name for p in bulk.iterdir())
    assert "old_table.parquet" not in names and "crashed.parquet.part" not in names
    assert "dedup_unlabelled_pairs.parquet" not in names  # the new run no longer exports it
    assert "keep.txt" in names and (bulk / "sub" / "inner.parquet").is_file()  # not owned: left alone
    assert "curve_technical.min_side.parquet" in names


def test_the_report_directory_stays_below_the_project_root(project: Path) -> None:
    assert report_dir(project, "runs/fit", "r1") == (project / "runs" / "fit" / "r1").resolve()
    with pytest.raises(FitError, match="outside the project root"):
        report_dir(project, "../outside", "r1")
    for bad in ("", "a/b", "a\\b", "..", "."):
        with pytest.raises(FitError, match="run id"):
            report_dir(project, "runs/fit", bad)


# ---- overlay ------------------------------------------------------------------------------------------------------------
def fitted_results(project: Path) -> list[Any]:
    store = fit_open_store(project)
    try:
        results, _ = run_experiments(store, fit_settings(), world())
    finally:
        store.close("run-1")
    return results


def evidence_file(project: Path, results: list[Any]) -> str:
    """The evidence report and the fit record (origin and adopted values) the profile loader checks."""
    path = project / "evidence" / "fit" / "r1" / REPORT_MD
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# evidence\n", encoding="utf-8")
    adopted: dict[str, Any] = {}
    for r in results:
        if r.adopted:
            adopted.update(r.values)
    record = {"origin": "dev", "values": adopted, "embedding_model": DEV_EMBEDDING}
    path.with_name(REPORT_JSON).write_text(json.dumps(record), encoding="utf-8")
    return "evidence/fit/r1/" + REPORT_MD


def test_the_overlay_keeps_its_header_and_carries_values_and_provenance(
    project: Path, unfitted: Path
) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    before = overlay.read_text(encoding="utf-8")
    results = fitted_results(project)
    values = write_overlay(overlay, project, results, [evidence_file(project, results)])
    after = overlay.read_text(encoding="utf-8")
    assert after.startswith(before.split(MARKER)[0].rstrip("\n")) and MARKER in after
    assert values["filters.min_side.flag_below"] == 256 and values["dedup.near_dup.phash_hamming_max"] == 8
    loaded = thaw(load_profile(overlay, project_root=project).values)
    assert (
        loaded["purpose"] == "smoke" and loaded["ground_truth"]["min_items_per_class"] == 30
    )  # header untouched
    assert loaded["filters"]["min_side"]["flag_below"] == 256
    assert loaded["dedup"]["near_dup"]["sscd_cosine_min"] == in_envelope(0.8)
    # T-DUPBAND: this world's true pairs outside the near region pass neither near signal, so S5 can flag none of
    # them and the band (fitted under S5's AND rule) cannot reach the recall target: not_run, the sentinel stays
    assert "dedup.possible_dup_band" not in values
    assert loaded["dedup"]["possible_dup_band"].name == "fit_from_audit"
    assert loaded["fitted"]["origin"] == "dev" and loaded["fitted"]["evidence"] == [
        "evidence/fit/r1/fit_evidence.md"
    ]
    assert loaded["fitted"]["keys"] == sorted(values)
    assert "dedup.max_cluster_size" not in values  # a sentinel that stays is never written


def test_a_header_that_sets_a_generated_key_is_refused(project: Path, unfitted: Path) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    overlay.write_text(
        overlay.read_text(encoding="utf-8").replace(
            "fit:\n", "filters:\n  aspect: {enabled: true}\nfit:\n", 1
        ),
        encoding="utf-8",
    )
    with pytest.raises(FitError, match="hand-written part of curation.dev.fitted.yaml sets"):
        results = fitted_results(project)
        write_overlay(overlay, project, results, [evidence_file(project, results)])


def test_values_that_do_not_load_back_restore_the_file(project: Path, unfitted: Path) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    before = overlay.read_bytes()
    results = fitted_results(project)
    bad = [
        r.__class__(**{**r.__dict__, "values": {"dedup.near_dup.sscd_cosine_min": 0.1}})
        if r.name == "dedup.near_dup"
        else r
        for r in results
    ]
    with pytest.raises(FitError, match="file restored"):
        write_overlay(overlay, project, bad, [evidence_file(project, bad)])  # 0.1 is below the envelope 0.86
    assert overlay.read_bytes() == before


# ---- run_fit and CLI ------------------------------------------------------------------------------------------------------
def test_run_fit_writes_the_report_then_the_overlay(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        fit_run, "load_inputs", lambda store, config, ids: world()
    )  # labelled double of S0-S4
    overlay = unfitted / "curation.dev.fitted.yaml"
    store = fit_open_store(project)
    try:
        report = run_fit(
            store, StubConfig(), fit_settings(), ["sc-b"], project_root=project, run_id="r1", overlay=overlay
        )
    finally:
        store.close("run-1")
    assert (project / "evidence" / "fit" / "r1" / REPORT_MD).is_file() and report.report_files[
        0
    ].name == REPORT_MD
    assert (project / "runs" / "fit" / "r1" / "curve_technical.min_side.parquet").is_file()
    assert not (project / "evidence" / "fit" / "r1" / "curve_technical.min_side.parquet").exists()
    assert report.overlay_values["filters.aspect.flag_above"] == 3.0 and report.resumed == ()
    loaded = thaw(load_profile(overlay, project_root=project).values)
    assert loaded["fitted"]["evidence"] == ["evidence/fit/r1/fit_evidence.md"]
    store = fit_open_store(project)
    try:
        again = run_fit(
            store, StubConfig(), fit_settings(), ["sc-b"], project_root=project, run_id="r1", overlay=overlay
        )
    finally:
        store.close("run-1")
    assert (
        sorted(again.resumed) == ["dedup", "health", "technical"]
        and again.overlay_values == report.overlay_values
    )


@pytest.mark.parametrize("named", [True, False])
def test_the_record_of_a_dedup_adoption_names_the_copy_descriptor_when_the_inputs_do(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch, named: bool
) -> None:
    """T-RESID (P5): `fit_result.json` carries `dedup_model` from `info.dedup_model` (a labelled double of the inputs); a
    caller that names none writes none, so the bytes of an older-shaped record do not change."""
    # the overlay is reloaded after the write and the loader compares the record's descriptor with the profile's, so the
    # double names the profile's own descriptor
    descriptor = copy_descriptor_identity(
        thaw(load_profile(unfitted / "curation.dev.fitted.yaml", project_root=project).values)
    )
    assert descriptor is not None and descriptor["files"]
    inputs = world()
    if named:
        inputs.info["dedup_model"] = descriptor
    monkeypatch.setattr(fit_run, "load_inputs", lambda store, config, ids: inputs)
    store = fit_open_store(project)
    try:
        report = run_fit(
            store,
            StubConfig(),
            fit_settings(),
            ["sc-b"],
            project_root=project,
            run_id="r-dedup",
            overlay=unfitted / "curation.dev.fitted.yaml",
        )
    finally:
        store.close("run-1")
    assert any(key.startswith("dedup.") for key in report.overlay_values)
    record = json.loads((project / "evidence" / "fit" / "r-dedup" / "fit_result.json").read_text("utf-8"))
    assert record.get("dedup_model") == (descriptor if named else None)
    assert ("dedup_model" in record) is named


class OtherConfig:
    def config_hash(self) -> str:
        return "sha256:other"  # a second run on another profile hash: its record differs byte for byte


def _first_run(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, Path, dict[str, bytes]]:
    """A successful run r1 (labelled double of S0-S4 readers); returns the overlay, the evidence directory and the
    bytes of the record and the report it wrote. The overlay is the `unfitted` copy: a test owns its fitted region."""
    monkeypatch.setattr(fit_run, "load_inputs", lambda store, config, ids: world())
    overlay = unfitted / "curation.dev.fitted.yaml"
    store = fit_open_store(project)
    try:
        run_fit(
            store, StubConfig(), fit_settings(), ["sc-b"], project_root=project, run_id="r1", overlay=overlay
        )
    finally:
        store.close("run-1")
    directory = project / "evidence" / "fit" / "r1"
    return overlay, directory, {n: (directory / n).read_bytes() for n in (REPORT_MD, REPORT_JSON)}


def test_a_refused_rerun_of_the_same_run_id_leaves_the_record_and_the_overlay_loadable(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # review N2, header clash: refused before the record is touched
    overlay, directory, record = _first_run(project, unfitted, monkeypatch)
    overlay_before = overlay.read_bytes()
    clashing = overlay_before.decode("utf-8").replace(
        "fit:\n", "filters:\n  aspect: {enabled: true}\nfit:\n", 1
    )
    overlay.write_bytes(clashing.encode("utf-8"))
    store = fit_open_store(project)
    try:
        with pytest.raises(FitError, match="hand-written part of curation.dev.fitted.yaml sets"):
            run_fit(
                store,
                OtherConfig(),
                fit_settings(),
                ["sc-b"],
                project_root=project,
                run_id="r1",
                overlay=overlay,
            )
    finally:
        store.close("run-2")
    assert {n: (directory / n).read_bytes() for n in record} == record
    assert overlay.read_bytes() == clashing.encode("utf-8")


def test_an_overlay_that_does_not_load_back_restores_the_old_record_too(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # review N2, reload failure: the overlay is restored by `write_overlay`, the record by `run_fit`
    overlay, directory, record = _first_run(project, unfitted, monkeypatch)
    overlay_before = overlay.read_bytes()
    results = fitted_results(project)
    bad = [
        r.__class__(**{**r.__dict__, "values": {"dedup.near_dup.sscd_cosine_min": 0.1}})
        if r.name == "dedup.near_dup"
        else r
        for r in results
    ]  # 0.1 is below the envelope 0.86
    monkeypatch.setattr(
        fit_run, "run_experiments", lambda store, settings, inputs, soft=None, cal_settings=None: (bad, [])
    )
    store = fit_open_store(project)
    try:
        with pytest.raises(FitError, match="file restored"):
            run_fit(
                store,
                OtherConfig(),
                fit_settings(),
                ["sc-b"],
                project_root=project,
                run_id="r1",
                overlay=overlay,
            )
    finally:
        store.close("run-3")
    assert {n: (directory / n).read_bytes() for n in record} == record
    assert overlay.read_bytes() == overlay_before
    thaw(
        load_profile(overlay, project_root=project).values
    )  # the old overlay still loads against the old record


def _second_run_with_another_value(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The second run adopts a value (0.99, valid in the envelope) other than the first run's, so a new overlay or
    record that is left behind differs from the old one and the loader refuses the pair."""
    shifted = [
        r.__class__(**{**r.__dict__, "values": {"dedup.near_dup.sscd_cosine_min": 0.99}})
        if r.name == "dedup.near_dup"
        else r
        for r in fitted_results(project)
    ]
    monkeypatch.setattr(
        fit_run,
        "run_experiments",
        lambda store, settings, inputs, soft=None, cal_settings=None: (shifted, []),
    )


def test_an_interrupt_during_the_overlay_reload_restores_the_overlay_and_the_record(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # fix 1, R1: a failure outside ProfileError/FitError/KeyError (labelled double: an interrupt) in the reload
    overlay, directory, record = _first_run(project, unfitted, monkeypatch)
    overlay_before = overlay.read_bytes()
    _second_run_with_another_value(project, monkeypatch)
    monkeypatch.setattr(
        fit_overlay, "load_profile", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt())
    )
    store = fit_open_store(project)
    try:
        with pytest.raises(KeyboardInterrupt):
            run_fit(
                store,
                OtherConfig(),
                fit_settings(),
                ["sc-b"],
                project_root=project,
                run_id="r1",
                overlay=overlay,
            )
    finally:
        store.close("run-4")
    assert {n: (directory / n).read_bytes() for n in record} == record
    assert overlay.read_bytes() == overlay_before
    thaw(load_profile(overlay, project_root=project).values)


def test_a_report_that_fails_after_deleting_the_old_record_gets_the_old_record_back(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # fix 1, R2, kept as a safety net: `write_report` no longer deletes the record (T-FLAKE-FIT round 2), but a report that
    # fails after it removed or replaced the old one (labelled double: a locked file) must still get the old record back
    overlay, directory, record = _first_run(project, unfitted, monkeypatch)
    overlay_before = overlay.read_bytes()
    _second_run_with_another_value(project, monkeypatch)

    def failing_report(directory: Path, *args: Any, **kwargs: Any) -> list[Path]:
        clear_owned(directory, names=(REPORT_MD, REPORT_JSON))
        raise OSError("labelled double: the record is locked")

    monkeypatch.setattr(fit_run, "write_report", failing_report)
    store = fit_open_store(project)
    try:
        with pytest.raises(OSError, match="locked"):
            run_fit(
                store,
                OtherConfig(),
                fit_settings(),
                ["sc-b"],
                project_root=project,
                run_id="r1",
                overlay=overlay,
            )
    finally:
        store.close("run-5")
    assert {n: (directory / n).read_bytes() for n in record} == record
    assert overlay.read_bytes() == overlay_before
    thaw(load_profile(overlay, project_root=project).values)


def _watch_replaces(monkeypatch: pytest.MonkeyPatch, directory: Path, fail_on: str | None) -> list[str]:
    """Spy on `os.replace` in the evidence module: at every replace of a record file the whole record must exist beside the
    old one (a moment without it is what a reader or a copy of the tree must never see), and the replace of `fail_on`
    raises (labelled double: the process dies between the write and the replace)."""
    real = os.replace
    seen: list[str] = []

    def spy(src: Any, dst: Any) -> None:
        name = Path(dst).name
        if name in (REPORT_MD, REPORT_JSON):
            assert all((directory / n).is_file() for n in (REPORT_MD, REPORT_JSON)), (
                "a moment without the record"
            )
            if name == fail_on and "died" not in seen:
                seen.append("died")  # once: the restore `run_fit` makes afterwards replaces the same file
                raise OSError(f"labelled double: the process died before it replaced {name}")
            seen.append(name)
        real(src, dst)

    monkeypatch.setattr(
        os, "replace", spy
    )  # the evidence module calls `os.replace`; the spy passes every other file on
    return seen


def _report_kwargs() -> dict[str, Any]:
    return {
        "run_id": "r1",
        "config_hash": "h",
        "settings": fit_settings(),
        "info": INFO,
        "overlay": "o",
        "bulk": "runs/fit/r1",
    }


@pytest.mark.parametrize("fail_on", [REPORT_MD, REPORT_JSON])
def test_a_crash_between_the_write_and_the_replace_leaves_the_old_record_loadable(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch, fail_on: str
) -> None:
    overlay, directory, record = _first_run(project, unfitted, monkeypatch)
    overlay_before = overlay.read_bytes()
    _second_run_with_another_value(project, monkeypatch)
    _watch_replaces(monkeypatch, directory, fail_on)
    store = fit_open_store(project)
    try:
        with pytest.raises(OSError, match="died before"):
            run_fit(
                store,
                OtherConfig(),
                fit_settings(),
                ["sc-b"],
                project_root=project,
                run_id="r1",
                overlay=overlay,
            )
    finally:
        store.close("run-6")
    # run_fit puts the old record back whatever stage failed; the report alone never took it away
    assert {n: (directory / n).read_bytes() for n in record} == record
    assert overlay.read_bytes() == overlay_before
    thaw(
        load_profile(overlay, project_root=project).values
    )  # the old overlay still loads against the old record


@pytest.mark.parametrize("fail_on", [REPORT_MD, REPORT_JSON])
def test_a_crashed_report_alone_leaves_the_json_the_loader_reads_whole(
    project: Path, monkeypatch: pytest.MonkeyPatch, fail_on: str
) -> None:
    """`write_report` on its own (no run_fit to put anything back): the JSON stays the old one until its own replace, which
    comes last; the markdown report is a whole file at every moment."""
    results = fitted_results(project)
    directory = report_dir(project, "evidence/fit", "r1")
    bulk = report_dir(project, "runs/fit", "r1")
    write_report(directory, bulk, results, **_report_kwargs())
    old = {n: (directory / n).read_bytes() for n in (REPORT_MD, REPORT_JSON)}
    _watch_replaces(monkeypatch, directory, fail_on)
    only_tech = [r for r in results if r.name.startswith("technical")]
    with pytest.raises(OSError, match="died before"):
        write_report(directory, bulk, only_tech, **_report_kwargs())
    assert (directory / REPORT_JSON).read_bytes() == old[REPORT_JSON]
    if fail_on == REPORT_MD:
        assert (directory / REPORT_MD).read_bytes() == old[REPORT_MD]  # nothing was replaced yet


def test_a_completed_rerun_replaces_the_record_and_is_never_without_one(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = fitted_results(project)
    directory = report_dir(project, "evidence/fit", "r1")
    bulk = report_dir(project, "runs/fit", "r1")
    write_report(directory, bulk, results, **_report_kwargs())
    old = {n: (directory / n).read_bytes() for n in (REPORT_MD, REPORT_JSON)}
    seen = _watch_replaces(monkeypatch, directory, None)
    only_tech = [r for r in results if r.name.startswith("technical")]
    write_report(directory, bulk, only_tech, **_report_kwargs())
    assert seen == [REPORT_MD, REPORT_JSON]  # the JSON the loader reads is replaced last
    assert {n: (directory / n).read_bytes() for n in old} != old
    assert json.loads((directory / REPORT_JSON).read_text("utf-8"))["results"] == [
        r.to_json() for r in only_tech
    ]
    assert not list(directory.glob("*.part"))


def test_a_failed_first_run_keeps_its_report_as_evidence_of_the_failure(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fit_run, "load_inputs", lambda store, config, ids: world())
    overlay = unfitted / "curation.dev.fitted.yaml"
    before = overlay.read_bytes()
    monkeypatch.setattr(
        fit_run, "write_overlay", lambda *a, **k: (_ for _ in ()).throw(FitError("labelled double: refused"))
    )
    store = fit_open_store(project)
    try:
        with pytest.raises(FitError, match="labelled double"):
            run_fit(
                store,
                StubConfig(),
                fit_settings(),
                ["sc-b"],
                project_root=project,
                run_id="r9",
                overlay=overlay,
            )
    finally:
        store.close("run-1")
    assert (
        project / "evidence" / "fit" / "r9" / REPORT_MD
    ).is_file()  # no old record existed: the new one stays
    assert overlay.read_bytes() == before


LOCAL = """schema_version: 1
extends: {parent}
status: ready
runtime: {{retry_limit: 1, teardown_timeout_s: 5}}
storage:
  map_timeout_s: 30
  claim_lease_s: 3600
  data_root: data
  backend: posix
  posix: {{replace_retries: {{max: 3, backoff_s: 0.0}}}}
  scratch: {{tier: node_local, path: scratch, max_gb: 1, claim_stale_s: 5, claim_poll_s: 1}}
  read: {{parallel_reads: 4, prefetch_shards: 2, range_read_mb: 1}}
  write: {{shard_target_mb: 64, parallel_writes: 4, orphan_min_age_s: 60}}
{purpose}"""


def local_profile(configs: Path, name: str, *, purpose: str | None = None) -> str:
    text = LOCAL.format(parent="curation.dev.fitted.yaml", purpose=f"purpose: {purpose}\n" if purpose else "")
    (configs / name).write_text(text, encoding="utf-8")
    return f"configs/{name}"


def args(project: Path, profile: str, overlay: str = "configs/curation.dev.fitted.yaml") -> list[str]:
    # T-P3BATCH2 F4: a relative path is read against the current directory, so the files are named in full
    return [
        "--profile",
        str(project / profile),
        "--project-root",
        str(project),
        "--run-id",
        "r1",
        "--overlay",
        str(project / overlay),
        "--scenario",
        "sc-b",
    ]


def populate(project: Path, configs: Path) -> None:
    """A dev-fitted file after a real fit: a generated region with one fitted value and a valid `fitted` block whose
    evidence report and fit record exist (test values). The live file's own content is never relied on, so these tests hold
    with or without fitted values in the repository, and the only problem a production purpose meets is the purpose rule."""
    evidence = project / "evidence" / "fit" / "r1"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "fit_evidence.md").write_text("# evidence\n", encoding="utf-8")
    record = {"origin": "dev", "values": {"filters.min_side.flag_below": 200}}
    (evidence / "fit_result.json").write_text(json.dumps(record), encoding="utf-8")
    with open(configs / "curation.dev.fitted.yaml", "a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            "filters:\n  min_side:\n    flag_below: 200\n"
            "fitted: {origin: dev, evidence: [evidence/fit/r1/fit_evidence.md], keys: [filters.min_side.flag_below]}\n"
        )


@pytest.mark.parametrize("populated", [False, True], ids=["no_fit_yet", "after_a_fit"])
def test_cli_refuses_a_production_profile(
    project: Path, unfitted: Path, capsys: pytest.CaptureFixture[str], populated: bool
) -> None:
    if populated:
        populate(project, unfitted)
    profile = local_profile(unfitted, "prod.yaml", purpose="production")
    assert main(args(project, profile)) == 2
    err = capsys.readouterr().err
    if populated:  # the inherited dev block is refused by the loader before the fit command's own check (decisions 55, 61)
        assert "1 problem(s)" in err and "fitted.origin" in err and "decisions 55 and 61" in err
    else:  # no block: the refusal is the fit command's own purpose check
        assert "overlay" in err and "requires a production overlay" in err


@pytest.mark.parametrize("populated", [False, True], ids=["no_fit_yet", "after_a_fit"])
def test_cli_refuses_a_production_overlay(
    project: Path, unfitted: Path, capsys: pytest.CaptureFixture[str], populated: bool
) -> None:
    configs = unfitted
    text = LOCAL.format(parent="curation.dev.example.yaml", purpose="").rstrip("\n")
    # test values: the profile does not inherit the overlay, so it sets the keys the fit mode reads itself
    precision = ", ".join(
        f"{f}: 0.9"
        for f in (
            "blur",
            "compression",
            "watermark_slight",
            "watermark_medium",
            "watermark_obvious",
            "nsfw_suggestive",
            "nsfw_explicit",
        )
    )
    (
        configs / "dev.yaml"
    ).write_text(  # a smoke profile that does not inherit the overlay, so only the overlay is production
        text
        + "\nground_truth: {min_items_per_class: 30}\n"
        + f"fit: {{min_folders_per_class: 8, precision_min: {{{precision}}}, "
        + "vlm_precision_min: {present: 0.9, keyword: 0.9, candidate: 0.9}, calibration: {ece_max: 0.05}}\n",
        encoding="utf-8",
    )
    profile = "configs/dev.yaml"
    overlay = configs / "curation.dev.fitted.yaml"
    overlay.write_text(
        overlay.read_text(encoding="utf-8").replace("\npurpose: smoke\n", "\npurpose: production\n", 1),
        encoding="utf-8",
    )
    if populated:
        populate(project, configs)
    assert main(args(project, profile)) == 2
    err = capsys.readouterr().err
    if populated:
        # a production overlay holding dev-fitted values is refused by the loader (decisions 55, 61)
        assert "1 problem(s)" in err and "fitted.origin" in err and "decisions 55 and 61" in err
    else:  # no block: the fit command's own check names the overlay
        assert "overlay" in err and "requires a smoke profile and overlay" in err


def test_cli_refuses_a_profile_that_still_has_sentinels_the_mode_reads(
    project: Path, unfitted: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(args(project, "configs/curation.dev.fitted.yaml")) == 2
    assert "orphan_min_age_s" in capsys.readouterr().err


def test_cli_prints_every_status_and_the_overlay_count(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = local_profile(unfitted, "dev.yaml")  # the run writes the overlay: it must own its fitted region
    monkeypatch.setattr(fit_run, "load_inputs", lambda store, config, ids: world())
    assert main(args(project, profile)) == 0
    out = capsys.readouterr().out
    assert "technical.min_side: start_retained" in out and "dedup.near_dup: fitted" in out
    assert "overlay" in out and "value(s) written" in out
