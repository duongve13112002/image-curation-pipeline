"""Regression tests of the T-013b review round 2 (F9 of the delta review, S1 and S2 of the second review). Each fails on
fix round 1 (0b35a75) and passes after; the module imports only names that exist there. The writer, scheduling and
capability doubles are labelled TEST DOUBLE; every file is a tiny synthetic file under the pytest base temp."""

from __future__ import annotations

import os
import stat
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from apply_helpers import PATHS, apply_settings, file_bytes, make_world, snapshot
from test_af04_capture import PosixBranch
from test_apply_run import _expected_out, _expected_quarantine

from curation.apply import fsops, run_apply, run_undo
from curation.apply.journal import INTENTS, SEGMENTS, read_records


def _temps(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.name.endswith((".part", ".tomb"))]


def _open_intents(directory: Path) -> int:
    seen = {(r["op_id"], r["token"]) for r in read_records(directory / SEGMENTS)}
    return sum((i["op_id"], i["token"]) not in seen for i in read_records(directory / INTENTS))


def _quarantined(root: Path, run: str, rel: str) -> Path:
    return root / "quar" / run / "a" / rel


# F9 (native hard links): the restored name is replaced by another writer right after the link; with other bytes, or
# with the same bytes (then only the identity check sees that the restored name is not the quarantined file)
@pytest.mark.parametrize("same_bytes", [False, True])
def test_undo_keeps_the_quarantine_when_the_restored_link_is_replaced(
    root: Path, monkeypatch: pytest.MonkeyPatch, same_bytes: bool
) -> None:
    w = make_world(root)
    result = run_apply(w.store, apply_settings(root), execute=True)
    original = root / "in" / "a" / "dogs" / "3.jpg"
    good = file_bytes("a", "dogs/3.jpg")
    theirs = good if same_bytes else b"Y" * len(good)
    real = fsops.hard_link

    def replaced_after_link(
        src: Path, dst: Path
    ) -> str:  # TEST DOUBLE: a writer replaces the new name at once
        out = real(src, dst)
        if out == "linked" and Path(dst) == original:
            os.unlink(fsops.native(original))
            original.write_bytes(theirs)
        return out

    monkeypatch.setattr(fsops, "hard_link", replaced_after_link)
    undone = run_undo(apply_settings(root), result.plan.plan_id, execute=True)
    details = {p["relative_path"]: (p["status"], p["detail"].split(":", 1)[0]) for p in undone.problems}
    assert details == {"dogs/3.jpg": ("conflict", "restored_path_changed")}, undone.text()
    quarantined = _quarantined(root, result.plan.apply_run_id, "dogs/3.jpg")
    assert quarantined.read_bytes() == good  # the verified copy stays
    assert original.read_bytes() == theirs  # the other writer's file is neither removed nor overwritten
    assert not fsops.same_file(original, quarantined)


# S1: a temporary copy of a READONLY file does not inherit the attribute, so its clean-up can never be blocked by it
def test_a_temporary_copy_of_a_read_only_file_is_removable(root: Path, read_only_inputs: list[Path]) -> None:
    src, part = root / "src.jpg", root / ".op.0.tok.part"
    src.write_bytes(b"bytes")
    os.chmod(src, stat.S_IREAD)
    read_only_inputs.append(src)
    fsops.copy_to_part(src, part)
    assert os.stat(part).st_mtime_ns == os.stat(src).st_mtime_ns
    fsops.remove(part)
    assert not part.exists() and src.read_bytes() == b"bytes"


