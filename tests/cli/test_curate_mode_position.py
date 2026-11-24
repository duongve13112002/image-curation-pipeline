"""Where the mode may stand on the command line (T-013a fix round 1): the mode is the first argument and nothing else decides it.
A mode after the options, a mode twice, `fit` or `apply` out of place and a mode word used as an option value never reach a
stage and never end in a traceback (exit 2, a message); `fit` passes its arguments through unchanged."""

from __future__ import annotations

from pathlib import Path

import pytest

from cli_doubles import Calls, make_runners
from curation.cli import main


def opts(root: Path, profile: Path, run_id: str = "r1") -> list[str]:
    return ["--profile", str(profile), "--project-root", str(root), "--run-id", run_id]


@pytest.mark.parametrize("mode", ["fit", "score", "route", "apply", "frobnicate"])
def test_a_mode_after_the_options_is_a_usage_error_not_a_traceback(
    mode: str, smoke: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    with pytest.raises(SystemExit) as exit_:
        main([*opts(root, smoke), mode], runners=make_runners(calls))
    assert exit_.value.code == 2 and calls.log == []
    err = capsys.readouterr().err
    assert "first argument must be a mode" in err and "Traceback" not in err


@pytest.mark.parametrize("second", ["score", "fit", "apply"])
def test_a_mode_written_twice_is_refused(
    second: str, smoke: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    with pytest.raises(SystemExit) as exit_:
        main(["score", *opts(root, smoke), second], runners=make_runners(calls))
    assert exit_.value.code == 2 and calls.log == []
    assert "unrecognized arguments" in capsys.readouterr().err


@pytest.mark.parametrize("word", ["fit", "apply", "score"])
def test_a_mode_word_as_an_option_value_is_data_not_the_mode(
    word: str, smoke: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    code = main(["score", *opts(root, smoke, run_id=word)], runners=make_runners(calls))
    assert code in (0, 4) and calls.names()[0] == "decode"
    gpu_kwargs = next(k for n, _, k in calls.log if n == "gpu_pass")
    # T-REFINFO B3: S2 also gets the folder-mode rules for the reference jobs
    assert calls.args_of("gpu_pass") and gpu_kwargs["run_id"] == word
    assert set(gpu_kwargs) == {"run_id", "reference_rules"}
    capsys.readouterr()


def test_empty_command_line_and_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as empty:
        main([])
    assert empty.value.code == 2 and "first argument must be a mode" in capsys.readouterr().err
    with pytest.raises(SystemExit) as helped:
        main(["--help"])
    out = capsys.readouterr().out
    assert (
        helped.value.code == 0
        and "score, route, decide, review-export, review-import, review-run, context-export, tree, fit".replace(
            " ", ""
        )
        in out.replace("\n", "").replace(" ", "")
    )
    with pytest.raises(SystemExit) as mode_help:
        main(["score", "--help"])
    assert mode_help.value.code == 0 and "--run-id" in capsys.readouterr().out


def test_fit_passes_its_arguments_through_verbatim_including_a_mode_word_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []

    def fit_main(argv: list[str] | None = None) -> int:  # LABELLED DOUBLE of curation.fit.__main__.main
        seen.append(list(argv or []))
        return 0

    monkeypatch.setattr("curation.fit.__main__.main", fit_main)
    rest = [
        "--scenario",
        "s2",
        "--run-id",
        "fit",
        "--profile",
        "p.yaml",
        "--overlay",
        "o.yaml",
        "--scenario",
        "apply",
    ]
    assert main(["fit", *rest]) == 0
    assert seen == [rest]  # nothing swallowed, reordered or reinterpreted


def test_a_second_fit_word_reaches_the_real_fit_parser_and_is_refused_there(
    smoke: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["fit", *opts(root, smoke), "--overlay", "o.yaml", "--scenario", "s", "fit"]
    with pytest.raises(SystemExit) as exit_:
        main(argv)
    assert exit_.value.code == 2 and "unrecognized arguments: fit" in capsys.readouterr().err
