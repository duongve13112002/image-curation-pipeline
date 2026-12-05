"""T-DEVPROV Q1 (N7, P8): a profile that declares `fitted.production_use` names its dev-tested values in the S9 report and in the
manifest's schema metadata; a profile without the block gives the same settings hash, report and manifest bytes as before."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from s8_helpers import STAGE_INPUT, settings, world
from s8_helpers import values as decision_values
from s9_helpers import export_values

from curation.decision import DecisionSettings, run_decisions
from curation.decision.run import replay_decisions
from curation.export import ExportConfigError, ExportSettings, read_manifest, run_export
from curation.export.errors import ExportPublishError
from curation.export.settings import PROVENANCE_KEY, PURPOSE_KEY
from stage_helpers import open_store

S8 = settings()
USE: dict[str, Any] = {
    "origin": "dev",
    "production_use": {"source_overlay": "configs/curation.dev.fitted.yaml"},
    "evidence": ["evidence/fit/routerv1-fit-4/fit_evidence.md"],
    "keys": ["router.candidate_p_min"],
}


def _values(fitted: dict[str, Any] | None, **changes: Any) -> dict[str, Any]:
    out: dict[str, Any] = export_values(**changes)
    if fitted is not None:
        out["fitted"] = fitted
    return out


def test_provenance_is_bound_only_when_production_use_is_declared() -> None:
    base = ExportSettings.from_values(_values(None))
    dev_only = ExportSettings.from_values(_values({k: v for k, v in USE.items() if k != "production_use"}))
    declared = ExportSettings.from_values(_values(USE))
    assert base.provenance is None and dev_only.provenance is None and base.stage_hash == dev_only.stage_hash
    assert declared.provenance is not None and declared.stage_hash != base.stage_hash
    assert json.loads(declared.provenance) == {
        "fitted_origin": "dev",
        "production_use": {"source_overlay": "configs/curation.dev.fitted.yaml"},
        "evidence": ["evidence/fit/routerv1-fit-4/fit_evidence.md"],
    }
    other = dict(USE, evidence=["evidence/fit/t022b-A-fit-1/fit_evidence.md"])
    assert ExportSettings.from_values(_values(other)).stage_hash != declared.stage_hash  # a refit rebuilds S9


def _run(
    root: Path, fitted: dict[str, Any] | None, fmt: str, purpose: str | None = None
) -> tuple[dict[str, Any], dict[bytes, bytes], list[str]]:
    store, w = open_store(root), world()
    w.vlm = [dict(r, warnings=[]) for r in w.vlm]
    assert run_decisions(store, S8, w, run_id="r1").status == "done"
    values = _values(fitted, format=fmt)
    if purpose is not None:
        values["purpose"] = purpose
    summary = run_export(
        store, ExportSettings.from_values(values, config_hash=S8.config_hash), S8, w, run_id="r1"
    )
    assert summary.status == "done", summary.text()
    assert summary.latest is not None
    table = read_manifest(root / "data" / summary.latest["manifests"]["a"])
    report = json.loads((root / "data" / summary.latest["report"]).read_bytes())
    return report, dict(table.schema.metadata or {}), table.column_names


def test_the_report_and_the_manifest_metadata_carry_it_and_no_column_changes(root: Path) -> None:
    report, meta, columns = _run(root, USE, "parquet")
    assert report[PROVENANCE_KEY]["fitted_origin"] == "dev"
    assert json.loads(meta[PROVENANCE_KEY.encode()]) == report[PROVENANCE_KEY]
    assert PROVENANCE_KEY not in columns


def test_the_arrow_manifest_carries_it_too(root: Path) -> None:
    report, meta, _ = _run(root, USE, "arrow")
    assert json.loads(meta[PROVENANCE_KEY.encode()]) == report[PROVENANCE_KEY]


def test_without_the_block_the_report_and_manifest_have_no_such_key(root: Path) -> None:
    report, meta, _ = _run(root, None, "parquet")
    assert PROVENANCE_KEY not in report and PROVENANCE_KEY.encode() not in meta


def test_smoke_purpose_is_bound_to_the_manifest_and_report(root: Path) -> None:
    report, meta, _ = _run(root, None, "parquet", purpose="smoke")
    assert report[PURPOSE_KEY] == "smoke"
    assert meta[PURPOSE_KEY.encode()] == b"smoke"
    smoke = _values(None)
    smoke["purpose"] = "smoke"
    production = {**smoke, "purpose": "production"}
    assert ExportSettings.from_values(smoke).stage_hash != ExportSettings.from_values(production).stage_hash


def test_production_export_refuses_smoke_profile_decisions(root: Path) -> None:
    store, inputs = open_store(root), world()
    assert run_decisions(store, S8, inputs, run_id="smoke").status == "done"
    production = _values(None)
    production["purpose"] = "production"
    production_hash = "sha256:" + "a" * 64
    prod_settings = ExportSettings.from_values(production, config_hash=production_hash)
    with pytest.raises(ExportConfigError, match="same profile"):
        run_export(store, prod_settings, S8, inputs, run_id="production")
    different_profile = replace(S8, config_hash=production_hash)
    with pytest.raises(ExportPublishError, match="different profile"):
        run_export(store, prod_settings, different_profile, inputs, run_id="production")


def test_production_export_resumes_decisions_after_budget_only_changes(root: Path) -> None:
    import hashlib

    from curation.profile.config import canonical_bytes, hashed_values

    def digest(probe_budget: int, decision_budget: int) -> str:
        values = {
            "concepts": {"probe": {"enabled": True, "population_cache_max_bytes": probe_budget}},
            "decision": {"run": {"cluster_index_max_bytes": decision_budget}},
        }
        return "sha256:" + hashlib.sha256(canonical_bytes(hashed_values(values))).hexdigest()

    before, after = digest(1000, 2000), digest(1001, 2001)
    store, inputs = open_store(root), world()
    inputs.vlm = [dict(row, warnings=[]) for row in inputs.vlm]
    assert run_decisions(store, replace(S8, config_hash=before), inputs, run_id="old").status == "done"
    production = _values(None)
    production["purpose"] = "production"
    settings = ExportSettings.from_values(production, config_hash=after)
    assert run_export(store, settings, replace(S8, config_hash=after), inputs, run_id="new").status == "done"


def test_production_export_refuses_mixed_profile_rows_in_one_shard(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, inputs = open_store(root), world()
    inputs.vlm = [dict(row, warnings=[]) for row in inputs.vlm]
    assert run_decisions(store, S8, inputs, run_id="smoke").status == "done"
    original = store.read_table

    def mixed(state: Any, key: str) -> pa.Table:
        table = original(state, key)
        if key.endswith("decisions.parquet"):
            foreign = table.slice(0, 1).set_column(
                table.schema.get_field_index("config_hash"),
                table.schema.field("config_hash"),
                pa.array(["sha256:" + "f" * 64]),
            )
            table = pa.concat_tables([table, foreign])
        return table

    monkeypatch.setattr(store, "read_table", mixed)
    production = _values(None)
    production["purpose"] = "production"
    settings = ExportSettings.from_values(production, config_hash=S8.config_hash)
    with pytest.raises(ExportPublishError, match="different profile"):
        run_export(store, settings, S8, inputs, run_id="production")


def test_export_refuses_missing_purpose(root: Path) -> None:
    values = _values(None)
    del values["purpose"]
    with pytest.raises(ExportConfigError, match="effective profile purpose"):
        run_export(open_store(root), ExportSettings.from_values(values), S8, world(), run_id="r1")


def test_production_decision_identity_ignores_profile_hash() -> None:
    production = {**decision_values(), "purpose": "production"}
    first = DecisionSettings.from_values(production, config_hash="sha256:first", stage_input=STAGE_INPUT)
    second = DecisionSettings.from_values(production, config_hash="sha256:second", stage_input=STAGE_INPUT)
    assert first.stage_hash == second.stage_hash
    smoke = DecisionSettings.from_values(
        {**production, "purpose": "smoke"}, config_hash="sha256:first", stage_input=STAGE_INPUT
    )
    assert first.stage_hash != smoke.stage_hash


def test_decision_rows_match_with_serial_and_parallel_workers() -> None:
    inputs = world()
    serial = replay_decisions(replace(S8, workers=1), inputs, {"base": None})["base"]
    parallel = replay_decisions(replace(S8, workers=2), inputs, {"base": None})["base"]

    def encoded(table: pa.Table) -> bytes:
        sink = pa.BufferOutputStream()
        with pa.ipc.new_stream(sink, table.schema) as writer:
            writer.write_table(table)
        return sink.getvalue().to_pybytes()

    assert encoded(serial) == encoded(parallel)
