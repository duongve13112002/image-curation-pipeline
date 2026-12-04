"""`python -m curation.ground_truth keyword-export|keyword-judge|keyword-import ...` (T-022d, decision 182).

`keyword-export --profile P --project-root R --run-id KRUN --scenario SID ... [--plan-only]` picks the gold images of
multi-keyword folders of the finished scenarios (`keyword_review.select_keyword_candidates`) and writes their sheets under
`review/KRUN/`; `--plan-only` prints the selection and writes nothing.

`keyword-judge --run-id KRUN [--plan-only]` gives each sheet to the agent CLIs of `review.agents.providers` (mode
`keyword-judge`; `keyword_judge.run_keyword_judge`). Exit 0 when every sheet is judged by every judge that may judge it, 3 when
some sheet is not run or failed (documented, not a crash), 2 on a refusal, 130 on an interrupt.

`keyword-import --run-id KRUN` reads the judgments back and commits the agent labels
(`keyword_agent_labels.import_keyword_judgments`); the router fit joins them only with `fit --keyword-labels KRUN`."""

from __future__ import annotations

import sys
import threading
from collections.abc import Sequence
from pathlib import Path

from curation.decision.errors import DecisionConfigError
from curation.profile import ProfileError, load_profile, thaw
from curation.review.run import ReviewRunError
from curation.storage import Storage, StorageError, StorageSettings
from curation.storage.keys import validate_component

from .errors import GroundTruthError, SilverError
from .hooks import load_scenario
from .keyword_review import KeywordJudgingSettings, export_keyword_review, select_keyword_candidates

MODE = "keyword-judge"  # protocol-bound: the run mode of docs/execution.md


def run_export_command(
    profile: Path, project_root: Path, run_id: str, scenario_ids: Sequence[str], plan_only: bool
) -> int:
    from curation.review.settings import ReviewSettings

    from .silver_cli import image_reader

    root = project_root.resolve()
    try:
        config = load_profile(profile, project_root=root)
        settings = KeywordJudgingSettings.from_config(config)
        storage = StorageSettings.from_config(config)
        validate_component(run_id, what="run id")
        store = Storage.open_read_only(storage, root) if plan_only else Storage.open(storage, root, run_id)
    except (ProfileError, GroundTruthError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        labels: list[dict[str, object]] = []
        roots: dict[str, str] = {}
        for sid in scenario_ids:
            scenario = load_scenario(store, sid)
            if scenario is None:
                raise SilverError(
                    f"scenario {sid!r} is not built: run `python -m curation.ground_truth build` first"
                )
            if scenario.root is None:
                raise SilverError(
                    f"scenario {sid!r} has no crawl copy to read images from (skipped or manifests output)"
                )
            labels.extend(scenario.labels)
            roots[sid] = scenario.root
        found, counts = select_keyword_candidates(labels, settings)
        print(f"keyword plan: {len(found)} images asked ({counts}), seed {settings.seed}")
        if plan_only:
            return 0
        review = ReviewSettings.from_config(config)
        report = export_keyword_review(store, review, run_id, found, image_reader(store, roots))
    except (ProfileError, GroundTruthError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        if plan_only:
            store.close()
        else:
            store.close(run_id)
    print(
        f"keyword export {run_id}: {len(report.written)} batch file(s), {report.images} image(s) written, "
        f"{report.skipped_in_batch} already in a batch"
    )
    return 0


def run_judge_command(profile: Path, project_root: Path, run_id: str, plan_only: bool) -> int:
    from curation.review.agent_settings import AgentSettings

    from .keyword_judge import keyword_families, min_judges_of, plan_keyword_judge, run_keyword_judge

    root = project_root.resolve()
    try:
        config = load_profile(profile, project_root=root, mode=MODE)
        ags = AgentSettings.from_config(config, root, keyword=True)
        min_judges_of(thaw(config.values), ags)  # refuses judges of too few families before any call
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
            print("\n".join(plan_keyword_judge(store, ags, run_id, families=families)))
            return 0
        report = run_keyword_judge(store, ags, run_id, project_root=root, families=families, cancel=cancel)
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
        f"keyword judge {run_id}: answered {report.answered}, already answered {report.already_answered}, "
        f"not run {report.not_run}, failed {report.failed}; calls {report.calls}, on record {report.spent}"
    )
    for line in (*report.warnings, *report.recovered):
        print(f"  note: {line}")
    return 0 if not report.not_run and not report.failed else 3


def run_import_command(profile: Path, project_root: Path, run_id: str) -> int:
    from curation.review.agent_settings import AgentSettings

    from .keyword_agent_labels import import_keyword_judgments
    from .keyword_judge import keyword_families, min_judges_of

    root = project_root.resolve()
    try:
        config = load_profile(profile, project_root=root, mode=MODE)
        ags = AgentSettings.from_config(config, root, keyword=True)
        minimum = min_judges_of(thaw(config.values), ags)
        families = keyword_families(thaw(config.values))
        store = Storage.open(StorageSettings.from_config(config), root, run_id)
    except (ProfileError, DecisionConfigError, GroundTruthError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        report = import_keyword_judgments(store, run_id, minimum, families)
    except (GroundTruthError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        store.close(run_id)
    print(
        f"keyword import {run_id}: {report.judgments} judgment(s) in {report.judgment_files} file(s) of {report.batches} "
        f"batch(es), judges {report.judges}, min_judges {report.min_judges}; {report.labels} agent label(s) "
        f"{report.labels_by_value}, excluded {report.excluded}"
        + (" (already committed)" if report.resumed else "")
    )
    return 0
