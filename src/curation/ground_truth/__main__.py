"""`python -m curation.ground_truth build --profile P --project-root R --run-id ID`: build or resume every enabled
ground-truth scenario of a profile (docs/stages/G-ground-truth.md). Exit code 0 when every instance is built,
resumed or skipped for lack of structure; a refusal prints its message and exits 2.

`python -m curation.ground_truth pin-split --profile P --project-root R --out PATH` (T-020b): write the current side of
every gold folder to a new Parquet pin file, for `ground_truth.split.pinned` once gold grows.

`python -m curation.ground_truth silver --profile P --project-root R --run-id ID --scenario SID [--plan-only]`
(T-022a piece 2): the teacher's silver labels and gold check; see `silver_cli.py`.

`python -m curation.ground_truth silver-judge --profile P --project-root R --run-id SILVER_RUN [--plan-only]` and
`silver-import` (T-022c): agent CLIs judge the silver disagreement sheets and their judgments become agent labels; see
`silver_judge_cli.py`.

`keyword-export|keyword-judge|keyword-import` (T-022d): the same for the keyword-visibility question of multi-keyword gold
folders; see `keyword_judge_cli.py`.

`python -m curation.ground_truth review-truth --profile P --project-root R --run-id ID` (T-025): user verdicts on
agent-judged review items become the evaluation-only table `review_truth.v1`; see `review_truth_cli.py`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from curation.profile import ProfileError, load_profile
from curation.storage import Storage, StorageError, StorageSettings

from .build import build_all, build_context, resolve_gold_root
from .config import GroundTruthSettings
from .errors import GroundTruthError
from .gold import scan_gold
from .pins import sides_of, write_pins


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m curation.ground_truth", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="build or resume every enabled scenario")
    build.add_argument("--profile", required=True, type=Path, help="profile file (extends allowed)")
    build.add_argument("--project-root", required=True, type=Path)
    build.add_argument("--run-id", required=True, help="one path component naming this run in the registry")
    bench = sub.add_parser(
        "benchmark-import",
        help="label the downloaded benchmarks (Kwentar, PITA) as a separate label class (T-SYNTH); reads data/datasets read only",
    )
    bench.add_argument("--profile", required=True, type=Path, help="profile file (extends allowed)")
    bench.add_argument("--project-root", required=True, type=Path)
    bench.add_argument("--run-id", required=True, help="one path component naming this run in the registry")
    voc = sub.add_parser(
        "import-voc",
        help="turn a VOC-layout dataset into folder-mode gold folders and a label sidecar (T-CANDEXT); reads the source only",
    )
    voc.add_argument("--profile", required=True, type=Path, help="profile file (extends allowed)")
    voc.add_argument("--project-root", required=True, type=Path)
    pin = sub.add_parser(
        "pin-split",
        help="write the current dev/test side of every gold folder to a Parquet pin file (T-020b), before gold grows",
    )
    pin.add_argument("--profile", required=True, type=Path, help="profile file (extends allowed)")
    pin.add_argument("--project-root", required=True, type=Path)
    pin.add_argument(
        "--out", required=True, help="project-relative path of the new pin file (never overwritten)"
    )
    silver = sub.add_parser(
        "silver",
        help="label gold images with the teacher VLM in two answer orders and gold-check it (T-022a piece 2)",
    )
    silver.add_argument("--profile", required=True, type=Path, help="profile file (extends allowed)")
    silver.add_argument("--project-root", required=True, type=Path)
    silver.add_argument("--run-id", required=True, help="one path component naming this silver run")
    silver.add_argument(
        "--scenario", action="append", required=True, help="a finished scenario id to ask about; repeatable"
    )
    silver.add_argument(
        "--plan-only", action="store_true", help="print the images and calls the run would use; call nothing"
    )
    for name, text in (
        (
            "silver-judge",
            "give each silver disagreement sheet to the agent CLIs of review.agents.providers (T-022c)",
        ),
        ("silver-import", "turn the judgments of a silver run into agent labels (T-022c)"),
    ):
        judge = sub.add_parser(name, help=text)
        judge.add_argument("--profile", required=True, type=Path, help="profile file (extends allowed)")
        judge.add_argument("--project-root", required=True, type=Path)
        judge.add_argument("--run-id", required=True, help="the id of the finished silver run")
        if name == "silver-judge":
            judge.add_argument(
                "--plan-only", action="store_true", help="print the sheets and calls; start nothing"
            )
    keyword_export = sub.add_parser(
        "keyword-export",
        help="pick the gold images of multi-keyword folders and write their keyword-visibility sheets (T-022d)",
    )
    keyword_export.add_argument("--profile", required=True, type=Path, help="profile file (extends allowed)")
    keyword_export.add_argument("--project-root", required=True, type=Path)
    keyword_export.add_argument("--run-id", required=True, help="one path component naming this keyword run")
    keyword_export.add_argument(
        "--scenario", action="append", required=True, help="a finished scenario id to ask about; repeatable"
    )
    keyword_export.add_argument(
        "--plan-only", action="store_true", help="print the selection; write no sheet"
    )
    for name, text in (
        (
            "keyword-judge",
            "give each keyword sheet to the agent CLIs of review.agents.providers (T-022d)",
        ),
        ("keyword-import", "turn the judgments of a keyword run into agent labels (T-022d)"),
    ):
        kj = sub.add_parser(name, help=text)
        kj.add_argument("--profile", required=True, type=Path, help="profile file (extends allowed)")
        kj.add_argument("--project-root", required=True, type=Path)
        kj.add_argument("--run-id", required=True, help="the id of the exported keyword run")
        if name == "keyword-judge":
            kj.add_argument(
                "--plan-only", action="store_true", help="print the sheets and calls; start nothing"
            )
    for name in ("pair-export", "pair-judge", "pair-import"):
        pair = sub.add_parser(name, help="cross-concept keyword review")
        pair.add_argument("--profile", required=True, type=Path)
        pair.add_argument("--project-root", required=True, type=Path)
        pair.add_argument("--run-id", required=True)
        if name == "pair-export":
            pair.add_argument("--pairs", required=True)
            pair.add_argument("--scenario", action="append", required=True)
        if name != "pair-import":
            pair.add_argument("--plan-only", action="store_true")
    uv = sub.add_parser(
        "user-verdicts-import",
        help="turn the user's Markdown verdict file into the label-override table of fit.user_verdicts.file (T-LABELFIX)",
    )
    uv.add_argument("--profile", required=True, type=Path)
    uv.add_argument("--project-root", required=True, type=Path)
    uv.add_argument("--run-id", required=True, help="one path component naming this run")
    uv.add_argument(
        "--scenario",
        action="append",
        required=True,
        help="a finished scenario the verdicts refer to; repeatable",
    )
    uv.add_argument(
        "--from", dest="source", required=True, type=Path, help="the user's verdict file (Markdown tables)"
    )
    ex = sub.add_parser(
        "vlm-exclusions-import",
        help="turn a CSV of keyword pairs whose gold label is wrong into the table of fit.vlm_label_exclusions.file "
        "(T-KWREFIT, decisions 552, 561)",
    )
    ex.add_argument("--profile", required=True, type=Path)
    ex.add_argument("--project-root", required=True, type=Path)
    ex.add_argument("--run-id", required=True, help="one path component naming this run")
    ex.add_argument(
        "--scenario", action="append", required=True, help="a finished scenario the rows refer to; repeatable"
    )
    ex.add_argument(
        "--from", dest="source", required=True, type=Path, help="the exclusion CSV (header by name)"
    )
    ex.add_argument(
        "--evidence",
        action="append",
        required=True,
        type=Path,
        help="a judge file behind the rows; its SHA-256 is recorded in every row; repeatable",
    )
    rt = sub.add_parser(
        "review-truth",
        help="turn user verdicts on agent-judged review items into the evaluation-only table review_truth.v1 (T-025)",
    )
    rt.add_argument("--profile", required=True, type=Path)
    rt.add_argument("--project-root", required=True, type=Path)
    rt.add_argument("--run-id", required=True, help="one path component naming this run")
    production = sub.add_parser("production-import", help="ingest a reviewed production-labelled sample")
    production.add_argument("--profile", required=True, type=Path)
    production.add_argument("--project-root", required=True, type=Path)
    production.add_argument("--run-id", required=True)
    production.add_argument("--source-id", required=True)
    production.add_argument("--snapshot-id", required=True)
    production.add_argument(
        "--manifest",
        required=True,
        action="append",
        type=Path,
        help="manifest path; relative to --project-root",
    )
    production.add_argument("--reviewed-digest", required=True, action="append")
    args = parser.parse_args(argv)
    # a relative profile path is read against the current directory, as `python -m curation` and `curation.profile` do
    # (`load_profile` alone would read it against the project root)
    if not args.profile.is_absolute():
        args.profile = Path.cwd() / args.profile
    if args.command == "user-verdicts-import":
        from .user_verdicts_cli import run_import_command as import_verdicts

        return import_verdicts(args.profile, args.project_root, args.run_id, args.scenario, args.source)
    if args.command == "vlm-exclusions-import":
        from .vlm_label_exclusions_cli import run_exclusions_import

        return run_exclusions_import(
            args.profile, args.project_root, args.run_id, args.scenario, args.source, args.evidence
        )
    if args.command == "review-truth":
        from .review_truth_cli import run_review_truth_command

        return run_review_truth_command(args.profile, args.project_root, args.run_id)
    if args.command == "production-import":
        return _production_import(args)
    if args.command in ("pair-export", "pair-judge", "pair-import"):
        from .concept_judge_cli import run_command

        return run_command(
            args.command,
            args.profile,
            args.project_root,
            args.run_id,
            pairs=getattr(args, "pairs", None),
            scenarios=getattr(args, "scenario", []),
            plan_only=getattr(args, "plan_only", False),
        )
    if args.command == "keyword-export":
        from .keyword_judge_cli import run_export_command

        return run_export_command(args.profile, args.project_root, args.run_id, args.scenario, args.plan_only)
    if args.command == "keyword-judge":
        from .keyword_judge_cli import run_judge_command

        return run_judge_command(args.profile, args.project_root, args.run_id, args.plan_only)
    if args.command == "keyword-import":
        from .keyword_judge_cli import run_import_command

        return run_import_command(args.profile, args.project_root, args.run_id)
    if args.command == "benchmark-import":
        return _benchmark_import(args.profile, args.project_root.resolve(), args.run_id)
    if args.command == "import-voc":
        return _import_voc(args.profile, args.project_root.resolve())
    if args.command == "pin-split":
        return _pin_split(args.profile, args.project_root.resolve(), args.out)
    if args.command == "silver":
        from .silver_cli import run_silver_command

        return run_silver_command(args.profile, args.project_root, args.run_id, args.scenario, args.plan_only)
    if args.command == "silver-judge":
        from .silver_judge_cli import run_judge_command

        return run_judge_command(args.profile, args.project_root, args.run_id, args.plan_only)
    if args.command == "silver-import":
        from .silver_judge_cli import run_import_command

        return run_import_command(args.profile, args.project_root, args.run_id)
    try:
        config = load_profile(args.profile, project_root=args.project_root)
        settings = GroundTruthSettings.from_config(config)
        store = Storage.open(StorageSettings.from_config(config), args.project_root.resolve(), args.run_id)
    except (ProfileError, GroundTruthError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        build_all(settings, store, args.project_root.resolve(), log=print)
    except (GroundTruthError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        store.close(args.run_id)
    return 0


def _production_import(args: argparse.Namespace) -> int:
    from curation.profile import thaw
    from curation.storage.keys import validate_component
    from curation.storage.layer import scratch_directory

    from .production_ingestion import (
        check_source_write_isolation,
        publish_scenario,
        refuse_dev_collision,
        validate_production_input,
    )
    from .production_provenance import ValidatedProductionInputs

    root = args.project_root.resolve()
    try:
        validate_component(args.run_id, what="run id")
        validate_component(args.source_id, what="source id")
        config = load_profile(args.profile, project_root=root)
        settings = GroundTruthSettings.from_config(config)
        storage = StorageSettings.from_config(config)
        if storage.backend != "posix":
            raise GroundTruthError("production ingestion requires a local data root")
        data_root = Path(storage.data_root)
        if not data_root.is_absolute():
            data_root = root / data_root
        values = thaw(config.values)

        def preflight() -> ValidatedProductionInputs:
            return validate_production_input(
                values,
                manifest_paths=tuple(args.manifest),
                reviewed_digests=tuple(args.reviewed_digest),
                project_root=root,
                data_root=data_root,
                source_id=args.source_id,
                snapshot_id=args.snapshot_id,
            )

        validated = preflight()
        check_source_write_isolation(validated.source_root, data_root, scratch_directory(root, storage))
        gold = scan_gold(validated.source_root, settings.exclude, settings.folder_mode)
        context = build_context(settings, gold, root)
        gold_files = {image.rel: image for folder in gold.folders for image in folder.images}

        def revalidate() -> ValidatedProductionInputs:
            current = preflight()
            current_gold = scan_gold(current.source_root, settings.exclude, settings.folder_mode)
            current_context = build_context(settings, current_gold, root)
            if current_gold.fingerprint != gold.fingerprint or current_context.split != context.split:
                raise GroundTruthError("production source or builder split changed during ingestion")
            return current

        # Validate the complete key before Storage.open writes its capability record.
        from .production_ingestion import prepare_scenario_rows

        prepare_scenario_rows(validated, context.split, gold_files, seed=settings.seed)
        if revalidate() != validated:
            raise GroundTruthError("manifest or source changed during preflight")
        if data_root.exists():
            read_only = Storage.open_read_only(storage, root)
            try:
                refuse_dev_collision(read_only, validated.source_id)
            finally:
                read_only.close()
        store = Storage.open(storage, root, args.run_id)
        try:
            resumed = publish_scenario(
                store,
                validated,
                context.split,
                gold_files,
                seed=settings.seed,
                config_hash=settings.config_hash(),
                gold_fingerprint=gold.fingerprint,
                manifest_paths=tuple(args.manifest),
                revalidate=revalidate,
            )
        finally:
            store.close(args.run_id)
    except (ProfileError, GroundTruthError, StorageError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(f"production scenario {validated.source_id}: {'resumed' if resumed else 'built'}")
    return 0


def _benchmark_import(profile: Path, root: Path, run_id: str) -> int:
    """Import the benchmarks the profile lists (`ground_truth.benchmarks`); nothing under `data/datasets/` is written."""
    from .benchmarks import BenchmarkSettings, import_benchmarks

    try:
        config = load_profile(profile, project_root=root)
        settings = GroundTruthSettings.from_config(config)
        bench = BenchmarkSettings.from_config(config)
        if bench is None:
            raise GroundTruthError("the profile has no ground_truth.benchmarks block")
        store = Storage.open(StorageSettings.from_config(config), root, run_id)
    except (ProfileError, GroundTruthError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        for line in import_benchmarks(settings, bench, store, root):
            print(json.dumps(line, sort_keys=True))
    except (GroundTruthError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        store.close(run_id)
    return 0


def _import_voc(profile: Path, root: Path) -> int:
    """Copy the chosen subset of a VOC-layout dataset into folder-mode gold and write its label sidecar."""
    from .voc_import import VocImportSettings, import_voc

    try:
        config = load_profile(profile, project_root=root)
        settings = VocImportSettings.from_config(config)
        report = import_voc(settings, root)
    except (ProfileError, GroundTruthError, OSError, KeyError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


def _pin_split(profile: Path, root: Path, out: str) -> int:
    """Read the gold set as the build would (same settings, same seed; a pin already in the profile is kept) and
    write its split to `out`. Reads only; writes only the pin file."""
    try:
        config = load_profile(profile, project_root=root)
        settings = GroundTruthSettings.from_config(config)
        gold = scan_gold(resolve_gold_root(settings, root), settings.exclude, settings.folder_mode)
        ctx = build_context(settings, gold, root)
        path = write_pins(root, out, ctx.split)
    except (ProfileError, GroundTruthError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(
        f"pinned {len(ctx.split.side)} folders {sides_of(ctx.split.side)} -> {path.relative_to(root).as_posix()}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
