"""`tests/scratch_dirs.py` (T-N209, decision 463): unique names under concurrency, refusal outside the project root,
cleanup, and a directory that inherits its parent's access rules (Windows) or follows the umask (POSIX)."""

from __future__ import annotations

import os
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pytest
import scratch_dirs
from scratch_dirs import ScratchRefused, make_scratch_dir, scratch_dir

WINDOWS = sys.platform == "win32"
CHILD = (
    "import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; from scratch_dirs import make_scratch_dir;"
    "root = Path(sys.argv[2]); base = Path(sys.argv[3]);"
    "[print(make_scratch_dir(base, project_root=root, name_chars=2)) for _ in range(int(sys.argv[4]))]"
)


def test_threads_never_share_a_name(tmp_path: Path) -> None:
    made: list[Path] = []
    guard = threading.Lock()

    def work() -> None:
        # two characters: 1296 names, so 8 threads x 40 directories meet collisions often enough to need the retry
        for _ in range(40):
            path = make_scratch_dir(tmp_path / "base", project_root=tmp_path, name_chars=2)
            with guard:
                made.append(path)

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(made) == 320 and len(set(made)) == 320
    assert all(p.is_dir() and p.parent == (tmp_path / "base").resolve() for p in made)


def test_two_processes_never_share_a_name(tmp_path: Path) -> None:
    tests_dir = str(Path(scratch_dirs.__file__).resolve().parent)
    argv = [
        sys.executable,
        "-X",
        "faulthandler",
        "-c",
        CHILD,
        tests_dir,
        str(tmp_path),
        str(tmp_path / "base"),
        "150",
    ]
    children = [subprocess.Popen(argv, stdout=subprocess.PIPE, text=True) for _ in range(2)]
    lines: list[str] = []
    for child in children:
        out, _ = child.communicate(timeout=120)
        assert child.returncode == 0
        lines += out.split()
    assert len(lines) == 300 and len(set(lines)) == 300
    assert all(Path(line).is_dir() for line in lines)


def test_prefix_and_name_length_are_the_caller_s(tmp_path: Path) -> None:
    path = make_scratch_dir(tmp_path / "b", project_root=tmp_path, prefix="run-", name_chars=5)
    assert path.name.startswith("run-") and len(path.name) == len("run-") + 5
    assert path.parent == (tmp_path / "b").resolve() and path.is_dir() and not any(path.iterdir())


def test_a_base_outside_the_root_is_refused_and_nothing_is_made(tmp_path: Path) -> None:
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    with pytest.raises(ScratchRefused, match="outside the project root"):
        make_scratch_dir(outside / "deeper", project_root=root)
    assert not outside.exists()
    with pytest.raises(ScratchRefused, match="outside the project root"):
        make_scratch_dir(root / ".." / "outside", project_root=root)
    assert not outside.exists()


def test_a_link_leaving_the_root_is_refused(tmp_path: Path) -> None:
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    link = root / "link"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except OSError:
        if not WINDOWS:
            raise
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
        if done.returncode:
            pytest.skip("neither a symbolic link nor a junction can be made here")
    with pytest.raises(ScratchRefused, match="outside the project root"):
        make_scratch_dir(link, project_root=root)
    assert not any(outside.iterdir())


@pytest.mark.parametrize("prefix", ["a/b", "a\\b", "c:", "..", "."])
def test_a_prefix_that_is_not_a_plain_name_part_is_refused(tmp_path: Path, prefix: str) -> None:
    with pytest.raises(ScratchRefused, match="prefix"):
        make_scratch_dir(tmp_path, project_root=tmp_path, prefix=prefix)
    assert not any(tmp_path.iterdir())


def test_a_zero_name_length_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ScratchRefused, match="name_chars"):
        make_scratch_dir(tmp_path, project_root=tmp_path, name_chars=0)


def test_a_runaway_collision_loop_ends_with_a_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scratch_dirs, "MAX_ATTEMPTS", 3)
    monkeypatch.setattr(secrets, "choice", lambda alphabet: "a")  # the module object `scratch_dirs` also uses
    assert make_scratch_dir(tmp_path, project_root=tmp_path, name_chars=2).name == "aa"
    with pytest.raises(ScratchRefused, match="no free name"):
        make_scratch_dir(tmp_path, project_root=tmp_path, name_chars=2)
    assert [p.name for p in tmp_path.iterdir()] == ["aa"]


def test_scratch_dir_removes_its_content_and_leaves_the_base(tmp_path: Path) -> None:
    with scratch_dir(tmp_path / "b", project_root=tmp_path) as path:
        (path / "inner").mkdir()
        (path / "inner" / "f.txt").write_text("x", encoding="utf-8")
        kept = path
    assert not kept.exists() and (tmp_path / "b").is_dir()


def test_scratch_dir_removes_the_directory_when_the_body_fails(tmp_path: Path) -> None:
    seen: list[Path] = []
    with pytest.raises(RuntimeError, match="boom"):
        with scratch_dir(tmp_path, project_root=tmp_path) as path:
            seen.append(path)
            raise RuntimeError("boom")
    assert not seen[0].exists()


def _icacls(path: Path) -> str:
    done = subprocess.run(["icacls", str(path)], capture_output=True, text=True, check=True)
    return done.stdout


@pytest.mark.skipif(not WINDOWS, reason="the access list is a Windows property")
def test_windows_directory_inherits_its_parent_access_rules(tmp_path: Path) -> None:
    # `(I)` marks an inherited entry in `icacls` output; it is the entry a sandbox identity's parent grants the user.
    assert "(I)" in _icacls(make_scratch_dir(tmp_path, project_root=tmp_path))


# First releases whose `os.mkdir(path, 0o700)` restricts the Windows DACL (docs.python.org `os.mkdir`: "Changed in
# version 3.11.10" and "3.12.4"; note N223). Python 3.12.4 and later include 3.13 (assumption in N223); 3.11.0-3.11.9
# and 3.10 and older create an inheriting directory, which is the CPython behaviour, not a defect of this project.
MKDTEMP_OWNER_ONLY = (3, 11, 10) <= sys.version_info[:3] < (3, 12) or sys.version_info[:3] >= (3, 12, 4)


@pytest.mark.skipif(not WINDOWS, reason="the access list is a Windows property")
@pytest.mark.skipif(
    not MKDTEMP_OWNER_ONLY,
    reason="CPython before 3.11.10 / 3.12.4 gives an mkdtemp directory its parent's inherited access rules (N223)",
)
def test_windows_mkdtemp_directory_does_not_inherit(tmp_path: Path) -> None:
    """The reason for the helper (note N209): this fails the day CPython stops making mkdtemp directories owner-only
    on a version that has the restriction. The helper itself is tested on every version by the inheritance test above."""
    path = Path(tempfile.mkdtemp(dir=tmp_path))
    try:
        assert "(I)" not in _icacls(path)
    finally:
        shutil.rmtree(path, ignore_errors=True)


@pytest.mark.skipif(WINDOWS, reason="mode bits are a POSIX property")
def test_posix_directory_follows_the_umask(tmp_path: Path) -> None:
    mask = os.umask(0)
    os.umask(mask)
    path = make_scratch_dir(tmp_path, project_root=tmp_path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o777 & ~mask
