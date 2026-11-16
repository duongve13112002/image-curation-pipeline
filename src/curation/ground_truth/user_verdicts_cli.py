"""`python -m curation.ground_truth user-verdicts-import --profile P --project-root R --run-id RID --scenario SID ... --from FILE`
(T-LABELFIX, decisions 270-272, 277).

Reads the user's verdict file (Markdown tables, `user_verdicts.py`), resolves every path against the committed S0 `files` and
`labels_gt` of the named finished scenarios (read only) and commits the table named by the profile's `fit.user_verdicts.file`
under the data root. Exit 0 on success, 2 on a refusal (a profile without that file name, an unreadable or unresolvable row)."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

from curation.profile import ProfileError, load_profile, thaw
from curation.storage import Storage, StorageError, StorageSettings

from .errors import GroundTruthError
from .user_verdicts import compare_of, import_user_verdicts, separator_of


def run_import_command(
    profile: Path, project_root: Path, run_id: str, scenario_ids: Sequence[str], source: Path
) -> int:
    from curation.fit.cal_inputs import _scenarios
    from curation.fit.errors import FitError
    from curation.fit.inputs import _read_files

    root = project_root.resolve()
    try:
        config = load_profile(profile, project_root=root)
        values = thaw(config.values)
        block = values.get("fit", {}).get("user_verdicts")
        name = block.get("file") if isinstance(block, dict) else None
        if not isinstance(name, str):
            raise GroundTruthError("the profile names no fit.user_verdicts.file: there is no table to write")
        compare = compare_of(values)
        separator = separator_of(values)
        text = source.read_text(encoding="utf-8")
        store = Storage.open(StorageSettings.from_config(config), root, run_id)
    except (ProfileError, GroundTruthError, StorageError, OSError, UnicodeError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        loaded = _scenarios(store, list(scenario_ids))
        files = {sid: _read_files(store, sid) for sid in loaded}
        labels = {sid: loaded[sid].labels for sid in loaded}
        report = import_user_verdicts(store, name, text, files, labels, compare, separator)
    except (GroundTruthError, FitError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        store.close(run_id)
    print(
        f"user verdicts {report.name}: {report.rows} row(s) {report.by_verdict}, origins {report.by_origin}, "
        f"digest {report.digest}" + (" (already committed)" if report.resumed else "")
    )
    return 0
