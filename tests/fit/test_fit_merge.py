"""T-FITMERGE: a fit run replaces only the overlay keys it fitted; every other key keeps its value and its evidence report.

The experiments are labelled doubles (`fitted_results`), the evidence records are written by the helper below in the shape
`write_report` writes them; the overlay merge, the profile reload and the loader's per-record check are real.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_fit_run import (
    DEV_EMBEDDING,
    OtherConfig,
    _first_run,
    _second_run_with_another_value,
    fit_settings,
    fitted_results,
)

from curation.fit import FitError
from curation.fit import overlay as fit_overlay
from curation.fit.evidence import REPORT_JSON, REPORT_MD
from curation.fit.overlay import MARKER, check_overlay, read_previous, write_overlay
from curation.fit.result import FITTED, NOT_RUN, FitResult
from curation.fit.run import run_fit
from curation.profile import ProfileError, load_profile, thaw
from fit_helpers import fit_open_store

MIN_SIDE = "filters.min_side.flag_below"
ASPECT = "filters.aspect.flag_above"
NEAR_DUP = "dedup.near_dup.phash_hamming_max"


def _subset(results: list[FitResult], prefix: str) -> list[FitResult]:
    return [r for r in results if r.name.startswith(prefix)]


def _with(result: FitResult, **values: Any) -> FitResult:
    return replace(result, values=values)


def _refused(result: FitResult) -> FitResult:
    return replace(result, status=NOT_RUN, values={}, reason="labelled double: too few images")


def _write_record(project: Path, run: str, results: list[FitResult], scenarios: list[str]) -> str:
    """The evidence report and fit record of `run` as `write_report` writes them (the parts the loader and the merge read)."""
    directory = project / "evidence" / "fit" / run
    directory.mkdir(parents=True, exist_ok=True)
    (directory / REPORT_MD).write_text("# evidence\n", encoding="utf-8")
    adopted = {k: v for r in results if r.adopted for k, v in r.values.items()}
    record = {
        "origin": "dev",
        "values": adopted,
        "embedding_model": DEV_EMBEDDING,
        "info": {"scenarios": dict.fromkeys(scenarios, "gold_baseline")},
        "results": [{"name": r.name, "values": dict(r.values)} for r in results],
    }
    (directory / REPORT_JSON).write_text(json.dumps(record), encoding="utf-8")
    return f"evidence/fit/{run}/{REPORT_MD}"


def _fit(
    overlay: Path, project: Path, run: str, results: list[FitResult], scenarios: list[str]
) -> fit_overlay.Merged:
    """One run in the order `run_fit` uses: plan against the old records, write the new record, write the overlay."""
    rel = f"evidence/fit/{run}/{REPORT_MD}"
    previous, merged = check_overlay(overlay, project, results, [rel], scenarios)
    _write_record(project, run, results, scenarios)
    write_overlay(overlay, project, results, [rel], scenarios=scenarios, previous=previous)
    return merged


def _block(overlay: Path) -> dict[str, Any]:
    tree = yaml.safe_load(overlay.read_text(encoding="utf-8").split(MARKER, 1)[1])
    block: dict[str, Any] = tree["fitted"]
    return block


def _bound(overlay: Path) -> dict[str, list[str]]:
    return {r["evidence"].split("/")[2]: r["keys"] for r in _block(overlay)["records"]}


def _loaded(overlay: Path, project: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = thaw(load_profile(overlay, project_root=project).values)
    return loaded


def test_two_runs_fitting_disjoint_keys_keep_both(project: Path, unfitted: Path) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    results = fitted_results(project)
    _fit(overlay, project, "r-tech", _subset(results, "technical"), ["sc-a"])
    _fit(overlay, project, "r-dup", _subset(results, "dedup"), ["sc-b"])
    bound = _bound(overlay)
    assert {MIN_SIDE, ASPECT} <= set(bound["r-tech"]) and NEAR_DUP in bound["r-dup"]
    assert MIN_SIDE not in bound["r-dup"] and NEAR_DUP not in bound["r-tech"]
    block = _block(overlay)
    assert block["evidence"] == ["evidence/fit/r-dup/fit_evidence.md", "evidence/fit/r-tech/fit_evidence.md"]
    assert block["keys"] == sorted(k for keys in bound.values() for k in keys)
    loaded = _loaded(overlay, project)  # the loader checks each key against its own record
    assert loaded["filters"]["min_side"]["flag_below"] == 256
    assert loaded["dedup"]["near_dup"]["phash_hamming_max"] == 8


def test_a_rerun_of_one_key_replaces_it_and_its_pointer(project: Path, unfitted: Path) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    results = fitted_results(project)
    tech = _subset(results, "technical")
    _fit(overlay, project, "r-1", tech, ["sc-a"])
    shifted = [_with(r, **{MIN_SIDE: 320}) if r.name == "technical.min_side" else _refused(r) for r in tech]
    merged = _fit(overlay, project, "r-2", shifted, ["sc-z"])  # another scenario set: the refusals are kept
    assert merged.released == {}
    bound = _bound(overlay)
    assert bound["r-2"] == [MIN_SIDE] and MIN_SIDE not in bound["r-1"] and ASPECT in bound["r-1"]
    assert (
        _loaded(overlay, project)["filters"]["min_side"]["flag_below"] == 320
    )  # r-1's record says 256: not its key now


def test_a_refusal_on_the_same_scenarios_releases_the_key_and_a_refusal_elsewhere_keeps_it(
    project: Path, unfitted: Path
) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    tech = _subset(fitted_results(project), "technical")
    _fit(overlay, project, "r-1", tech, ["sc-a"])
    refused = [_refused(r) if r.name == "technical.min_side" else r for r in tech]
    elsewhere = _fit(overlay, project, "r-2", refused, ["sc-z"])
    assert elsewhere.released == {} and MIN_SIDE in _bound(overlay)["r-1"]
    same = _fit(overlay, project, "r-3", refused, ["sc-a"])
    assert set(same.released) == {MIN_SIDE} and "same scenarios" in same.released[MIN_SIDE]
    assert MIN_SIDE not in {k for keys in _bound(overlay).values() for k in keys}
    assert "min_side" not in _loaded(overlay, project).get("fitted", {}).get("keys", [])


def test_an_experiment_that_did_not_run_never_releases_a_key(project: Path, unfitted: Path) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    results = fitted_results(project)
    _fit(overlay, project, "r-1", _subset(results, "technical"), ["sc-a"])
    merged = _fit(
        overlay, project, "r-2", _subset(results, "dedup"), ["sc-a"]
    )  # same scenarios, no technical result
    assert merged.released == {} and MIN_SIDE in _bound(overlay)["r-1"]


def _fail_the_reload_of(monkeypatch: pytest.MonkeyPatch, overlay: Path, error: BaseException) -> list[Path]:
    """Make the reload `write_overlay` runs after its write fail; the planning loads (the parent) stay real. The returned
    list records each reload, so a test sees that the failure came after the write and the restore ran."""
    real = load_profile
    reloads: list[Path] = []

    def load(path: Path, **kwargs: Any) -> Any:
        if Path(path) == overlay:
            reloads.append(overlay)
            raise error
        return real(path, **kwargs)

    monkeypatch.setattr(fit_overlay, "load_profile", load)
    return reloads


def test_an_interrupted_write_restores_the_old_bytes(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    results = fitted_results(project)
    _fit(overlay, project, "r-1", _subset(results, "technical"), ["sc-a"])
    before = overlay.read_bytes()
    reloads = _fail_the_reload_of(monkeypatch, overlay, KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        _fit(overlay, project, "r-2", _subset(results, "dedup"), ["sc-b"])
    assert reloads == [overlay]  # the failure came after the write, so the restore ran
    assert overlay.read_bytes() == before


def test_the_restore_never_shows_a_reader_an_empty_or_partial_overlay(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-FLAKE-FIT: the overlay is only ever replaced whole (temp file plus `os.replace`), on the write and on the restore;
    `path.write_bytes` truncates first, and a test copying the tree at that moment read an empty file."""
    overlay = unfitted / "curation.dev.fitted.yaml"
    results = fitted_results(project)
    _fit(overlay, project, "r-1", _subset(results, "technical"), ["sc-a"])
    before = overlay.read_bytes()
    opened: list[Path] = []
    real = Path.write_bytes

    def spy(self: Path, data: bytes) -> int:
        opened.append(self)
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", spy)
    _fail_the_reload_of(monkeypatch, overlay, FitError("does not load"))
    with pytest.raises(FitError, match="file restored"):
        _fit(overlay, project, "r-2", _subset(results, "dedup"), ["sc-b"])
    assert overlay.read_bytes() == before
    assert (
        overlay not in opened and len(opened) == 2
    )  # the new bytes and the restore, both through the temp file
    assert not overlay.with_name(overlay.name + ".part").exists()


