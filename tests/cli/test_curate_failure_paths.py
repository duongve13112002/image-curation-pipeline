"""What can go wrong between the steps of `curate` and what is left behind (the pre-mortem of T-013a): an unencodable name in the
report, a missing library, a refusal after the storage is open, a stage that returns something unexpected, a scratch path the
containment rule refuses. The stage run functions are labelled doubles."""

from __future__ import annotations

import io
import sys
from pathlib import Path
from typing import Any

import pytest

from cli_doubles import Calls, make_runners
from cli_helpers import write_child
from curation.cli import compose, main
from curation.storage import Storage


def argv_of(root: Path, profile: Path, mode: str = "score") -> list[str]:
    return [mode, "--profile", str(profile), "--project-root", str(root), "--run-id", "r1"]


def test_a_name_the_console_cannot_encode_does_not_crash_the_report(
    smoke: Path, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="ascii", errors="strict"))
    calls = Calls(raises={"decode": RuntimeError("cannot read folder кот")})  # a folder name in Cyrillic
    code = main(argv_of(root, smoke), runners=make_runners(calls))
    sys.stdout.flush()
    assert (
        code == 3 and b"\\u043a" in raw.getvalue()
    )  # escaped, not lost, not an UnicodeEncodeError after the run


def test_a_missing_stage_library_is_a_refusal_before_anything_runs(
    smoke: Path, root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken() -> Any:
        raise ImportError("No module named 'faiss'")

    # `curation.cli.main` as an attribute is the function (the package re-exports it), so take the module from `sys.modules`
    monkeypatch.setattr(sys.modules["curation.cli.main"], "default_runners", broken)
    assert main(argv_of(root, smoke)) == 1
    assert "cannot be imported" in capsys.readouterr().err and not (root / "data").exists()


def test_a_refusal_after_the_storage_opened_still_closes_it(
    smoke: Path, root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    closed: list[str | None] = []
    real_close = Storage.close

    def close(self: Storage, run_id: str | None = None) -> None:
        closed.append(run_id)
        real_close(self, run_id)

    def chain(*_: Any) -> Any:
        def steps(_store: Any) -> Any:
            raise ValueError("inputs cannot be built")

        return steps

    monkeypatch.setattr(Storage, "close", close)
    monkeypatch.setitem(compose._CHAINS, "score", chain)
    calls = Calls()
    assert main(argv_of(root, smoke), runners=make_runners(calls)) == 1
    assert closed == ["r1"] and calls.log == []
    assert "inputs cannot be built" in capsys.readouterr().err


def test_a_stage_that_returns_something_unexpected_is_a_failed_stage_not_a_crash(
    smoke: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(argv_of(root, smoke), runners=make_runners(Calls(), decode=lambda *a, **k: object()))
    out = capsys.readouterr().out
    assert code == 3 and "S0/S1 decode: failed: AttributeError" in out and "S2 gpu_pass: skipped" in out


def test_a_non_boolean_parallel_stages_is_refused_naming_the_key(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = write_child(root, {"runtime.parallel_stages": "yes"})
    calls = Calls()
    assert main(argv_of(root, profile), runners=make_runners(calls)) == 1
    assert calls.log == [] and "runtime.parallel_stages" in capsys.readouterr().err


def test_a_scratch_path_inside_the_data_root_is_refused_before_a_stage_runs(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = write_child(
        root, {"storage.scratch.path": "data/scratch"}
    )  # the containment rule is kept, not loosened
    calls = Calls()
    assert main(argv_of(root, profile), runners=make_runners(calls)) == 1
    assert calls.log == [] and "storage.scratch.path" in capsys.readouterr().err
