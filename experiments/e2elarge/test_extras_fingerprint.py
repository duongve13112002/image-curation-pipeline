"""T-E2EXFP: the extras key carries the base corpus's gold fingerprint, so a pooled calibration fit accepts it.

TEST-ONLY: a tiny synthetic project; a tiny base build plus tiny extras builds, their keys installed into one data root, and
the fit's own scenario loading (`fit.cal_inputs._scenarios`, `fit.inputs.one_build`, `fit.inputs.content_splits`).
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from curation.fit.cal_inputs import _scenarios
from curation.fit.errors import FitInputError
from curation.fit.inputs import ScenarioRows, content_splits, one_build
from curation.ground_truth import load_scenario
from curation.ground_truth.build import STAGE
from curation.storage import shard_id_for
from experiments.e2elarge.__main__ import _parser
from experiments.e2elarge.build import build_corpus
from experiments.e2elarge.extras import build_extras, rekey_extras
from experiments.e2elarge.extras import spec_from_mapping as extras_spec
from experiments.e2elarge.install import InstallError, _write, install_key_tables, open_store, read_index
from experiments.e2elarge.spec import CorpusSpec, SpecError
from experiments.e2elarge.spec import spec_from_mapping as corpus_spec
from experiments.e2elarge.split import CALIBRATION
from experiments.e2elarge.test_extras import extras_values
from experiments.e2elarge.test_integration import settings_for
from experiments.e2elarge.tiny_corpus import make_project, short_project_root, tiny_values


@pytest.fixture(scope="module")
def project() -> tuple[Path, CorpusSpec]:
    root = short_project_root()
    make_project(root)
    base = corpus_spec(tiny_values(root, gold=False), root)
    build_corpus(base, log=lambda s: None)
    return root, base


def _extras(project: tuple[Path, CorpusSpec], name: str, out: str, base: CorpusSpec | None = None) -> Any:
    root, main_spec = project
    xs = extras_spec(
        extras_values(output_root=out, source={"name": name, "key_kind": "wrong_folder"}),
        root,
        base or main_spec,
    )
    build_extras(xs, log=lambda s: None)
    return xs


def _pooled(store: Any, ids: list[str]) -> None:
    """What `load_cal_inputs` does first with the scenarios: load, one-build check, one split side per content."""
    loaded = _scenarios(store, ids)
    one_build({sid: sc.scenario for sid, sc in loaded.items()})
    # TEST DOUBLE: the S0/S1 `files` rows (a decode pass is not run here) are derived from the key's own file rows
    decoded = {
        sid: [
            {
                "source_id": sid,
                "relative_path": f["relative_path"],
                "status": "ok",
                "content_id": "sha256:" + f["sha256"],
            }
            for f in sc.files
        ]
        for sid, sc in loaded.items()
    }
    content_splits(
        [ScenarioRows(sid, str(sc.scenario["kind"]), sc.labels, decoded[sid]) for sid, sc in loaded.items()]
    )


def _legacy_key(xs: Any, root: Path, settings: Any) -> None:
    """Rewrite the extras build's key as the T-E2EX build wrote it: the fingerprint is the extras spec digest."""
    store = open_store(settings, root, "legacy", data_root=read_index(xs.output_root, CALIBRATION, root)[0])
    try:
        loaded = load_scenario(store, xs.scenario_id)
        state = store.read_state(STAGE, shard_id_for(xs.scenario_id))
        assert loaded is not None and state is not None
        _write(
            store,
            dataclasses.replace(loaded, scenario={**loaded.scenario, "gold_fingerprint": xs.digest}),
            state.stage_hash,
        )
    finally:
        store.close("legacy")


def test_extras_key_carries_the_base_digest_and_pools_with_the_main_scenarios(
    project: tuple[Path, CorpusSpec],
) -> None:
    root, base = project
    xs = _extras(project, "calx", "x")
    cal = settings_for(base, "pool")
    install_key_tables(base.output_root, CALIBRATION, cal, root)
    assert {r["status"] for r in install_key_tables(xs.output_root, CALIBRATION, cal, root)} == {"installed"}
    store = open_store(cal, root, "check")
    try:
        sc = load_scenario(store, xs.scenario_id)
        assert sc is not None
        assert sc.scenario["gold_fingerprint"] == base.digest != xs.digest
        assert sc.scenario["config_hash"] == xs.digest
        state = store.read_state(STAGE, shard_id_for(xs.scenario_id))
        assert state is not None and state.input_digest == base.digest
        _pooled(store, ["web-folders-cal", "mixed-crawl-cal", "root-files-cal", xs.scenario_id])
    finally:
        store.close("check")


