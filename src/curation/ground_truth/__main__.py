"""`python -m curation.ground_truth build --profile P --project-root R --run-id ID`: build or resume every enabled
ground-truth scenario of a profile (docs/stages/G-ground-truth.md). Exit code 0 when every instance is built,
resumed or skipped for lack of structure; a refusal prints its message and exits 2."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from curation.profile import ProfileError, load_profile
from curation.storage import Storage, StorageError, StorageSettings

from .build import build_all
from .config import GroundTruthSettings
from .errors import GroundTruthError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m curation.ground_truth", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="build or resume every enabled scenario")
    build.add_argument("--profile", required=True, type=Path, help="profile file (extends allowed)")
    build.add_argument("--project-root", required=True, type=Path)
    build.add_argument("--run-id", required=True, help="one path component naming this run in the registry")
    args = parser.parse_args(argv)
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


if __name__ == "__main__":
    raise SystemExit(main())
