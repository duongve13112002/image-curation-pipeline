"""The external-validation run (T-CANDEXT): load the committed stage tables of the external scenarios, apply the frozen head,
write the evidence. One resumable shard of the stage `fit` (R-031), keyed like the router shard, plus the frozen calibrator's
SHA-256, so another artifact never resumes. It writes `<evidence_root>/<run_id>/` and `<report_root>/<run_id>/` and **never
the overlay or a calibrator artifact**: the gold overlay is changed only by `combine.py`.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from curation.storage import Storage

from .cal_inputs import load_cal_inputs
from .cal_settings import CalSettings
from .cv_settings import CvSettings
from .errors import FitConfigError
from .evidence import report_dir, write_report
from .external import ExternalSettings, fit_external, load_frozen
from .result import FitResult
from .run import _experiment
from .settings import FitSettings

NO_OVERLAY = "none: the external validation never writes the overlay (combine_cuts does, decision 256)"


@dataclass(frozen=True)
class ExternalReport:
    result: FitResult
    resumed: bool
    report_files: tuple[Path, ...]


def run_external(
    store: Storage,
    config: Any,
    settings: FitSettings,
    scenario_ids: list[str],
    *,
    project_root: Path,
    run_id: str,
) -> ExternalReport:
    cv = CvSettings.from_config(config)
    if not cv.by_folds or cv.replicated_rows != "once":
        raise FitConfigError(
            "the external fit needs fit.confirm_scope: folds and fit.replicated_rows: once in the profile"
        )
    external = ExternalSettings.from_config(config)
    cal = CalSettings.from_config(config, router=True, vlm=False, held=None)
    data = load_cal_inputs(store, config, project_root, scenario_ids, cal, router=True, vlm=False)
    assert data.pairs is not None
    info = dict(data.info)
    frozen = load_frozen(store, cal, external.calibrator, str(info["embedding_model_id"]))
    info["confirm_scope"] = {
        "scope": cv.scope,
        "folds": cv.folds,
        "min_confirming_folds": cv.min_confirming_folds,
        "seed": cv.seed,
    }
    info["external_validation"] = {
        "calibrator": external.calibrator,
        "sha256": frozen.sha256,
        "fit_id": frozen.fit_id,
    }
    pairs, folders = data.pairs, data.folders
    digest = {
        "pairs": [asdict(p) for p in pairs],
        "model": info.get("embedding_model_id"),
    }
    view = {**cal.view(), **cv.view(), **external.view(), "calibrator_sha256": frozen.sha256}
    results, resumed = _experiment(
        store,
        view,
        "external",
        digest,
        lambda: [fit_external(cal, pairs, info, cv, frozen, external.calibrator, folders)],
        info,
    )
    evidence = report_dir(project_root, settings.evidence_root, run_id)
    bulk = report_dir(project_root, settings.report_root, run_id)
    files = write_report(
        evidence,
        bulk,
        results,
        run_id=run_id,
        config_hash=config.config_hash(),
        settings=settings,
        info=info,
        overlay=NO_OVERLAY,
        bulk=bulk.relative_to(project_root.resolve()).as_posix(),
    )
    return ExternalReport(results[0], resumed, tuple(files))
