"""Regression tests of the T-013b review round 1 (F1 to F8; F5 is in test_apply_cli.py, F7 in test_apply_run.py).
Each one fails on the round-0 code (d2b2117) and passes after the fix. Links are junctions on Windows (`dir_link`);
every test removes the links it made as links (`os.rmdir`/`os.unlink` on the link), never by recursing through them."""

from __future__ import annotations

import hashlib
import io
import json
import os
from collections.abc import Iterator
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from apply_helpers import apply_settings, dir_link, file_bytes, make_world, snapshot

from curation.apply import ApplyRefused, fsops, run_apply, run_undo
from curation.apply import execute as ex
from curation.apply.journal import RECORD_SCHEMA, SEGMENTS
from curation.export import LATEST_KEY, read_manifest


def _drop_link(link: Path) -> None:
    """Remove a directory symlink or junction itself (never its target's contents)."""
    if os.path.islink(link):
        os.unlink(link)
    else:
        os.rmdir(link)  # a junction: removes the reparse point only


@pytest.fixture
def links() -> Iterator[list[Path]]:
    made: list[Path] = []
    yield made
    for link in reversed(made):
        if fsops.lexists(link) and fsops.is_link(link):
            _drop_link(link)


def _link(made: list[Path], link: Path, target: Path) -> None:
    dir_link(link, target)
    made.append(link)


# F1: a move deleted a same-size changed source when the destinations already held its old bytes
@pytest.mark.parametrize("mode", ["move", "copy"])
def test_a_same_size_changed_source_is_never_removed_even_if_destinations_hold_the_old_bytes(
    root: Path, mode: str
) -> None:
    w = make_world(root)
    old = {"cats/1.jpg": file_bytes("a", "cats/1.jpg"), "dogs/1.jpg": file_bytes("a", "dogs/1.jpg")}
    for folder, rel in (("Cat", "cats/1.jpg"), ("Feline", "cats/1.jpg"), ("Dog", "dogs/1.jpg")):
        dest = root / "out" / folder / "1.jpg"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(old[rel])  # a destination from an earlier run, holding the manifest's bytes
    new = {rel: data.replace(b"one", b"ONE") for rel, data in old.items()}
    for rel, data in new.items():
        assert len(data) == len(old[rel]) and data != old[rel]
        (root / "in" / "a" / rel).write_bytes(data)
    result = run_apply(w.store, apply_settings(root, **{"apply.mode": mode}), execute=True)
    details = {p["relative_path"]: (p["status"], p["detail"]) for p in result.problems}
    assert details == {rel: ("conflict", "source_changed") for rel in new}, result.text()
    for rel, data in new.items():
        assert (root / "in" / "a" / rel).read_bytes() == data  # the changed original is never removed
    assert (root / "out" / "Dog" / "1.jpg").read_bytes() == old["dogs/1.jpg"]


# F2: undo silently omitted quarantines done before the chunk's outcome segment was written
def test_undo_refuses_an_interrupted_apply_until_execute_reconciles_it(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(root)
    before = snapshot(root / "in")
    real = ex.write_segment

    def crash(directory: Path, records: object, schema: pa.Schema = RECORD_SCHEMA) -> object:
        if directory.name == SEGMENTS:  # TEST DOUBLE: the process dies right before an outcome segment
            raise OSError("simulated crash before the outcome segment")
        return real(directory, records, schema)  # type: ignore[arg-type]

    monkeypatch.setattr(ex, "write_segment", crash)
    # one chunk holds every operation: with several chunks, `pool.map` cancels the queued ones after the first crash,
    # and whether a later chunk had already started is a race (CI run 44742394716, windows 3.12)
    with pytest.raises(OSError, match="simulated crash"):
        run_apply(w.store, apply_settings(root, **{"apply.chunk_ops": 100}), execute=True)
    monkeypatch.setattr(ex, "write_segment", real)
    quarantined = snapshot(root / "quar")
    assert len(quarantined) == 3  # the files were quarantined, no outcome says so
    settings = apply_settings(root)
    plan_id = run_apply(w.store, settings).plan.plan_id
    for execute in (False, True):
        with pytest.raises(ApplyRefused, match="interrupted"):
            run_undo(settings, plan_id, execute=execute)
    again = run_apply(w.store, settings, execute=True)
    assert again.counts["done"] == 9 and not again.problems, again.text()
    undone = run_undo(settings, plan_id, execute=True)
    assert undone.counts["done"] == 3 and not undone.problems, undone.text()
    assert snapshot(root / "in") == before


# F3: undo followed a junction at a quarantine parent and deleted a file outside the quarantine root
def test_undo_never_follows_a_link_below_the_quarantine_root(root: Path, links: list[Path]) -> None:
    w = make_world(root)
    result = run_apply(w.store, apply_settings(root), execute=True)
    qdir = root / "quar" / result.plan.apply_run_id / "a" / "dogs"
    foreign = root / "foreign"
    foreign.mkdir()
    (foreign / "3.jpg").write_bytes(file_bytes("a", "dogs/3.jpg"))  # someone else's file with the same bytes
    (qdir / "3.jpg").unlink()
    qdir.rmdir()
    _link(links, qdir, foreign)
    undone = run_undo(apply_settings(root), result.plan.plan_id, execute=True)
    details = {p["relative_path"]: (p["status"], p["detail"].split(":", 1)[0]) for p in undone.problems}
    assert details == {"dogs/3.jpg": ("conflict", "unsafe_path")}, undone.text()
    assert (foreign / "3.jpg").read_bytes() == file_bytes("a", "dogs/3.jpg")
    assert not (root / "in" / "a" / "dogs" / "3.jpg").exists()


# F4: latest.json checksums were trusted without binding them to the committed S9 state
def test_an_altered_manifest_with_a_matching_altered_latest_json_is_refused(root: Path) -> None:
    w = make_world(root)
    key = json.loads((root / "data" / LATEST_KEY).read_bytes())["manifests"]["a"]
    path = root / "data" / key
    table = read_manifest(path.read_bytes(), name=key)
    rows = table.to_pylist()
    rows[0]["remove"] = not rows[0]["remove"]  # a valid manifest with one decision flipped
    buf = io.BytesIO()
    pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), buf)
    data = buf.getvalue()
    read_manifest(data, name=key)  # still a readable manifest
    path.write_bytes(data)
    latest_path = root / "data" / LATEST_KEY
    doc = json.loads(latest_path.read_bytes())
    doc["files"][key] = dict(doc["files"][key], size=len(data), sha256=hashlib.sha256(data).hexdigest())
    latest_path.write_text(json.dumps(doc), "utf-8")
    before = snapshot(root / "in")
    with pytest.raises(ApplyRefused, match="does not name the committed S9 shard"):
        run_apply(w.store, apply_settings(root), execute=True)
    assert snapshot(root / "in") == before and not (root / "out").exists()


