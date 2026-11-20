"""Integration tests: split folders and run ids, the key installer, the fit-coverage table, the dry plan, the shipped specs
against the three run profiles, and the run scorers on tiny synthetic tables (labelled doubles; no pipeline stage runs)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from curation.ground_truth import load_scenario
from curation.storage import StorageSettings
from experiments.e2elarge.__main__ import main
from experiments.e2elarge.build import build_corpus
from experiments.e2elarge.coverage import FITS, coverage_table, key_coverage
from experiments.e2elarge.install import InstallError, install_key_tables, open_store, read_index
from experiments.e2elarge.plan_report import check_limits, dry_plan
from experiments.e2elarge.run_score import (
    auc_delong,
    cluster_score,
    load_config,
    s7_score,
    score_run,
    separation_score,
    too_small_statement,
)
from experiments.e2elarge.spec import spec_from_mapping, validate_values
from experiments.e2elarge.tiny_corpus import make_project, short_project_root, tiny_values

HERE = Path(__file__).parent
CONFIGS = HERE.parents[1] / "configs"


def settings_for(spec: Any, name: str) -> StorageSettings:
    """A run profile's storage block as a test double: its own data root and scratch below the project."""
    values = {**spec["storage"], "data_root": f"run/{name}"}
    values["scratch"] = {**spec["storage"]["scratch"], "path": f"scratch/{name}"}
    return StorageSettings.from_values(values, resume=True)


@pytest.fixture(scope="module")
def built() -> dict[str, Any]:
    root = short_project_root()
    make_project(root)
    spec = spec_from_mapping(tiny_values(root), root)
    build_corpus(spec, log=lambda s: None)
    return {"root": root, "spec": spec}


# ---- key installer ---------------------------------------------------------------------------------------------------
def test_install_key_tables_installs_then_recognises_the_same_table(built: dict[str, Any]) -> None:
    spec, root = built["spec"], built["root"]
    cal = settings_for(spec, "cal")
    first = install_key_tables(spec.output_root, "calibration", cal, root)
    assert {r["scenario_id"] for r in first} == {
        "web-folders-cal",
        "mixed-crawl-cal",
        "root-files-cal",
        "gold-copy-cal",
    }
    assert {r["status"] for r in first} == {"installed"}
    assert {r["status"] for r in install_key_tables(spec.output_root, "calibration", cal, root)} == {
        "already_installed"
    }
    store = open_store(cal, root, "check")
    try:
        for r in first:
            assert len(load_scenario(store, r["scenario_id"]).labels) == r["rows"]  # type: ignore[union-attr]
    finally:
        store.close("check")
    held = install_key_tables(spec.output_root, "held_out", settings_for(spec, "held"), root)
    assert {r["scenario_id"] for r in held} == {"web-folders", "mixed-crawl", "root-files", "gold-copy"}


def test_dry_run_writes_nothing_and_a_different_table_is_refused(built: dict[str, Any]) -> None:
    spec, root = built["spec"], built["root"]
    dry = settings_for(spec, "dry")
    assert {
        r["status"] for r in install_key_tables(spec.output_root, "held_out", dry, root, dry_run=True)
    } == {"would_install"}
    store = open_store(dry, root, "check")
    try:
        assert load_scenario(store, "web-folders") is None
    finally:
        store.close("check")
    values = tiny_values(root)
    values["seed"], values["output_root"] = 99, "o2"
    other = spec_from_mapping(values, root)
    build_corpus(other, log=lambda s: None)
    target = settings_for(spec, "clash")
    install_key_tables(spec.output_root, "calibration", target, root)
    with pytest.raises(InstallError, match="different key table"):
        install_key_tables(other.output_root, "calibration", target, root)


def test_paths_outside_the_project_and_unbuilt_folders_are_refused(built: dict[str, Any]) -> None:
    root = built["root"]
    with pytest.raises(InstallError, match="outside the project root"):
        read_index(root.parent / "elsewhere", "calibration", root)
    (root / "empty").mkdir(exist_ok=True)
    with pytest.raises(InstallError, match="no finished build"):
        read_index(root / "empty", "calibration", root)
    with pytest.raises(InstallError, match="outside the project root"):
        open_store(settings_for(built["spec"], "x"), root, "x", data_root=root.parent / "other")
    with pytest.raises(InstallError, match="side must be"):
        install_key_tables(built["spec"].output_root, "dev", settings_for(built["spec"], "y"), root)


