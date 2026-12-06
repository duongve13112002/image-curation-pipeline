"""T-PURGEMODELS: a finished pytest base temp holds no directory name that `purge_tmp.py` protects.

Covers the sweep (`tests/protected_names.py`) that the session fixtures of `tests/conftest.py` and of this tree's
conftest run at the end of a session: it removes every protected-name directory from the session's own base temp, and it
refuses (deleting nothing) when the base temp is not a plain path below the project's `.tmp/`. A real inner pytest run
shows the changed fixtures leave nothing behind, and that without the sweep the very same tests do leave protected names
(so the check is not vacuous). These tests are labelled doubles where they replace the guard's `_remove`.

Platform note (Linux and Windows): junctions and symlinks both through `aw_helpers.make_link`."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from aw_helpers import _load_protected_names, make_link

pn = _load_protected_names()
REPO: Path = pn.REPO
GUARD = pn.guard()
NAMES = sorted(GUARD.PROTECTED_NAMES)


@pytest.fixture
def base(tmp_path: Path) -> Path:
    """A base-temp-like directory below this run's own base temp, which must itself lie under the project's `.tmp`."""
    tmp = Path(os.path.realpath(REPO / ".tmp"))
    if tmp not in Path(os.path.realpath(tmp_path)).parents:
        pytest.skip(
            "run pytest with --basetemp under the project's .tmp/ (the session sweep needs it)"
        )
    target = Path(os.path.realpath(tmp_path)) / "bt"
    target.mkdir()
    return target


def _fill(path: Path) -> None:
    (path / "deep").mkdir(parents=True)
    (path / "deep" / "weights.bin").write_bytes(b"x")
    (path / "top.txt").write_bytes(b"y")


@pytest.mark.parametrize("name", [*NAMES, ".SECRETS", "Models", "PM-State"])
def test_every_protected_name_is_removed_at_any_depth(base: Path, name: str) -> None:
    _fill(base / "a" / "b" / name)
    (base / "a" / "keep").mkdir()
    (base / "a" / "keep" / "file.txt").write_bytes(b"k")
    assert pn.find_protected(base) == [base / "a" / "b" / name]
    assert pn.sweep_protected(base) == 1
    assert pn.find_protected(base) == []
    assert (
        (base / "a" / "b").is_dir()
        and (base / "a" / "keep" / "file.txt").is_file()
        and base.is_dir()
    )


@pytest.mark.parametrize(("parent", "name"), sorted(GUARD.PROTECTED_PAIRS))
def test_a_protected_pair_is_removed(base: Path, parent: str, name: str) -> None:
    _fill(base / "x" / parent / name)
    assert pn.sweep_protected(base) == 1
    assert (base / "x" / parent).is_dir() and not (base / "x" / parent / name).exists()


def test_a_name_next_to_the_protected_one_is_kept(base: Path) -> None:
    for name in ("models-copy", "my.secrets", "run", ".venv2", "model-store"):
        _fill(base / name)
    assert pn.sweep_protected(base) == 0
    assert all(
        (base / n / "top.txt").is_file()
        for n in ("models-copy", "my.secrets", "run", ".venv2", "model-store")
    )


def test_the_sweep_refuses_a_base_temp_outside_the_projects_tmp(tmp_path: Path) -> None:
    outside = tmp_path / "bt"
    _fill(outside / "models")
    with pytest.raises(pn.SweepRefused, match="not below"):
        pn.sweep_protected(outside, project_root=tmp_path / "other-project")
    assert (outside / "models" / "deep" / "weights.bin").is_file()  # nothing was deleted


def test_a_worktree_accepts_a_base_temp_in_the_main_checkouts_tmp_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-AGYTMP: the agy test runner's TEMP is `<main>/.tmp/at/<id8>/t`, outside the worktree; the sweep of a worktree
    accepts that base, but never one in another worktree or outside the main checkout's `.tmp`."""
    main = Path(os.path.realpath(tmp_path)) / "m"
    worktree = main / ".tmp" / "worktrees" / "w"
    worktree.mkdir(parents=True)
    monkeypatch.setattr(GUARD, "PROJECT", worktree)
    runner = main / ".tmp" / "at" / "63aacdc7" / "t" / "pytest-of-x" / "pytest-0"
    runner.mkdir(parents=True)
    assert pn.checked_base(runner, worktree) == runner
    own = worktree / ".tmp" / "b"
    own.mkdir(parents=True)
    assert pn.checked_base(own, worktree) == own
    other = main / ".tmp" / "worktrees" / "v" / ".tmp" / "b"
    other.mkdir(parents=True)
    with pytest.raises(pn.SweepRefused, match="not in the main checkout"):
        pn.checked_base(other, worktree)
    for refused in (main / "data" / "b", worktree / "src" / "b"):
        refused.mkdir(parents=True)
        with pytest.raises(pn.SweepRefused):
            pn.checked_base(refused, worktree)


