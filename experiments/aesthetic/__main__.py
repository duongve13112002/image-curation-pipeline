"""Dataset validation entry point for the unfinished aesthetic experiment."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from .check_profile import check_profile
from .dataset_fetch import fetch_datasets
from .dataset_profile import load_dataset_profile
from .datasets import read_tad66k
from .evaluate_cli import evaluate_profile
from .fetch import open_http
from .fit_cli import fit_profile_head
from .flag_fit_cli import fit_flag_profile
from .judge_pilot import judge_pilot
from .profile import load_profile


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate the aesthetic experiment dataset inputs")
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--dataset-profile", type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--split", choices=("test", "tune"), default="test", help="rows `score` scores")
    parser.add_argument(
        "command",
        choices=(
            "validate-dataset",
            "check-profile",
            "fetch",
            "embed",
            "fit-head",
            "fit-flag",
            "score",
            "evaluate",
            "judge-pilot",
            "fit-vlm",
            "vlm-smoke",
            "vlm-swap",
        ),
    )
    args = parser.parse_args()
    if args.command in {"fit-vlm", "vlm-smoke", "vlm-swap"}:
        if args.profile is None:
            parser.error(f"{args.command} requires --profile")
        from .vlm_pipeline import fit_vlm_profile, pipeline_vlm, smoke_vlm_profile, swap_vlm_profile

        stage = {"fit-vlm": fit_vlm_profile, "vlm-smoke": smoke_vlm_profile, "vlm-swap": swap_vlm_profile}
        full = load_profile(args.profile, args.project_root)
        if full["scoring"]["candidate"] != 4 or full["vlm"]["mode"] == "generate":
            parser.error(f"{args.command} needs candidate 4 in a letter mode")
        with pipeline_vlm(full, args.project_root) as vlm:
            print(json.dumps({args.command: str(stage[args.command](full, vlm))}))
        return
    if args.command == "judge-pilot":
        if args.profile is None:
            parser.error("judge-pilot requires --profile")
        print(
            json.dumps(
                judge_pilot(load_profile(args.profile, args.project_root), args.profile, args.project_root)
            )
        )
        return
    if args.command == "check-profile":
        if args.profile is None or args.sha256 is None:
            parser.error("check-profile requires --profile and --sha256")
        print(check_profile(args.profile, args.project_root, args.sha256))
        return
    if args.command == "score":
        if args.profile is None:
            parser.error("score requires --profile")
        from .score_cli import score_with_profile  # lazy: imports torch, absent from the CPU CI profile

        result = score_with_profile(
            load_profile(args.profile, args.project_root),
            args.profile,
            args.project_root,
            split=args.split,
        )
        print(json.dumps({"scores": str(result)}))
        return
    if args.command == "embed":
        if args.profile is None:
            parser.error("embed requires --profile")
        from .embed_cli import embed_profile  # lazy: imports torch, absent from the CPU CI profile

        result = embed_profile(load_profile(args.profile, args.project_root), args.profile)
        print(json.dumps({"embeddings": str(result)}))
        return
    if args.command == "evaluate":
        if args.profile is None:
            parser.error("evaluate requires --profile")
        result = evaluate_profile(
            load_profile(args.profile, args.project_root), args.project_root, args.profile
        )
        print(json.dumps({"evidence": str(result)}))
        return
    if args.command == "fit-flag":
        if args.profile is None:
            parser.error("fit-flag requires --profile")
        result = fit_flag_profile(
            load_profile(args.profile, args.project_root), args.project_root, args.profile
        )
        print(json.dumps({"flag_fit": str(result)}))
        return
    if args.command == "fit-head":
        if args.profile is None:
            parser.error("fit-head requires --profile")
        result = fit_profile_head(load_profile(args.profile, args.project_root), args.profile)
        print(json.dumps({"head": str(result)}))
        return
    if args.command == "fetch":
        if args.profile is None:
            parser.error("fetch requires --profile")
        full = load_profile(args.profile, args.project_root)
        entries = [item for item in full["artifacts"] if item["category"] == "dataset"]
        extracted = fetch_datasets(
            args.project_root, entries, full["download"], full["paths"]["download_ledger"], opener=open_http
        )
        print(json.dumps({"extracted": [str(path) for path in extracted]}))
        return
    if args.dataset_profile is None:
        parser.error("validate-dataset requires --dataset-profile")
    profile = load_dataset_profile(args.dataset_profile, args.project_root)
    rows = read_tad66k(profile.labels, seed=profile.seed, tune_count=profile.tune_count)
    print(
        json.dumps(
            {"seed": profile.seed, "tune_count": profile.tune_count, "splits": Counter(x.split for x in rows)}
        )
    )


if __name__ == "__main__":
    main()
