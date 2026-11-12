"""Resume through the command with the REAL decode pass (S0/S1) on three tiny synthetic images: the second run skips every
finished shard and says `resumed`. The later stages are labelled doubles."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from cli_doubles import Calls, make_runners
from cli_helpers import write_child
from curation.cli import main
from curation.decode import run_decode_pass


def _png(path: Path, colour: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (48, 32), colour).save(path)


def test_second_score_run_skips_every_finished_decode_shard(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for i, colour in enumerate([(200, 10, 10), (10, 200, 10), (10, 10, 200)]):
        _png(root / "in" / "cat" / f"{i}.png", colour)
    profile = write_child(
        root, {"runtime.shard_size": 2, "runtime.cpu_workers": 1, "integrity.min_side_px": 8}
    )
    argv = ["score", "--profile", str(profile), "--project-root", str(root), "--run-id", "r1"]

    runners = make_runners(Calls())
    from dataclasses import replace

    runners = replace(runners, decode=run_decode_pass)  # the real stage function, not a double
    main(argv, runners=runners)
    first = capsys.readouterr().out
    assert "S0/S1 decode: done: 2 shard(s), 0 already committed" in first  # 3 images at shard_size 2

    main(argv, runners=runners)
    second = capsys.readouterr().out
    assert "S0/S1 decode: resumed: 2 shard(s), 2 already committed" in second
