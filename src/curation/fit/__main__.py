"""`python -m curation.fit --profile P --project-root R --run-id ID --overlay O --scenario ID [--scenario ID ...]`.

Fits finished scored ground-truth scenarios and writes evidence and fitted values to the named overlay. A smoke run
uses dev provenance. A production run requires an independently ingested production baseline, matching production
profile and overlay, and revalidates its source evidence before writing. Unsupported production inputs are refused.
Exit code 0 means the run finished, 2 means refusal and 3 means the fit pool timed out.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from curation.ground_truth.errors import GroundTruthError
from curation.profile import ProfileError, load_profile
from curation.profile.paths import against_cwd
from curation.storage import Storage, StorageError, StorageSettings

from .errors import FitError
from .run import run_fit
from .settings import FitSettings


def _smoke(config: object, what: str) -> None:
    purpose = config.get("purpose")  # type: ignore[attr-defined]
    if purpose != "smoke":
        raise FitError(f"{what} has purpose {purpose!r}: a smoke fit requires a smoke profile and overlay")


def main(argv: list[str] | None = None) -> int:
    args_in = sys.argv[1:] if argv is None else argv
    if args_in and args_in[0] == "collect-artifact":  # T-022b: the identity-map file of a VLM collection run
        from .collect import main as collect_main

        return collect_main(args_in[1:])
    if args_in and args_in[0] in (
        "external",
        "combine",
    ):  # T-CANDEXT: the external fit and decision 256's combination
        return _external_main(args_in[0], args_in[1:])
    parser = argparse.ArgumentParser(prog="python -m curation.fit", description=__doc__)
    parser.add_argument(
        "--profile", required=True, type=Path, help="profile of the score run (extends allowed)"
    )
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--run-id", required=True, help="one path component naming this run in the registry")
    parser.add_argument("--overlay", required=True, type=Path, help="the dev-fitted profile file to update")
    parser.add_argument("--scenario", required=True, action="append", dest="scenarios", help="a scenario id")
    parser.add_argument(
        "--silver-run",
        default=None,
        help="id of a finished, accepted silver run (python -m curation.ground_truth silver): adds the blur, "
        "compression, watermark and NSFW fits; without it those values are not fitted this run, and the overlay keeps "
        "the ones an earlier run fitted (T-FITMERGE)",
    )
    parser.add_argument(
        "--silver-agent-labels",
        action="store_true",
        help="with --silver-run: also join the agent labels of its disagreeing fields (python -m curation.ground_truth "
        "silver-import); never joined unless asked, and a field a judge was unsure of stays excluded",
    )
    parser.add_argument(
        "--router",
        action="store_true",
        help="fit the S6 calibrator and band limits (T-022b) from the S3 tables of the scenarios (gold and construction "
        "labels); needs router.precision_target in the profile",
    )
    parser.add_argument(
        "--calibration-only",
        "--router-only",  # the earlier spelling, same flag
        dest="calibration_only",
        action="store_true",
        help="with --router and/or --vlm-calls: run those calibration fits alone (no technical, health, dedup or "
        "silver fit, and none of their inputs read or checked); needed when fit.confirm_scope is folds and the "
        "scenarios would also feed the health or dedup fits (T-FITCV), and on a calibration key whose dev/test split is "
        "by item (a folder may then hold both sides, which the health fit refuses); no --silver-run or "
        "--benchmark-source",
    )
    parser.add_argument(
        "--soft-labels",
        action="store_true",
        dest="soft_labels",
        help="with --calibration-only: also run the blur, compression and watermark fits on the constructed labels of the "
        "`defect_positives` scenarios among --scenario (fit.label_sources must list `synthetic`); the technical, health "
        "and dedup fits stay out, and no silver or benchmark source is read",
    )
    parser.add_argument(
        "--keyword-labels",
        default=None,
        metavar="KEYWORD_RUN",
        help="with --router: join the agent keyword-visibility labels of a keyword run (python -m curation.ground_truth "
        "keyword-import) into the keyword head's rows (T-022d); never joined unless asked",
    )
    parser.add_argument(
        "--vlm-calls",
        action="store_true",
        help="fit the S7 calibration, vlm.keyword_verification and decision.vlm_* limits (T-022b) from the committed raw "
        "answers of a collection run (see `collect-artifact`); needs fit.vlm_precision_min in the profile",
    )
    parser.add_argument(
        "--concept-labels", metavar="CONCEPT_RUN", help="join imported concept-pair verdicts with --router"
    )
    parser.add_argument(
        "--benchmark-source",
        action="append",
        default=[],
        dest="benchmark_sources",
        metavar="SOURCE_ID",
        help="an imported benchmark source (`python -m curation.ground_truth benchmark-import`); needs fit.label_sources",
    )
    args = parser.parse_args(args_in)
    args.profile = against_cwd(args.profile)
    root = args.project_root.resolve()
    overlay = against_cwd(args.overlay)
    production = False
    try:
        config = load_profile(args.profile, project_root=root, mode="fit")
        production = config.get("purpose") == "production"
        if production:
            try:
                overlay.resolve().relative_to(root)
            except ValueError:
                raise FitError("production overlay resolves outside the project root") from None
        overlay_config = load_profile(overlay, project_root=root)
        if production:
            if overlay_config.get("purpose") != "production":
                raise FitError(
                    f"production fit requires a production overlay: overlay {args.overlay} has purpose {overlay_config.get('purpose')!r}"
                )
            for name, candidate in (("profile", config), ("overlay", overlay_config)):
                fitted = candidate.values.get("fitted")
                if fitted is not None and fitted.get("origin") != "production":
                    raise FitError(f"production fit {name} cannot inherit dev-fitted values")
            from .run import check_production_label_sources

            check_production_label_sources(
                silver_run=args.silver_run,
                silver_agent_labels=args.silver_agent_labels,
                benchmark_sources=args.benchmark_sources,
                keyword_labels=args.keyword_labels,
                concept_labels=args.concept_labels,
                soft_labels=args.soft_labels,
            )
        else:
            _smoke(config, f"profile {args.profile}")
            _smoke(overlay_config, f"overlay {args.overlay}")
        settings = FitSettings.from_config(config)
        storage = StorageSettings.from_config(config)
        if production:
            from curation.fspath import is_under, resolve
            from curation.ground_truth.production_ingestion import check_source_write_isolation
            from curation.storage.layer import scratch_directory

            from .evidence import report_dir
            from .inputs import production_provenance
            from .run import check_production_evidence_target

            check_production_evidence_target(root, settings.evidence_root, args.run_id)
            if storage.backend != "posix":
                raise FitError("production fit requires a local data root")
            data_path = Path(storage.data_root)
            if not data_path.is_absolute():
                data_path = root / data_path
            for sid in args.scenarios:
                matches = [s for s in config.get("input.sources") if s.get("id") == sid]
                if len(matches) != 1 or not isinstance(matches[0].get("root"), str):
                    raise FitError(f"production source {sid!r} has no configured local root")
                source = Path(matches[0]["root"])
                if not source.is_absolute():
                    source = root / source
                check_source_write_isolation(source, data_path, scratch_directory(root, storage))
                targets = (
                    overlay,
                    report_dir(root, settings.evidence_root, args.run_id),
                    report_dir(root, settings.report_root, args.run_id),
                )
                if any(is_under(resolve(target), resolve(source)) for target in targets):
                    raise FitError(f"production fit output overlaps source {sid!r}")
            read_only = Storage.open_read_only(storage, root)
            try:
                data_root = read_only.local_root()
                if data_root is None:
                    raise FitError("production fit requires a local data root")
                production_provenance(read_only, config, root, data_root, args.scenarios)
            finally:
                read_only.close()
        store = Storage.open(storage, root, args.run_id)
    except (ProfileError, FitError, GroundTruthError, StorageError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        report = run_fit(
            store,
            config,
            settings,
            list(args.scenarios),
            project_root=root,
            run_id=args.run_id,
            overlay=overlay,
            silver_run=args.silver_run,
            silver_agent_labels=args.silver_agent_labels,
            router=args.router,
            vlm_calls=args.vlm_calls,
            keyword_labels=args.keyword_labels,
            concept_labels=args.concept_labels,
            calibration_only=args.calibration_only,
            benchmark_sources=tuple(args.benchmark_sources),
            soft_labels=args.soft_labels,
            **({"production": True} if production else {}),
        )
    except TimeoutError as exc:
        print(f"failed: {exc}", file=sys.stderr)
        return 3
    except (FitError, GroundTruthError, StorageError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        store.close(args.run_id)
    for r in report.results:
        print(f"{r.name}: {r.status}: {r.reason}")
    if report.resumed:
        print(f"resumed from committed shards: {', '.join(report.resumed)}")
    print(f"report: {report.report_files[0]}")
    print(f"overlay {overlay}: {len(report.overlay_values)} value(s) written")
    for key, why in sorted(report.overlay_released.items()):
        print(f"overlay: released {key}: {why}")
    return 0


def _external_main(command: str, argv: list[str]) -> int:
    """`external --profile P --project-root R --run-id ID --scenario SID [...]`: the frozen-head fit of the candidate-strong
    cut on the external scenarios (writes evidence only). `combine --profile P --project-root R --run-id ID --overlay O
    --gold-run G --external-run E`: decision 256, the stricter of the two fitted cuts, written through the overlay writer."""
    parser = argparse.ArgumentParser(prog=f"python -m curation.fit {command}")
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--run-id", required=True, help="one path component naming this run")
    if command == "external":
        parser.add_argument("--scenario", required=True, action="append", dest="scenarios")
    else:
        parser.add_argument(
            "--overlay", required=True, type=Path, help="the dev-fitted profile file to update"
        )
        parser.add_argument(
            "--gold-run", required=True, help="run id of the gold router fit that fitted the cut"
        )
        parser.add_argument("--external-run", required=True, help="run id of the external fit")
    args = parser.parse_args(argv)
    args.profile = against_cwd(args.profile)
    root = args.project_root.resolve()
    try:
        config = load_profile(args.profile, project_root=root, mode="fit")
        _smoke(config, f"profile {args.profile}")
        settings = FitSettings.from_config(config)
        if command == "combine":
            from .combine import run_combine

            overlay = against_cwd(args.overlay)
            _smoke(load_profile(overlay, project_root=root), f"overlay {args.overlay}")
            result, record, _ = run_combine(
                config,
                settings,
                project_root=root,
                run_id=args.run_id,
                overlay=overlay,
                gold_run=args.gold_run,
                external_run=args.external_run,
            )
            print(f"{result.name}: {result.status}: {result.reason}")
            print(f"record: {record}")
            return 0
        from .external_run import run_external

        store = Storage.open(StorageSettings.from_config(config), root, args.run_id)
        try:
            report = run_external(
                store, config, settings, list(args.scenarios), project_root=root, run_id=args.run_id
            )
        finally:
            store.close(args.run_id)
    except (ProfileError, FitError, GroundTruthError, StorageError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(f"{report.result.name}: {report.result.status}: {report.result.reason}")
    if report.resumed:
        print("resumed from a committed shard")
    print(f"report: {report.report_files[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
