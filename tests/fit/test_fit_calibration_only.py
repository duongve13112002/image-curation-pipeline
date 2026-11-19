"""`--calibration-only` (T-E2ELARGE-fit): a run of the router and VLM fits builds none of the technical, health and dedup
inputs, so the refusals of those fits never fire on a key they do not read; the calibration fits keep their own guards.

The stage rows are labelled doubles (no stage ran), as in test_fit_inputs.py.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from cal_helpers import cal_settings
from cv_helpers import INFO, grouped_world

from curation.fit import FitError, FitInputError
from curation.fit import cal_inputs as fit_cal_inputs
from curation.fit import inputs as fit_inputs
from curation.fit import run as fit_run
from curation.fit.cal_inputs import CalData, load_cal_inputs
from curation.fit.evidence import render_markdown
from curation.fit.inputs import FAMILIES, FitInputs, load_inputs
from curation.fit.result import FitResult
from curation.fit.run import run_experiments, run_fit
from curation.ground_truth import LoadedScenario
from fit_helpers import fit_file, fit_label, fit_open_store
from fit_helpers import fit_settings as base_settings

NO_STORE: Any = None  # the refusals and the captured experiments never touch the store


class NoConfig:
    values: dict[str, Any] = {}


def capture(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Any, Any]]:
    seen: list[tuple[str, Any, Any]] = []

    def fake(
        store: Any, view: Any, name: str, digest: Any, compute: Any, info: Any
    ) -> tuple[list[FitResult], bool]:
        seen.append((name, view, digest))
        return [], False

    monkeypatch.setattr(fit_run, "_experiment", fake)
    return seen


def router_inputs() -> FitInputs:
    return FitInputs(None, None, None, dict(INFO), cal=CalData(pairs=grouped_world(), info={}))


def scenario(sid: str, kind: str, labels: list[dict[str, Any]], fingerprint: str = "fp-1") -> LoadedScenario:
    row = {
        "kind": kind,
        "skipped_reason": None,
        "gold_fingerprint": fingerprint,
        "config_hash": "cfg-1",
        "scenario_id": sid,
    }
    return LoadedScenario(sid, row, labels, [], {})


def both_sides_folder(sid: str) -> tuple[LoadedScenario, list[dict[str, Any]]]:
    """One folder whose two images are on different split sides: the item-level split of the e2elarge calibration key."""
    labels = [
        fit_label(sid, "x/1.jpg", split="dev", split_group="g1"),
        fit_label(sid, "x/2.jpg", split="test", split_group="g2"),
    ]
    files = [
        fit_file(sid, "x/1.jpg", folder="x", content="c1"),
        fit_file(sid, "x/2.jpg", folder="x", content="c2"),
    ]
    return scenario(sid, "wrong_folder", labels), files


class Reads:
    """Records which stage tables a `load_inputs` call read."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, scenarios: dict[str, LoadedScenario], files: dict[str, Any]
    ):
        self.calls: list[str] = []
        monkeypatch.setattr(fit_inputs, "load_scenario", lambda store, sid: scenarios[sid])

        def read_files(store: Any, sid: str) -> Any:
            self.calls.append(f"files:{sid}")
            return files[sid]

        def health(store: Any, config: Any, sid: str) -> Any:
            self.calls.append(f"health:{sid}")
            return [{"concept_ordinal": 0, "folder": "x"}], [
                {"content_id": "c1", "own_concept_ids": [0], "own_rank": [1]},
                {"content_id": "c2", "own_concept_ids": [0], "own_rank": [2]},
            ]

        def audit(store: Any, config: Any) -> Any:
            self.calls.append("audit")
            return []

        monkeypatch.setattr(fit_inputs, "_read_files", read_files)
        monkeypatch.setattr(fit_inputs, "_read_health_tables", health)
        monkeypatch.setattr(fit_inputs, "_read_audit", audit)
        monkeypatch.setattr(fit_inputs, "_group_cosines", lambda store, config: lambda members: {})
        monkeypatch.setattr(fit_inputs, "embedding_identity", lambda config: {"model": "m"})