# F9 (copy branch): the temporary copy is damaged after its stream digest was taken
@pytest.mark.parametrize(("posix", "refusal"), [(False, False), (True, False), (True, True)])
def test_undo_keeps_the_quarantine_when_the_restored_copy_is_damaged(
    root: Path, monkeypatch: pytest.MonkeyPatch, posix: bool, refusal: bool
) -> None:
    w = make_world(root)
    result = run_apply(w.store, apply_settings(root), execute=True)
    good = file_bytes("a", "dogs/3.jpg")
    real_copy = fsops.copy_to_part
    if posix:
        monkeypatch.setattr(fsops, "os", PosixBranch())
    real_link = fsops.hard_link

    def cross(src: Path, dst: Path) -> str:  # TEST DOUBLE: cross-volume restore only
        if src.parent != dst.parent:
            return "cross"
        if refusal:
            if dst == root / "in" / "a" / "dogs" / "3.jpg":
                dst.write_bytes(b"competitor")
            return "unsupported"
        return real_link(src, dst)

    monkeypatch.setattr(fsops, "hard_link", cross)

    def damaged(src: Path, part: Path) -> tuple[str, int]:  # TEST DOUBLE: bytes change after the digest
        digest = real_copy(src, part)
        if Path(src).name == "3.jpg" and Path(src).parent.name == "dogs":
            Path(part).write_bytes(b"X" * len(good))
        return digest

    monkeypatch.setattr(fsops, "copy_to_part", damaged)
    undone = run_undo(apply_settings(root, **{"runtime.retry_limit": 0}), result.plan.plan_id, execute=True)
    if refusal:
        assert undone.counts["failed"] == 3, undone.text()
        assert all(
            "atomic no-replace publication requires hard links" in p["detail"] for p in undone.problems
        )
        assert _quarantined(root, result.plan.apply_run_id, "dogs/3.jpg").read_bytes() == good
        assert (root / "in" / "a" / "dogs" / "3.jpg").read_bytes() == b"competitor"
        return
    details = {p["relative_path"]: (p["status"], p["detail"].split(":", 1)[0]) for p in undone.problems}
    assert details == {"dogs/3.jpg": ("conflict", "restored_path_changed")}, undone.text()
    assert _quarantined(root, result.plan.apply_run_id, "dogs/3.jpg").read_bytes() == good
    assert undone.counts["done"] == 2


@pytest.fixture
def read_only_inputs(root: Path) -> Iterator[list[Path]]:
    files: list[Path] = []
    yield files
    for p in files:  # give the attribute back so the base temp can be removed
        if p.exists():
            os.chmod(p, stat.S_IREAD | stat.S_IWRITE)


# S1: READONLY inputs (ordinary on Windows) never abort the run, never strand a tomb or a temporary file
@pytest.mark.parametrize("mode", ["copy", "move"])
def test_read_only_inputs_never_abort_the_run_or_leave_tombs(
    root: Path, mode: str, read_only_inputs: list[Path]
) -> None:
    w = make_world(root)
    for p in (root / "in").rglob("*"):
        if p.is_file():
            os.chmod(p, stat.S_IREAD)
            read_only_inputs.append(p)
    before = snapshot(root / "in")
    result = run_apply(w.store, apply_settings(root, **{"apply.mode": mode}), execute=True)
    assert _open_intents(result.directory) == 0  # every chunk outcome was written
    assert _temps(root) == []
    if (
        os.name == "nt"
    ):  # a READONLY file is never removed: removals (and moves) are reported, nothing is copied twice
        removing = 9 if mode == "move" else 3
        assert result.counts == {"done_earlier": 0, "done": 9 - removing, "conflict": removing, "failed": 0}
        assert {p["detail"] for p in result.problems} == {"source_read_only"}, result.text()
        assert snapshot(root / "in") == before
        if mode == "copy":
            assert snapshot(root / "out") == _expected_out(root)
    else:  # POSIX: a read-only mode does not prevent removal from a writable directory
        assert result.counts["done"] == 9, result.text()


