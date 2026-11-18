"""T-012e: the guard that keeps tests from writing into the checkout they run in (`tests/checkout_guard.py`), and the proof
that the helper which wrote tiny weight files into the repository's `models/` now refuses a root that is the checkout.

Platform note (Linux and Python 3.11): `pathlib` and a temporary fake repository only; no link, signal or OS call."""

from __future__ import annotations

from pathlib import Path

import pytest

import checkout_guard as guard
from gp_helpers import MODEL_IDS, MODELS_DIR, write_model_files


def _fake_repo(base: Path) -> Path:
    repo = base / "repo"
    for name in (*guard.GUARDED_TREES, ".tmp", "src"):
        (repo / name).mkdir(parents=True)
    return repo


def test_the_checkout_itself_and_its_guarded_trees_are_refused() -> None:
    for target in (
        guard.REPO,
        guard.REPO / "models",
        guard.REPO / "models" / "m" / "weights.bin",
        guard.REPO / "src",
    ):
        with pytest.raises(guard.CheckoutWriteError, match="inside"):
            guard.refuse_checkout_target(target)


def test_a_relative_root_is_resolved_before_the_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(guard.REPO)  # `Path(".")` is then the checkout: the shape of the defect
    with pytest.raises(guard.CheckoutWriteError):
        guard.refuse_checkout_target(Path("."))
    with pytest.raises(guard.CheckoutWriteError):
        guard.refuse_checkout_target(Path("models"))


def test_a_path_under_dot_tmp_or_outside_the_repository_is_accepted(tmp_path: Path) -> None:
    repo = _fake_repo(tmp_path)
    assert (
        guard.refuse_checkout_target(repo / ".tmp" / "t" / "p", repo=repo)
        == (repo / ".tmp" / "t" / "p").resolve()
    )
    assert (
        guard.refuse_checkout_target(tmp_path / "elsewhere", repo=repo) == (tmp_path / "elsewhere").resolve()
    )
    for target in (repo, repo / "models", repo / ".cache" / "x", repo / "data", repo / ".tmpx"):
        with pytest.raises(guard.CheckoutWriteError):
            guard.refuse_checkout_target(target, repo=repo)


def test_the_helper_that_writes_tiny_weights_refuses_the_checkout_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = guard.snapshot()
    for root in (guard.REPO, Path(".")):
        monkeypatch.chdir(guard.REPO)
        with pytest.raises(guard.CheckoutWriteError):
            write_model_files(root)
    guard.assert_unchanged(before)  # nothing was added under models/, .cache/ or data/


def test_the_helper_still_writes_under_a_temporary_root(root: Path) -> None:
    registry = write_model_files(root)
    assert set(registry) == set(MODEL_IDS)
    assert all((root / MODELS_DIR / model_id / "weights.bin").is_file() for model_id in MODEL_IDS)


def test_the_session_check_reports_an_added_a_removed_and_a_changed_file(tmp_path: Path) -> None:
    repo = _fake_repo(tmp_path)
    (repo / "models" / "keep.bin").write_bytes(b"1234")
    (repo / "models" / "gone.bin").write_bytes(b"x")
    (repo / "data" / "t.parquet").write_bytes(b"abc")
    before = guard.snapshot(repo)
    guard.assert_unchanged(before, repo)  # an untouched tree passes
    (repo / ".tmp" / "scratch.txt").write_text("a test may write here", encoding="utf-8")
    (repo / "src" / "m.py").write_text("outside the guarded trees", encoding="utf-8")
    guard.assert_unchanged(before, repo)
    (repo / "models" / "new" / "weights.bin").parent.mkdir()
    (repo / "models" / "new" / "weights.bin").write_bytes(b"w")
    (repo / "models" / "gone.bin").unlink()
    (repo / "data" / "t.parquet").write_bytes(b"abcdef")  # other size
    with pytest.raises(guard.CheckoutWriteError) as caught:
        guard.assert_unchanged(before, repo)
    text = str(caught.value)
    assert "added: models/new/weights.bin" in text
    assert "removed: models/gone.bin" in text
    assert "changed: data/t.parquet" in text
    assert "keep.bin" not in text and "scratch" not in text and "m.py" not in text
