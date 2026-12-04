"""`python -m curation.ground_truth vlm-exclusions-import --profile P --project-root R --run-id RID --scenario SID ...
--from CSV --evidence FILE ...` (T-KWREFIT, decisions 552, 561).

Reads the exclusion CSV (`vlm_label_exclusions.py`), resolves every path against the committed S0 `files` of the named finished
scenarios (read only), hashes each evidence file (the judge files behind the rows) and commits the table named by the profile's
`fit.vlm_label_exclusions.file` under the data root. Exit 0 on success, 2 on a refusal."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

from curation.decision.errors import DecisionConfigError
from curation.profile import ProfileError, load_profile, thaw
from curation.storage import Storage, StorageError, StorageSettings

from .errors import GroundTruthError
from .keyword_judge import keyword_families
from .user_verdicts import compare_of, separator_of
from .vlm_label_exclusions import import_exclusions, load_judge_evidence


def run_exclusions_import(
    profile: Path,
    project_root: Path,
    run_id: str,
    scenario_ids: Sequence[str],
    source: Path,
    evidence: Sequence[Path],
) -> int:
    from curation.fit.cal_inputs import _scenarios
    from curation.fit.errors import FitError
    from curation.fit.inputs import _read_files

    root = project_root.resolve()
    try:
        config = load_profile(profile, project_root=root)
        values = thaw(config.values)
        block = values.get("fit", {}).get("vlm_label_exclusions")
        name = block.get("file") if isinstance(block, dict) else None
        if not isinstance(name, str):
            raise GroundTruthError(
                "the profile names no fit.vlm_label_exclusions.file: there is no table to write"
            )
        compare = compare_of(values)
        separator = separator_of(values)
        raw_families = values.get("ground_truth", {}).get("silver", {}).get("families")
        if not isinstance(raw_families, dict):
            raise GroundTruthError("ground_truth.silver.families must be a model-to-family mapping")
        families = keyword_families(values)
        text = source.read_text(encoding="utf-8")
        loaded_evidence = [load_judge_evidence(p, families=families) for p in evidence]
        store = Storage.open(StorageSettings.from_config(config), root, run_id)
    except (ProfileError, GroundTruthError, DecisionConfigError, StorageError, OSError, UnicodeError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        loaded = _scenarios(store, list(scenario_ids))
        files = {sid: _read_files(store, sid) for sid in loaded}
        report = import_exclusions(store, name, text, files, compare, separator, loaded_evidence)
    except (GroundTruthError, FitError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        store.close(run_id)
    print(
        f"vlm label exclusions {report.name}: {report.rows} row(s) {report.by_kind}, evidence "
        f"{[f'{e.file} ({e.family}) {e.sha256}' for e in loaded_evidence]}, digest {report.digest}"
        + (" (already committed)" if report.resumed else "")
    )
    return 0