# ---- fit coverage ----------------------------------------------------------------------------------------------------
def test_fit_coverage_table_follows_the_readers_kinds_and_rows(built: dict[str, Any]) -> None:
    spec, root = built["spec"], built["root"]
    rows = key_coverage(spec.output_root, "calibration", settings_for(spec, "cov"), root)
    assert len(rows) == len(FITS) * 4
    by = {(r["fit"], r["scenario"]): r for r in rows}
    run_fits = [f.name for f in FITS if f.step != "not run"]
    assert len(run_fits) == 4
    for name in run_fits:
        assert by[(name, "web-folders-cal")]["accepted"] and by[(name, "gold-copy-cal")]["accepted"]
        for blind in ("mixed-crawl-cal", "root-files-cal"):  # free-style kinds: not read, zero rows, said so
            assert not by[(name, blind)]["accepted"] and by[(name, blind)]["rows"] == 0
    technical = next(f.name for f in FITS if f.name.startswith("technical"))
    assert not any(
        by[(technical, s)]["accepted"] for s in ("web-folders-cal", "gold-copy-cal")
    )  # no gold_baseline here
    # the router count equals an independent count: distinct decoded contents with one consistent gold/user truth
    store = open_store(
        settings_for(spec, "ind"), root, "ind", data_root=read_index(spec.output_root, "calibration", root)[0]
    )
    try:
        for sid in ("web-folders-cal", "gold-copy-cal"):
            sc = load_scenario(store, sid)
            assert sc is not None
            sha = {f["relative_path"]: f["sha256"] for f in sc.files}
            truth: dict[str, set[tuple[frozenset[str], frozenset[str]]]] = {}
            for r in sc.labels:
                if (
                    r["tier"] == "gold"
                    and r["annotator"] == "user"
                    and r["label_certainty"] in ("gold_exact", "gold_partial")
                ):
                    key = (
                        frozenset(r["known_present_tags"]) | frozenset(r["expected_tags"]),
                        frozenset(r["unknown_tags"]),
                    )
                    truth.setdefault(sha[r["occurrence_id"]["relative_path"]], set()).add(key)
            want = sum(1 for v in truth.values() if len(v) == 1)
            got = by[(run_fits[0], sid)]["rows"]
            assert got == want and got > 0, (sid, got, want)
    finally:
        store.close("ind")


def test_coverage_counts_only_accepted_kinds() -> None:
    assert coverage_table({}) == []


# ---- split folders and run ids ---------------------------------------------------------------------------------------
def test_a_flat_tree_has_one_source_root_and_both_sides_install() -> None:
    tmp_path = short_project_root()  # short path: the Windows 259-character limit of the key store
    make_project(tmp_path)
    values = tiny_values(tmp_path, gold=False)
    values["output_root"] = "s"
    values["layout"]["split_dirs"] = None
    values["layout"]["source_id_suffix"] = {"calibration": "-smoke", "held_out": "-smoke"}
    spec = spec_from_mapping(values, tmp_path)
    build_corpus(spec, log=lambda s: None)
    assert {p.name for p in spec.crawl_root.iterdir()} == {"web-folders", "mixed-crawl", "root-files"}
    rows = pq.read_table(spec.output_root / "label_table.parquet").to_pylist()
    assert {r["source_id"] for r in rows} == {"web-folders-smoke", "mixed-crawl-smoke", "root-files-smoke"}
    assert all(r["relative_path"] == f"{r['source_name']}/{r['relative_path_in_source']}" for r in rows)
    assert {r["split"] for r in rows} == {"calibration", "held_out"}
    # both sides install into separate roots under the same ids; the fit-reader table works on both
    for side in ("calibration", "held_out"):
        out = install_key_tables(
            spec.output_root, side, settings_for(spec, f"s{side[0]}"), tmp_path
        )  # short: Windows path limit
        assert {r["scenario_id"] for r in out} == {
            "web-folders-smoke",
            "mixed-crawl-smoke",
            "root-files-smoke",
        }
        table = key_coverage(spec.output_root, side, settings_for(spec, f"c{side[0]}"), tmp_path)
        assert any(r["rows"] > 0 for r in table if r["step"] == "3.4")


