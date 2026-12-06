"""T-P3BATCH3 item 3 (T-POPCHECK2 residual P3; R-031, R-034): `main()` drives the REAL S8 stage (`run_decisions`) and the REAL
review stages on a real posix store, and the real reader refuses an empty store as a `not_run`.

Labelled doubles: the S9 export runner (`cli_doubles`) and one `MemInputs` (the S8 test double of `DecisionInputs`, tiny
synthetic tables) in place of the storage reader that would need S2..S7 shards; the thumbnail reader. The profile loader, the
settings, the chain composition, the S8 stage and its store writes, the review export and the review import are real."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "decision"))

from s8_helpers import MemInputs, jpeg, world

import curation.decode
from cli_doubles import Calls, make_runners
from cli_helpers import write_ready
from curation.cli import main
from curation.cli import outcome as oc
from curation.decision import run_decisions
from curation.decision.verdicts import JUDGE_SCHEMA
from curation.review import import_verdicts
from curation.storage import Storage
from curation.storage.tables import write_parquet


class Spy:
    """Wraps a real stage function: keeps the store it was given (a labelled recorder, no behaviour change)."""

    def __init__(self, real: Any) -> None:
        self.real = real
        self.store: Storage | None = None

    def __call__(self, store: Storage, *a: Any, **k: Any) -> Any:
        self.store = store
        return self.real(store, *a, **k)


def _thumbnail(_store: Storage, _shard: str, _offset: int) -> tuple[str, bytes]:
    return "m.jpg", jpeg()


def run(
    mode: str, root: Path, profile: Path, capsys: pytest.CaptureFixture[str], calls: Calls, **override: Any
) -> tuple[int, str]:
    argv = [mode, "--profile", str(profile), "--project-root", str(root), "--run-id", "run-1"]
    code = main(argv, runners=make_runners(calls, **override))
    got = capsys.readouterr()
    return code, got.out + got.err


@pytest.fixture
def ready(root: Path) -> Path:
    """The ready profile with the two sources of the `world()` double (`a` folder mode, `f` free style)."""
    (root / "in2").mkdir()
    sources = [
        {"id": "a", "root": "in", "mode": "folder", "concept_csv": "auto", "info_root": None},
        {"id": "f", "root": "in2", "mode": "free_style", "concept_csv": None, "info_root": None},
    ]
    return write_ready(root, {"input.sources": sources})


@pytest.fixture
def mem(monkeypatch: pytest.MonkeyPatch) -> MemInputs:
    """`StorageDecisionInputs` is built in the composition root from `curation.decision` when the steps are built."""
    w = world()
    monkeypatch.setattr("curation.decision.StorageDecisionInputs", lambda *a, **k: w)
    monkeypatch.setattr(curation.decode, "read_thumbnail", _thumbnail)
    return w


def test_decide_runs_the_real_s8_stage_through_main_and_a_rerun_resumes(
    ready: Path, root: Path, mem: MemInputs, capsys: pytest.CaptureFixture[str]
) -> None:
    spy, calls = Spy(run_decisions), Calls()
    code, out = run("decide", root, ready, capsys, calls, decisions=spy)
    assert code == oc.EXIT_OK and "S8 decisions" in out and "2 shard(s), 0 already committed" in out
    assert "outcome:keep" in out and calls.names() == ["export"]  # S9 (the double) ran after S8
    assert spy.store is not None
    from curation.decision.run import shard_id
    from curation.decision.tables import STAGE

    assert all(spy.store.read_state(STAGE, shard_id(r)) is not None for r in mem.shards())
    code2, out2 = run("decide", root, ready, capsys, Calls(), decisions=Spy(run_decisions))
    assert code2 == oc.EXIT_OK and "2 shard(s), 2 already committed" in out2


def test_decide_on_an_empty_store_is_a_not_run_through_the_real_reader_and_skips_s9(
    ready: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    code, out = run(
        "decide", root, ready, capsys, calls, decisions=run_decisions
    )  # the reader is real: no S5 table yet
    assert code == oc.EXIT_NOT_RUN and "S8 decisions: not_run: source 'a': no committed decode index" in out
    assert "failed" not in out  # a missing upstream stage is a `not_run`, never a failure


def put_verdicts(store: Storage, key: str, rows: list[dict[str, Any]]) -> None:
    writer = store.open_writer(key)
    write_parquet(writer, pa.Table.from_pylist(rows, schema=JUDGE_SCHEMA))
    writer.commit()


def verdict_row(path: str) -> dict[str, Any]:
    return {
        "occurrence_id": {"source_id": "a", "relative_path": path},
        "batch_id": "1",
        "verdict": "keep",
        "tags": ["Dog"],
        "source": "agent",
        "agent": "judge-1",
        "model": "m",
        "effort": "low",
        "prompt_id": "p1",
        "reason": "looks like a dog",
        "reviewed_at": "2026-11-12T10:00:00+00:00",
    }


def test_review_import_through_main_commits_the_verdicts_resumes_and_refuses_an_unanswered_file(
    ready: Path, root: Path, mem: MemInputs, capsys: pytest.CaptureFixture[str]
) -> None:
    spy = Spy(run_decisions)
    assert run("decide", root, ready, capsys, Calls(), decisions=spy)[0] == oc.EXIT_OK
    from curation.review import export_review

    export = Spy(export_review)
    code, _ = run("review-export", root, ready, capsys, Calls(), review_export=export)
    assert code == oc.EXIT_OK and spy.store is not None
    put_verdicts(spy.store, "review/run-1/verdicts-1.parquet", [verdict_row("dogs/2.jpg")])
    imp = Spy(import_verdicts)
    code, out = run("review-import", root, ready, capsys, Calls(), review_import=imp)
    assert code == oc.EXIT_OK and "review-import: done: 1 verdict file(s), 1 row(s), 1 new or changed" in out
    code, out = run("review-import", root, ready, capsys, Calls(), review_import=Spy(import_verdicts))
    assert code == oc.EXIT_OK and "review-import: resumed" in out  # the same files, the same accumulated rows
    put_verdicts(spy.store, "review/run-1/verdicts-9.parquet", [verdict_row("dogs/2.jpg")])  # no batch-9
    code, out = run("review-import", root, ready, capsys, Calls(), review_import=Spy(import_verdicts))
    assert code != oc.EXIT_OK and "batch-9.parquet" in out
