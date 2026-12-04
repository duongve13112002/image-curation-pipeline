"""`python -m curation.ground_truth silver-judge|silver-import --profile P --project-root R --run-id SILVER_RUN` (T-022c).

`silver-judge [--plan-only]` gives each silver disagreement sheet of the run to the agent CLIs of `review.agents.providers`
(mode `silver-judge`; `silver_judge.run_silver_judge`) and prints what was answered, what is not run and what failed.
`--plan-only` reads the sheets and the call records and starts nothing. Exit 0 when every sheet is judged by every judge that
may judge it, 3 when some sheet is not run or failed (documented, not a crash), 2 on a refusal.

`silver-import` reads the judgments back and commits the agent labels (`silver_agent_labels.import_silver_judgments`); the soft
fits join them only with `fit --silver-agent-labels`. Exit 0, or 2 on a refusal."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

from curation.decision.errors import DecisionConfigError
from curation.profile import ProfileError, load_profile, thaw
from curation.review.run import ReviewRunError
from curation.storage import Storage, StorageError, StorageSettings
from curation.storage.keys import validate_component

from .errors import GroundTruthError
from .silver import read_silver

MODE = "silver-judge"  # protocol-bound: the run mode of docs/execution.md


def run_judge_command(profile: Path, project_root: Path, run_id: str, plan_only: bool) -> int:
    from curation.review.agent_settings import AgentSettings

    from .keyword_judge import keyword_families
    from .silver_judge import plan_silver_judge, run_silver_judge

    root = project_root.resolve()
    try:
        config = load_profile(profile, project_root=root, mode=MODE)
        ags = AgentSettings.from_config(config, root, silver=True)
        families = keyword_families(thaw(config.values))
        storage = StorageSettings.from_config(config)
        validate_component(run_id, what="run id")
        store = Storage.open_read_only(storage, root) if plan_only else Storage.open(storage, root, run_id)
    except (ProfileError, DecisionConfigError, GroundTruthError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    cancel = threading.Event()
    try:
        if plan_only:
            print("\n".join(plan_silver_judge(store, ags, run_id, families=families)))
            return 0
        report = run_silver_judge(store, ags, run_id, project_root=root, cancel=cancel, families=families)
    except KeyboardInterrupt:
        cancel.set()  # the runner stops every child it started before the interrupt leaves it
        print("interrupted: every child call was stopped; the next run resumes", file=sys.stderr)
        return 130
    except (ReviewRunError, GroundTruthError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        if plan_only:
            store.close()
        else:
            store.close(run_id)
    print(
        f"silver judge {run_id}: answered {report.answered}, already answered {report.already_answered}, "
        f"not run {report.not_run}, failed {report.failed}; calls {report.calls}, on record {report.spent}"
    )
    for line in (*report.warnings, *report.recovered):
        print(f"  note: {line}")
    return 0 if not report.not_run and not report.failed else 3


def run_import_command(profile: Path, project_root: Path, run_id: str) -> int:
    from .keyword_judge import keyword_families
    from .silver_agent_labels import import_silver_judgments

    root = project_root.resolve()
    try:
        config = load_profile(profile, project_root=root, mode=MODE)
        families = keyword_families(thaw(config.values))
        store = Storage.open(StorageSettings.from_config(config), root, run_id)
    except (ProfileError, DecisionConfigError, GroundTruthError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        tables = read_silver(store, run_id)
        report = import_silver_judgments(store, run_id, tables.review_items, families)
    except (GroundTruthError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        store.close(run_id)
    print(
        f"silver import {run_id}: {report.judgments} judgment(s) in {report.judgment_files} file(s) of {report.batches} "
        f"batch(es), judges {report.judges}; {report.labels} agent label(s), excluded {report.excluded}"
        + (" (already committed)" if report.resumed else "")
    )
    return 0