def test_the_health_input_still_refuses_a_folder_on_both_sides_and_a_calibration_only_load_does_not(
    monkeypatch: pytest.MonkeyPatch, project: Path
) -> None:
    sc, files = both_sides_folder("sc-w")
    reads = Reads(monkeypatch, {"sc-w": sc}, {"sc-w": files})
    store = fit_open_store(project)
    try:
        with pytest.raises(
            FitInputError, match="images on both split sides"
        ):  # the guard stays for the health fit
            load_inputs(store, NoConfig(), ["sc-w"])
        assert "health:sc-w" in reads.calls
        reads.calls.clear()
        got = load_inputs(store, NoConfig(), ["sc-w"], families=())
    finally:
        store.close("run-1")
    assert reads.calls == []  # no S0 files, S3 health tables or S4 audit were read
    assert (got.gold_images, got.folder_items, got.dup) == (None, None, None)
    assert got.info["ignored_scenarios"] == ["sc-w"] and "health" not in got.info


def test_one_family_builds_only_its_own_inputs(monkeypatch: pytest.MonkeyPatch, project: Path) -> None:
    sc, files = both_sides_folder("sc-w")
    base = scenario("sc-b", "gold_baseline", [fit_label("sc-b", "y/1.jpg", split="dev", split_group="g9")])
    nd = scenario("sc-n", "near_duplicates", [fit_label("sc-n", "n/1.jpg", split="dev", near_group="ng")])
    every = {
        "sc-w": sc,
        "sc-b": base,
        "sc-n": nd,
    }
    rows = {
        "sc-w": files,
        "sc-b": [fit_file("sc-b", "y/1.jpg", folder="y", content="c3")],
        "sc-n": [fit_file("sc-n", "n/1.jpg", folder="n", content="c4")],
    }
    reads = Reads(monkeypatch, every, rows)
    store = fit_open_store(project)
    try:
        got = load_inputs(store, NoConfig(), list(every), families=("technical",))
        assert got.gold_images is not None and len(got.gold_images) == 1
        assert got.folder_items is None and got.dup is None
        assert sorted(reads.calls) == ["files:sc-b"]  # the wrong_folder and near-dup scenarios are not read
        reads.calls.clear()
        got = load_inputs(store, NoConfig(), ["sc-b", "sc-n"], families=("health",))
        assert got.gold_images is None and got.dup is None and got.folder_items is not None
        assert sorted(reads.calls) == ["files:sc-b", "health:sc-b"]
        reads.calls.clear()
        got = load_inputs(store, NoConfig(), ["sc-n", "sc-b"], families=("dedup",))
        assert got.dup is not None and got.gold_images is None
        assert "audit" in reads.calls and "files:sc-b" not in reads.calls
        assert got.info["ignored_scenarios"] == ["sc-b"]
    finally:
        store.close("run-1")


def test_the_default_builds_every_family_and_an_unknown_family_is_refused(
    monkeypatch: pytest.MonkeyPatch, project: Path
) -> None:
    sc, files = both_sides_folder("sc-w")
    base = scenario("sc-b", "gold_baseline", [fit_label("sc-b", "y/1.jpg", split="dev", split_group="g3")])
    reads = Reads(
        monkeypatch,
        {"sc-w": sc, "sc-b": base},
        {"sc-w": files, "sc-b": [fit_file("sc-b", "y/1.jpg", folder="y")]},
    )
    assert FAMILIES == ("technical", "health", "dedup")
    store = fit_open_store(project)
    try:
        with pytest.raises(FitInputError, match=r"unknown input families \['soft'\]"):
            load_inputs(store, NoConfig(), ["sc-b"], families=("technical", "soft"))
        # the default reads the technical scenario and reaches the health refusal of the other one
        with pytest.raises(FitInputError, match="images on both split sides"):
            load_inputs(store, NoConfig(), ["sc-b", "sc-w"])
    finally:
        store.close("run-1")
    assert "files:sc-b" in reads.calls and "files:sc-w" in reads.calls


