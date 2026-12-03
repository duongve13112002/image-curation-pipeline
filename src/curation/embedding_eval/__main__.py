"""Command line of the A4 bake-off.

    python -m curation.embedding_eval export-arm --profile P --project-root R --run-id ID --arm NAME --source SRC --out DIR
    python -m curation.embedding_eval compare --profile P --project-root R --key-dir D --arm DIR [--arm DIR ...] --out DIR

`export-arm` freezes the current S2 and S3 result of one profile; `compare` reads the frozen arms and the answer key of
the profile's `embedding.bakeoff.scenario` and writes `a4_result.json` and `a4_numbers.md` under `--out`."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from curation.profile import load_profile
from curation.profile.paths import against_cwd


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m curation.embedding_eval")
    sub = ap.add_subparsers(dest="command", required=True)
    ex = sub.add_parser("export-arm")
    ex.add_argument("--profile", required=True, type=Path)
    ex.add_argument("--project-root", required=True, type=Path)
    ex.add_argument("--run-id", required=True)
    ex.add_argument("--arm", required=True)
    ex.add_argument("--source", required=True)
    ex.add_argument("--out", required=True, type=Path)
    cp = sub.add_parser("compare")
    cp.add_argument("--profile", required=True, type=Path)
    cp.add_argument("--project-root", required=True, type=Path)
    cp.add_argument("--key-dir", required=True, type=Path)
    cp.add_argument("--arm", action="append", required=True, type=Path)
    cp.add_argument("--out", required=True, type=Path)
    args = ap.parse_args(argv)
    args.profile = against_cwd(args.profile)
    root = args.project_root.resolve()
    config = load_profile(
        args.profile, project_root=root, mode="score" if args.command == "export-arm" else None
    )
    if args.command == "export-arm":
        from curation.concepts import ConceptsSettings
        from curation.gpu_pass import GpuPassSettings
        from curation.storage import Storage, StorageSettings
        from curation.storage.keys import validate_component

        from .export import export_arm
        from .snapshot import save_arm

        validate_component(args.run_id, what="run id")
        store = Storage.open_read_only(StorageSettings.from_config(config), root)
        try:
            arm = export_arm(
                store,
                GpuPassSettings.from_config(config),
                ConceptsSettings.from_config(config),
                name=args.arm,
                source_id=args.source,
                profile_sha256=hashlib.sha256(args.profile.read_bytes()).hexdigest(),
            )
        finally:
            store.close()
        save_arm(arm, args.out)
        print(f"arm {arm.name}: {len(arm.paths)} images, {len(arm.folder_order)} concepts -> {args.out}")
        return 0
    from .compare import compare, load_key
    from .report import render
    from .settings import BakeoffSettings
    from .snapshot import load_arm

    settings = BakeoffSettings.from_config(config)
    pinned = None
    if settings.pinned is not None:  # T-020b: the folders of the earlier run, for the unpinned scope
        from curation.ground_truth.pins import read_pins

        pinned = frozenset(read_pins(root, settings.pinned)[0])
    result = compare(
        [load_arm(d) for d in args.arm], load_key(args.key_dir, settings.scenario), settings, pinned
    )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "a4_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (args.out / "a4_numbers.md").write_text(
        render(result, confidence=settings.confidence, method=settings.interval_method), encoding="utf-8"
    )
    print(json.dumps(result["verdict"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