def test_a_missing_or_edited_record_is_refused_for_its_own_key_only(project: Path, unfitted: Path) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    results = fitted_results(project)
    _fit(overlay, project, "r-tech", _subset(results, "technical"), ["sc-a"])
    _fit(overlay, project, "r-dup", _subset(results, "dedup"), ["sc-b"])
    dup_record = project / "evidence" / "fit" / "r-dup" / REPORT_JSON
    good = dup_record.read_text(encoding="utf-8")
    edited = json.loads(good)
    edited["values"][NEAR_DUP] = 1
    dup_record.write_text(json.dumps(edited), encoding="utf-8")
    with pytest.raises(ProfileError) as info:
        _loaded(overlay, project)
    text = str(info.value)
    # records are sorted by report path: r-dup is entry 0, r-tech entry 1; only the edited record's key is refused
    assert (
        "fitted.records[0]" in text and NEAR_DUP in text and "records[1]" not in text and MIN_SIDE not in text
    )
    dup_record.unlink()
    with pytest.raises(ProfileError, match="does not exist"):
        _loaded(overlay, project)
    with pytest.raises(FitError, match="cannot be read"):  # the merge refuses to keep a value it cannot check
        read_previous(overlay, project)
    dup_record.write_text(good, encoding="utf-8")
    _loaded(overlay, project)


