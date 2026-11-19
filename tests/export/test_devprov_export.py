"""T-DEVPROV Q1 (N7, P8): a profile that declares `fitted.production_use` names its dev-tested values in the S9 report and in the
manifest's schema metadata; a profile without the block gives the same settings hash, report and manifest bytes as before."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from s8_helpers import settings, world
from s9_helpers import export_values

from curation.decision import run_decisions
from curation.export import ExportSettings, read_manifest, run_export
from curation.export.settings import PROVENANCE_KEY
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
    root: Path, fitted: dict[str, Any] | None, fmt: str
) -> tuple[dict[str, Any], dict[bytes, bytes], list[str]]:
    store, w = open_store(root), world()
    w.vlm = [dict(r, warnings=[]) for r in w.vlm]
    assert run_decisions(store, S8, w, run_id="r1").status == "done"
    values = _values(fitted, format=fmt)
    summary = run_export(store, ExportSettings.from_values(values), S8, w, run_id="r1")
    assert summary.status == "done", summary.text()
    ext = "parquet" if fmt == "parquet" else "arrow"
    table = read_manifest(root / "data" / f"exports/r1/a/manifest.{ext}")
    report = json.loads((root / "data" / "exports/r1/report.json").read_bytes())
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