# ---- the calibration loader keeps its own guards -----------------------------------------------------------------
def test_the_calibration_loader_still_refuses_a_content_on_both_sides_and_other_builds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a = scenario("sc-a", "wrong_folder", [fit_label("sc-a", "x/1.jpg", split="dev", split_group="g")])
    b = scenario(
        "sc-b", "wrong_folder", [fit_label("sc-b", "x/1.jpg", split="test", split_group="g")], "fp-2"
    )
    scenarios = {"sc-a": a, "sc-b": b}
    monkeypatch.setattr(fit_cal_inputs, "_scenarios", lambda store, ids: {s: scenarios[s] for s in ids})
    monkeypatch.setattr(
        fit_cal_inputs, "_read_files", lambda store, sid: [fit_file(sid, "x/1.jpg", folder="x", content="c1")]
    )
    settings = cal_settings()
    with pytest.raises(FitInputError, match="different ground-truth builds"):
        load_cal_inputs(NO_STORE, None, Path("."), ["sc-a", "sc-b"], settings, router=True, vlm=False)
    scenarios["sc-b"] = scenario("sc-b", "wrong_folder", b.labels)  # one build now: the content is the leak
    with pytest.raises(FitInputError, match="content c1 is on both split sides"):
        load_cal_inputs(NO_STORE, None, Path("."), ["sc-a", "sc-b"], settings, router=True, vlm=False)


# ---- the run -----------------------------------------------------------------------------------------------------
class Stop(Exception):
    pass


@pytest.mark.parametrize("restricted", [True, False])
def test_run_fit_names_no_input_family_for_a_calibration_only_run(
    monkeypatch: pytest.MonkeyPatch, project: Path, restricted: bool
) -> None:
    seen: list[Any] = []

    def recorder(store: Any, config: Any, ids: Any, **kw: Any) -> Any:
        seen.append(kw.get("families"))
        raise Stop

    monkeypatch.setattr(fit_run, "load_inputs", recorder)
    args: dict[str, Any] = {"project_root": project, "run_id": "r", "overlay": project / "o.yaml"}
    with pytest.raises(Stop):
        run_fit(NO_STORE, None, base_settings(), ["s"], vlm_calls=True, calibration_only=restricted, **args)
    assert seen == [() if restricted else None]  # the default run passes nothing: it builds every family


def test_a_calibration_only_run_reads_no_label_source_and_records_the_restriction(
    monkeypatch: pytest.MonkeyPatch, project: Path
) -> None:
    """Labelled doubles for every loader: the run stops at `run_experiments`, after the point where the silver and
    label-source inputs would have been built. A `defect_positives` scenario in the list must not build them."""
    from types import SimpleNamespace

    def never(*a: Any, **k: Any) -> Any:
        raise AssertionError("a label-source input was read by a calibration-only run")

    got: dict[str, Any] = {}

    def stop(store: Any, settings: Any, inputs: Any, soft: Any, **kw: Any) -> Any:
        got.update(info=inputs.info, kwargs=kw, soft=soft)
        raise Stop

    monkeypatch.setattr(
        fit_run,
        "load_inputs",
        lambda *a, **k: SimpleNamespace(info={"scenarios": {"d": "defect_positives"}}, cal=None),
    )
    monkeypatch.setattr(fit_run, "overlay_view", lambda overlay, root: {})
    monkeypatch.setattr(fit_run, "CalSettings", SimpleNamespace(from_config=lambda *a, **k: cal_settings()))
    monkeypatch.setattr(fit_run, "load_cal_inputs", lambda *a, **k: SimpleNamespace(info={"x": 1}))
    monkeypatch.setattr(fit_run, "load_defect_rows", never)
    monkeypatch.setattr(fit_run, "load_defect_inputs", never)
    monkeypatch.setattr(fit_run, "read_benchmark_labels", never)
    monkeypatch.setattr(fit_run, "run_experiments", stop)
    settings = SimpleNamespace(
        confirm_scope="test_split", label_sources=SimpleNamespace(sources=("synthetic", "benchmark"))
    )
    with pytest.raises(Stop):
        run_fit(
            NO_STORE,
            None,
            settings,  # type: ignore[arg-type]
            ["d"],
            project_root=project,
            run_id="r",
            overlay=project / "o.yaml",
            vlm_calls=True,
            calibration_only=True,
        )
    assert got["info"]["calibration_only"] == {
        "fits": ["vlm"],
        "not_run": ["technical", "health", "dedup", "soft"],
    }
    assert (
        got["kwargs"]["calibration_only"] is True
        and "label_settings" not in got["kwargs"]
        and got["soft"] is None
    )