def _legacy_overlay(project: Path, home: Path) -> Path:
    """A dev fitted file in the shape written before T-FITMERGE: one evidence report for all keys, no `records`. The test
    owns it (never the live file, whose shape a real fit changes)."""
    overlay = home / "curation.dev.fitted.yaml"
    results = _subset(fitted_results(project), "technical") + _subset(fitted_results(project), "concepts")
    rel = _write_record(project, "r-old", results, ["sc-old"])
    values = {k: v for r in results if r.adopted for k, v in r.values.items()}
    text = fit_overlay.generated_block(fit_overlay.Merged(values, dict.fromkeys(values, rel), {}, values))
    tree = yaml.safe_load(text)
    tree["fitted"].pop("records")
    head = overlay.read_text(encoding="utf-8").split(MARKER, 1)[0]
    overlay.write_text(head + MARKER + "\n" + yaml.dump(tree, sort_keys=True), encoding="utf-8")
    return overlay


def test_a_single_evidence_file_loads_and_migrates_on_the_next_merge(project: Path, unfitted: Path) -> None:
    overlay = _legacy_overlay(project, unfitted)
    legacy = _block(overlay)
    assert "records" not in legacy and len(legacy["evidence"]) == 1
    loaded = _loaded(overlay, project)
    assert loaded["fitted"]["keys"] == legacy["keys"]
    previous = read_previous(overlay, project)
    assert set(previous.values) == set(legacy["keys"]) and set(previous.source.values()) == set(
        legacy["evidence"]
    )
    tech = _subset(fitted_results(project), "technical")
    only_min_side = [
        _with(r, **{MIN_SIDE: 320}) if r.name == "technical.min_side" else _refused(r) for r in tech
    ]
    _fit(overlay, project, "r-new", only_min_side, ["sc-new"])
    bound = _bound(overlay)
    assert bound["r-new"] == [MIN_SIDE] and MIN_SIDE not in bound["r-old"]
    assert set(legacy["keys"]) - {MIN_SIDE} == set(bound["r-old"])  # nothing else moved or went
    _loaded(overlay, project)


