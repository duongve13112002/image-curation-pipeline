"""Regression tests for journal-owned names and post-link races."""

import os
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.apply import fsops, recover
from curation.apply.journal import INTENT_SCHEMA, INTENTS, SEGMENTS, write_segment


class PosixBranch:
    name = "posix"

    def __getattr__(self, name: str) -> Any:
        return getattr(os, name)


@pytest.mark.parametrize("folder", ["x.capture", "x.tomb"])
@pytest.mark.parametrize("posix", [False, True])
def test_user_suffix_folder_survives_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, folder: str, posix: bool
) -> None:
    directory = tmp_path / folder
    directory.mkdir()
    source = directory / "image.jpg"
    other = directory / "other.jpg"
    other.write_bytes(b"other image")
    attempt = recover.new_attempt("operation", [directory / "destination.jpg"], source, removes_source=True)
    assert attempt.tomb is not None
    attempt.tomb.write_bytes(b"original image")
    attempt.parts[0].write_bytes(b"partial")
    journal = tmp_path / "journal"
    (journal / INTENTS).mkdir(parents=True)
    (journal / SEGMENTS).mkdir()
    write_segment(journal / INTENTS, [recover.intent_of("operation", "move", source, attempt)], INTENT_SCHEMA)
    if posix:
        monkeypatch.setattr(fsops, "os", PosixBranch())
    assert recover.reconcile(journal, INTENTS, SEGMENTS, [tmp_path]) == []
    assert recover.sweep(journal, SEGMENTS, [tmp_path]) == []
    assert source.read_bytes() == b"original image"
    assert other.read_bytes() == b"other image"
    assert directory.is_dir() and not attempt.parts[0].exists()


@given(
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789._-", min_size=1, max_size=60).filter(
        lambda s: s not in {".", ".."}
    )
)
def test_classifier_matches_only_generated_names(user_name: str) -> None:
    attempt = recover.new_attempt("operation", [Path("dest")], Path("source"), removes_source=True)
    assert attempt.tomb is not None and attempt.capture is not None
    assert recover._classify(attempt.parts[0], "operation", attempt.token) == "part"
    assert recover._classify(attempt.tomb, "operation", attempt.token) == "tomb"
    assert recover._classify(attempt.capture, "operation", attempt.token) == "capture"
    assert recover._classify(Path(user_name) / "entry", "operation", attempt.token) is None
    assert recover._classify(Path(user_name), "operation", attempt.token) is None
    assert recover._classify(attempt.capture.with_name(user_name), "operation", attempt.token) == (
        "capture" if user_name == "entry" else None
    )


def test_publish_preserves_part_if_link_is_replaced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    part, dest, rival = (tmp_path / name for name in ("part", "dest", "rival"))
    part.write_bytes(b"original")
    rival.write_bytes(b"rival")
    real_link = fsops.hard_link

    def compete(src: Path, dst: Path) -> str:
        result = real_link(src, dst)
        os.replace(rival, dest)
        return result

    monkeypatch.setattr(fsops, "os", PosixBranch())
    monkeypatch.setattr(fsops, "hard_link", compete)
    assert not fsops.publish(part, dest)
    assert part.read_bytes() == b"original" and dest.read_bytes() == b"rival"


def test_capture_restore_preserves_capture_if_link_is_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, rival, third = (tmp_path / name for name in ("source", "rival", "third"))
    source.write_bytes(b"original")
    rival.write_bytes(b"rival")
    third.write_bytes(b"third")
    attempt = recover.new_attempt("operation", [], source, removes_source=True)
    assert attempt.tomb is not None and attempt.capture is not None
    real_hard_link, real_link = fsops.hard_link, os.link

    def compete(src: Path, dst: Path) -> str:
        result = real_hard_link(src, dst)
        os.replace(rival, source)
        return result

    def replace_after_restore(src: Any, dst: Any) -> None:
        real_link(src, dst)
        if Path(src) == attempt.capture:
            os.replace(third, source)

    proxy = PosixBranch()
    proxy.link = replace_after_restore  # type: ignore[method-assign]
    monkeypatch.setattr(fsops, "os", proxy)
    monkeypatch.setattr(fsops, "hard_link", compete)
    with pytest.raises(fsops.UnsafePath, match="source changed during restoration"):
        fsops.remove_verified(source, attempt.tomb, "unused", attempt.capture)
    assert attempt.capture.read_bytes() == b"rival"
    assert source.read_bytes() == b"third" and attempt.tomb.read_bytes() == b"original"
