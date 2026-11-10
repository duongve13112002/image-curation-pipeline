"""`python -m curation.profile <file> --project-root <dir> [--mode <mode>]`: check a profile.

Without `--mode` the inspect level runs: the profile is validated and its sentinels are listed by key path.
With a run mode the same sentinels are refused where that mode reads them. Exit code 0 = accepted, 1 = refused,
2 = bad command line. The command line is the only place a relative path is read against the current directory.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .load import load_profile
from .problems import ProfileError
from .reads import MODES


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m curation.profile", description=__doc__)
    parser.add_argument("profile", type=Path, help="profile file")
    parser.add_argument("--project-root", type=Path, required=True, help="project root (never searched for)")
    parser.add_argument(
        "--mode", choices=sorted(MODES), default=None, help="run mode; omit for inspect level"
    )
    args = parser.parse_args(argv)
    profile = args.profile if args.profile.is_absolute() else Path.cwd() / args.profile
    try:
        config = load_profile(profile, project_root=args.project_root, mode=args.mode)
    except ProfileError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    level = args.mode or "inspect"
    print(f"accepted at {level} level: {config.get('status')} profile, hash {config.config_hash()}")
    for use in config.sentinels:
        print(f"  sentinel {use.name:16} {use.path}  ({use.origin})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
