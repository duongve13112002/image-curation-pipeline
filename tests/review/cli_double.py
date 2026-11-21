"""TEST DOUBLE of an agent CLI (T-013c). It is NOT a real agent and proves nothing about any real CLI; it only stands where the
runner starts a child process, so the runner's own behaviour can be tested: it reads the prompt (standard input or a file),
finds the batch JSON the runner appended, and answers in the mode it is given.

    cli_double.py --mode MODE --log FILE [--who NAME] [--prompt-file | --stdin] [--pids FILE] [--fail-first N] [--meet N]

Each call records one line `<who> <batch_id>` under `--log` (`record` / `recorded`: one file per line, so calls that start at the
same moment never overwrite each other; plain appends do on Windows) so a test can tell which provider got which batch.
`--meet N` makes the call wait, after it has recorded itself, until N calls have recorded: it answers only if N calls were
running at once (it fails after `MEET_S` seconds otherwise), which is how a test proves overlap by an observable event.
Modes: ok, prose (JSON inside text), envelope (`{"result": "<json text>"}`), no_json, exit1, bad_numbers (an item missing),
bad_tag (a `keep` whose tag is not a keyword), bad_verdict, truncated (an envelope left open), two_answers (two conflicting
answers), open_tail (one answer, then an unfinished object), array_wrapped (prose, then the answer inside an array),
padded_two_answers (two answers with 6000 spaces between them), env (logs TEMP, TMP and TMPDIR, then answers), flood
(standard output without end), dup_key (a verdict names `verdict` twice), sleep (spawns a grandchild, records its PID, waits), leave (spawns a
grandchild, records its PID, answers validly and exits at once). Every process the double starts ends by itself after
`BOUND_S` seconds, whatever the runner does."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

BOUND_S = 120  # every sleeping process of the double ends by itself within this
MEET_S = 30  # how long a `--meet` call waits for the others
SLEEPER = f"import time; time.sleep({BOUND_S})"


def parts_of(log: Path) -> Path:
    return log.with_name(log.name + ".d")


def record(log: Path, line: str) -> None:
    """Add one line to the log without ever touching another line: the next free numbered file is taken with an exclusive
    create (atomic on Windows and POSIX), so concurrent calls cannot overwrite each other."""
    parts = parts_of(log)
    parts.mkdir(exist_ok=True)
    number = 0
    while True:
        try:
            fd = os.open(parts / f"{number:08d}", os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        except FileExistsError:
            number += 1
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(line + "\n")
        return


def recorded(log: Path) -> list[str]:
    """The lines recorded so far, in the order their files were taken (a file just created and not yet written is skipped)."""
    parts = parts_of(log)
    if not parts.is_dir():
        return []
    lines = (f.read_text(encoding="utf-8").strip() for f in sorted(parts.iterdir()))
    return [line for line in lines if line]


def batch_of(prompt: str) -> dict[str, Any]:
    body = prompt.split("Batch:\n", 1)[1]
    parsed = json.loads(body)
    assert isinstance(parsed, dict)
    return parsed


def answer(batch: dict[str, Any], mode: str) -> dict[str, Any]:
    verdicts: list[dict[str, Any]] = []
    for item in batch["items"]:
        concepts = item["concepts"]
        tags = [concepts[0]["keywords"][0]] if concepts else []
        verdicts.append(
            {"sheet_index": item["sheet_index"], "verdict": "keep", "tags": tags, "reason": "double"}
        )
    if mode == "bad_numbers":
        verdicts = verdicts[:-1]
    elif mode == "bad_tag":
        verdicts[0]["tags"] = ["no-such-keyword"]
        verdicts[0]["verdict"] = "keep"
    elif mode == "bad_verdict":
        verdicts[0]["verdict"] = "maybe"
    elif mode == "all_unsure":
        verdicts = [{**v, "verdict": "unsure", "tags": []} for v in verdicts]
    return {"batch_id": batch["batch_id"], "verdicts": verdicts}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--who", default="double")
    ap.add_argument("--prompt-file")
    ap.add_argument("--stdin", action="store_true")
    ap.add_argument("--pids")
    ap.add_argument("--fail-first", type=int, default=0)
    ap.add_argument("--meet", type=int, default=0)
    args = ap.parse_args()
    prompt = sys.stdin.read() if args.stdin else Path(args.prompt_file).read_text(encoding="utf-8")
    batch = batch_of(prompt)
    log = Path(args.log)
    previous = recorded(log)
    record(log, f"{args.who} {batch['batch_id']}")
    if args.meet:
        end = time.monotonic() + MEET_S
        while len(recorded(log)) < args.meet:
            if time.monotonic() >= end:
                sys.stderr.write(f"double: fewer than {args.meet} calls were running at once\n")
                return 1
            time.sleep(0.01)
    mode = "exit1" if len(previous) < args.fail_first else args.mode
    if mode in ("sleep", "leave"):
        child = subprocess.Popen(
            [sys.executable, "-c", SLEEPER],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if args.pids:
            Path(args.pids).write_text(f"{child.pid}\n", encoding="utf-8")
        if mode == "sleep":
            time.sleep(BOUND_S)
            return 0
        mode = "ok"  # `leave`: a valid answer, then exit at once and leave the background process running
    if mode == "env":  # reports the temp folders the runner gave it, then answers validly
        seen = "|".join(os.environ.get(name, "") for name in ("TEMP", "TMP", "TMPDIR"))
        record(log, f"ENV {seen}")
        mode = "ok"
    if mode == "flood":  # writes standard output without end (bounded by BOUND_S)
        chunk, end = "x" * 65536, time.monotonic() + BOUND_S
        while time.monotonic() < end:
            sys.stdout.write(chunk)
            sys.stdout.flush()
            time.sleep(0.01)
        return 0
    if mode == "exit1":
        sys.stderr.write("double: failing on purpose\n")
        return 1
    if mode == "no_json":
        print("I am not able to help with this request.")
        return 0
    if mode == "empty":  # T-P3B: a CLI that ends cleanly with nothing on standard output
        return 0
    if mode in ("stderr_partial", "stderr_long"):  # T-P3B: a valid answer, but standard error reports trouble
        if mode == "stderr_partial":
            sys.stderr.write("Warning: Partial Output, the reply stopped early\n")
        else:  # the text the profile names is the last thing written, far past a small capture bound
            sys.stderr.write("w" * 9000 + " partial output\n")
        mode = "ok"
    text = json.dumps(answer(batch, mode))
    if (
        mode == "truncated"
    ):  # an envelope left open: the answer is complete inside it, the outer object never closes
        print('{"result": ' + text)
        return 0
    if mode == "two_answers":  # two conflicting answers, one after the other
        print(text + "\n" + json.dumps(answer(batch, "all_unsure")))
        return 0
    if mode == "open_tail":  # one complete answer, then an object that is never finished
        print(text + "\n{")
        return 0
    if mode == "array_wrapped":  # prose, then the answer inside an array
        print("Here is my answer:\n[" + text + "]")
        return 0
    if (
        mode == "padded_two_answers"
    ):  # a complete answer, a long gap, then a conflicting answer past any small capture bound
        print(text + " " * 6000 + json.dumps(answer(batch, "all_unsure")))
        return 0
    if mode == "dup_key":  # every verdict names `verdict` twice: `unsure`, then `keep`
        print(text.replace('"verdict": "keep"', '"verdict": "unsure", "verdict": "keep"'))
        return 0
    if mode == "prose":
        print("Here is my answer: " + text + " Hope it helps.")
    elif mode == "envelope":
        print(json.dumps({"result": text, "usage": {"calls": 1}}))
    elif mode in ("env_ok", "env_denied", "env_error", "env_nostatus"):  # an agy-shaped envelope (T-REVRUN)
        env: dict[str, Any] = {
            "response": text,
            "status": "ERROR" if mode == "env_error" else "SUCCESS",
            "denied_actions": ["read sheet.jpg"] if mode == "env_denied" else [],
        }
        if mode == "env_nostatus":
            del env["status"]
        print(json.dumps(env))
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
