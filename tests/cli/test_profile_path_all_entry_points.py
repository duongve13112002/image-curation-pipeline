"""T-P3BATCH2 fix round 1 (F4): a relative `--profile` (and `--overlay`) of `fit`, `fit external`, `fit combine`,
`fit collect-artifact`, `apply` and `embedding_eval` is read against the current directory, as `python -m curation` reads
it (docs/run-guide.md), never against `--project-root`. Labelled double: `load_profile` records the path it is given."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.apply import __main__ as apply_cli
from curation.embedding_eval import __main__ as eval_cli
from curation.fit import __main__ as fit_cli
from curation.fit import collect as collect_cli
from curation.fit.settings import FitSettings

RUN = ["--run-id", "r"]
FIT = ["--profile", "p.yaml", "--overlay", "o.yaml", *RUN, "--scenario", "s"]
COMBINE = [
    "combine",
    "--profile",
    "p.yaml",
    "--overlay",
    "o.yaml",
    *RUN,
    "--gold-run",
    "g",
    "--external-run",
    "e",
]

# (module, entry, arguments, the files read, in order: the profile, then the overlay where the command reads one)
CASES = [
    (fit_cli, fit_cli.main, FIT, ["p.yaml", "o.yaml"]),
    (fit_cli, fit_cli.main, COMBINE, ["p.yaml", "o.yaml"]),
    (fit_cli, fit_cli.main, ["external", "--profile", "p.yaml", *RUN, "--scenario", "s"], ["p.yaml"]),
    (collect_cli, collect_cli.main, ["--profile", "p.yaml", *RUN, "--name", "n"], ["p.yaml"]),
    (apply_cli, apply_cli.main, ["run", "--profile", "p.yaml"], ["p.yaml"]),
    (apply_cli, apply_cli.main, ["undo", "--profile", "p.yaml", "--plan", "sha256:x"], ["p.yaml"]),
    (
        eval_cli,
        eval_cli.main,
        ["export-arm", "--profile", "p.yaml", *RUN, "--arm", "a", "--source", "s", "--out", "o"],
        ["p.yaml"],
    ),
    (
        eval_cli,
        eval_cli.main,
        ["compare", "--profile", "p.yaml", "--key-dir", "k", "--arm", "a", "--out", "o"],
        ["p.yaml"],
    ),
]


class _Stop(Exception):
    """Raised by the double once every expected file was asked for: nothing after it is under test."""


@pytest.mark.parametrize(
    ("module", "entry", "args", "files"),
    CASES,
    ids=[" ".join(c[2][:1]) + str(i) for i, c in enumerate(CASES)],
)
def test_a_relative_profile_and_overlay_are_read_against_the_current_directory(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    module: Any,
    entry: Any,
    args: list[str],
    files: list[str],
) -> None:
    here, root = tmp_path / "here", tmp_path / "root"
    here.mkdir()
    root.mkdir()
    monkeypatch.chdir(here)
    seen: list[Path] = []

    def load(path: Path, **_: Any) -> dict[str, str]:
        seen.append(path)
        if len(seen) == len(files):
            raise _Stop
        return {"purpose": "smoke"}  # passes the smoke-purpose check of the fit mode

    monkeypatch.setattr(module, "load_profile", load)
    monkeypatch.setattr(FitSettings, "from_config", classmethod(lambda cls, config: object()))
    with pytest.raises(_Stop):
        entry([*args, "--project-root", str(root)])
    assert seen == [here / name for name in files]
    # an absolute path is kept as given
    seen.clear()
    absolute = tmp_path / "elsewhere" / "p.yaml"
    swapped = [str(absolute) if a == "p.yaml" else a for a in args]
    with pytest.raises(_Stop):
        entry([*swapped, "--project-root", str(root)])
    assert seen[0] == absolute
