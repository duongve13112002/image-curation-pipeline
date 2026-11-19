"""`python -m experiments.e2elarge build --spec <yaml> --out <dir>` and `... score --labels ... --manifest ...`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .score import SPLITS, score
from .spec import SpecError, load_spec

DEFAULT_TARGETS = Path(__file__).with_name("score.example.yaml")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="experiments.e2elarge")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build the corpus, the label table and the key tables")
    b.add_argument("--spec", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True, help="output root; must equal the spec's output_root")
    s = sub.add_parser("score", help="score an S9 manifest against the label table")
    s.add_argument("--labels", type=Path, required=True)
    s.add_argument("--manifest", type=Path, required=True)
    s.add_argument("--split", choices=SPLITS, default="held_out")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--targets", type=Path, default=DEFAULT_TARGETS)
    args = ap.parse_args(argv)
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
        else:
            summary = score(args.labels, args.manifest, args.split, args.out, args.targets)
            print(summary)
    except SpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