# S1: a clean-up that fails is recorded with its path, never aborts the chunk, and is retried by the next run
def test_a_failed_clean_up_is_recorded_and_retried_by_the_next_run(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(root)
    real_copy, real_remove = fsops.copy_to_part, fsops.remove

    def broken_copy(src: Path, part: Path) -> tuple[str, int]:  # TEST DOUBLE: an I/O error after the copy
        real_copy(src, part)
        raise OSError("simulated I/O error after the copy")

    def locked(path: Path) -> None:  # TEST DOUBLE: temporary files are locked (an indexer, an antivirus)
        if Path(path).name.endswith(".part"):
            raise PermissionError("simulated lock")
        real_remove(path)

    monkeypatch.setattr(fsops, "copy_to_part", broken_copy)
    monkeypatch.setattr(fsops, "remove", locked)
    first = run_apply(w.store, apply_settings(root), execute=True)  # must not raise
    assert _open_intents(first.directory) == 0
    kept = sorted(p for p in _temps(root))
    assert kept and all(p.name.endswith(".part") for p in kept)
    reported = {path for p in first.problems for path in p.get("paths", [])}
    assert {str(p) for p in kept} <= reported, first.text()
    monkeypatch.setattr(fsops, "copy_to_part", real_copy)
    monkeypatch.setattr(fsops, "remove", real_remove)
    again = run_apply(w.store, apply_settings(root), execute=True)
    assert _temps(root) == [] and not again.problems, again.text()
    assert snapshot(root / "out") == _expected_out(root)


# S2: an error after the tomb rename must not make the retry treat the source as already moved
@pytest.mark.parametrize("retries", [1, 0])
def test_an_error_after_the_tomb_rename_never_records_a_move_that_did_not_happen(
    root: Path, monkeypatch: pytest.MonkeyPatch, retries: int
) -> None:
    w = make_world(root)
    real_hash = fsops.hash_file
    failed: list[Path] = []
    guard = threading.Lock()

    def flaky(
        path: Path,
    ) -> tuple[str, int]:  # TEST DOUBLE: the first tomb read fails once (a transient lock)
        if Path(path).name.endswith(".tomb"):
            with guard:
                first = not failed
                if first:
                    failed.append(Path(path))
            if first:
                raise PermissionError("simulated transient lock")
        return real_hash(path)

    monkeypatch.setattr(fsops, "hash_file", flaky)
    settings = apply_settings(root, **{"apply.mode": "move", "runtime.retry_limit": retries})
    result = run_apply(w.store, settings, execute=True)
    assert failed and _temps(root) == []
    remaining = {
        str(p.relative_to(root / "in")).replace("\\", "/") for p in (root / "in").rglob("*") if p.is_file()
    }
    done = {
        (o.source_id, o.relative_path)
        for o in result.plan.ops
        if o.op_id in {r["op_id"] for r in read_records(result.directory / SEGMENTS) if r["status"] == "done"}
    }
    for (
        source,
        rel,
    ) in PATHS:  # a row journalled done has left the input; a row still there is not journalled done
        if (source, rel) in done:
            assert f"{source}/{rel}" not in remaining, (source, rel, result.text())
    if retries:
        assert result.counts["done"] == 9 and remaining == {"a/cats/info.txt"}, result.text()
    else:
        assert result.counts["failed"] == 1, result.text()
        monkeypatch.setattr(fsops, "hash_file", real_hash)
        again = run_apply(w.store, settings, execute=True)
        assert again.counts["done"] == 1 and not again.problems, again.text()
    assert snapshot(root / "out") == _expected_out(root)
    assert snapshot(root / "quar") == _expected_quarantine(root, result.plan.apply_run_id)


# Codex caveat: a tomb kept because its source path was taken is reported on every run and goes back once it is free
def test_a_kept_tomb_is_reported_on_every_run_and_restored_once_its_path_is_free(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(root)
    real_hash = fsops.hash_file
    source = root / "in" / "a" / "dogs" / "1.jpg"

    def writer_takes_the_name(
        path: Path,
    ) -> tuple[str, int]:  # TEST DOUBLE: a writer recreates the source meanwhile
        if Path(path).name.endswith(".tomb") and Path(path).parent == source.parent and not source.exists():
            source.write_bytes(b"a new file written meanwhile")
            raise PermissionError("simulated lock on the tomb")
        return real_hash(path)

    monkeypatch.setattr(fsops, "hash_file", writer_takes_the_name)
    settings = apply_settings(root, **{"apply.mode": "move", "runtime.retry_limit": 0})
    first = run_apply(w.store, settings, execute=True)
    monkeypatch.setattr(fsops, "hash_file", real_hash)
    tombs = [p for p in _temps(root) if p.name.endswith(".tomb")]
    assert len(tombs) == 1 and tombs[0].read_bytes() == file_bytes("a", "dogs/1.jpg")
    assert any("tomb_kept" in p["detail"] and str(tombs[0]) in p["detail"] for p in first.problems), (
        first.text()
    )
    second = run_apply(w.store, settings, execute=True)  # still taken: reported again, nothing removed
    assert any("tomb_kept" in p["detail"] for p in second.problems), second.text()
    assert tombs[0].exists() and source.read_bytes() == b"a new file written meanwhile"
    source.unlink()  # the user clears the conflict
    third = run_apply(w.store, settings, execute=True)
    assert _temps(root) == [] and not third.problems, third.text()
    assert snapshot(root / "out") == _expected_out(root)
