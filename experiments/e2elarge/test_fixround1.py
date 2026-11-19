"""Tests of fix round 1 (review of e2eint, F1 and F2, F4 to F8): the calibration side's own dev/test split, the key rows
that the scorers may call negatives, the evidence statement, derived seen/unseen lists, split groups, equal-byte
merging and the separation scorer's dropped rows. Test-only doubles are labelled; every build is a tiny synthetic one."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from curation.fit.pairs import truth_of
from curation.ground_truth import load_scenario
from experiments.e2elarge.__main__ import main
from experiments.e2elarge.build import build_corpus
from experiments.e2elarge.coverage import (
    CLASS_KEYS,
    coverage_problems,
    coverage_table,
    key_coverage,
    synth_files,
)
from experiments.e2elarge.install import (
    EVIDENCE_README,
    InstallError,
    install_key_tables,
    open_store,
    read_index,
    write_evidence_readme,
)
from experiments.e2elarge.label_table import split_plan
from experiments.e2elarge.layout import load_names, plan_corpus
from experiments.e2elarge.run_score import s7_score, separation_score
from experiments.e2elarge.score import (
    _names,
    construction_negative,
    key_says_folder_present,
    metrics,
    report_markdown,
)
from experiments.e2elarge.sources import fold, humanize
from experiments.e2elarge.spec import SpecError, spec_from_mapping, validate_values
from experiments.e2elarge.test_integration import settings_for
from experiments.e2elarge.tiny_corpus import make_project, tiny_values


@pytest.fixture(scope="module")
def fit_built(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    root = tmp_path_factory.mktemp("f1")
    make_project(root)
    values = tiny_values(root)
    values["split"]["calibration_share"] = (
        0.5  # a tiny corpus needs a large calibration side to have both splits
    )
    values["gold_copy"]["ground_truth"]["split"]["dev_fraction"] = 0.5
    spec = spec_from_mapping(values, root)
    report = build_corpus(spec, log=lambda s: None)
    rows = pq.read_table(spec.output_root / "label_table.parquet").to_pylist()
    return {"root": root, "spec": spec, "rows": rows, "report": report}


# ---- F1: the calibration key has dev AND test rows -------------------------------------------------------------------
def test_calibration_key_has_dev_and_test_rows_for_every_fit_class(fit_built: dict[str, Any]) -> None:
    spec, root = fit_built["spec"], fit_built["root"]
    install_key_tables(spec.output_root, "calibration", settings_for(spec, "k"), root)
    store = open_store(
        settings_for(spec, "r"), root, "r", data_root=read_index(spec.output_root, "calibration", root)[0]
    )
    try:
        loaded = load_scenario(store, "web-folders-cal")
        assert loaded is not None
        splits = {r["split"] for r in loaded.labels}
        assert splits == {"dev", "test"}, splits  # before the fix every calibration key row was `dev`
        truth = truth_of("web-folders-cal", loaded.labels, synth_files(loaded))[0]
        assert {t.split for t in truth.values()} == {"dev", "test"}  # as the fit reader sees it
    finally:
        store.close("r")
    table = key_coverage(spec.output_root, "calibration", settings_for(spec, "cov"), root)
    for fit_name in {r["fit"] for r in table if r["step"] == "3.4"}:
        mine = [r for r in table if r["fit"] == fit_name and r["accepted"]]
        assert sum(r["dev_present"] for r in mine) > 0 and sum(r["test_present"] for r in mine) > 0, fit_name
    assert [p for p in coverage_problems(table, 1) if not p.startswith("Haiku calibration, keyword")] == []
    assert any(
        "test_" in p for p in coverage_problems(table, 10_000)
    )  # a floor the tiny corpus misses: a stop
    # the held-out key is untouched: all `test`
    held = install_key_tables(spec.output_root, "held_out", settings_for(spec, "h"), root)
    store = open_store(
        settings_for(spec, "hr"), root, "hr", data_root=read_index(spec.output_root, "held_out", root)[0]
    )
    try:
        assert held
        for sid in read_index(spec.output_root, "held_out", root)[1]:
            sc = load_scenario(store, sid)
            assert sc is not None and {r["split"] for r in sc.labels} <= {"test"}
    finally:
        store.close("hr")


def test_split_group_is_the_split_unit_and_units_never_straddle_a_split(fit_built: dict[str, Any]) -> None:
    rows = [r for r in fit_built["rows"] if not r["is_gold_copy"]]
    key: dict[str, tuple[str, str]] = {}
    for r in rows:  # F6: one group, one side and one dev/test, whatever the folder
        assert key.setdefault(r["split_group"], (r["split"], r["fit_split"])) == (r["split"], r["fit_split"])
        if r["near_dup_group"]:
            assert r["split_group"] == r["near_dup_group"]
        assert (r["fit_split"] == "") == (r["split"] == "held_out")
    gold = [r for r in fit_built["rows"] if r["is_gold_copy"]]
    by_group: dict[str, set[tuple[str, str]]] = {}
    for r in gold:
        by_group.setdefault(r["split_group"], set()).add((r["split"], r["fit_split"]))
    assert all(len(v) == 1 for v in by_group.values())  # a gold keyword component stays whole
    rep = fit_built["report"]
    assert "units_merged_by_equal_source_bytes" in rep and set(rep["by_split_and_fit_split"]) >= {
        "calibration/dev",
        "calibration/test",
        "held_out/-",
    }


def test_the_second_split_is_independent_of_the_first_and_refuses_a_missing_share(tmp_path: Path) -> None:
    make_project(tmp_path)
    values = tiny_values(tmp_path)
    spec = spec_from_mapping(values, tmp_path)
    plan = plan_corpus(spec, load_names(spec.names_file))
    a = split_plan(spec, plan)
    assert (
        a.fit
        and set(a.fit.values()) <= {"dev", "test"}
        and set(a.fit) <= {u for u, s in a.side.items() if s == "calibration"}
    )
    assert a == split_plan(spec, plan)  # deterministic
    values["split"]["fit_dev_share"] = 0.1
    b = split_plan(spec_from_mapping(values, tmp_path), plan)
    assert b.side == a.side and b.fit != a.fit  # the share moves only the second split
    del values["split"]["fit_dev_share"]
    with pytest.raises(SpecError, match="fit_dev_share"):
        validate_values(values)
    values["split"]["fit_dev_share"] = 1.0
    with pytest.raises(SpecError, match="fit_dev_share"):
        validate_values(values)


def test_coverage_problems_stop_on_a_short_split_class_of_a_fit_that_runs() -> None:
    def row(step: str, **kw: int) -> dict[str, Any]:
        base = dict.fromkeys(CLASS_KEYS, 40)
        return {
            "fit": f"f{step}",
            "step": step,
            "scenario": "s",
            "kind": "k",
            "accepted": True,
            "rows": 1,
            **base,
            **kw,
        }

    assert coverage_problems([row("3.4")], 30) == []
    assert coverage_problems([row("3.4", test_absent=29)], 30) == [
        "f3.4 (step 3.4): test_absent = 29, minimum 30"
    ]
    assert coverage_problems([row("3.4", test_absent=0)], 0) == []
    assert coverage_problems([row("not run", test_absent=0)], 30) == []  # a fit the procedure does not run
    two = [row("3.7", test_present=20), row("3.7", test_present=15)]  # scenarios of one fit are pooled
    assert coverage_problems(two, 30) == []
    assert coverage_table({}) == []


def test_the_coverage_markdown_prints_stop_lines_and_the_floor(fit_built: dict[str, Any]) -> None:
    from experiments.e2elarge.coverage import markdown

    spec, root = fit_built["spec"], fit_built["root"]
    table = key_coverage(spec.output_root, "calibration", settings_for(spec, "mk"), root)
    text = markdown(table, 10_000)
    assert "Floor per class and split: 10000" in text and "STOP: " in text and "dev present" in text
    assert "Every fit the procedure runs reaches the floor" in markdown(table, 0)
    assert "STOP" not in markdown(table)  # no floor given (the held-out key): no verdict


# ---- F2: off-topic rows the key calls present are not negatives ------------------------------------------------------
def _off(path: str, folder: list[str], present: list[str], **kw: Any) -> dict[str, Any]:
    return {
        "source_id": "s", "relative_path_in_source": path, "folder_correct": False, "off_topic": True,
        "folder_concept_tags": folder, "known_present_tags": present, **kw,
    }  # fmt: skip


def test_scorers_leave_out_off_topic_rows_whose_folder_keyword_the_key_knows_present() -> None:
    contradicted = _off("a.jpg", ["Dog"], ["dog"])  # folded keywords intersect: the key says "present"
    construction = _off("b.jpg", ["dog"], ["cat"])
    assert key_says_folder_present(contradicted) and not construction_negative(contradicted)
    assert construction_negative(construction)
    own = {"source_id": "s", "relative_path_in_source": "o.jpg", "folder_correct": True, "off_topic": False,
           "folder_concept_tags": ["dog"], "known_present_tags": ["dog"]}  # fmt: skip
    labels = [own, contradicted, construction]
    calls = [
        {
            "source_id": "s",
            "relative_path": p,
            "request_kind": "own",
            "status": "ok",
            "raw_p_present": v,
            "cluster_id": p,
        }
        for p, v in (("o.jpg", 0.9), ("a.jpg", 0.8), ("b.jpg", 0.1))
    ]
    out = s7_score(labels, calls, [], [], {}, 0.95, 2, None)
    assert out["own_requests_scored"] == {
        "in_own_folder": 1,
        "off_topic": 1,
    }  # the contradicted row is not a negative
    assert out["off_topic_own_requests_left_out_key_says_present"] == 1
    assert "construction negatives (assumption)" in out["off_topic_negatives"]

    def mrow(r: dict[str, Any], remove: bool, tags: list[str]) -> dict[str, Any]:
        base = {"expected_outcome": None, "m_remove": remove, "m_tags": tags, "m_uncertain": None, "m_reasons": [],
                "hard_reason_expected": "", "expected_tags": [], "source_mode": "folder", "folder_name": "x",
                "soft_edit": False, "near_dup_group": None}  # fmt: skip
        return {**base, **r}

    rows = [mrow(contradicted, False, ["dog"]), mrow(construction, True, [])]
    m = metrics(rows)
    assert m["off_topic_removed_share"] == (1, 1) and m["off_topic_kept_with_folder_tag"] == (0, 0)
    assert m["off_topic_rows_left_out_key_says_present"] == (1, 2)


def test_no_off_topic_row_of_the_corpus_has_a_folder_keyword_the_key_knows_present(
    fit_built: dict[str, Any],
) -> None:
    # seta and setb hold classes of the same keyword (`001.cls0`): `take_item` used to avoid only the same (set, class)
    off = [r for r in fit_built["rows"] if r["off_topic"] and not r["is_gold_copy"]]
    assert off
    for r in off:
        assert not key_says_folder_present(r), r["relative_path"]
        if r["true_topic"] and not r["true_topic"].startswith("pool:"):
            assert fold(humanize(r["true_topic"].split("/", 1)[1])) not in {
                fold(k) for k in r["folder_concept_tags"]
            }


def test_take_item_avoids_every_class_with_the_folders_keyword(tmp_path: Path) -> None:
    from experiments.e2elarge.sources import POOL

    make_project(tmp_path)
    values = tiny_values(tmp_path)
    values["off_topic"] = {
        "share_per_folder": 1.0,
        "pool_share": 0.0,
    }  # many off-topic images: the old rule showed
    values["augment"]["share"] = 0.1
    total = 0
    for seed in range(
        12
    ):  # a plan is cheap; across seeds the old rule (same set and class only) lets some through
        values["seed"] = seed
        spec = spec_from_mapping(values, tmp_path)
        plan = plan_corpus(spec, load_names(spec.names_file))
        off = [o for o in plan.outs if o.kind == "off_topic" and o.src.cls != POOL]
        total += len(off)  # seta and setb hold classes of the same keyword (`001.cls0`)
        for o in off:
            assert fold(humanize(o.src.cls)) not in {fold(k) for k in o.folder_keywords}, (
                seed,
                o.src.item_id,
            )
    assert total > 100


def test_the_fit_split_uses_its_own_random_stream() -> None:
    from experiments.e2elarge.split import DEV, FIT_LABEL, SIDE_LABEL, TEST, assign_split

    units = [(f"u{i:03d}", "s", ("0", "")) for i in range(80)]
    side = assign_split(units, 0.5, 7)
    fit = assign_split(units, 0.5, 7, FIT_LABEL, (DEV, TEST))
    assert FIT_LABEL != SIDE_LABEL and set(fit.values()) == {DEV, TEST}
    assert [side[u[0]] == "calibration" for u in units] != [fit[u[0]] == DEV for u in units]


# ---- F4: the evidence statement is written by a CLI step -------------------------------------------------------------
def test_the_evidence_readme_is_written_by_the_cli_inside_the_project(tmp_path: Path) -> None:
    out = tmp_path / "runs" / "e2elarge" / "evidence" / "README.md"
    assert main(["evidence-readme", "--project-root", str(tmp_path), "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert (
        text == EVIDENCE_README and "NOT mean the user's hand-sorted set" in text and "annotator user" in text
    )
    assert "silver, keyword-review and technical fits are NOT run" in text.replace("\n", " ")
    with pytest.raises(InstallError, match="outside the project root"):
        write_evidence_readme(tmp_path.parent / "elsewhere" / "README.md", tmp_path)
    assert (
        main(
            ["evidence-readme", "--project-root", str(tmp_path), "--out", str(tmp_path.parent / "x" / "R.md")]
        )
        == 2
    )


# ---- F5: seen and unseen lists come from the rows --------------------------------------------------------------------
def test_seen_and_unseen_lists_are_derived_from_the_label_rows() -> None:
    rows = [{"source_dataset": "alpha", "seen_by_earlier_fits": True}, {"source_dataset": "beta", "seen_by_earlier_fits": False},
            {"source_dataset": "gamma", "seen_by_earlier_fits": False}]  # fmt: skip
    assert (
        _names(rows, True) == "alpha" and _names(rows, False) == "beta, gamma" and _names([], True) == "none"
    )
    stats = {"matched_full": 0, "matched_in_source": 0, "label_rows_without_manifest_row": [], "manifest_unmatched": [],
             "manifest_other_split": 0, "manifest_ambiguous": [], "manifest_duplicates": []}  # fmt: skip
    scored = [{**r, "off_topic": False, "folder_concept_tags": [], "known_present_tags": []} for r in rows]
    text = report_markdown("held_out", scored, stats, [], [], {"confidence": 0.95, "max_listed": 1}, 3)
    assert "optimistic): alpha; unseen: beta, gamma" in text and "caltech256" not in text
    assert "construction negatives (assumption)" in text


# ---- F7: equal source bytes are one unit -----------------------------------------------------------------------------
def test_source_items_with_equal_bytes_share_a_unit_and_a_side(tmp_path: Path) -> None:
    make_project(tmp_path)
    spec = spec_from_mapping(tiny_values(tmp_path), tmp_path)
    plan = plan_corpus(spec, load_names(spec.names_file))
    base = split_plan(spec, plan)
    assert base.merged == 0
    units = sorted({o.group or o.src.item_id for o in plan.outs if (o.group or o.src.item_id) in base.side})
    first = units[0]
    other = next(u for u in units if base.side[u] != base.side[first])  # a unit on the other side
    content = {o.src.item_id: f"h-{o.group or o.src.item_id}" for o in plan.outs}
    # make the two units' source items byte-identical (the double of a public set holding one image twice)
    for o in plan.outs:
        if (o.group or o.src.item_id) == other:
            content[o.src.item_id] = content[
                next(p.src.item_id for p in plan.outs if (p.group or p.src.item_id) == first)
            ]
    merged = split_plan(spec, plan, content=content)
    assert merged.merged == 1 and merged.canon[other] == merged.canon[first]
    assert merged.side[other] == merged.side[first] and merged.fit.get(other) == merged.fit.get(first)


# ---- F8: the separation scorer reports the rows it drops -------------------------------------------------------------
def test_separation_reports_rows_without_a_signal_value() -> None:
    def lab(i: int, ops: list[str]) -> dict[str, Any]:
        return {"source_id": "s", "relative_path_in_source": f"{i}.jpg", "is_gold_copy": False, "defect": "none",
                "near_dup_group": None, "edit_ops": ops, "edit_count": len(ops), "pool_defect": "none",
                "off_topic": False}  # fmt: skip

    labels = [lab(i, ["blur"]) for i in range(4)] + [lab(i + 10, []) for i in range(5)]
    signals = [
        {"source_id": "s", "relative_path": f"{i}.jpg", "signal": "blur_lap", "value": float(i)}
        for i in range(3)
    ]
    signals += [
        {"source_id": "s", "relative_path": f"{i + 10}.jpg", "signal": "blur_lap", "value": 9.0 + i}
        for i in range(2)
    ]
    cfg = {"confidence": 0.95, "min_rows": 2,
           "separation": {"blur": {"signals": ["blur_lap"], "ops": ["blur"], "pool_defects": []}}}  # fmt: skip
    (row,) = separation_score(labels, signals, cfg)
    assert (row["positives"], row["clean"]) == (3, 2)
    assert (row["positives_without_value"], row["clean_without_value"]) == (1, 3)
    assert json.dumps(row)  # serialisable
