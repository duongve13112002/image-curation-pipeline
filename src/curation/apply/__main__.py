"""`python -m curation.apply run --profile P --project-root R --run-id ID [--source S ...] [--manifest FILE] [--execute]`
`python -m curation.apply undo --profile P --project-root R --run-id ID --plan PLAN [--execute]`

`run` checks that the manifests are the current S9 export of the profile, plans every file operation and writes the
plan and its report into `apply.journal`; it touches no file unless `--execute` is given. `undo` restores the
quarantined files of one plan. Mode, roots and workers come from the profile only (`apply.*`). This command does not
build the S8 inputs (the composition root of T-013a will), so check (d) is `not_run` here and a profile with
`apply.remove_mode: delete` is refused. Exit code 0 when every operation is done, 1 when some are conflicts or
failures (listed), 2 for a refusal. Running `--execute` on real data needs the user's go (decision 88).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from curation.profile import ProfileError, load_profile
from curation.storage import Storage, StorageError, StorageSettings

from .errors import ApplyError
from .execute import run_apply
from .settings import ApplySettings
from .undo import run_undo


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m curation.apply", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "undo"):
        p = sub.add_parser(name)
        p.add_argument("--profile", required=True, type=Path)
        p.add_argument("--project-root", required=True, type=Path)
        p.add_argument(
            "--run-id", required=True, help="one path component naming this run in the storage layer"
        )
        p.add_argument("--execute", action="store_true", help="perform the operations (default: dry run)")
        if name == "run":
            p.add_argument(
                "--source", action="append", dest="sources", help="a source id (default: every source)"
            )
            p.add_argument("--manifest", type=Path, help="a manifest file; must be the published one")
        else:
            p.add_argument("--plan", required=True, help="the plan id printed by `run`")
    args = parser.parse_args(argv)
    root = args.project_root.resolve()
    try:
        config = load_profile(args.profile, project_root=root, mode="apply")
        settings = ApplySettings.from_config(config, project_root=root)
        if args.command == "undo":
            undone = run_undo(settings, args.plan, execute=args.execute)
            print(undone.text())
            return 1 if undone.problems else 0
        manifest = args.manifest.read_bytes() if args.manifest is not None else None
        store = Storage.open(StorageSettings.from_config(config), root, args.run_id)
        try:
            result = run_apply(
                store, settings, execute=args.execute, source_ids=args.sources, manifest_bytes=manifest
            )
        finally:
            store.close(args.run_id)
    except (ProfileError, ApplyError, StorageError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(result.text())
    print(f"plan id: {result.plan.plan_id}")
    return 1 if result.problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
