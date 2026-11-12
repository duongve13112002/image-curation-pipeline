"""Unit tests of the review round 1 helpers (T-013b): `fsops.check_under`, `fsops.remove_verified`,
`recover.reconcile` and `readonly.ReadOnlyExport`. The F1 to F8 regressions themselves are in test_apply_fix_round1.py (importable on the round-0
code so they can be shown to fail there); these helpers did not exist in round 0."""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from apply_helpers import apply_settings, make_world
from test_apply_fix_round1 import _link, links  # noqa: F401  # `links` is the fixture that removes the junctions

from curation.apply import ApplyRefused, fsops, run_apply
from curation.apply.journal import INTENT_SCHEMA, INTENTS, SEGMENTS, read_records, unfinished, write_segment
from curation.apply.readonly import ReadOnlyExport
from curation.apply.recover import intent_of, new_attempt, reconcile


def test_a_link_below_a_root_is_refused_even_when_its_target_is_inside_the_root(
    root: Path,
    links: list[Path],  # noqa: F811
) -> None:
    out = root / "out"
    (out / "Cat").mkdir(parents=True)
    _link(links, out / "Dog", out / "Cat")
    for path in (out / "Dog", out / "Dog" / "1.jpg"):
        with pytest.raises(fsops.UnsafePath, match="link or junction"):
            fsops.check_under(path, out)
    with pytest.raises(fsops.UnsafePath, match="link"):
        fsops.ensure_dir(out / "Dog" / "sub", out)
    assert list((out / "Cat").iterdir()) == []
    fsops.check_under(out / "Cat" / "1.jpg", out)  # a plain path below the root passes


# F2/F7: reconciling an interrupted attempt removes only what its intent names and puts its tomb back
def test_reconcile_removes_named_parts_restores_the_tomb_and_closes_the_intent(root: Path) -> None:
    out, src_root, journal = root / "out", root / "in", root / "journal" / "p"
    for d in (out / "Dog", src_root / "dogs", journal / INTENTS, journal / SEGMENTS):
        d.mkdir(parents=True)
    source = src_root / "dogs" / "1.jpg"
    attempt = new_attempt("op1", [out / "Dog" / "1.jpg"], source, removes_source=True)
    assert attempt.tomb is not None
    attempt.parts[0].write_bytes(b"half a copy")  # left by a killed attempt
    attempt.tomb.write_bytes(b"the source")  # renamed away just before its verified removal
    foreign = out / "Dog" / ".op1.0.part"  # the deterministic round-0 name: not named by any intent
    foreign.write_bytes(b"someone's file")
    write_segment(journal / INTENTS, [intent_of("op1", "move", source, attempt)], INTENT_SCHEMA)
    assert len(unfinished(journal)) == 1
    problems = reconcile(journal, INTENTS, SEGMENTS, [out, src_root])
    assert problems == []
    assert not attempt.parts[0].exists() and not attempt.tomb.exists()
    assert source.read_bytes() == b"the source" and foreign.read_bytes() == b"someone's file"
    assert unfinished(journal) == []
    (closing,) = read_records(journal / SEGMENTS)
    assert closing["status"] == "failed" and closing["detail"] == "interrupted_attempt_reconciled"


def test_reconcile_keeps_a_tomb_whose_source_path_was_recreated(root: Path) -> None:
    src_root, journal = root / "in", root / "journal" / "p"
    for d in (src_root, journal / INTENTS, journal / SEGMENTS):
        d.mkdir(parents=True)
    source = src_root / "1.jpg"
    attempt = new_attempt("op1", [], source, removes_source=True)
    assert attempt.tomb is not None
    attempt.tomb.write_bytes(b"the earlier file")
    source.write_bytes(b"a new file in its place")
    write_segment(journal / INTENTS, [intent_of("op1", "quarantine", source, attempt)], INTENT_SCHEMA)
    (problem,) = reconcile(journal, INTENTS, SEGMENTS, [src_root])
    assert problem["status"] == "conflict" and problem["detail"].startswith("tomb_kept")
    assert source.read_bytes() == b"a new file in its place"
    assert attempt.tomb.read_bytes() == b"the earlier file"


# F5: the command's read-only view plans exactly what the storage layer plans, and refuses what it cannot read
def test_the_read_only_view_plans_like_the_storage_layer_and_refuses_other_data_roots(root: Path) -> None:
    w = make_world(root)
    settings = apply_settings(root)
    view = ReadOnlyExport(w.store.settings, root)
    assert run_apply(view, settings).plan.plan_id == run_apply(w.store, settings).plan.plan_id
    with pytest.raises(ApplyRefused, match="check \\(d\\) needs the storage layer"):
        run_apply(view, settings, s8=w.s8_check())
    object_store = SimpleNamespace(backend="object", posix=None, data_root="s3://bucket/data")  # TEST DOUBLE
    with pytest.raises(ApplyRefused, match="posix data root only"):
        ReadOnlyExport(object_store, root)  # type: ignore[arg-type]
    missing = SimpleNamespace(
        backend="posix", posix=w.store.settings.posix, data_root="nowhere"
    )  # TEST DOUBLE
    with pytest.raises(ApplyRefused, match="not a directory"):
        ReadOnlyExport(missing, root)  # type: ignore[arg-type]
    assert not (root / "nowhere").exists()


# F1 class: a source is removed only while it still holds the reference bytes
def test_remove_verified_removes_only_the_expected_bytes(root: Path) -> None:
    path, tomb = root / "f.jpg", root / ".op.tok.tomb"
    path.write_bytes(b"changed")
    other = "sha256:" + hashlib.sha256(b"original").hexdigest()
    assert fsops.remove_verified(path, tomb, other) is False
    assert path.read_bytes() == b"changed" and not tomb.exists()
    same = "sha256:" + hashlib.sha256(b"changed").hexdigest()
    assert fsops.remove_verified(path, tomb, same) is True
    assert not path.exists() and not tomb.exists()
