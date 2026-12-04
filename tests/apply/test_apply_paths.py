"""Path hazards of the apply script (T-013b pre-mortem): links and junctions under the input and output roots, a move
across volumes, a file system without hard links, and Windows long paths. The volume and hard-link cases replace one
function with a labelled TEST DOUBLE (monkeypatch) because a second volume or a FAT disk is not available in CI."""

from __future__ import annotations

import errno
import os
import shutil
import threading
from pathlib import Path

import pytest
from apply_helpers import apply_settings, dir_link, file_bytes, make_world, snapshot
from test_af04_capture import PosixBranch
from test_apply_run import _expected_out, _expected_quarantine

from curation.apply import execute, fsops, run_apply
from curation.apply.execute import _do_op
from curation.apply.plan import Op
from curation.apply.recover import new_attempt

_dir_link = dir_link


def test_a_destination_folder_that_is_a_link_leaving_the_output_root_is_never_written(root: Path) -> None:
    w = make_world(root)
    outside = root / "outside"
    outside.mkdir()
    (root / "out").mkdir()
    _dir_link(root / "out" / "Dog", outside)
    result = run_apply(w.store, apply_settings(root, **{"apply.mode": "move"}), execute=True)
    (problem,) = result.problems
    assert problem["relative_path"] == "dogs/1.jpg" and problem["status"] == "conflict"
    assert problem["detail"].startswith("unsafe_path:") and "link or junction" in problem["detail"]
    assert list(outside.iterdir()) == []
    assert (root / "in" / "a" / "dogs" / "1.jpg").read_bytes() == file_bytes("a", "dogs/1.jpg")


def test_a_source_below_a_link_leaving_the_input_root_is_not_touched(root: Path) -> None:
    w = make_world(root)
    elsewhere = root / "elsewhere"
    shutil.move(str(root / "in" / "a" / "dogs"), str(elsewhere))
    _dir_link(root / "in" / "a" / "dogs", elsewhere)
    result = run_apply(w.store, apply_settings(root, **{"apply.mode": "move"}), execute=True)
    details = {p["relative_path"]: (p["status"], p["detail"].split(":", 1)[0]) for p in result.problems}
    assert details == {rel: ("conflict", "unsafe_path") for rel in ("dogs/1.jpg", "dogs/2.jpg", "dogs/3.jpg")}
    assert sorted(p.name for p in elsewhere.iterdir()) == ["1.jpg", "2.jpg", "3.jpg"]


def test_a_source_that_is_a_file_link_is_not_touched(root: Path) -> None:
    w = make_world(root)
    target = root / "in" / "a" / "dogs" / "1.jpg"
    real = root / "real.jpg"
    shutil.move(str(target), str(real))
    try:
        os.symlink(real, target)
    except OSError as exc:
        pytest.skip(f"not_run: this account cannot create a file symlink ({exc})")
    result = run_apply(w.store, apply_settings(root, **{"apply.mode": "move"}), execute=True)
    details = {p["relative_path"]: p["detail"].split(":", 1)[0] for p in result.problems}
    assert details == {"dogs/1.jpg": "unsafe_path"}
    assert os.path.islink(target) and real.read_bytes() == file_bytes("a", "dogs/1.jpg")


@pytest.mark.parametrize(("posix", "refusal"), [(False, False), (True, False), (True, True)])
def test_a_move_across_volumes_copies_verifies_then_removes(
    root: Path, monkeypatch: pytest.MonkeyPatch, posix: bool, refusal: bool
) -> None:
    w = make_world(root)
    before = snapshot(root / "in")
    taken = root / "out" / "Dog" / "1.jpg"
    if posix:
        monkeypatch.setattr(fsops, "os", PosixBranch())
    real_link, real_remove, real_holds = fsops.hard_link, fsops.remove_verified, execute._holds
    verified: list[Path] = []
    checks = threading.local()

    def cross(src: Path, dst: Path) -> str:  # TEST DOUBLE: only links across directories cross volumes
        if src.parent != dst.parent:
            return "cross"
        if refusal:
            if dst == taken:
                taken.write_bytes(b"competitor")
            return "unsupported"
        return real_link(src, dst)

    def holds(dst: Path, expect: str) -> bool:
        result = real_holds(dst, expect)
        if result:
            checks.digest = expect
        return result

    def remove_after_publication(src: Path, tomb: Path, expect: str, capture: Path | None = None) -> bool:
        assert src.exists() and getattr(checks, "digest", None) == expect
        checks.digest = None
        verified.append(src)
        return real_remove(src, tomb, expect, capture)

    monkeypatch.setattr(fsops, "hard_link", cross)
    monkeypatch.setattr(execute, "_holds", holds)
    monkeypatch.setattr(fsops, "remove_verified", remove_after_publication)
    result = run_apply(
        w.store, apply_settings(root, **{"apply.mode": "move", "runtime.retry_limit": 0}), execute=True
    )
    if refusal:
        assert result.counts["failed"] == 9, result.text()
        assert all(
            "atomic no-replace publication requires hard links" in p["detail"] for p in result.problems
        )
        assert taken.read_bytes() == b"competitor" and snapshot(root / "in") == before
        assert snapshot(root / "out") == {str(taken): b"competitor"}
        assert not snapshot(root / "quar") and not verified
        return
    assert result.counts["done"] == 9 and not result.problems, result.text()
    assert len(verified) == 9
    assert snapshot(root / "out") == _expected_out(root)
    assert snapshot(root / "quar") == _expected_quarantine(root, result.plan.apply_run_id)
    assert {p.name for p in (root / "in").rglob("*") if p.is_file()} == {"info.txt"}


