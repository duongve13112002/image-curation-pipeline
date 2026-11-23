"""T-E2E-FIX1: the write guard maps a Git-Bash `cd /d/...` to `D:\\...` on Windows only (`shell_targets.cwd_candidates`).

Before the fix `Path('/d/x').is_absolute()` was False on Windows, so `cd /d/x` became the base `D:\\d\\x` and every relative
write target after it was refused as "outside the project root" (run T-E2E-SMOKE, `cd /d/Project_github/... && cat > .tmp/...`).
Windows-only cases skip elsewhere; the POSIX case skips on Windows; the pure-text helper runs everywhere."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import guard_config as gc
import pytest
import shell_targets as st
import tool_guard as tg
from aw_helpers import GITATTRIBUTES, git
from hypothesis import given
from hypothesis import strategies as s

WINDOWS_ONLY = pytest.mark.skipif(
    os.name != "nt", reason="Git Bash drive paths exist on Windows only"
)
ALLOWED = [".tmp", "runs"]


def _config() -> dict[str, Any]:
    cfg = json.loads(json.dumps(gc.load()))
    cfg["write_guard"]["allowed_dirs"] = ALLOWED
    return gc.validate(cfg)


def verdict(repo: Path, command: str, mode: str) -> str:
    args = argparse.Namespace(config=None, git_mode=mode, worktree=None)
    event = {
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "session_id": "t-cd-drive",
        "cwd": str(repo),
    }
    blocks, _ = tg.evaluate(tg.Context(event, _config(), args, repo))
    return "B" if blocks else "A"


def git_bash(path: Path) -> str:
    """`D:\\a\\b` as Git Bash spells it: `/d/a/b`."""
    text = str(path)
    return "/" + text[0].lower() + text[2:].replace("\\", "/")


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = Path(os.path.realpath(tmp_path_factory.mktemp("cd-drive-repo")))
    git(root, "init", "-q", "-b", "main")
    (root / ".gitattributes").write_bytes(GITATTRIBUTES.encode())
    (root / ".gitignore").write_bytes(b".tmp/\nruns/\n")
    files = {
        "tasks/STATUS.md": b"# status\n",
        "src/fix.py": b"x = 1\n",
        ".tmp/T/tracked.txt": b"tracked inside the allowlist\n",
    }
    for rel, data in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    git(root, "add", "-A")
    git(root, "add", "-f", ".tmp/T/tracked.txt")  # ignored by .gitignore, tracked on purpose
    git(root, "commit", "-q", "-m", "fixture")
    for rel in (".tmp/T", "runs/r"):
        (root / rel).mkdir(parents=True, exist_ok=True)
    return root


# ---- the helper (pure text, every platform) -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "mapped"),
    [
        ("/d/x", "d:/x"),
        ("/D/x/y", "D:/x/y"),
        ("/c/Users/a", "c:/Users/a"),  # another drive letter
        ("/z/q", "z:/q"),
        ("/d", "d:/"),
        ("/d/", "d:/"),
        ("/d//x", "d:/x"),
        ("/cygdrive/e/p", "e:/p"),
        ("/mnt/c/Users", "c:/Users"),
        ("/dd/x", None),  # two letters: a POSIX directory, not a drive
        ("/usr/x", None),
        ("/mnt/foo", None),
        ("//d/x", None),
        ("d:/x", None),
        ("d:\\x", None),
        ("x/d/y", None),
        ("", None),
        ("/", None),
    ],
)
def test_git_bash_drive_path_maps_only_drive_spellings(text: str, mapped: str | None) -> None:
    assert st.git_bash_drive_path(text) == mapped


@given(
    letter=s.sampled_from("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"),
    prefix=s.sampled_from(["/", "/cygdrive/", "/mnt/"]),
    rest=s.lists(s.text(alphabet="abc._- ", min_size=1, max_size=6), max_size=4),
)
def test_property_a_mapped_path_is_a_drive_path_and_maps_no_further(
    letter: str, prefix: str, rest: list[str]
) -> None:
    text = prefix + letter + "".join("/" + p for p in rest)
    mapped = st.git_bash_drive_path(text)
    assert mapped == letter + ":/" + "/".join(rest)
    # idempotent: the result starts with a drive, not a slash
    assert st.git_bash_drive_path(mapped) is None


@given(text=s.text(max_size=12).filter(lambda t: not t.startswith("/")))
def test_property_text_without_a_leading_slash_is_never_mapped(text: str) -> None:
    assert st.git_bash_drive_path(text) is None


# ---- cwd_candidates -------------------------------------------------------------------------------------------------


@WINDOWS_ONLY
def test_cd_git_bash_path_becomes_its_windows_drive_path(repo: Path) -> None:
    gb = git_bash(repo)
    bases = st.cwd_candidates(repo, [gb], "bash")
    assert bases is not None
    # the cd target itself is a candidate, as `D:\...`
    assert Path(os.path.realpath(repo)) in bases[1:]
    # what the bug produced: `D:\d\...`
    bogus = Path(repo.drive + "\\" + gb.lstrip("/").replace("/", "\\"))
    assert bogus not in bases


@WINDOWS_ONLY
def test_cd_to_another_drive_letter_maps_to_that_drive(repo: Path) -> None:
    other = "z" if repo.drive.lower() != "z:" else "y"
    bases = st.cwd_candidates(repo, [f"/{other}/some/dir"], "bash")
    assert bases is not None
    wanted = os.path.normcase(f"{other}:\\some\\dir")
    assert any(os.path.normcase(str(b)) == wanted for b in bases)


@WINDOWS_ONLY
def test_powershell_set_location_is_not_remapped(repo: Path) -> None:
    bases = st.cwd_candidates(repo, ["/d/x"], "ps")
    assert bases is not None
    # a PowerShell path is not a Git Bash path
    assert Path("d:/x") not in bases


@pytest.mark.skipif(
    os.name == "nt", reason="a POSIX path is unchanged on POSIX; Windows has its own cases"
)
def test_posix_cd_path_is_unchanged_on_linux(tmp_path: Path) -> None:
    bases = st.cwd_candidates(tmp_path, ["/d/foo"], "bash")
    assert bases == [tmp_path, Path("/d/foo")]


# ---- the guard end to end (both hook modes) ---------------------------------------------------------------------------


@WINDOWS_ONLY
@pytest.mark.parametrize("mode", ["pm", "worker"])
@pytest.mark.parametrize(
    "template",
    [
        "cd {gb} && echo x > .tmp/T/a.txt",  # the input that misfired in run T-E2E-SMOKE
        "cd {gb} && cat > .tmp/T/b.py <<'EOF'\nx = 1\nEOF",
        "cd {gb} && echo x | tee runs/r/log.txt",
        "cd {gb}; mkdir -p .tmp/T/sub",
        "cd {gb} && echo x > {gb}/.tmp/T/c.txt",  # a Git-Bash target word with the same cd
    ],
)
def test_cd_with_a_git_bash_path_allows_relative_targets_in_the_allowlist(
    repo: Path, mode: str, template: str
) -> None:
    assert verdict(repo, template.format(gb=git_bash(repo)), mode) == "A"


@WINDOWS_ONLY
@pytest.mark.parametrize("mode", ["pm", "worker"])
def test_the_same_commands_without_the_cd_were_and_stay_allowed(repo: Path, mode: str) -> None:
    assert verdict(repo, "echo x > .tmp/T/a.txt", mode) == "A"


@WINDOWS_ONLY
@pytest.mark.parametrize("mode", ["pm", "worker"])
@pytest.mark.parametrize(
    "target",
    [
        "src/fix.py",
        "tasks/STATUS.md",
        ".tmp/T/tracked.txt",  # tracked, although inside the allowlist
        "newfile.txt",
        ".git/config",
        "../outside.txt",
        ".secrets/key",  # review F1: the secrets refusal also holds after the drive mapping
    ],
)
def test_refusal_a_tracked_or_non_allowlisted_target_still_blocks_after_the_cd(
    repo: Path, mode: str, target: str
) -> None:
    assert verdict(repo, f"cd {git_bash(repo)} && echo x > {target}", mode) == "B"


@WINDOWS_ONLY
@pytest.mark.parametrize("mode", ["pm", "worker"])
def test_refusal_a_cd_to_another_drive_does_not_vouch_for_a_relative_target(
    repo: Path, mode: str
) -> None:
    other = "z" if repo.drive.lower() != "z:" else "y"
    assert verdict(repo, f"cd /{other}/elsewhere && echo x > .tmp/T/a.txt", mode) == "B"


@WINDOWS_ONLY
@pytest.mark.parametrize("mode", ["pm", "worker"])
def test_refusal_a_posix_directory_outside_the_project_still_blocks(repo: Path, mode: str) -> None:
    assert verdict(repo, "cd /usr/lib && echo x > .tmp/T/a.txt", mode) == "B"