# F6: ensure_dir created directories through a junction before checking it
def test_ensure_dir_creates_nothing_through_a_link(root: Path, links: list[Path]) -> None:
    out, foreign = root / "out", root / "foreign"
    out.mkdir()
    foreign.mkdir()
    _link(links, out / "Dog", foreign)
    try:
        fsops.ensure_dir(out / "Dog" / "sub" / "deeper", out)
    except (ValueError, OSError) as exc:  # UnsafePath; round 0 raised OSError after creating the directories
        refused: Exception | None = exc
    else:
        refused = None
    assert list(foreign.iterdir()) == []  # nothing was created through the junction
    assert isinstance(refused, fsops.UnsafePath) and "link" in str(refused)
    (out / "file").write_bytes(b"x")
    with pytest.raises(fsops.UnsafePath, match="not a directory"):
        fsops.ensure_dir(out / "file" / "sub", out)
    with pytest.raises(fsops.UnsafePath, match="not below"):
        fsops.ensure_dir(root / "elsewhere", out)
    assert not (root / "elsewhere").exists()
    fsops.ensure_dir(out / "Cat" / "sub", out)
    assert (out / "Cat" / "sub").is_dir()


def test_a_journal_plan_directory_that_is_a_link_is_refused(root: Path, links: list[Path]) -> None:
    w = make_world(root)
    settings = apply_settings(root)
    plan = run_apply(w.store, settings).plan
    directory = settings.journal / plan.plan_id.split(":", 1)[1]
    for p in directory.iterdir():
        p.unlink()
    directory.rmdir()
    foreign = root / "foreign"
    foreign.mkdir()
    _link(links, directory, foreign)
    with pytest.raises(ApplyRefused, match="not safe"):
        run_apply(w.store, settings, execute=True)
    with pytest.raises(ApplyRefused, match="not safe"):
        run_undo(settings, plan.plan_id, execute=True)
    assert list(foreign.iterdir()) == []


# F8: an absolute or relative `--plan` escaped `apply.journal`
@pytest.mark.parametrize(
    "plan_id",
    [
        "ABSOLUTE",
        "../outside",
        "sha256:" + "a" * 63,
        "sha256:" + "A" * 64,
        "sha256:" + "a" * 64 + "/..",
        "a" * 64 + "\\..",
        "",
    ],
)
def test_undo_refuses_a_plan_that_is_not_a_plan_id(root: Path, plan_id: str) -> None:
    w = make_world(root)
    settings = apply_settings(root)
    run_apply(w.store, settings, execute=True)
    outside = root / "outside"
    outside.mkdir()
    if plan_id == "ABSOLUTE":  # the absolute path of the real plan directory is still not a plan id
        plan_id = str(next(p for p in settings.journal.iterdir() if p.is_dir()))
    for execute in (False, True):
        with pytest.raises(ApplyRefused, match="is not a plan id"):
            run_undo(settings, plan_id, execute=execute)
