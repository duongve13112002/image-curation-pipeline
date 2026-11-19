"""`python -m experiments.e2elarge <command>`: build, plan, install-key, fit-coverage, export-run, score, score-run."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .score import SPLITS, score
from .spec import SpecError, load_spec

HERE = Path(__file__).parent
DEFAULT_TARGETS = HERE / "score.example.yaml"
DEFAULT_RUN_CONFIG = HERE / "run_score.example.yaml"
SIDES = ("calibration", "held_out")


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="experiments.e2elarge")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build the corpus, the label table and the key tables")
    b.add_argument("--spec", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True, help="output root; must equal the spec's output_root")
    p = sub.add_parser(
        "plan", help="dry plan: counts per source, split, edit op and defect (no image is read)"
    )
    p.add_argument("--spec", type=Path, required=True)
    p.add_argument(
        "--max-files", type=int, required=True, help="hard maximum (decision 362: 30000); exit 3 above it"
    )
    p.add_argument("--target-files", type=int, required=True)
    p.add_argument(
        "--tolerance", type=float, required=True, help="allowed share away from the target, e.g. 0.1"
    )
    k = sub.add_parser("install-key", help="install one side's key tables into the data root of a profile")
    k.add_argument("--built", type=Path, required=True, help="the build's output root")
    k.add_argument("--side", choices=SIDES, required=True)
    k.add_argument(
        "--profile", type=Path, required=True, help="the run profile whose storage.data_root receives the key"
    )
    k.add_argument("--project-root", type=Path, required=True)
    k.add_argument("--dry-run", action="store_true")
    c = sub.add_parser(
        "fit-coverage", help="rows each fit of the run procedure reads from one side's key tables"
    )
    c.add_argument("--built", type=Path, required=True)
    c.add_argument("--side", choices=SIDES, required=True)
    c.add_argument("--profile", type=Path, required=True)
    c.add_argument("--project-root", type=Path, required=True)
    w = sub.add_parser(
        "evidence-readme",
        help="write the fixed statement of what 'gold' means in the fit evidence of this corpus",
    )
    w.add_argument("--project-root", type=Path, required=True)
    w.add_argument("--out", type=Path, required=True, help="e.g. runs/e2elarge/evidence/README.md")
    e = sub.add_parser(
        "export-run", help="export a finished run's S1/S2/S5/S6/S7 tables and ledger count to Parquet"
    )
    e.add_argument("--profile", type=Path, required=True)
    e.add_argument("--project-root", type=Path, required=True)
    e.add_argument(
        "--chunk-set", default=None, help="vlm.stage.chunk_set of the run (omit for the unnamed layout)"
    )
    e.add_argument("--run-id", required=True)
    e.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("score", help="score an S9 manifest against the label table")
    s.add_argument("--labels", type=Path, required=True)
    s.add_argument("--manifest", type=Path, required=True)
    s.add_argument("--split", choices=SPLITS, default="held_out")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--targets", type=Path, default=DEFAULT_TARGETS)
    r = sub.add_parser(
        "score-run", help="score clusters, S7 and soft-signal separation from an `export-run` folder"
    )
    r.add_argument("--labels", type=Path, required=True)
    r.add_argument("--exports", type=Path, required=True)
    r.add_argument("--split", choices=SPLITS, default="held_out")
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--config", type=Path, default=DEFAULT_RUN_CONFIG)
    r.add_argument(
        "--min-side-px",
        type=int,
        default=None,
        help="the run's integrity.min_side_px (for the too-small statement)",
    )
    r.add_argument(
        "--p-cut",
        type=float,
        default=None,
        help="the fitted decision.vlm_present_p_min, for an accuracy at that cut",
    )
    return ap


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.cmd == "build":
            from curation.fspath import resolve

            from .build import build_corpus

            spec = load_spec(args.spec)
            if resolve(args.out) != spec.output_root:
                raise SpecError(
                    f"--out {str(args.out)!r} is not the spec's output_root {str(spec.output_root)!r}"
                )
            report = build_corpus(spec)
            print(f"built {report['label_rows']} rows; disk check {report['disk']}")
        elif args.cmd == "plan":
            from .plan_report import check_limits, dry_plan

            report = dry_plan(load_spec(args.spec))
            print(json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False))
            problems = check_limits(report, args.max_files, args.target_files, args.tolerance)
            for p in problems:
                print(f"PROBLEM: {p}", file=sys.stderr)
            return 3 if problems else 0
        elif args.cmd == "install-key":
            from .install import install_key_tables, profile_storage

            settings = profile_storage(args.profile, args.project_root)
            for row in install_key_tables(
                args.built, args.side, settings, args.project_root, dry_run=args.dry_run
            ):
                print(row)
        elif args.cmd == "fit-coverage":
            from .coverage import coverage_problems, key_coverage, markdown, min_items_per_class
            from .install import profile_storage

            settings = profile_storage(args.profile, args.project_root)
            table = key_coverage(args.built, args.side, settings, args.project_root)
            # the fits read only the calibration side's key; the held-out key (all `test`) is never a fit input
            floor = (
                min_items_per_class(args.profile, args.project_root) if args.side == "calibration" else None
            )
            print(markdown(table, floor))
            if floor is not None and coverage_problems(table, floor):
                return 3  # a fit that cannot reach the floor on dev and on test cannot confirm any value: stop (3.1b)
        elif args.cmd == "evidence-readme":
            from .install import write_evidence_readme

            print(write_evidence_readme(args.out, args.project_root))
        elif args.cmd == "export-run":
            from .run_score import export_run

            print(export_run(args.profile, args.project_root, args.chunk_set, args.out, args.run_id))
        elif args.cmd == "score-run":
            from .run_score import score_run

            score_run(
                args.labels,
                args.split,
                args.exports,
                args.config,
                args.out,
                min_side_px=args.min_side_px,
                p_cut=args.p_cut,
            )
            print(f"report: {args.out / 'run_score.md'}")
        else:
            print(score(args.labels, args.manifest, args.split, args.out, args.targets))
    except Exception as exc:  # noqa: BLE001  (a refusal of any layer is reported, never a traceback of the operator's input)
        from .install import InstallError

        if isinstance(exc, SpecError | InstallError | ValueError):
            print(f"error: {exc}", file=sys.stderr)
            return 2
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