ROUTER = FitResult(
    name="router.present",
    status=FITTED,
    reason="labelled double",
    values={"router.present_p_min": 0.8, "router.absent_p_max": 0.1, "router.candidate_p_min": 0.4},
)


def test_the_router_fit_can_write_below_the_real_header(project: Path, unfitted: Path) -> None:
    """T-FITHDR (was a strict xfail): the real header holds no key under a section the router fit writes, and the router
    input `router.precision_target` still reaches the profile, from the parent."""
    overlay = unfitted / "curation.dev.fitted.yaml"
    assert "\nrouter:" not in overlay.read_text(encoding="utf-8").split(MARKER, 1)[0]
    _fit(overlay, project, "r-3", [ROUTER], ["sc-c"])
    loaded = _loaded(overlay, project)
    assert loaded["router"]["present_p_min"] == 0.8 and loaded["router"]["precision_target"] == 0.99


def test_a_third_record_with_router_values_merges_and_all_three_load(project: Path, unfitted: Path) -> None:
    """The next real fit (the router fit) adds a third record whose values are bound to the embedding model: the merge keeps
    the two before it and the loader checks each against its own record."""
    overlay = unfitted / "curation.dev.fitted.yaml"
    results = fitted_results(project)
    _fit(overlay, project, "r-1", _subset(results, "technical"), ["sc-a"])
    _fit(overlay, project, "r-2", _subset(results, "dedup") + _subset(results, "concepts"), ["sc-b"])
    _fit(overlay, project, "r-3", [ROUTER], ["sc-c"])
    bound = _bound(overlay)
    assert set(bound) == {"r-1", "r-2", "r-3"} and "router.present_p_min" in bound["r-3"]
    loaded = _loaded(overlay, project)
    assert loaded["router"]["present_p_min"] == 0.8 and loaded["filters"]["min_side"]["flag_below"] == 256
    assert loaded["dedup"]["near_dup"]["phash_hamming_max"] == 8


def test_a_child_that_restates_the_fitted_block_next_to_inherited_records_is_refused(
    project: Path, unfitted: Path
) -> None:
    """Maps merge by key and lists are replaced, so a child's own `evidence` and `keys` meet the parent's `records`: the two
    disagree and the loader refuses (fail closed). Only the overlay writer produces `records`; no child restates a block."""
    overlay = unfitted / "curation.dev.fitted.yaml"
    results = fitted_results(project)
    first = _fit(overlay, project, "r-a", _subset(results, "technical"), ["sc-a"])
    _fit(overlay, project, "r-b", _subset(results, "dedup"), ["sc-b"])
    assert first.released == {}
    child = unfitted / "child.yaml"
    child.write_text(
        "schema_version: 1\nextends: curation.dev.fitted.yaml\nstatus: ready\n", encoding="utf-8"
    )
    assert (
        _loaded(child, project)["fitted"]["keys"] == _block(overlay)["keys"]
    )  # control: inheriting alone loads
    child.write_text(
        "schema_version: 1\nextends: curation.dev.fitted.yaml\n"
        f"fitted: {{origin: dev, evidence: [evidence/fit/r-a/{REPORT_MD}], keys: [{MIN_SIDE}]}}\n",
        encoding="utf-8",
    )
    with pytest.raises(ProfileError, match="must bind every key of fitted.keys"):
        _loaded(child, project)


def test_a_block_naming_several_reports_without_records_is_not_merged(project: Path, unfitted: Path) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    results = _subset(fitted_results(project), "technical")
    _fit(overlay, project, "r-1", results, ["sc-a"])
    text = overlay.read_text(encoding="utf-8")
    head, body = text.split(MARKER, 1)
    tree = yaml.safe_load(body)
    tree["fitted"].pop("records")
    tree["fitted"]["evidence"].append("evidence/fit/r-1/other.md")
    overlay.write_text(head + MARKER + "\n" + yaml.dump(tree, sort_keys=True), encoding="utf-8")
    with pytest.raises(FitError, match="cannot tell which report each key cites"):
        read_previous(overlay, project)


