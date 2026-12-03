"""Commands for cross-concept review."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from curation.decision.errors import DecisionConfigError
from curation.fit.errors import FitError
from curation.profile import ProfileError, load_profile, thaw
from curation.review.agent_settings import AgentSettings
from curation.review.run import ReviewRunError
from curation.review.settings import ReviewSettings
from curation.storage import Storage, StorageError, StorageSettings
from curation.storage.keys import validate_component

from .concept_pairs import questions_and_membership, validate_against_build
from .concept_review import export_pairs, import_pairs, run_pair_judge
from .errors import GroundTruthError
from .hooks import load_scenario
from .keyword_judge import keyword_families, min_judges_of
from .pins import pin_path
from .silver_cli import image_reader


def run_command(command: str, profile: Path, root: Path, run_id: str, **options: Any) -> int:
    root = root.resolve()
    store = None
    try:
        config = load_profile(
            profile, project_root=root, mode="keyword-judge" if command != "pair-export" else None
        )
        storage = StorageSettings.from_config(config)
        validate_component(run_id, what="run id")
        plan_only = options.get("plan_only", False) and command != "pair-import"
        store = Storage.open_read_only(storage, root) if plan_only else Storage.open(storage, root, run_id)
        if command == "pair-export":
            scenarios = options["scenarios"]
            table = pq.read_table(pin_path(root, options["pairs"]))
            rows = validate_against_build(table, store, config, scenarios)
            seed = config.get("ground_truth.seed")
            groups = questions_and_membership(rows, seed)
            print(f"pair plan: {len(rows)} pairs, {len(groups)} images")
            if not options["plan_only"]:
                roots = {}
                for sid in scenarios:
                    scenario = load_scenario(store, sid)
                    if scenario is None or scenario.root is None:
                        raise ValueError(f"scenario {sid!r} has no crawl")
                    roots[sid] = scenario.root
                print(
                    export_pairs(
                        store,
                        ReviewSettings.from_config(config),
                        run_id,
                        rows,
                        seed,
                        image_reader(store, roots),
                    )
                )
        else:
            agents = AgentSettings.from_config(config, root, keyword=True)
            values = thaw(config.values)
            minimum = min_judges_of(values, agents)
            families = keyword_families(values)
            if minimum < 2:
                raise ValueError("concept review needs at least two judge families")
            if command == "pair-import":
                print(import_pairs(store, run_id, families, minimum))
            elif options["plan_only"]:
                from curation.review.export import numbered, review_prefix

                from .concept_review import PAIR_BATCH_FILE

                print(
                    f"pair judge plan: {len(numbered(store, review_prefix(run_id), PAIR_BATCH_FILE))} sheets"
                )
            else:
                report = run_pair_judge(store, agents, run_id, root, families)
                print(report)
                return 0 if not report.not_run and not report.failed else 3
        return 0
    except KeyboardInterrupt:
        print("interrupted: pair judge stopped", file=sys.stderr)
        return 130
    except (
        ValueError,
        OSError,
        RuntimeError,
        ProfileError,
        StorageError,
        GroundTruthError,
        FitError,
        DecisionConfigError,
        ReviewRunError,
    ) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        if store is not None:
            if plan_only:
                store.close()
            else:
                store.close(run_id)
