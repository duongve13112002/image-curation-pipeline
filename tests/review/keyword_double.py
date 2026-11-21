"""TEST DOUBLE of an agent CLI that judges a keyword-visibility sheet (T-022d). It is NOT a real agent and proves nothing about any
real CLI: it stands where the runner starts a child process. It reads the prompt file, finds the batch JSON the runner appended and
answers in the mode it is given.

    keyword_double.py --mode MODE --log FILE [--who NAME] --prompt-file FILE [--pick visible|not_visible]

Each call records one line `<who> <batch_id>` under `--log` (`cli_double.record`). Modes: ok (`--pick` for every keyword),
alternate (visible for even keyword indexes, not_visible for odd), unsure, bad_value (a value outside the contract),
missing_keyword (one keyword left out), twice_keyword (a keyword answered twice), wrong_batch, foreign_binding (a well-formed
answer whose binding is another sheet's), no_json, exit1."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from cli_double import batch_of, record


def answer(batch: dict[str, Any], mode: str, pick: str) -> dict[str, Any]:
    judgments = []
    for item in batch["items"]:
        answers = []
        for kw in item["keywords"]:
            k = kw["keyword_index"]
            value = ("visible" if k % 2 == 0 else "not_visible") if mode == "alternate" else pick
            if mode == "unsure":
                value = "unsure"
            elif mode == "bad_value":
                value = "maybe"
            answers.append({"keyword_index": k, "value": value, "evidence": "double"})
        if mode == "missing_keyword":
            answers = answers[:-1] or answers
        if mode == "twice_keyword":
            answers = [*answers, answers[0]]
        judgments.append({"sheet_index": item["sheet_index"], "answers": answers})
    batch_id = "999" if mode == "wrong_batch" else batch["batch_id"]
    binding = "0" * 16 if mode == "foreign_binding" else batch["binding"]
    return {"batch_id": batch_id, "binding": binding, "judgments": judgments}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", required=True)
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--who", default="double")
    parser.add_argument("--prompt-file", required=True, type=Path)
    parser.add_argument("--pick", default="visible", choices=["visible", "not_visible"])
    parser.add_argument(
        "--dump", type=Path, default=None, help="write the batch JSON of each call to FILE-<batch id>"
    )
    args = parser.parse_args()
    batch = batch_of(args.prompt_file.read_text(encoding="utf-8"))
    record(args.log, f"{args.who} {batch['batch_id']}")
    if args.dump is not None:
        args.dump.with_name(f"{args.dump.name}-{batch['batch_id']}").write_text(
            json.dumps(batch), encoding="utf-8"
        )
    if args.mode == "exit1":
        return 1
    if args.mode == "no_json":
        print("I cannot decide")
        return 0
    if args.mode in (
        "env_denied",
        "env_ok",
    ):  # an agy-shaped envelope: a valid reply, with or without a refused tool call
        reply = json.dumps(answer(batch, "ok", args.pick))
        denied = ["read sheet"] if args.mode == "env_denied" else []
        print(json.dumps({"response": reply, "status": "SUCCESS", "denied_actions": denied}))
        return 0
    mode = args.mode
    if mode == "stderr_partial":  # T-P3B: a valid answer, but standard error reports a partial reply
        sys.stderr.write("Warning: Partial Output\n")
        mode = "ok"
    print(json.dumps(answer(batch, mode, args.pick)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
