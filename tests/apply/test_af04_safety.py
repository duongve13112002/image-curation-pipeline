"""Publication and recovery regressions using synthetic files only."""

from __future__ import annotations

import hashlib
import multiprocessing
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from apply_helpers import apply_settings

from curation.apply import execute, fsops, run_undo
from curation.apply.currency import CurrentExport
from curation.apply.journal import INTENT_SCHEMA, INTENTS, SEGMENTS, unfinished, write_segment
from curation.apply.recover import intent_of, new_attempt, reconcile


def _publisher(part: str, destination: str, ready: Any, proceed: Any, result: Any) -> None:
    dest = Path(destination)
    assert not dest.exists()
    ready.set()
    if not proceed.wait(20):
        raise RuntimeError("competitor did not publish")
    result.put(fsops.publish(Path(part), dest))


def _competitor(destination: str, ready: Any, proceed: Any) -> None:
    if not ready.wait(20):
        raise RuntimeError("publisher did not check")
    with Path(destination).open("xb") as stream:
        stream.write(b"competitor bytes")
    proceed.set()


def test_two_processes_preserve_competing_destination(tmp_path: Path) -> None:
    part, dest = tmp_path / "part", tmp_path / "destination"
    part.write_bytes(b"publisher bytes")
    ctx = multiprocessing.get_context("spawn")
    ready, proceed, result = ctx.Event(), ctx.Event(), ctx.Queue()
    publisher = ctx.Process(target=_publisher, args=(str(part), str(dest), ready, proceed, result))
    competitor = ctx.Process(target=_competitor, args=(str(dest), ready, proceed))
    publisher.start()
    competitor.start()
    try:
        publisher.join(30)
        competitor.join(30)
        assert publisher.exitcode == competitor.exitcode == 0
        assert result.get(timeout=5) is False
        assert dest.read_bytes() == b"competitor bytes"
        assert part.read_bytes() == b"publisher bytes"
    finally:
        for process in (publisher, competitor):
            if process.is_alive():
                process.terminate()
                process.join(10)
        result.close()
        result.join_thread()


def test_competing_tomb_is_never_replaced(tmp_path: Path) -> None:
    source, tomb = tmp_path / "source", tmp_path / "attempt.tomb"
    source.write_bytes(b"source bytes")
    tomb.write_bytes(b"competitor bytes")
    with pytest.raises(FileExistsError):
        fsops.remove_verified(
            source,
            tomb,
            "sha256:" + hashlib.sha256(b"source bytes").hexdigest(),
            tmp_path / ".test.capture" / "entry",
        )
    assert source.read_bytes() == b"source bytes"
    assert tomb.read_bytes() == b"competitor bytes"


def test_interrupted_tomb_link_is_reconciled(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.write_bytes(b"source bytes")
    journal = tmp_path / "journal"
    (journal / INTENTS).mkdir(parents=True)
    (journal / SEGMENTS).mkdir()
    attempt = new_attempt("operation", [], source, removes_source=True)
    assert attempt.tomb is not None
    write_segment(journal / INTENTS, [intent_of("operation", "quarantine", source, attempt)], INTENT_SCHEMA)
    # This is the actual state after the POSIX link succeeds and before unlink executes.
    os.link(source, attempt.tomb)
    assert source.read_bytes() == attempt.tomb.read_bytes() == b"source bytes"
    assert reconcile(journal, INTENTS, SEGMENTS, [tmp_path]) == []
    assert not unfinished(journal)
    assert source.read_bytes() == b"source bytes"
    assert not attempt.tomb.exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX hard-link publication branch")
def test_crash_between_link_and_unlink_leaves_both_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, tomb = tmp_path / "source", tmp_path / "attempt.tomb"
    source.write_bytes(b"source bytes")

    def crash(_path: Path) -> None:
        raise RuntimeError("interrupted before unlink")

    monkeypatch.setattr(fsops, "remove", crash)
    capture = tmp_path / ".test.capture" / "entry"
    with pytest.raises(RuntimeError, match="interrupted before unlink"):
        fsops.remove_verified(source, tomb, "sha256:" + hashlib.sha256(b"source bytes").hexdigest(), capture)
    assert capture.read_bytes() == tomb.read_bytes() == b"source bytes"
    assert os.path.samefile(capture, tomb)


@pytest.mark.parametrize(("replacement", "expected"), [("_", "CON_"), ("-", "CON-")])
def test_reserved_source_name_is_mapped_and_undone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replacement: str, expected: str
) -> None:
    root = tmp_path / "project"
    source = root / "in" / "a" / "image.jpg"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"image bytes")
    settings = apply_settings(root, **{"apply.unsafe_char_replacement": replacement})
    settings = replace(settings, sources=(replace(settings.sources[0], id="CON"),))
    digest = "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest()
    table = pa.table({"relative_path": ["image.jpg"], "remove": [True], "tags": [[]], "content_id": [digest]})
    current = CurrentExport({"attempt_id": "a"}, {"CON": table}, {"CON": "sha256:manifest"})
    monkeypatch.setattr(execute, "check_current", lambda *args, **kwargs: current)
    result = execute.run_apply(None, settings, execute=True)  # type: ignore[arg-type]
    target = result.plan.ops[0].destinations[0]
    assert target.parent.name == expected
    assert target.read_bytes() == b"image bytes" and not source.exists()
    undone = run_undo(settings, result.plan.plan_id, execute=True)
    assert undone.counts["done"] == 1, undone.text()
    assert source.read_bytes() == b"image bytes" and not target.exists()