def test_a_scenario_of_another_base_build_is_still_refused(project: tuple[Path, CorpusSpec]) -> None:
    root, base = project
    values = tiny_values(root, gold=False)
    values["seed"], values["output_root"] = 99, "o2"
    other = corpus_spec(values, root)
    build_corpus(other, log=lambda s: None)
    foreign = _extras(project, "calz", "xz", other)
    xs = _extras(project, "caly", "xy")
    cal = settings_for(base, "refuse")
    install_key_tables(xs.output_root, CALIBRATION, cal, root)
    install_key_tables(foreign.output_root, CALIBRATION, cal, root)
    store = open_store(cal, root, "check")
    try:
        assert xs.base.digest != foreign.base.digest
        with pytest.raises(FitInputError, match="different ground-truth builds"):
            _pooled(store, [xs.scenario_id, foreign.scenario_id])
    finally:
        store.close("check")


def test_rekey_and_replace_repair_a_legacy_build_without_touching_other_stage_state(
    project: tuple[Path, CorpusSpec],
) -> None:
    root, base = project
    xs = _extras(project, "calr", "xr")
    cal = settings_for(base, "legacy")
    _legacy_key(xs, root, cal)  # the key as the T-E2EX build wrote it
    install_key_tables(base.output_root, CALIBRATION, cal, root)
    install_key_tables(xs.output_root, CALIBRATION, cal, root)
    store = open_store(cal, root, "check")
    try:
        with pytest.raises(FitInputError, match="different ground-truth builds"):
            _pooled(store, ["web-folders-cal", xs.scenario_id])
        with store.shard_writer("other_stage", shard_id_for(xs.scenario_id), "h:1", "d:1") as w:
            w.write_bytes("x.bin", b"1")  # another stage's state for the same source
        before = store.read_state("other_stage", shard_id_for(xs.scenario_id))
    finally:
        store.close("check")
    assert rekey_extras(xs, log=lambda s: None)["gold_fingerprint"] == base.digest
    with pytest.raises(InstallError, match=r"--replace"):  # a changed key is never replaced silently
        install_key_tables(xs.output_root, CALIBRATION, cal, root)
    dry = install_key_tables(xs.output_root, CALIBRATION, cal, root, dry_run=True, replace=True)
    assert [r["status"] for r in dry] == ["would_replace"]
    store = open_store(cal, root, "check")
    try:
        assert load_scenario(store, xs.scenario_id).scenario["gold_fingerprint"] == xs.digest  # type: ignore[union-attr]
    finally:
        store.close("check")
    assert [
        r["status"] for r in install_key_tables(xs.output_root, CALIBRATION, cal, root, replace=True)
    ] == ["replaced"]
    assert [
        r["status"] for r in install_key_tables(xs.output_root, CALIBRATION, cal, root, replace=True)
    ] == ["already_installed"]
    store = open_store(cal, root, "check")
    try:
        _pooled(store, ["web-folders-cal", "mixed-crawl-cal", xs.scenario_id])
        assert store.read_state("other_stage", shard_id_for(xs.scenario_id)) == before
    finally:
        store.close("check")


def test_rekey_refuses_a_missing_other_or_changed_build(project: tuple[Path, CorpusSpec]) -> None:
    root, base = project
    xs = _extras(project, "calq", "xq")
    other = extras_spec(
        extras_values(output_root="xq", seed=8, source={"name": "calq", "key_kind": "wrong_folder"}),
        root,
        base,
    )
    with pytest.raises(SpecError, match="another specification"):
        rekey_extras(other, log=lambda s: None)
    empty = extras_spec(
        extras_values(output_root="xnone", source={"name": "caln", "key_kind": "wrong_folder"}), root, base
    )
    with pytest.raises(SpecError, match="no finished extras build"):
        rekey_extras(empty, log=lambda s: None)
    victim = next(p for p in xs.view.crawl_root.rglob("*") if p.is_file() and p.suffix == ".jpg")
    data = victim.read_bytes()
    victim.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))  # same size, other bytes: only the hash can tell
    with pytest.raises(SpecError, match="missing or changed"):
        rekey_extras(xs, log=lambda s: None)


def test_cli_flags_exist_and_default_to_off() -> None:
    p = _parser()
    a = p.parse_args(
        ["install-key", "--built", "b", "--side", "calibration", "--profile", "p", "--project-root", "."]
    )
    assert a.replace is False
    a = p.parse_args(
        [
            "install-key",
            "--built",
            "b",
            "--side",
            "calibration",
            "--profile",
            "p",
            "--project-root",
            ".",
            "--replace",
        ]
    )
    assert a.replace is True
    assert p.parse_args(["build-extras", "--spec", "s", "--out", "o"]).rekey is False
    assert p.parse_args(["build-extras", "--spec", "s", "--out", "o", "--rekey"]).rekey is True