def test_a_rerun_with_the_same_run_id_that_does_not_refit_a_kept_key_is_refused(
    project: Path, unfitted: Path
) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    results = fitted_results(project)
    _fit(overlay, project, "r-1", results, ["sc-a"])
    before = overlay.read_bytes()
    with pytest.raises(FitError, match="use a new run id"):
        check_overlay(
            overlay, project, _subset(results, "technical"), ["evidence/fit/r-1/fit_evidence.md"], ["sc-z"]
        )
    assert overlay.read_bytes() == before
    # the same run id on the same scenarios, the dedup experiments ran again and adopt less: their old keys are released
    rerun = [r if r.name.startswith("technical") else _refused(r) for r in results]
    _, merged = check_overlay(overlay, project, rerun, ["evidence/fit/r-1/fit_evidence.md"], ["sc-a"])
    assert NEAR_DUP in merged.released


def test_a_generated_region_the_fit_block_does_not_account_for_is_not_merged(
    project: Path, unfitted: Path
) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    results = fitted_results(project)
    _fit(overlay, project, "r-1", _subset(results, "technical"), ["sc-a"])
    overlay.write_text(
        overlay.read_text(encoding="utf-8") + "router:\n  precision_target: 0.5\n", encoding="utf-8"
    )
    with pytest.raises(FitError, match="does not list"):
        read_previous(overlay, project)


def test_a_fitted_value_dropped_from_the_lists_is_refused_but_a_replaced_one_is_not(
    project: Path, unfitted: Path
) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    tech = _subset(fitted_results(project), "technical")
    _fit(overlay, project, "r-1", tech, ["sc-a"])
    shifted = [_with(r, **{MIN_SIDE: 320}) if r.name == "technical.min_side" else _refused(r) for r in tech]
    _fit(overlay, project, "r-2", shifted, ["sc-z"])
    _loaded(overlay, project)  # r-1's record still says 256 for MIN_SIDE: replaced by r-2, so not a problem
    head, body = overlay.read_text(encoding="utf-8").split(MARKER, 1)
    tree = yaml.safe_load(body)
    block = tree["fitted"]
    block["keys"].remove(ASPECT)  # still in the profile and still equal to r-1's record, listed nowhere now
    block["records"][0]["keys"].remove(ASPECT)
    overlay.write_text(head + MARKER + "\n" + yaml.dump(tree, sort_keys=True), encoding="utf-8")
    with pytest.raises(ProfileError, match="is not listed in fitted.keys"):
        _loaded(overlay, project)


def test_run_fit_reports_the_keys_it_released(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    overlay, _, _ = _first_run(project, unfitted, monkeypatch)
    _second_run_with_another_value(project, monkeypatch)  # near_dup now adopts its cosine alone
    store = fit_open_store(project)
    try:
        report = run_fit(
            store, OtherConfig(), fit_settings(), ["sc-b"], project_root=project, run_id="r2", overlay=overlay
        )
    finally:
        store.close("run-9")
    assert set(report.overlay_released) == {NEAR_DUP}
    assert set(_bound(overlay)) == {"r2"} and NEAR_DUP not in _bound(overlay)["r2"]
    assert _loaded(overlay, project)["dedup"]["near_dup"]["sscd_cosine_min"] == 0.99


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda b: b["records"][0]["keys"].append(b["records"][1]["keys"][0]), "exactly one evidence report"),
        (lambda b: b["records"][1]["keys"].pop(), "exactly one evidence report"),
        (lambda b: b["evidence"].reverse(), "same order"),
    ],
)
def test_the_loader_refuses_records_that_disagree_with_the_lists(
    project: Path, unfitted: Path, edit: Any, message: str
) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    results = fitted_results(project)
    _fit(overlay, project, "r-a", _subset(results, "technical"), ["sc-a"])
    _fit(overlay, project, "r-b", _subset(results, "dedup"), ["sc-b"])
    head, body = overlay.read_text(encoding="utf-8").split(MARKER, 1)
    tree = yaml.safe_load(body)
    edit(tree["fitted"])
    overlay.write_text(head + MARKER + "\n" + yaml.dump(tree, sort_keys=True), encoding="utf-8")
    with pytest.raises(ProfileError, match=message):
        _loaded(overlay, project)
