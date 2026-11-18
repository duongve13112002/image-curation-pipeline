"""Path rules: containment after links, `..`, credential paths under `.secrets/` and never touched."""

from __future__ import annotations

import builtins
import io
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from curation.profile import paths as P
from curation.profile import thaw
from profile_helpers import get_path, has_problem, load_data, problems_of, set_path


def make_dir_link(link: Path, target: Path) -> bool:
    """A directory symlink, or a junction on Windows; False when neither can be created here."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if sys.platform == "win32":
        done = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=False
        )
        return done.returncode == 0
    return False


@pytest.mark.parametrize("text", ["a/b", "x.txt", "./a"])
def test_relative_paths_are_accepted(tmp_path: Path, text: str) -> None:
    assert P.check_relative(tmp_path, text) is None


@pytest.mark.parametrize(
    "text", ["/abs/x", "C:\\x", "C:/x", "\\\\host\\share\\x", "..", "a/../b", "a\\..\\b", "../a"]
)
def test_relative_kind_refuses_absolute_and_parent_segments(tmp_path: Path, text: str) -> None:
    assert P.check_relative(tmp_path, text)


@pytest.mark.parametrize("text", ["a\\b", "sub\\file.txt", ".\\a", "a/b\\c"])
def test_a_backslash_in_a_relative_path_is_refused_by_every_check_on_every_platform(
    tmp_path: Path, text: str
) -> None:
    """The same text must name the same place on Windows and Linux, so a backslash is never a separator."""
    for check in (P.check_relative, P.check_project_dir, P.check_data_path, P.check_secret_path):
        message = check(tmp_path, text)
        assert message and "backslash" in message, (check.__name__, text)
    assert "backslash" in (P.check_parent_profile(text) or "")
    assert P.check_parent_profile("../a.yaml") is None


@pytest.mark.skipif(sys.platform == "win32", reason="a backslash is a path separator on Windows")
def test_on_linux_a_backslash_never_becomes_one_file_name_inside_the_project(tmp_path: Path) -> None:
    """On Linux `a\\b` is a single file name; the rule refuses it rather than letting it slip past the segment checks."""
    (tmp_path / "a\\b").mkdir()
    # the odd name really exists here, so a `Path` based check would see one segment
    assert (tmp_path / "a\\b").is_dir()
    assert "backslash" in (P.check_data_path(tmp_path, "a\\b") or "")
    # the parent segment is refused in backslash form too
    assert P.check_project_dir(tmp_path, "a\\..\\..\\x")


@pytest.mark.parametrize("text", ["a/..b", "a/b..", "..a", "a/.../b", "a/b.c"])
def test_dots_inside_a_name_are_not_parent_segments(text: str) -> None:
    assert not P.has_parent_segment(text)


def test_project_dir_stays_inside_the_project(tmp_path: Path) -> None:
    root = tmp_path / "project"
    # not `models`: the purge guard refuses a tree holding that name, and the rule is the same for any project directory
    (root / "store").mkdir(parents=True)
    assert P.check_project_dir(root, "store") is None
    assert P.check_project_dir(root, "store/sub") is None  # need not exist
    assert P.check_project_dir(root, str(root / "store")) is None
    assert P.check_project_dir(root, "../models")
    assert P.check_project_dir(root, "models\\..\\..\\x")
    assert P.check_project_dir(root, str(tmp_path / "outside"))


def test_project_dir_refuses_a_link_that_leaves_the_project(tmp_path: Path) -> None:
    root, outside = tmp_path / "project", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    if not make_dir_link(root / "linked", outside):
        pytest.skip("no symlink or junction available in this environment")
    message = P.check_project_dir(root, "linked/inner")
    assert message and "outside the project root" in message


def test_data_path_allows_absolute_anywhere_and_contains_relative(tmp_path: Path) -> None:
    root, outside = tmp_path / "project", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    assert P.check_data_path(root, "data/work") is None
    assert P.check_data_path(root, str(outside / "work")) is None  # decision 56
    assert P.check_data_path(root, "../work")
    if make_dir_link(root / "linked", outside):
        assert P.check_data_path(root, "linked/work")


@pytest.mark.skipif(sys.platform == "win32", reason="a drive-less rooted path is absolute on POSIX")
def test_a_windows_absolute_path_is_refused_on_posix(tmp_path: Path) -> None:
    assert P.check_data_path(tmp_path, "C:\\data\\work")


@pytest.mark.skipif(
    sys.platform != "win32", reason="a rooted path without a drive is not absolute on Windows"
)
def test_a_posix_absolute_path_is_refused_on_windows(tmp_path: Path) -> None:
    assert P.check_data_path(tmp_path, "/data/work")


@pytest.mark.parametrize(
    "text",
    [".secrets/k.json", ".secrets/sub/k.json", "./.secrets/k.json", ".secrets//k.json"],
)
def test_credential_paths_under_secrets_are_accepted(tmp_path: Path, text: str) -> None:
    assert P.check_secret_path(tmp_path, text) is None


@pytest.mark.parametrize(
    "text",
    [
        "k.json",
        "secrets/k.json",
        ".secrets",
        ".secrets/",
        ".secrets\\",
        ".secrets/../k.json",
        ".secrets/sub/../../k.json",
        "x/.secrets/k.json",
        ".secretsX/k.json",
        "..",
        "",
    ],
)
def test_credential_paths_outside_secrets_or_with_parent_segments_are_refused(
    tmp_path: Path, text: str
) -> None:
    assert P.check_secret_path(tmp_path, text)


def test_absolute_credential_paths_must_be_inside_the_projects_secrets(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    assert P.check_secret_path(root, str(root / ".secrets" / "k.json")) is None
    assert P.check_secret_path(root, str(root / ".secrets" / "a" / "k.json")) is None
    assert P.check_secret_path(root, str(root / "k.json"))
    assert P.check_secret_path(root, str(root / ".secrets"))
    assert P.check_secret_path(root, str(tmp_path / ".secrets" / "k.json"))  # another project's folder
    assert P.check_secret_path(root, str(root / ".secretsX" / "k.json"))


def test_a_secrets_folder_that_is_a_link_leaving_the_project_is_refused(tmp_path: Path) -> None:
    root, outside = tmp_path / "project", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    if not make_dir_link(root / ".secrets", outside):
        pytest.skip("no symlink or junction available in this environment")
    assert P.check_secret_path(root, ".secrets/k.json")


@pytest.mark.skipif(sys.platform != "win32", reason="case-insensitive file names")
def test_secret_folder_name_is_matched_case_insensitively_on_windows(tmp_path: Path) -> None:
    assert P.check_secret_path(tmp_path, ".SECRETS/k.json") is None


def test_the_credential_file_is_never_opened_stat_ed_listed_or_read(
    root: Path, ready: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    secrets = root / ".secrets"
    secrets.mkdir()
    canary = secrets / "object-store.json"
    canary.write_text("canary-not-a-credential", encoding="utf-8")  # present: it must still never be touched
    set_path(ready, "storage.object.credentials.key_file", ".secrets/object-store.json")
    set_path(ready, "vlm.backends.cloud_claude.api_key_file", ".secrets/claude-key.txt")  # absent: no check
    seen: list[str] = []

    def spy(real: Callable[..., Any]) -> Callable[..., Any]:
        def wrapper(path: Any, *args: Any, **kwargs: Any) -> Any:
            try:
                seen.append(os.fspath(path))
            except TypeError:  # a file descriptor
                pass
            return real(path, *args, **kwargs)

        return wrapper

    for owner, name in [
        (os, "stat"),
        (os, "lstat"),
        (os, "scandir"),
        (os, "listdir"),
        (os, "open"),
        (builtins, "open"),
        (io, "open"),
    ]:
        monkeypatch.setattr(owner, name, spy(getattr(owner, name)))
    config = load_data(root, ready, "score")
    names = {"object-store.json", "claude-key.txt"}
    touched = [s for s in seen if Path(s).name in names]
    assert touched == [], touched
    assert thaw(config.values)["vlm"]["backends"]["cloud_claude"]["api_key_file"] == ".secrets/claude-key.txt"


def test_credential_keys_are_checked_through_the_loader(root: Path, ready: dict[str, Any]) -> None:
    key = "vlm.backends.cloud_claude.api_key_file"
    for good in (".secrets/anything.json", ".secrets/a/b.txt"):
        set_path(ready, key, good)
        assert problems_of(root, ready) == [], good
    for bad in (
        "keys/x.json",
        "../.secrets/x.json",
        ".secrets/../x.json",
        "/etc/passwd",
        ".secrets",
        ".secrets\\a\\b.txt",
    ):
        set_path(ready, key, bad)
        assert has_problem(problems_of(root, ready), key, "path"), bad


def test_writable_locations_inside_a_read_only_input_root_are_refused(
    root: Path, ready: dict[str, Any]
) -> None:
    root_of_input = get_path(ready, "input.sources[0].root")
    set_path(ready, "storage.data_root", f"{root_of_input}/work")
    problems = problems_of(root, ready)
    assert has_problem(problems, "storage.data_root", "path")
    assert any("read-only input root" in p.message for p in problems)
    set_path(ready, "storage.data_root", "data")
    set_path(ready, "storage.scratch.path", f"{root_of_input}/scratch")
    assert has_problem(problems_of(root, ready), "storage.scratch.path", "path")
    # a backslash form is refused outright (it would be a file name on Linux), never read as the same place
    set_path(ready, "storage.scratch.path", f"{root_of_input}\\scratch")
    assert any("backslash" in p.message for p in problems_of(root, ready) if p.path == "storage.scratch.path")


def test_an_input_root_may_sit_beside_the_data_root(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "storage.data_root", "data")
    assert problems_of(root, ready) == []


def test_resolved_origin_paths_never_leak_into_the_config(root: Path, ready: dict[str, Any]) -> None:
    config = load_data(root, ready)
    assert str(root) not in config.canonical_json().decode("utf-8")
    assert all(str(root) not in f.name for f in config.files)