def test_gold_copy_files_go_to_the_side_of_their_label_and_concept_files_to_their_folders_sides() -> None:
    from experiments.e2elarge.build import gold_placement

    lab = [
        {"occurrence_id": {"relative_path": p}, "split": s}
        for p, s in [
            ("a/1.jpg", "dev"),
            ("a/2.jpg", "dev"),
            ("b/1.jpg", "test"),
            ("c/1.jpg", "dev"),
            ("c/2.jpg", "test"),
            ("flat.jpg", "test"),
        ]
    ]
    files = [
        {"relative_path": p}
        for p in [
            "a/1.jpg",
            "a/2.jpg",
            "a/info.txt",
            "b/1.jpg",
            "b/info.txt",
            "c/1.jpg",
            "c/2.jpg",
            "c/info.txt",
            "empty/info.txt",
            "flat.jpg",
            "mapping.csv",
        ]
    ]
    got = gold_placement(lab, files)
    assert (
        got["a/1.jpg"] == {"calibration"}
        and got["b/1.jpg"] == {"held_out"}
        and got["flat.jpg"] == {"held_out"}
    )
    assert got["a/info.txt"] == {"calibration"} and got["b/info.txt"] == {"held_out"}
    assert got["c/info.txt"] == {
        "calibration",
        "held_out",
    }  # a folder with images on both sides has its concept file on both
    assert got["empty/info.txt"] == set()  # a folder with no labelled file is placed nowhere
    assert got["mapping.csv"] == {"calibration", "held_out"}  # a source-root file is in both side roots


def test_the_planned_edit_chain_stratifies_the_split(built: dict[str, Any]) -> None:
    from experiments.e2elarge.label_table import split_units
    from experiments.e2elarge.layout import load_names, plan_corpus

    spec = built["spec"]
    plan = plan_corpus(spec, load_names(spec.names_file))
    assert split_units(spec, plan) != split_units(
        spec, plan, {}
    )  # the chain is part of the stratum's sort key
    assert split_units(spec, plan) == split_units(spec, plan)  # deterministic


def test_split_suffix_rules_are_enforced() -> None:
    raw = yaml.safe_load((HERE / "corpus.example.yaml").read_text(encoding="utf-8"))
    raw["layout"]["source_id_suffix"] = {"calibration": "", "held_out": ""}
    with pytest.raises(Exception, match="different suffixes"):
        validate_values(raw)
    raw["layout"]["split_dirs"] = None
    raw["layout"]["source_id_suffix"] = {"calibration": "-a", "held_out": ""}
    with pytest.raises(Exception, match="must be equal"):
        validate_values(raw)
    raw["layout"]["split_dirs"] = {"calibration": "x", "held_out": "x"}
    raw["layout"]["source_id_suffix"] = {"calibration": "-a", "held_out": ""}
    with pytest.raises(Exception, match="different folders"):
        validate_values(raw)


# ---- shipped specs and profiles --------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["example", "e2elarge", "smoke"])
def test_shipped_specs_validate(name: str) -> None:
    validate_values(yaml.safe_load((HERE / f"corpus.{name}.yaml").read_text(encoding="utf-8")))


def _sources(spec: dict[str, Any], side: str, with_gold: bool) -> set[tuple[str, str, str]]:
    lay = spec["layout"]
    base = f"{spec['output_root']}/{lay['crawl_dir']}" + (
        f"/{lay['split_dirs'][side]}" if lay["split_dirs"] else ""
    )
    out = set()
    for key, mode in (
        ("folder_source", "folder"),
        ("free_style_source", "free_style"),
        ("root_source", "folder"),
    ):
        name = lay[key]["name"]
        out.add((name + lay["source_id_suffix"][side], f"{base}/{name}", mode))
    if with_gold:
        g = spec["gold_copy"]["name"]
        out.add((g + lay["source_id_suffix"][side], f"{base}/{g}", "folder"))
    return out


@pytest.mark.parametrize(
    ("spec_name", "profile", "side"),
    [
        ("e2elarge", "curation.dev.e2elarge.yaml", "held_out"),
        ("e2elarge", "curation.dev.e2elarge.cal.yaml", "calibration"),
        ("smoke", "curation.dev.e2elarge.smoke.yaml", "calibration"),
    ],
)
def test_profile_sources_equal_the_builders_layout(spec_name: str, profile: str, side: str) -> None:
    spec = validate_values(yaml.safe_load((HERE / f"corpus.{spec_name}.yaml").read_text(encoding="utf-8")))
    cfg = yaml.safe_load((CONFIGS / profile).read_text(encoding="utf-8"))
    got = {(s["id"], s["root"], s["mode"]) for s in cfg["input"]["sources"]}
    assert got == _sources(spec, side, bool(spec["gold_copy"]["enabled"]))
    # the data roots of the two split profiles are not the build's output folder
    assert cfg["storage"]["data_root"] != spec["output_root"]