@pytest.mark.parametrize("posix", [False, True])
def test_a_file_system_without_hard_links_refuses_posix_publication(
    root: Path, monkeypatch: pytest.MonkeyPatch, posix: bool
) -> None:
    w = make_world(root)
    before = snapshot(root / "in")
    if posix:
        monkeypatch.setattr(fsops, "os", PosixBranch())
    taken = root / "out" / "Dog" / "1.jpg"
    taken.parent.mkdir(parents=True)
    posix_branch = fsops.os.name == "posix"
    if not posix_branch:
        taken.write_bytes(b"not ours")

    def no_links(src: str, dst: str) -> None:  # TEST DOUBLE: a file system without hard links
        if posix_branch and Path(dst) == taken:
            taken.write_bytes(b"not ours")  # competitor arrives at the publication boundary
        raise OSError(errno.EPERM, "hard links are not supported")

    monkeypatch.setattr(fsops.os, "link", no_links)
    result = run_apply(w.store, apply_settings(root, **{"runtime.retry_limit": 0}), execute=True)
    assert taken.read_bytes() == b"not ours"
    if posix_branch:
        assert result.counts["failed"] == 9 and len(result.problems) == 9, result.text()
        assert all(
            "atomic no-replace publication requires hard links" in p["detail"] for p in result.problems
        )
        assert snapshot(root / "in") == before
        assert snapshot(root / "out") == {str(taken): b"not ours"}
        assert not snapshot(root / "quar")
    else:
        assert result.counts["done"] == 8 and result.counts["conflict"] == 1, result.text()
    assert not list((root / "out").rglob("*.part"))


@pytest.mark.parametrize("posix", [False, True])
def test_publish_refuses_an_existing_destination_on_every_path(
    root: Path, monkeypatch: pytest.MonkeyPatch, posix: bool
) -> None:
    if posix:
        monkeypatch.setattr(fsops, "os", PosixBranch())
    part, dst = root / "x.part", root / "x"
    for outcome in ("linked", "unsupported"):
        part.write_bytes(b"new")
        dst.write_bytes(b"old")
        if outcome == "unsupported":
            monkeypatch.setattr(fsops, "hard_link", lambda s, d: "unsupported")  # TEST DOUBLE
            if fsops.os.name == "posix":
                with pytest.raises(OSError) as error:
                    fsops.publish(part, dst)
                assert error.value.errno == errno.ENOTSUP
                assert dst.read_bytes() == b"old" and part.read_bytes() == b"new"
                continue
        assert fsops.publish(part, dst) is False
        assert dst.read_bytes() == b"old" and part.read_bytes() == b"new"
        dst.unlink()
        assert fsops.publish(part, dst) is True
        assert dst.read_bytes() == b"new" and not part.exists()
        dst.unlink()


def test_a_path_longer_than_260_characters_is_copied_and_moved(root: Path) -> None:
    deep = ["d" * 60, "e" * 60, "f" * 60, "g" * 60]
    s = apply_settings(root, **{"apply.mode": "move"})
    src = s.source("a").root.joinpath(*deep, "file.jpg")
    os.makedirs(fsops.native(src.parent), exist_ok=True)
    with open(fsops.native(src), "wb") as fh:
        fh.write(b"deep bytes")
    sha, _ = fsops.hash_file(src)
    dest = s.output_root.joinpath("t" * 60, "u" * 60, "v" * 60, "w" * 60, "file.jpg")
    assert len(str(dest)) > 260 and len(str(src)) > 260
    op = Op("op1", "a", "/".join([*deep, "file.jpg"]), "move", src, (dest,), ("t",), sha)
    rec = _do_op(op, new_attempt(op.op_id, op.destinations, src, removes_source=True), s)
    assert rec["status"] == "done", rec
    assert not fsops.lexists(src) and fsops.hash_file(dest)[0] == sha