def test_a_plain_checkout_does_not_accept_its_parents_tmp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a checkout at `<main>/.tmp/worktrees/<n>` gets the main-checkout `.tmp`; any other project keeps its own."""
    project = Path(os.path.realpath(tmp_path)) / "m" / ".tmp" / "other" / "w"
    project.mkdir(parents=True)
    monkeypatch.setattr(GUARD, "PROJECT", project)
    base = project.parent.parent / "at" / "t"
    base.mkdir(parents=True)
    with pytest.raises(pn.SweepRefused, match="not below"):
        pn.checked_base(base, project)


def test_the_sweep_refuses_the_project_root_itself_and_the_tmp_directory(tmp_path: Path) -> None:
    for refused in (REPO, REPO / ".tmp"):
        with pytest.raises(pn.SweepRefused, match="not below"):
            pn.sweep_protected(refused, REPO)


def test_the_sweep_refuses_a_base_temp_inside_a_protected_tree(base: Path) -> None:
    inside = base / "pm-state" / "bt"
    _fill(inside / "runs")
    with pytest.raises(pn.SweepRefused, match="protected tree"):
        pn.sweep_protected(inside)
    assert (inside / "runs" / "top.txt").is_file()


def test_the_sweep_refuses_a_base_temp_reached_through_a_link(base: Path, tmp_path: Path) -> None:
    real = tmp_path / "real-bt"
    _fill(real / "models")
    link = tmp_path / "linked-bt"
    if not make_link(link, real):
        pytest.skip("this platform refuses links")
    with pytest.raises(pn.SweepRefused, match="link or another spelling"):
        pn.sweep_protected(link)
    assert (real / "models" / "top.txt").is_file()


def test_a_link_is_removed_as_an_entry_and_never_followed(base: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious.txt").write_bytes(b"p")
    vault = tmp_path / "vault"
    (vault / ".secrets").mkdir(parents=True)
    (vault / ".secrets" / "key").write_bytes(b"k")
    if not make_link(base / "models", outside) or not make_link(base / "harmless", vault):
        pytest.skip("this platform refuses links")
    # `harmless` is a link: not entered, so the `.secrets` behind it stays unseen
    assert pn.find_protected(base) == [base / "models"]
    assert pn.sweep_protected(base) == 1
    assert not os.path.lexists(base / "models")  # the protected-name link is gone
    assert (outside / "precious.txt").read_bytes() == b"p"  # what it pointed to is untouched
    # a link with another name is left alone, not followed
    assert os.path.lexists(base / "harmless")
    assert (vault / ".secrets" / "key").read_bytes() == b"k"


def test_a_runaway_tree_fails_instead_of_being_swept(
    base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fill(base / "models")
    for index in range(5):
        (base / f"f{index}").mkdir()
    monkeypatch.setattr(pn, "MAX_ENTRIES", 3)
    with pytest.raises(pn.SweepRefused, match="more than 3 entries"):
        pn.sweep_protected(base)
    assert (base / "models" / "top.txt").is_file()


def test_a_failed_removal_is_reported_without_a_name_below_a_secrets_entry(
    base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Labelled double: the guard's `_remove` fails and prints a line for a file under `.secrets`."""
    _fill(base / "p" / ".secrets")

    def failing(path: str, expected: Any = None) -> bool:
        print(f"  could not remove {path}{os.sep}credential-file-name")
        print("  could not remove some other thing")
        return False

    monkeypatch.setattr(GUARD, "_remove", failing)
    with pytest.raises(pn.SweepRefused) as caught:
        pn.sweep_protected(base)
    text = str(caught.value)
    assert "credential-file-name" not in text and "hidden" in text and "some other thing" in text


def _inner_run(inner: Path, plugin_dir: Path | None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    paths = [str(plugin_dir)] if plugin_dir else []
    env["PYTHONPATH"] = os.pathsep.join([*paths, env.get("PYTHONPATH", "")])
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [
        sys.executable,
        "-B",
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "--basetemp",
        str(inner),
    ]
    if plugin_dir:
        command += ["-p", "noop_sweep"]
    command += ["-n", "0", "tests/vlm/test_vlm_secret.py"]
    return subprocess.run(
        command, cwd=REPO, env=env, capture_output=True, text=True, timeout=600, check=False
    )


def test_the_changed_fixtures_leave_no_protected_name_in_the_base_temp(
    base: Path, tmp_path: Path
) -> None:
    """A real inner pytest run of a test file that writes `.secrets/` into its project roots. With the sweep switched off
    by a labelled plugin the protected name is there; with the session fixture as shipped it is not."""
    plugin = tmp_path / "plugin"
    plugin.mkdir()
    (plugin / "noop_sweep.py").write_text(
        "def pytest_collection(session):\n"
        "    import protected_names\n"
        "    protected_names.sweep_protected = lambda *a, **k: 0  # test double: the sweep is off\n",
        encoding="utf-8",
    )
    off = base / "off"
    done = _inner_run(off, plugin)
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    assert pn.find_protected(off), (
        "the control run left no protected name: the check below would prove nothing"
    )

    on = base / "on"
    done = _inner_run(on, None)
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    assert on.is_dir() and any(on.iterdir())
    assert pn.find_protected(on) == []
