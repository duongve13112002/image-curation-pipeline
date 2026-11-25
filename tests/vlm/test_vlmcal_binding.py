"""T-VLMCAL (decision 513): the S7 calibration file is bound by the profile (`vlm.stage.calibration_use` and the
canonical-body digest `vlm.stage.calibration_sha256`), the fit adopts name, digest and `adjudicate` together, S8 refuses
chunks of another binding, and the fit refuses colliding artifact names. S7 runs against the loopback TEST DOUBLE
(`doubles.Double`); the calibration files are identity DOUBLES (`s7s_calibration_doc`). A double is never live evidence."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st
from s7s_helpers import (
    CAL_NAME,
    OK,
    RAW,
    S7Inputs,
    calls,
    s7s_bind,
    s7s_calibration_doc,
    s7s_config,
    s7s_write_calibration,
    settings_for,
    uncertain,
)

from curation.fit.artifacts import bind_artifact_values, check_names, finalize, planned_artifact_hashes
from curation.fit.errors import FitError
from curation.fit.overlay import Previous, merge
from curation.fit.owned import VLM_ARTIFACT_KEY
from curation.fit.result import FITTED, FitResult
from curation.profile.reads import refusals
from curation.profile.sentinels import Sentinel
from curation.router.artifact import body_sha256, canonical
from curation.storage import Storage
from curation.storage.base import write_bytes
from curation.vlm import VlmConfigError
from curation.vlm.chunk_sets import chunk_shard_id
from curation.vlm.stage import run_adjudication
from curation.vlm.stage_calibration import (
    COLLECT_FIT_ID,
    DIGEST_PATTERN,
    VLM_DIGEST_KEY,
    VLM_USE_KEY,
    CalibrationError,
    VlmBinding,
    use_digest,
)
from curation.vlm.stage_settings import StageSettings, vlm_binding_of
from curation.vlm.stage_tables import STAGE
from doubles import Double

CUT = "decision.vlm_present_p_min"
SHA_A, SHA_B = "sha256:" + "a" * 64, "sha256:" + "b" * 64


def _collect_doc(s: StageSettings) -> dict[str, Any]:
    doc = s7s_calibration_doc(s)
    doc["identity"]["fit_id"] = COLLECT_FIT_ID
    doc["sha256"] = body_sha256(doc)
    return doc


def _collect_parent(root: Path, d: Double) -> StageSettings:
    """The collection profile: `collect`, the identity file, the digest still `fit_from_gt`."""
    cfg = s7s_config(root, urls={"main": d.url}, over={VLM_USE_KEY: "collect"})
    cfg.set(VLM_DIGEST_KEY, Sentinel("fit_from_gt"))
    return StageSettings.from_config(cfg, root)


# ---- T1: the round trip from a collection parent through the fit's adopted values ----------------------------------------
def test_vlmcal_fit_adopts_name_digest_and_use_and_s7_adjudicates_from_a_collection_parent(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    parent = _collect_parent(root, d)
    assert parent.binding == VlmBinding("collect", None)
    fitted = s7s_calibration_doc(parent)
    fitted_name = "vlm_fitted.json"
    body = {k: v for k, v in fitted.items() if k != "sha256"}
    result = FitResult(
        "vlm.calibration",
        FITTED,
        "test",
        values={VLM_ARTIFACT_KEY: fitted_name},
        artifacts={fitted_name: body},
    )
    planned = planned_artifact_hashes([result], "fit-run-1", "evidence/fit/fit-run-1/fit_evidence.md")
    (bound,) = bind_artifact_values([result], planned)
    assert dict(bound.values) == {
        VLM_ARTIFACT_KEY: fitted_name,
        VLM_DIGEST_KEY: planned[fitted_name],
        VLM_USE_KEY: "adjudicate",
    }
    # the bytes `write_artifacts` writes (`finalize` + `canonical`), so the digest is the file's own `sha256` member
    final = finalize(body, "fit-run-1", "evidence/fit/fit-run-1/fit_evidence.md")
    assert final["sha256"] == planned[fitted_name]
    write_bytes(posix_store.backend, fitted_name, canonical(final))
    s7s_write_calibration(posix_store, _collect_doc(parent))
    cfg = s7s_config(root, urls={"main": d.url}, over=dict(bound.values))
    child = StageSettings.from_config(cfg, root)
    run_adjudication(posix_store, child, S7Inputs(uncertain(2)))
    rows = calls(posix_store)
    assert rows and all(r["status"] == "ok" and r["p_present"] == pytest.approx(RAW) for r in rows)


# ---- T2: an adjudicating profile without the overlay -------------------------------------------------------------------------
def test_vlmcal_adjudicate_without_the_fit_digest_is_refused_at_load_and_in_s7(root: Path) -> None:
    values: dict[str, Any] = {
        "vlm": {"stage": {"calibration_use": "adjudicate", "calibration_sha256": Sentinel("fit_from_gt")}}
    }
    assert [r.path for r in refusals(values, "route")] == [VLM_DIGEST_KEY]
    values["vlm"]["stage"]["calibration_use"] = "collect"
    assert refusals(values, "route") == []  # a collection run consumes no probability
    assert [r.path for r in refusals(values, "decide")] == [VLM_DIGEST_KEY]
    cfg = s7s_config(root)
    cfg.set(VLM_DIGEST_KEY, Sentinel("fit_from_gt"))
    with pytest.raises(VlmConfigError, match="calibration_sha256"):
        StageSettings.from_config(cfg, root)
    with pytest.raises(VlmConfigError, match="calibration_use"):
        StageSettings.from_config(s7s_config(root).delete(VLM_USE_KEY), root)


# ---- T3 / T9: the collection file under each use -----------------------------------------------------------------------------
def test_vlmcal_collect_file_is_refused_under_adjudicate_and_gives_collect_rows_under_collect(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d, calibrate=False)
    doc = _collect_doc(s)
    s7s_write_calibration(posix_store, doc)
    with pytest.raises(CalibrationError, match="collection identity map"):
        run_adjudication(posix_store, s7s_bind(s, doc), S7Inputs(uncertain(1)))
    assert d.count == 0
    collect = _collect_parent(root, d)
    run_adjudication(posix_store, collect, S7Inputs(uncertain(2)))
    rows = calls(posix_store)
    assert rows and all(
        (r["status"], r["reason"], r["p_present"]) == ("unadjudicated", "CALIBRATION_COLLECT", None)
        for r in rows
    )
    assert all(r["raw_p_present"] == pytest.approx(RAW) for r in rows)
    # a fitted map under `collect` is refused too: the use names which kind of file the run reads
    s7s_write_calibration(posix_store, s7s_calibration_doc(s))
    with pytest.raises(CalibrationError, match="is a fitted map"):
        run_adjudication(posix_store, collect, S7Inputs(uncertain(1)))


# ---- T4: a valid fitted file of another fit -----------------------------------------------------------------------------------
def test_vlmcal_a_fitted_file_with_another_digest_is_refused_naming_the_key_and_fit_id(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d)  # bound to the default double
    other = s7s_calibration_doc(s)
    other["identity"]["fit_id"] = "fit-other"
    other["sha256"] = body_sha256(other)
    s7s_write_calibration(posix_store, other)
    with pytest.raises(
        CalibrationError, match=r"calibration_sha256 expects .*fit_id 'fit-other'|fit_id 'fit-other'.*expects"
    ):
        run_adjudication(posix_store, s, S7Inputs(uncertain(1)))
    assert d.count == 0


# ---- T7: every allowed answer mode needs its entry under adjudicate (F5) --------------------------------------------------------
def test_vlmcal_probe_backend_with_one_mode_map_is_refused_under_adjudicate(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d, calibrate=False, over={"vlm.backends.main.logprobs": "probe"})
    doc = s7s_calibration_doc(s, modes=("score_first_token",))
    s7s_write_calibration(posix_store, doc)
    with pytest.raises(CalibrationError, match="structured_answer"):
        run_adjudication(posix_store, s7s_bind(s, doc), S7Inputs(uncertain(1)))
    assert d.count == 0


# ---- T5: a held cut whose record cites another digest (F3) ---------------------------------------------------------------------
def _previous(cited: str) -> Previous:
    rel = "evidence/fit/old/fit_evidence.md"
    values = {CUT: 0.9, VLM_ARTIFACT_KEY: "renamed.json", VLM_DIGEST_KEY: SHA_A}
    return Previous(
        values=values,
        source=dict.fromkeys(values, rel),
        owner=dict.fromkeys(values, "vlm.present"),
        scope=dict.fromkeys([rel], None),
        hashes={rel: {"renamed.json": cited}},
    )


def test_vlmcal_a_held_vlm_cut_is_released_when_its_record_cites_another_digest() -> None:
    kept = merge(_previous(SHA_A), [], [], None)
    assert kept.values[CUT] == 0.9 and CUT not in kept.released
    moved = merge(_previous(SHA_B), [], [], None)
    assert CUT not in moved.values and "calibration_sha256" in moved.released[CUT]


# ---- T6: S8 reads only chunks of the profile's binding (F4) --------------------------------------------------------------------
def test_vlmcal_s8_refuses_a_chunk_of_another_binding_and_decide_refuses_collect(
    root: Path, posix_store: Storage
) -> None:
    from curation.cli.compose import decision_inputs
    from curation.decision import DecisionInputError, StorageDecisionInputs

    parts = {"calibration": SHA_B, "calibration_use": use_digest("collect")}
    with posix_store.shard_writer(
        STAGE, chunk_shard_id(None, 0), "sha256:" + "1" * 64, "sha256:" + "2" * 64, parts
    ):
        pass

    def reader(binding: VlmBinding) -> Any:
        return StorageDecisionInputs(
            posix_store, ["dataset"], cast(Any, None), chunk_set=None, rep_stage_hash="x", vlm_binding=binding
        )

    with pytest.raises(DecisionInputError, match="written with calibration"):
        reader(VlmBinding("adjudicate", SHA_B))._chunk_states()
    with posix_store.shard_writer(
        STAGE,
        chunk_shard_id(None, 0),
        "sha256:" + "3" * 64,
        "sha256:" + "2" * 64,
        {"calibration": SHA_B, "calibration_use": use_digest("adjudicate")},
    ):
        pass
    assert len(reader(VlmBinding("adjudicate", SHA_B))._chunk_states()) == 1
    cfg = s7s_config(root, over={VLM_USE_KEY: "collect"})
    cfg.set(VLM_DIGEST_KEY, Sentinel("fit_from_gt"))
    with pytest.raises(DecisionInputError, match="'collect'"):
        decision_inputs(posix_store, cfg, None, None)


# ---- T8: colliding artifact names (F6) -----------------------------------------------------------------------------------------
def test_vlmcal_colliding_artifact_names_are_refused_before_any_write() -> None:
    def res(name: str, file: str) -> FitResult:
        return FitResult(name, FITTED, "t", values={"k." + name: file}, artifacts={file: {"schema": "x"}})

    s = cast(Any, SimpleNamespace(vlm_collection_artifact="vlm_collect.json"))
    check_names([res("a", "one.json"), res("b", "two.json")], s)
    with pytest.raises(FitError, match="written by both"):
        check_names([res("a", "one.json"), res("b", "one.json")], s)
    with pytest.raises(FitError, match="collection"):
        check_names([res("router", "vlm_collect.json")], s)


# ---- T10: the digest validator (Hypothesis, `ci` profile) ---------------------------------------------------------------------
@given(st.one_of(st.text(max_size=80), st.from_regex(DIGEST_PATTERN, fullmatch=True), st.integers()))
def test_vlmcal_digest_validator_accepts_exactly_the_body_sha_form(value: Any) -> None:
    cfg = SimpleNamespace(get=lambda path: {VLM_USE_KEY: "adjudicate", VLM_DIGEST_KEY: value}[path])
    ok = isinstance(value, str) and re.fullmatch(DIGEST_PATTERN, value) is not None
    if ok:
        assert vlm_binding_of(cfg) == VlmBinding("adjudicate", value)
    else:
        with pytest.raises(VlmConfigError):
            vlm_binding_of(cfg)


def test_vlmcal_calibration_use_enters_the_stage_hash(root: Path) -> None:
    from curation.vlm.stage import stage_hash
    from curation.vlm.stage_calibration import parse_calibration

    s = StageSettings.from_config(s7s_config(root), root)
    cal = parse_calibration(s7s_calibration_doc(s))
    other = dataclasses.replace(s, binding=VlmBinding("collect", None))
    assert stage_hash(s, cal) != stage_hash(other, cal)
    assert CAL_NAME == s.calibration_artifact
