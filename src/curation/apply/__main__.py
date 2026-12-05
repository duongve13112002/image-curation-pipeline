"""`python -m curation.apply run --profile P --project-root R [--source S ...] [--manifest FILE] [--execute]`
`python -m curation.apply undo --profile P --project-root R --plan PLAN [--execute]`

`run` checks that the manifests are the current S9 export of the profile, plans every file operation and writes the
plan and its report into `apply.journal`; it touches no file unless `--execute` is given. `undo` restores the
quarantined files of one plan (`PLAN` is the plan id `run` prints). Mode, roots and workers come from the profile only
(`apply.*`). The command reads the export through a read-only view of a posix data root (`readonly.ReadOnlyExport`: a
storage reader whose every write call is refused; no probe, run record or scratch) and writes nothing outside the
journal. It builds the S8 settings and inputs of the profile as `decide` does (`apply.compose`), so check (d) proves the
decisions are the ones S9 published; a profile whose S8 inputs cannot be built is refused. Exit code 0 when every operation is done, 1 when some are conflicts or failures (listed), 2 for a refusal, 3 when
Ctrl+C stopped the command (resumable: rerun it; `stop_report.json` / `undo_stop_report.json` in the plan's journal).
Running `--execute` on real data needs the user's go (decision 88).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from curation import cancel
from curation.profile import ProfileError, load_profile
from curation.profile.paths import against_cwd
from curation.storage import StorageError, StorageSettings

from .compose import build_s8_check
from .drive import EXIT_STOPPED
from .errors import ApplyError
from .execute import run_apply
from .readonly import ReadOnlyExport
from .settings import ApplySettings
from .undo import run_undo


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m curation.apply", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "undo"):
        p = sub.add_parser(name)
        p.add_argument("--profile", required=True, type=Path)
        p.add_argument("--project-root", required=True, type=Path)
        p.add_argument("--execute", action="store_true", help="perform the operations (default: dry run)")
        if name == "run":
            p.add_argument(
                "--source", action="append", dest="sources", help="a source id (default: every source)"
            )
            p.add_argument("--manifest", type=Path, help="a manifest file; must be the published one")
        else:
            p.add_argument("--plan", required=True, help="the plan id printed by `run` (sha256:<64 hex>)")
    args = parser.parse_args(argv)
    args.profile = against_cwd(args.profile)
    # Ctrl+C is recorded, not raised: planning ends at its next row, the chunk pool stops submitting and waits up to
    # `apply.teardown_timeout_s` for the running chunks (drive.py), so the journal always knows what happened
    with cancel.scope():
        return _command(args)


def _command(args: argparse.Namespace) -> int:
    root = args.project_root.resolve()
    try:
        config = load_profile(args.profile, project_root=root, mode="apply")
        settings = ApplySettings.from_config(config, project_root=root)
        if args.command == "undo":
            undone = run_undo(settings, args.plan, execute=args.execute)
            print(undone.text())
            return EXIT_STOPPED if undone.stopped else 1 if undone.problems else 0
        manifest = args.manifest.read_bytes() if args.manifest is not None else None
        store = ReadOnlyExport(StorageSettings.from_config(config), root)
        try:
            result = run_apply(
                store,
                settings,
                execute=args.execute,
                source_ids=args.sources,
                manifest_bytes=manifest,
                s8=build_s8_check(store, config),
            )
        finally:
            store.close()
    except (ProfileError, ApplyError, StorageError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except cancel.Cancelled as exc:
        print(f"stopped before any file operation: {exc}", file=sys.stderr)
        return EXIT_STOPPED
    print(result.text())
    print(f"plan id: {result.plan.plan_id}")
    return EXIT_STOPPED if result.stopped else 1 if result.problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
