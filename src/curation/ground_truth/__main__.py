"""`python -m curation.ground_truth build --profile P --project-root R --run-id ID`: build or resume every enabled
ground-truth scenario of a profile (docs/stages/G-ground-truth.md). Exit code 0 when every instance is built,
resumed or skipped for lack of structure; a refusal prints its message and exits 2.

`python -m curation.ground_truth pin-split --profile P --project-root R --out PATH` (T-020b): write the current side of
every gold folder to a new Parquet pin file, for `ground_truth.split.pinned` once gold grows."""

from __future__ import annotations

import argparse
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
    pin = sub.add_parser(
        "pin-split",
        help="write the current dev/test side of every gold folder to a Parquet pin file (T-020b), before gold grows",
    )
    pin.add_argument("--profile", required=True, type=Path, help="profile file (extends allowed)")
    pin.add_argument("--project-root", required=True, type=Path)
    pin.add_argument(
        "--out", required=True, help="project-relative path of the new pin file (never overwritten)"
    )
    args = parser.parse_args(argv)
    if args.command == "pin-split":
        return _pin_split(args.profile, args.project_root.resolve(), args.out)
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
