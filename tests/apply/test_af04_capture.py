"""Real filesystem exercise of the POSIX capture sequence with a platform-selection double."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from apply_helpers import apply_settings

from curation.apply import execute, fsops
from curation.apply.currency import CurrentExport
from curation.apply.journal import INTENT_SCHEMA, INTENTS, SEGMENTS, read_records, unfinished, write_segment
from curation.apply.recover import intent_of, new_attempt, reconcile


class PosixBranch:
    name = "posix"

    def __getattr__(self, name: str) -> Any:
        return getattr(os, name)


@pytest.mark.parametrize("occupied", [False, True])
def test_concurrent_source_replacement_is_preserved_and_journalled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, occupied: bool
) -> None:
    root = tmp_path / "project"
    source = root / "in" / "a" / "image.jpg"
    source.parent.mkdir(parents=True)
    (root / "in" / "f").mkdir(parents=True)
    source.write_bytes(b"original")
    rival = source.parent / "rival"
    rival.write_bytes(b"competitor")
    digest = "sha256:" + hashlib.sha256(b"original").hexdigest()
    table = pa.table({"relative_path": ["image.jpg"], "remove": [True], "tags": [[]], "content_id": [digest]})
    current = CurrentExport({"attempt_id": "a"}, {"a": table}, {"a": "sha256:manifest"})
    monkeypatch.setattr(execute, "check_current", lambda *args, **kwargs: current)
    monkeypatch.setattr(fsops, "os", PosixBranch())
    real_hard_link = fsops.hard_link
    real_link = os.link

    def link_then_compete(src: Path, dst: Path) -> str:
        result = real_hard_link(src, dst)
        if dst.name.endswith(".tomb") and result == "linked":
            os.replace(rival, source)
        return result

    def occupy_before_restore(src: Any, dst: Any) -> None:
        if occupied and Path(dst) == source and Path(src).parent.name.endswith(".capture"):
            source.write_bytes(b"third writer")
        real_link(src, dst)

    monkeypatch.setattr(fsops, "hard_link", link_then_compete)
    monkeypatch.setattr(fsops.os, "link", occupy_before_restore, raising=False)
    result = execute.run_apply(None, apply_settings(root), execute=True)  # type: ignore[arg-type]
    records = read_records(result.directory / SEGMENTS)
    assert records[0]["status"] == "conflict"
    assert "source changed during removal" in records[0]["detail"]
    if occupied:
        assert source.read_bytes() == b"third writer"
        captures = [Path(p) for p in records[0]["leftovers"] if Path(p).parent.name.endswith(".capture")]
        assert len(captures) == 1 and captures[0].read_bytes() == b"competitor"
    else:
        assert source.read_bytes() == b"competitor"
    tombs = [Path(p) for p in records[0]["leftovers"] if p.endswith(".tomb")]
    assert len(tombs) == 1 and tombs[0].read_bytes() == b"original"


@pytest.mark.parametrize("point", ["mkdir", "link", "rename", "capture_unlink", "tomb_unlink"])
def test_capture_crash_points_reconcile_without_losing_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, point: str
) -> None:
    source = tmp_path / "source"
    source.write_bytes(b"original")
    kept = tmp_path / "verified-destination"
    os.link(source, kept)
    attempt = new_attempt("operation", [], source, removes_source=True)
    assert attempt.tomb is not None and attempt.capture is not None
    journal = tmp_path / "journal"
    (journal / INTENTS).mkdir(parents=True)
    (journal / SEGMENTS).mkdir()
    write_segment(journal / INTENTS, [intent_of("operation", "quarantine", source, attempt)], INTENT_SCHEMA)
    real_mkdir, real_rename = os.mkdir, os.rename
    real_hard_link, real_remove = fsops.hard_link, fsops.remove

    def mkdir(path: Any, mode: int = 0o777) -> None:
        real_mkdir(path, mode)
        if point == "mkdir":
            raise RuntimeError(point)

    def link(src: Path, dst: Path) -> str:
        outcome = real_hard_link(src, dst)
        if point == "link":
            raise RuntimeError(point)
        return outcome

    def rename(src: Any, dst: Any) -> None:
        real_rename(src, dst)
        if point == "rename":
            raise RuntimeError(point)

    def remove(path: Path) -> None:
        real_remove(path)
        if (point == "capture_unlink" and path == attempt.capture) or (
            point == "tomb_unlink" and path == attempt.tomb
        ):
            raise RuntimeError(point)

    with monkeypatch.context() as patch:
        proxy = PosixBranch()
        proxy.mkdir = mkdir  # type: ignore[method-assign]
        proxy.rename = rename  # type: ignore[method-assign]
        patch.setattr(fsops, "os", proxy)
        patch.setattr(fsops, "hard_link", link)
        patch.setattr(fsops, "remove", remove)
        with pytest.raises(RuntimeError, match=point):
            fsops.remove_verified(
                source, attempt.tomb, "sha256:" + hashlib.sha256(b"original").hexdigest(), attempt.capture
            )
    assert kept.read_bytes() == b"original"
    assert reconcile(journal, INTENTS, SEGMENTS, [tmp_path]) == []
    assert not unfinished(journal)
    if point != "tomb_unlink":
        assert source.read_bytes() == b"original"
    else:
        assert kept.read_bytes() == b"original"
    assert not attempt.tomb.exists() and not attempt.capture.exists()


def test_crash_after_competitor_restore_link_preserves_both_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, rival = tmp_path / "source", tmp_path / "rival"
    source.write_bytes(b"original")
    rival.write_bytes(b"competitor")
    attempt = new_attempt("operation", [], source, removes_source=True)
    assert attempt.tomb is not None and attempt.capture is not None
    journal = tmp_path / "journal"
    (journal / INTENTS).mkdir(parents=True)
    (journal / SEGMENTS).mkdir()
    write_segment(journal / INTENTS, [intent_of("operation", "quarantine", source, attempt)], INTENT_SCHEMA)
    real_hard_link, real_link = fsops.hard_link, os.link

    def link_then_compete(src: Path, dst: Path) -> str:
        result = real_hard_link(src, dst)
        os.replace(rival, source)
        return result

    def restore_then_crash(src: Any, dst: Any) -> None:
        real_link(src, dst)
        if Path(src) == attempt.capture:
            raise RuntimeError("crash after restore link")

    with monkeypatch.context() as patch:
        proxy = PosixBranch()
        proxy.link = restore_then_crash  # type: ignore[method-assign]
        patch.setattr(fsops, "os", proxy)
        patch.setattr(fsops, "hard_link", link_then_compete)
        with pytest.raises(RuntimeError, match="crash after restore link"):
            fsops.remove_verified(
                source, attempt.tomb, "sha256:" + hashlib.sha256(b"original").hexdigest(), attempt.capture
            )
    assert source.read_bytes() == attempt.capture.read_bytes() == b"competitor"
    problems = reconcile(journal, INTENTS, SEGMENTS, [tmp_path])
    assert len(problems) == 1 and problems[0]["status"] == "conflict"
    assert source.read_bytes() == b"competitor" and attempt.tomb.read_bytes() == b"original"
    assert not attempt.capture.exists() and not unfinished(journal)
