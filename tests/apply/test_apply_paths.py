"""Path hazards of the apply script (T-013b pre-mortem): links and junctions under the input and output roots, a move
across volumes, a file system without hard links, and Windows long paths. The volume and hard-link cases replace one
function with a labelled TEST DOUBLE (monkeypatch) because a second volume or a FAT disk is not available in CI."""

from __future__ import annotations

import errno
import os
import shutil
from pathlib import Path

import pytest
from apply_helpers import apply_settings, dir_link, file_bytes, make_world, snapshot
from test_apply_run import _expected_out, _expected_quarantine

from curation.apply import fsops, run_apply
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


def test_a_move_across_volumes_copies_verifies_then_removes(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(root)
    monkeypatch.setattr(
        fsops, "hard_link", lambda src, dst: "cross"
    )  # TEST DOUBLE: every link crosses a volume
    result = run_apply(w.store, apply_settings(root, **{"apply.mode": "move"}), execute=True)
    assert result.counts["done"] == 9 and not result.problems, result.text()
    assert snapshot(root / "out") == _expected_out(root)
    assert snapshot(root / "quar") == _expected_quarantine(root, result.plan.apply_run_id)
    assert {p.name for p in (root / "in").rglob("*") if p.is_file()} == {"info.txt"}


def test_a_file_system_without_hard_links_still_never_overwrites(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(root)

    def no_links(src: str, dst: str) -> None:  # TEST DOUBLE: a file system without hard links
        raise OSError(errno.EPERM, "hard links are not supported")

    monkeypatch.setattr(fsops.os, "link", no_links)
    taken = root / "out" / "Dog" / "1.jpg"
    taken.parent.mkdir(parents=True)
    taken.write_bytes(b"not ours")
    result = run_apply(w.store, apply_settings(root), execute=True)
    assert result.counts["done"] == 8 and result.counts["conflict"] == 1, result.text()
    assert taken.read_bytes() == b"not ours"
    expected = _expected_out(root)
    expected[str(taken)] = b"not ours"
    assert snapshot(root / "out") == expected
    assert not list((root / "out").rglob("*.part"))


def test_publish_refuses_an_existing_destination_on_every_path(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    part, dst = root / "x.part", root / "x"
    for outcome in ("linked", "unsupported"):
        part.write_bytes(b"new")
        dst.write_bytes(b"old")
        if outcome == "unsupported":
            monkeypatch.setattr(fsops, "hard_link", lambda s, d: "unsupported")  # TEST DOUBLE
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
