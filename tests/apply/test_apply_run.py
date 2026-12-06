"""The apply script end to end on a real S8 -> S9 export over a tiny synthetic tree (T-013b): dry run, copy, move,
quarantine, delete, resume, undo, conflicts and the stale-manifest checks (a) to (d)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from apply_helpers import NOTES, PATHS, World, apply_settings, cid, file_bytes, make_world, snapshot
from s9_helpers import export_block

from curation.apply import ApplyLocked, ApplyRefused, run_apply, run_undo
from curation.apply.journal import SEGMENTS, plan_dir, read_plan
from curation.apply.lock import journal_lock
from curation.export import LATEST_KEY


def _suffixed(source: str, rel: str) -> str:
    stem, ext = rel.rsplit("/", 1)[-1].rsplit(".", 1)
    digest = hashlib.sha256((source + "\0" + rel).encode()).hexdigest()
    return f"{stem}~{digest[:8]}.{ext}"


def _expected_out(root: Path) -> dict[str, bytes]:
    out, b = root / "out", file_bytes
    return {
        str(out / "Cat" / "1.jpg"): b("a", "cats/1.jpg"),
        str(out / "Feline" / "1.jpg"): b("a", "cats/1.jpg"),
        str(out / "Dog" / "1.jpg"): b("a", "dogs/1.jpg"),
        str(out / "_untagged" / _suffixed("a", "cats/2.jpg")): b("a", "cats/2.jpg"),
        str(out / "_untagged" / _suffixed("a", "dogs/2.jpg")): b("a", "dogs/2.jpg"),
        str(out / "_untagged" / _suffixed("f", "free/2.jpg")): b("f", "free/2.jpg"),
        str(out / "_untagged" / "1.jpg"): b("f", "free/1.jpg"),
    }


def _expected_quarantine(root: Path, run: str) -> dict[str, bytes]:
    q = root / "quar" / run / "a"
    return {str(q / rel): file_bytes("a", rel) for rel in ("cats/3.jpg", "notes.txt", "dogs/3.jpg")}


def _inputs(root: Path) -> dict[str, bytes]:
    return snapshot(root / "in")


def test_dry_run_writes_only_the_plan_and_report(root: Path) -> None:
    w = make_world(root)
    before = _inputs(root)
    result = run_apply(w.store, apply_settings(root))
    assert not result.executed
    assert _inputs(root) == before
    assert not (root / "out").exists() and not (root / "quar").exists()
    files = sorted(p.name for p in result.directory.iterdir())
    assert files == ["plan.parquet", "plan_report.json"]
    report = json.loads((result.directory / "plan_report.json").read_text("utf-8"))
    assert report["rows_per_kind"] == {"copy": 6, "move": 0, "quarantine": 3, "delete": 0, "skip": 1}
    assert report["rows_per_note"] == {"concept_file": 1}
    assert report["checks"]["d_decisions_current"].startswith("not_run")
    assert report["unverified_rows"] == 1  # notes.txt has no content id
    plan = {r["relative_path"]: r for r in read_plan(result.directory).to_pylist()}
    assert plan["cats/info.txt"]["kind"] == "skip" and plan["cats/info.txt"]["destinations"] == []


def test_execute_copies_into_tag_and_untagged_folders_and_quarantines_removed_rows(root: Path) -> None:
    w = make_world(root)
    result = run_apply(w.store, apply_settings(root), execute=True, s8=w.s8_check())
    assert result.counts == {"done_earlier": 0, "done": 9, "conflict": 0, "failed": 0}, result.text()
    assert result.plan.summary()["checks"]["d_decisions_current"] == "passed"
    assert snapshot(root / "out") == _expected_out(root)
    assert snapshot(root / "quar") == _expected_quarantine(root, result.plan.apply_run_id)
    kept = {k for k, v in PATHS.items() if k[1] not in ("cats/3.jpg", "notes.txt", "dogs/3.jpg")}
    for source, rel in kept:  # copy mode: kept originals stay, the concept file is untouched
        assert (root / "in" / source / rel).read_bytes() == file_bytes(source, rel)
    for rel in ("cats/3.jpg", "notes.txt", "dogs/3.jpg"):
        assert not (root / "in" / "a" / rel).exists()
    assert not list((root / "out").rglob("*.part")) and not list((root / "quar").rglob("*.part"))


def test_a_rerun_is_a_resume_that_changes_nothing(root: Path) -> None:
    w = make_world(root)
    first = run_apply(w.store, apply_settings(root), execute=True)
    tree = {p: Path(p).stat().st_mtime_ns for p in snapshot(root / "out", root / "quar")}
    again = run_apply(w.store, apply_settings(root, **{"apply.workers": 1}), execute=True)
    assert again.plan.plan_id == first.plan.plan_id  # workers are not in the plan id
    assert again.counts == {"done_earlier": 9, "done": 0, "conflict": 0, "failed": 0}
    assert {p: Path(p).stat().st_mtime_ns for p in snapshot(root / "out", root / "quar")} == tree


@pytest.mark.parametrize(
    "lost", [("segments",), ("segments", "intents")]
)  # journal.SEGMENTS, journal.INTENTS
def test_a_lost_journal_resumes_from_identical_destinations_and_keeps_a_foreign_part(
    root: Path, lost: tuple[str, ...]
) -> None:
    w = make_world(root)
    first = run_apply(w.store, apply_settings(root), execute=True)
    for sub in lost:
        for seg in (first.directory / sub).iterdir():
            seg.unlink()  # a kill after the file operations, before any outcome segment was written
    dest = root / "out" / "Dog" / "1.jpg"
    op = next(o for o in first.plan.ops if o.relative_path == "dogs/1.jpg")
    # F7: a file with the deterministic name the round-0 code used (`.{op_id}.0.part`) is not proven ours by any
    # intent of this journal, so it is kept, whoever wrote it
    foreign = dest.parent / f".{op.op_id}.0.part"
    foreign.write_bytes(b"someone's file")
    again = run_apply(w.store, apply_settings(root), execute=True)
    assert again.counts["done"] == 9 and again.counts["conflict"] == 0, again.text()
    assert foreign.read_bytes() == b"someone's file"
    foreign.unlink()
    assert snapshot(root / "out") == _expected_out(root)
    assert snapshot(root / "quar") == _expected_quarantine(root, first.plan.apply_run_id)


def test_undo_restores_every_quarantined_file_byte_for_byte(root: Path) -> None:
    w = make_world(root)
    before = _inputs(root)
    result = run_apply(w.store, apply_settings(root), execute=True)
    settings = apply_settings(root)
    dry = run_undo(settings, result.plan.plan_id)
    assert len(dry.restores) == 3 and not dry.executed
    assert snapshot(root / "quar") == _expected_quarantine(root, result.plan.apply_run_id)
    undone = run_undo(settings, result.plan.plan_id, execute=True)
    assert undone.counts == {"done_earlier": 0, "done": 3, "conflict": 0, "failed": 0}, undone.text()
    assert _inputs(root) == before
    assert snapshot(root / "quar") == {}
    again = run_undo(settings, result.plan.plan_id, execute=True)
    assert again.counts["done_earlier"] == 3 and again.counts["done"] == 0


def test_undo_never_overwrites_an_original_path_holding_other_bytes(root: Path) -> None:
    w = make_world(root)
    result = run_apply(w.store, apply_settings(root), execute=True)
    (root / "in" / "a" / "dogs" / "3.jpg").write_bytes(b"a new file in its place")
    undone = run_undo(apply_settings(root), result.plan.plan_id, execute=True)
    assert undone.counts["conflict"] == 1 and undone.counts["done"] == 2
    assert (root / "in" / "a" / "dogs" / "3.jpg").read_bytes() == b"a new file in its place"
    quarantined = root / "quar" / result.plan.apply_run_id / "a" / "dogs" / "3.jpg"
    assert quarantined.read_bytes() == file_bytes("a", "dogs/3.jpg")


def test_move_mode_moves_kept_files_and_a_multi_tag_row_lands_in_every_tag_folder(root: Path) -> None:
    w = make_world(root)
    result = run_apply(w.store, apply_settings(root, **{"apply.mode": "move"}), execute=True)
    assert result.counts["done"] == 9, result.text()
    assert snapshot(root / "out") == _expected_out(root)
    remaining = {str(Path(p).relative_to(root / "in")).replace("\\", "/") for p in _inputs(root)}
    assert remaining == {"a/cats/info.txt"}  # only the concept file stays
    detail = {r["relative_path"]: r for r in result.problems}
    assert not detail


def test_an_existing_different_destination_is_a_conflict_and_is_left_alone(root: Path) -> None:
    w = make_world(root)
    dest = root / "out" / "Dog" / "1.jpg"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"someone else's file")
    same = root / "out" / "Cat" / "1.jpg"
    same.parent.mkdir(parents=True)
    same.write_bytes(file_bytes("a", "cats/1.jpg"))
    result = run_apply(w.store, apply_settings(root, **{"apply.mode": "move"}), execute=True)
    assert result.counts["conflict"] == 1 and result.counts["done"] == 8
    (problem,) = result.problems
    assert problem["relative_path"] == "dogs/1.jpg" and problem["detail"].startswith("destination_differs")
    assert dest.read_bytes() == b"someone else's file"
    assert (root / "in" / "a" / "dogs" / "1.jpg").exists()  # a move never removes a source it could not place
    assert (
        same.read_bytes() == file_bytes("a", "cats/1.jpg")
        and not (root / "in" / "a" / "cats" / "1.jpg").exists()
    )


def test_a_source_changed_after_the_manifest_is_not_copied(root: Path) -> None:
    w = make_world(root)
    (root / "in" / "a" / "dogs" / "1.jpg").write_bytes(b"changed after the manifest")
    result = run_apply(w.store, apply_settings(root, **{"apply.mode": "move"}), execute=True)
    (problem,) = result.problems
    assert problem["relative_path"] == "dogs/1.jpg" and problem["detail"] == "source_changed"
    assert not (root / "out" / "Dog" / "1.jpg").exists()
    assert (root / "in" / "a" / "dogs" / "1.jpg").read_bytes() == b"changed after the manifest"
    assert not list((root / "out").rglob("*.part"))


def test_a_changed_multi_tag_source_is_copied_nowhere(root: Path) -> None:
    w = make_world(root)
    (root / "in" / "a" / "cats" / "1.jpg").write_bytes(b"changed after the manifest")
    result = run_apply(w.store, apply_settings(root), execute=True)
    details = {p["relative_path"]: p["detail"] for p in result.problems}
    assert details == {"cats/1.jpg": "source_changed"}
    assert not (root / "out" / "Cat").exists() or not list((root / "out" / "Cat").iterdir())
    assert not (root / "out" / "Feline").exists() or not list((root / "out" / "Feline").iterdir())


def test_a_conflict_resolved_by_the_user_is_done_on_the_next_run(root: Path) -> None:
    w = make_world(root)
    blocker = root / "out" / "Dog" / "1.jpg"
    blocker.parent.mkdir(parents=True)
    blocker.write_bytes(b"in the way")
    first = run_apply(w.store, apply_settings(root), execute=True)
    assert first.counts["conflict"] == 1
    blocker.unlink()
    again = run_apply(w.store, apply_settings(root), execute=True)
    assert again.counts == {"done_earlier": 8, "done": 1, "conflict": 0, "failed": 0}, again.text()
    assert snapshot(root / "out") == _expected_out(root)


def test_undo_refuses_a_quarantined_file_whose_bytes_changed(root: Path) -> None:
    w = make_world(root)
    result = run_apply(w.store, apply_settings(root), execute=True)
    quarantined = root / "quar" / result.plan.apply_run_id / "a" / "dogs" / "3.jpg"
    quarantined.write_bytes(b"edited in quarantine")
    undone = run_undo(apply_settings(root), result.plan.plan_id, execute=True)
    details = {p["relative_path"]: p["detail"] for p in undone.problems}
    assert details == {"dogs/3.jpg": "quarantined_file_changed"}
    assert not (root / "in" / "a" / "dogs" / "3.jpg").exists()
    assert quarantined.read_bytes() == b"edited in quarantine"


def test_delete_mode_needs_check_d_and_never_deletes_a_row_without_content_id(root: Path) -> None:
    w = make_world(root)
    settings = apply_settings(root, **{"apply.remove_mode": "delete"})
    with pytest.raises(ApplyRefused, match="check \\(d\\)"):
        run_apply(w.store, settings)
    before = _inputs(root)
    result = run_apply(w.store, settings, execute=True, s8=w.s8_check())
    assert result.counts["done"] == 9, result.text()
    kinds = {o.relative_path: o.kind for o in result.plan.ops}
    assert kinds["cats/3.jpg"] == kinds["dogs/3.jpg"] == "delete" and kinds["notes.txt"] == "quarantine"
    assert (
        not (root / "in" / "a" / "cats" / "3.jpg").exists()
        and not (root / "in" / "a" / "dogs" / "3.jpg").exists()
    )
    assert snapshot(root / "quar") == {
        str(root / "quar" / result.plan.apply_run_id / "a" / "notes.txt"): NOTES
    }
    assert len(before) - len(_inputs(root)) == 3


def test_delete_refuses_a_source_whose_bytes_changed(root: Path) -> None:
    w = make_world(root)
    (root / "in" / "a" / "dogs" / "3.jpg").write_bytes(b"not the rejected bytes any more")
    settings = apply_settings(root, **{"apply.remove_mode": "delete"})
    result = run_apply(w.store, settings, execute=True, s8=w.s8_check())
    (problem,) = result.problems
    assert problem["relative_path"] == "dogs/3.jpg" and problem["detail"] == "source_changed"
    assert (root / "in" / "a" / "dogs" / "3.jpg").exists()


def _tamper_latest(root: Path, **changes: object) -> None:
    path = root / "data" / LATEST_KEY
    doc = json.loads(path.read_bytes())
    doc.update(changes)
    path.write_text(json.dumps(doc), "utf-8")


@pytest.mark.parametrize(
    "case", ["no_latest", "altered_manifest", "export_block_changed", "attempt_mismatch"]
)
def test_a_stale_or_altered_export_is_refused_and_nothing_is_written(root: Path, case: str) -> None:
    w = make_world(root)
    settings = apply_settings(root)
    if case == "no_latest":
        (root / "data" / LATEST_KEY).unlink()
        match = "no S9 export"
    elif case == "altered_manifest":
        manifest = root / "data" / json.loads((root / "data" / LATEST_KEY).read_bytes())["manifests"]["a"]
        data = bytearray(manifest.read_bytes())
        data[-20] ^= 0xFF
        manifest.write_bytes(bytes(data))
        match = "not the published one"
    elif case == "export_block_changed":
        block = export_block()
        block["remove"]["no_match"] = True
        settings = apply_settings(root, export=block)
        match = "export block of the profile changed"
    else:
        _tamper_latest(root, attempt_id="another-attempt")
        match = "does not name the committed S9 shard"
    before = _inputs(root)
    with pytest.raises(ApplyRefused, match=match):
        run_apply(w.store, settings, execute=True)
    assert _inputs(root) == before and not (root / "out").exists() and not (root / "journal").exists()


def test_check_d_refuses_decisions_that_are_no_longer_current(root: Path) -> None:
    w = make_world(root)
    w.inputs.digest = "g2"  # an earlier stage was rerun: the committed decisions are stale
    with pytest.raises(ApplyRefused, match="not current"):
        run_apply(w.store, apply_settings(root), execute=True, s8=w.s8_check())
    assert not (root / "out").exists()


def test_a_named_manifest_must_be_the_published_one_and_selects_its_source(root: Path) -> None:
    w = make_world(root)
    key = json.loads((root / "data" / LATEST_KEY).read_bytes())["manifests"]["f"]
    published = (root / "data" / key).read_bytes()
    result = run_apply(w.store, apply_settings(root), manifest_bytes=published)
    assert list(result.plan.current.manifests) == ["f"]
    with pytest.raises(ApplyRefused, match="not one of the manifests"):
        run_apply(w.store, apply_settings(root), manifest_bytes=published + b"x")


def test_a_manifest_without_content_id_is_refused(root: Path) -> None:
    block = export_block()
    block["extra_columns"] = ["outcome"]
    w = make_world(root, export=block)
    with pytest.raises(ApplyRefused, match="no content_id column"):
        run_apply(w.store, apply_settings(root, export=block))


def test_a_second_run_on_one_journal_is_refused_while_the_lock_is_held(root: Path) -> None:
    w = make_world(root)
    settings = apply_settings(root)
    first = run_apply(w.store, settings)  # a dry run creates the plan directory
    assert plan_dir(settings.journal, first.plan.plan_id).is_dir()
    with journal_lock(settings.journal):
        with pytest.raises(ApplyLocked):
            run_apply(w.store, settings, execute=True)
        with pytest.raises(ApplyLocked):
            run_undo(settings, first.plan.plan_id, execute=True)
    assert not (root / "out").exists()


def test_chunk_ops_sets_the_number_of_journal_segments(root: Path) -> None:
    w = make_world(root)
    result = run_apply(w.store, apply_settings(root, **{"apply.chunk_ops": 4}), execute=True)
    assert len(list((result.directory / SEGMENTS).iterdir())) == 3  # 9 operations in chunks of 4
    w2 = make_world(root / "second")
    result2 = run_apply(w2.store, apply_settings(root / "second", **{"apply.chunk_ops": 10}), execute=True)
    assert len(list((result2.directory / SEGMENTS).iterdir())) == 1


def _world_ok(w: World) -> None:
    assert w.store is not None


def test_the_cid_helper_matches_the_written_bytes(root: Path) -> None:
    w = make_world(root)
    _world_ok(w)
    assert (
        cid("c1")
        == "sha256:" + hashlib.sha256((root / "in" / "a" / "cats" / "1.jpg").read_bytes()).hexdigest()
    )


def test_smoke_purpose_refuses_execute_and_writes_nothing(root: Path) -> None:
    w = make_world(root, purpose="smoke")
    before = snapshot(root / "in")
    with pytest.raises(ApplyRefused, match="smoke"):
        run_apply(w.store, apply_settings(root, purpose="smoke"), execute=True)
    assert snapshot(root / "in") == before
    assert not (root / "out").exists() and not (root / "quar").exists() and not (root / "journal").exists()


def test_smoke_purpose_allows_dry_run_and_reports_purpose(root: Path) -> None:
    w = make_world(root, purpose="smoke")
    dry = run_apply(w.store, apply_settings(root, purpose="smoke"), execute=False)
    assert not dry.executed and "profile purpose: smoke" in dry.text()
    assert not (root / "out").exists() and not (root / "quar").exists()


def test_production_purpose_executes_and_reports_purpose(root: Path) -> None:
    w = make_world(root, purpose="production")
    result = run_apply(w.store, apply_settings(root, purpose="production"), execute=True)
    assert result.executed and "profile purpose: production" in result.text()
    assert snapshot(root / "out") == _expected_out(root)


def test_undo_works_regardless_of_purpose(root: Path) -> None:
    w_smoke = make_world(root / "s", purpose="smoke")
    s_smoke = apply_settings(root / "s", purpose="smoke")
    dry = run_apply(w_smoke.store, s_smoke, execute=False)
    assert not run_undo(s_smoke, dry.plan.plan_id, execute=False).executed
    assert run_undo(s_smoke, dry.plan.plan_id, execute=True).executed

    w_prod = make_world(root / "p", purpose="production")
    s_prod = apply_settings(root / "p", purpose="production")
    before = snapshot(root / "p" / "in")
    ran = run_apply(w_prod.store, s_prod, execute=True)
    s_as_smoke = apply_settings(root / "p", purpose="smoke")
    undone = run_undo(s_as_smoke, ran.plan.plan_id, execute=True)
    assert undone.executed and undone.counts.get("done", 0) > 0
    assert snapshot(root / "p" / "in") == before