def test_the_restriction_changes_neither_the_router_stage_hash_view_nor_its_input_digest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The router shard's stage hash is (format, name, rule revision, settings view); its input digest the pair rows, the
    embedding id and the label provenance. What `load_inputs` built is in neither, so a restricted run resumes a
    `--router-only` run of earlier days and an unrestricted run resumes a restricted one."""
    seen = capture(monkeypatch)
    s = cal_settings(vlm=False)
    run_experiments(NO_STORE, base_settings(), router_inputs(), cal_settings=s, calibration_only=True)
    restricted = [x for x in seen if x[0] == "router"]
    seen.clear()
    with_gold = FitInputs(
        [],
        [],
        None,
        {**INFO, "technical": {"s": {"kept_gold_images": 0}}},
        cal=CalData(pairs=grouped_world(), info={}),
    )
    run_experiments(NO_STORE, base_settings(), with_gold, cal_settings=s)
    unrestricted = [x for x in seen if x[0] == "router"]
    assert restricted == unrestricted and len(restricted) == 1
    assert {x[0] for x in seen} == {
        "technical",
        "health",
        "router",
    }  # dedup has no data: a `not_run` result, no shard


def test_a_calibration_only_run_runs_only_the_calibration_shards(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = capture(monkeypatch)
    items_world = FitInputs(
        [], [], None, dict(INFO), cal=CalData(pairs=grouped_world(), vlm=[], roles={}, info={})
    )
    run_experiments(
        NO_STORE, base_settings(), items_world, cal_settings=cal_settings(), calibration_only=True
    )
    assert sorted(x[0] for x in seen) == ["router", "vlm"]


def test_the_report_records_the_restriction_and_only_then() -> None:
    text = render_markdown(
        [],
        run_id="r",
        config_hash="h",
        settings=base_settings(),
        info={**INFO, "calibration_only": {"fits": ["router", "vlm"], "not_run": ["technical", "health"]}},
        overlay="o.yaml",
        bulk="b",
    )
    assert "Calibration-only run: only the `router`, `vlm` calibration fit(s) ran" in text
    assert "`technical`, `health` fits did not run" in text
    plain = render_markdown(
        [], run_id="r", config_hash="h", settings=base_settings(), info=dict(INFO), overlay="o.yaml", bulk="b"
    )
    assert "Calibration-only" not in plain


def test_run_fit_refusals() -> None:
    args: dict[str, Any] = {"project_root": Path("."), "run_id": "r", "overlay": Path("o.yaml")}
    with pytest.raises(FitError, match="needs --router or --vlm-calls"):
        run_fit(NO_STORE, None, base_settings(), ["s"], calibration_only=True, **args)


# ---- T-E2EX: --soft-labels extends the restriction with the constructed-label soft fits ---------------------------------
def _soft_world(monkeypatch: pytest.MonkeyPatch, kinds: dict[str, str]) -> dict[str, Any]:
    """Labelled doubles for every loader up to `run_experiments`; records what the soft path read."""
    from types import SimpleNamespace

    got: dict[str, Any] = {"read": []}

    def stop(store: Any, settings: Any, inputs: Any, soft: Any, **kw: Any) -> Any:
        got.update(info=inputs.info, defect=inputs.defect, kwargs=kw, soft=soft)
        raise Stop

    monkeypatch.setattr(
        fit_run,
        "load_inputs",
        lambda *a, **k: SimpleNamespace(info={"scenarios": kinds}, cal=None, defect=None),
    )
    monkeypatch.setattr(fit_run, "overlay_view", lambda overlay, root: {})
    monkeypatch.setattr(
        fit_run, "load_defect_rows", lambda store, sid: got["read"].append(sid) or [{"row": sid}]
    )
    monkeypatch.setattr(
        fit_run, "load_defect_inputs", lambda *a, **k: ({"synthetic": "D"}, {"synthetic": {}})
    )
    monkeypatch.setattr(fit_run, "SoftSettings", SimpleNamespace(from_config=lambda c: "SS"))
    monkeypatch.setattr(fit_run, "run_experiments", stop)
    return got


def _soft_settings(sources: Any = ("synthetic",)) -> Any:
    from types import SimpleNamespace

    label_sources = None if sources is None else SimpleNamespace(sources=tuple(sources))
    return SimpleNamespace(confirm_scope="test_split", label_sources=label_sources)


def test_soft_labels_run_reads_only_the_constructed_labels_and_says_so(
    monkeypatch: pytest.MonkeyPatch, project: Path
) -> None:
    got = _soft_world(monkeypatch, {"s": "wrong_folder", "d": "defect_positives"})
    with pytest.raises(Stop):
        run_fit(
            NO_STORE, None, _soft_settings(), ["s", "d"],  # type: ignore[arg-type]
            project_root=project, run_id="r", overlay=project / "o.yaml", calibration_only=True, soft_labels=True,
        )  # fmt: skip
    assert got["read"] == ["d"]  # only the defect_positives scenario was read
    assert got["defect"] == {"synthetic": "D"} and got["soft"] == "SS"
    assert got["kwargs"]["calibration_only"] is True and got["kwargs"]["label_settings"].sources == (
        "synthetic",
    )
    assert got["info"]["calibration_only"] == {
        "fits": ["soft (constructed labels)"],
        "not_run": ["technical", "health", "dedup"],  # `soft` is no longer in the list: it ran
    }


def test_soft_labels_refusals(monkeypatch: pytest.MonkeyPatch, project: Path) -> None:
    args: dict[str, Any] = {"project_root": project, "run_id": "r", "overlay": project / "o.yaml"}
    _soft_world(monkeypatch, {"s": "wrong_folder"})
    with pytest.raises(FitError, match="extends --calibration-only"):
        run_fit(NO_STORE, None, _soft_settings(), ["s"], soft_labels=True, **args)  # type: ignore[arg-type]
    with pytest.raises(FitError, match="needs the profile block fit.label_sources"):
        run_fit(NO_STORE, None, _soft_settings(None), ["s"], calibration_only=True, soft_labels=True, **args)  # type: ignore[arg-type]
    with pytest.raises(
        FitError, match="no `defect_positives` scenario"
    ):  # nothing to fit on: never a silent empty run
        run_fit(NO_STORE, None, _soft_settings(), ["s"], calibration_only=True, soft_labels=True, **args)  # type: ignore[arg-type]
    with pytest.raises(
        FitError, match="no silver or label-source fit"
    ):  # the restriction's own refusals are kept
        run_fit(
            NO_STORE,
            None,
            _soft_settings(),
            ["s"],
            calibration_only=True,
            soft_labels=True,
            silver_run="x",
            **args,
        )  # type: ignore[arg-type]
    with pytest.raises(FitError, match="no silver or label-source fit"):
        run_fit(
            NO_STORE,
            None,
            _soft_settings(),
            ["s"],
            calibration_only=True,
            soft_labels=True,
            benchmark_sources=("b",),
            **args,
        )  # type: ignore[arg-type]