# ---- dry plan --------------------------------------------------------------------------------------------------------
def test_dry_plan_counts_and_limits(built: dict[str, Any]) -> None:
    rep = dry_plan(built["spec"])
    assert sum(rep["by_source_and_side"].values()) == rep["files_non_gold"] == sum(rep["by_side"].values())
    assert sum(rep["by_dataset_and_side"].values()) == rep["files_non_gold"]
    assert rep["files_total_upper_bound"] >= rep["files_non_gold"]
    total = rep["files_total_upper_bound"]
    assert check_limits(rep, total, total, 0.0) == []
    assert "exceed the maximum" in check_limits(rep, total - 1, total, 0.0)[0]
    assert "away from the target" in check_limits(rep, total, total * 2, 0.1)[0]


def test_plan_command_exit_codes(
    built: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    values = tiny_values(built["root"])
    path = tmp_path / "spec.yaml"
    path.write_text(yaml.safe_dump(values, allow_unicode=True), encoding="utf-8")
    total = dry_plan(built["spec"])["files_total_upper_bound"]
    assert (
        main(
            [
                "plan",
                "--spec",
                str(path),
                "--max-files",
                str(total),
                "--target-files",
                str(total),
                "--tolerance",
                "0.1",
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "plan",
                "--spec",
                str(path),
                "--max-files",
                "1",
                "--target-files",
                str(total),
                "--tolerance",
                "0.1",
            ]
        )
        == 3
    )
    assert "exceed the maximum" in capsys.readouterr().err


# ---- run scorers on synthetic tables ----------------------------------------------------------------------------------
def test_auc_matches_hand_counts() -> None:
    assert auc_delong([0.9, 0.8, 0.7], [0.1, 0.2, 0.3], 0.95)[0] == 1.0
    assert auc_delong([1, 1, 1], [1, 1, 1], 0.95)[0] == 0.5
    auc, lo, hi = auc_delong([1, 2, 3], [2, 3, 4], 0.95)
    assert auc == pytest.approx(2 / 9) and 0.0 <= lo <= auc <= hi <= 1.0
    with pytest.raises(ValueError, match="at least 2"):
        auc_delong([1], [1, 2], 0.95)


def _label(path: str, group: str | None = None, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "source_id": "web-folders", "relative_path_in_source": path, "near_dup_group": group, "edit_ops": [],
        "edit_count": 0, "pool_defect": "none", "defect": "none", "is_gold_copy": False, "off_topic": False,
        "folder_correct": True, "split": "held_out", "width": 64, "height": 64,
        "folder_concept_tags": ["x"], "known_present_tags": ["x"],
    }  # fmt: skip
    return {**base, **kw}


def test_cluster_score_by_hand() -> None:
    labels = [
        _label(p, g)
        for p, g in [
            ("a1", "g1"),
            ("a2", "g1"),
            ("a3", "g1"),
            ("b1", "g2"),
            ("b2", "g2"),
            ("s1", None),
            ("s2", None),
            ("gone", None),
        ]
    ]
    cl = {"a1": "C1", "a2": "C1", "a3": "C2", "b1": "C3", "b2": "C3", "s1": "C3", "s2": "C4"}
    out = cluster_score(
        labels,
        [{"source_id": "web-folders", "relative_path": p, "cluster_id": c} for p, c in cl.items()],
        0.95,
    )
    assert out["rows_scored"] == 7 and out["rows_without_cluster"] == 1
    assert out["pair_recall"][:2] == (2, 4)  # g1: 3 pairs, g2: 1 pair; together in one cluster: a1a2 and b1b2
    assert out["pair_precision"][:2] == (2, 4)  # C1: 1 pair, C3: 3 pairs
    assert out["foreign_pairs"] == 2
    assert out["groups_kept_whole"][:2] == (1, 2)
    assert out["clusters_mixing_group_and_other"] == 1


def test_separation_uses_only_the_right_rows_and_says_when_it_cannot() -> None:
    cfg = load_config(HERE / "run_score.example.yaml")
    cfg["min_rows"] = 5
    labels, sig = [], []
    for i in range(10):
        edited = _label(f"e{i}", edit_ops=["blur"], edit_count=1)
        clean = _label(f"c{i}")
        labels += [edited, clean, _label(f"g{i}", is_gold_copy=True, edit_ops=["blur"], edit_count=1), _label(f"d{i}", "grp"),
                   _label(f"o{i}", off_topic=True, folder_correct=False)]  # fmt: skip
        sig.append(
            {"source_id": "web-folders", "relative_path": f"o{i}", "signal": "blur_lap", "value": 1000.0}
        )  # foreign image: in neither class
        sig += [{"source_id": "web-folders", "relative_path": f"e{i}", "signal": "blur_lap", "value": 10.0 + i},
                {"source_id": "web-folders", "relative_path": f"c{i}", "signal": "blur_lap", "value": float(i)},
                {"source_id": "web-folders", "relative_path": f"g{i}", "signal": "blur_lap", "value": -1000.0},
                {"source_id": "web-folders", "relative_path": f"d{i}", "signal": "blur_lap", "value": 1000.0}]  # fmt: skip
    rows = {(r["filter"], r["signal"]): r for r in separation_score(labels, sig, cfg)}
    blur = rows[("blur", "blur_lap")]
    assert (blur["positives"], blur["clean"], blur["auc"]) == (
        10,
        10,
        1.0,
    )  # gold copy and group members are in neither class
    assert blur["label"] == "measured, not used by any decision"
    assert (
        rows[("watermark", "watermark_p")]["auc"] is None
        and "not computed" in rows[("watermark", "watermark_p")]["note"]
    )


def test_s7_score_bands_status_auc_cut_and_spend() -> None:
    labels = [_label(f"p{i}") for i in range(6)] + [
        _label(f"n{i}", off_topic=True, folder_correct=False, known_present_tags=["y"]) for i in range(6)
    ]
    calls = [
        {"source_id": "web-folders", "relative_path": f"p{i}", "cluster_id": f"c{i}", "request_kind": "own", "status": "ok", "raw_p_present": 0.9 - i * 0.01, "p_present": 0.9 - i * 0.01}
        for i in range(6)
    ] + [
        {"source_id": "web-folders", "relative_path": f"n{i}", "cluster_id": f"d{i}", "request_kind": "own", "status": "ok", "raw_p_present": 0.2 + i * 0.01, "p_present": 0.2 + i * 0.01}
        for i in range(6)
    ] + [{"source_id": "web-folders", "relative_path": "p0", "cluster_id": "c0", "request_kind": "candidate", "status": "failed", "raw_p_present": None},
         {"source_id": "elsewhere", "relative_path": "x", "cluster_id": "z", "request_kind": "own", "status": "ok", "raw_p_present": 0.5}]  # fmt: skip
    routing = [{"cluster_id": f"c{i}", "band": "uncertain"} for i in range(6)] + [
        {"cluster_id": f"d{i}", "band": "partial"} for i in range(6)
    ]
    answers = [
        {
            "ask_key": f"k{i}",
            "attempts_sent": 1 + (i == 0),
            "usage_input_tokens": 100,
            "usage_output_tokens": 5,
            "usage_thinking_tokens": None,
        }
        for i in range(13)
    ]
    out = s7_score(labels, calls, routing, answers, {"counted": 14, "budget": 50}, 0.95, 5, 0.5)
    assert out["calls_per_band_and_kind"] == {"partial/own": 6, "uncertain/candidate": 1, "uncertain/own": 6}
    assert out["calls_rows_outside_scope"] == 1 and out["status_per_kind"]["candidate/failed"] == 1
    assert out["own_raw_p_present_auc"][0] == 1.0
    assert out["own_accuracy_at_cut"]["correct"] == 12 and out["own_accuracy_at_cut"]["n"] == 12
    assert out["spend"]["tokens"] == {
        "usage_input_tokens": 1300,
        "usage_output_tokens": 65,
        "usage_thinking_tokens": 0,
    }
    assert out["spend"]["attempts_sent_sum_over_answers"] == 14 and out["spend"][
        "budget_used_share"
    ] == pytest.approx(0.28)
    none = s7_score(labels, calls, routing, answers, {}, 0.95, 5, None)
    assert "no cut given" in none["own_accuracy_at_cut"] and none["spend"]["budget_used_share"] is None
    few = s7_score(labels, calls, routing, answers, {}, 0.95, 50, None)
    assert "not computed" in few["own_raw_p_present_auc"]


def test_s7_score_uses_unadjudicated_rows_that_carry_a_raw_answer() -> None:
    """Defect 4 (T-E2EX): a run whose calibration lacked a kind has every row `unadjudicated` with the raw answer kept; the
    scorer used to keep `status == ok` only and saw 0 rows. Raw AUC counts every answered row; a cut counts calibrated rows."""
    labels = [_label(f"p{i}") for i in range(6)] + [
        _label(f"n{i}", off_topic=True, folder_correct=False, known_present_tags=["y"]) for i in range(6)
    ]
    una = {
        "status": "unadjudicated",
        "reason": "CALIBRATION_MISSING",
        "p_present": None,
        "request_kind": "own",
    }
    calls = [
        {
            **una,
            "source_id": "web-folders",
            "relative_path": f"p{i}",
            "cluster_id": "c",
            "raw_p_present": 0.9 - i * 0.01,
        }
        for i in range(6)
    ]
    calls += [
        {
            **una,
            "source_id": "web-folders",
            "relative_path": f"n{i}",
            "cluster_id": "c",
            "raw_p_present": 0.2 + i * 0.01,
        }
        for i in range(6)
    ]
    calls += [{**una, "source_id": "web-folders", "relative_path": "p0", "cluster_id": "c", "raw_p_present": None, "reason": "BUDGET_EXHAUSTED"}]  # fmt: skip
    out = s7_score(labels, calls, [], [], {}, 0.95, 5, 0.5)
    assert out["own_requests_scored"] == {"in_own_folder": 6, "off_topic": 6}
    assert out["own_raw_p_present_auc"][0] == 1.0
    assert out["own_rows_answered"] == 12 and out["own_rows_calibrated"] == 0
    assert (
        out["own_accuracy_at_cut"]["n"] == 0 and out["own_accuracy_at_cut"]["wilson"] is None
    )  # no calibrated row: no cut applied
    assert out["unadjudicated_rows_per_kind_status_reason"] == {
        "own/unadjudicated/BUDGET_EXHAUSTED": 1,
        "own/unadjudicated/CALIBRATION_MISSING": 12,
    }
    assert out["rows_without_answer_per_kind"] == {"own": 1}
    calls[0] = {
        **calls[0],
        "status": "ok",
        "reason": None,
        "p_present": 0.97,
    }  # one calibrated row is measured at the cut
    mixed = s7_score(labels, calls, [], [], {}, 0.95, 5, 0.5)
    assert mixed["own_rows_calibrated"] == 1 and mixed["own_accuracy_at_cut"]["n"] == 1
    assert mixed["own_accuracy_at_cut"]["answered_rows_not_calibrated_left_out"] == 11


def test_too_small_is_reported_untested_when_the_cut_is_below_every_tiny_image() -> None:
    tiny = [_label(f"t{i}", defect="tiny", width=8 + i, height=9 + i) for i in range(3)]
    assert "NOT TESTED" in too_small_statement(tiny, 1)
    assert "NOT TESTED" in too_small_statement(
        tiny, 8
    )  # boundary: the smallest tiny side is 8, which is not below 8
    assert "tested on 1 of 3" in too_small_statement(tiny, 9)
    assert "cannot be said" in too_small_statement(tiny, None)
    assert "NOT TESTED" in too_small_statement([], 32)


def test_score_run_writes_the_report_with_every_statement(tmp_path: Path) -> None:
    labels = [
        _label(f"p{i}", "g" if i < 2 else None, edit_ops=["blur"] if i % 2 else [], edit_count=i % 2)
        for i in range(8)
    ]
    full = [
        {k: (v if v is not None else None) for k, v in r.items()} | {"source_name": "web-folders"}
        for r in labels
    ]
    pq.write_table(pa.Table.from_pylist(full), tmp_path / "labels.parquet")
    ex = tmp_path / "ex"
    ex.mkdir()
    pq.write_table(
        pa.Table.from_pylist(
            [{"source_id": "web-folders", "relative_path": f"p{i}", "cluster_id": "C"} for i in range(8)]
        ),
        ex / "clusters.parquet",
    )
    parts = score_run(
        tmp_path / "labels.parquet",
        "held_out",
        ex,
        HERE / "run_score.example.yaml",
        tmp_path / "out",
        min_side_px=1,
        p_cut=None,
    )
    text = (tmp_path / "out" / "run_score.md").read_text(encoding="utf-8")
    assert "NOT TESTED" in text and "measured, not used by any decision" in text
    assert "S7 (Haiku)" in text and "not scored: its export was not given" in text
    assert parts["clusters"]["rows_scored"] == 8
    assert json.loads((tmp_path / "out" / "run_score.json").read_text(encoding="utf-8"))["too_small"]
