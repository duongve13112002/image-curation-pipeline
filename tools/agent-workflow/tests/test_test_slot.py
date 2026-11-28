"""test_slot.py (T-TOOL-4 C3): which program a bare command name starts, and the slot lifecycle around it."""

from __future__ import annotations

import importlib.util
import os
import stat
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType

import pytest
from aw_helpers import make_link, patch_module_sleep
from hypothesis import given
from hypothesis import strategies as st

TOOLS = Path(__file__).resolve().parents[1]


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("test_slot_t", TOOLS / "test_slot.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ts = load()


def make_tool(folder: Path, name: str, says: str) -> Path:
    """An executable `name` that prints `says` (a .cmd on Windows, a shell script elsewhere): a labelled double."""
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        path = folder / f"{name}.cmd"
        path.write_text(f"@echo {says}\r\n", encoding="ascii")
    else:
        path = folder / name
        path.write_text(f"#!/bin/sh\necho {says}\n", encoding="ascii")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Two directories holding a `probe-tool`: the one beside the running interpreter and the one first on PATH."""
    own, other = tmp_path / "venv-bin", tmp_path / "system-bin"
    make_tool(own, "probe-tool", "own")
    make_tool(other, "probe-tool", "other")
    monkeypatch.setattr(ts, "SLOTS", tmp_path / "slots")
    monkeypatch.setattr(sys, "executable", str(own / "python"))
    monkeypatch.setenv("PATH", str(other) + os.pathsep + os.environ.get("PATH", ""))
    return {"own": own, "other": other, "slots": tmp_path / "slots"}


def test_a_bare_name_runs_the_program_beside_the_interpreter_not_the_first_on_path(
    world: dict[str, Path], capfd: pytest.CaptureFixture[str]
) -> None:
    assert ts.main(["--", "probe-tool"]) == 0
    assert capfd.readouterr().out.strip() == "own"


def test_a_name_with_a_directory_is_used_as_given(
    world: dict[str, Path], capfd: pytest.CaptureFixture[str]
) -> None:
    other = next(world["other"].glob("probe-tool*"))
    assert ts.main(["--", str(other)]) == 0
    assert capfd.readouterr().out.strip() == "other"


def test_the_interpreter_directory_leads_the_childs_path(world: dict[str, Path]) -> None:
    command, env = ts._prepare(["probe-tool", "x"])
    assert env["PATH"].split(os.pathsep)[0] == str(world["own"])
    assert Path(command[0]).parent == world["own"] and command[1:] == ["x"]


def test_a_name_found_nowhere_is_left_to_the_system_and_reported(
    world: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    assert ts.main(["--", "no-such-program-xyz"]) == 127
    assert "cannot run" in capsys.readouterr().err
    assert (world["slots"] / "locks").is_dir()
    assert list((world["slots"] / "locks").glob("slot-*.lock")) == []  # the slot was given back


def test_the_slot_is_released_after_a_normal_run(world: dict[str, Path]) -> None:
    assert ts.main(["--", "probe-tool"]) == 0
    assert (world["slots"] / "locks").is_dir()
    assert list((world["slots"] / "locks").glob("slot-*.lock")) == []


def _real_python() -> str:
    """A working interpreter path: the test process was started by one before `sys.executable` was patched."""
    return str(Path(sys.base_prefix) / ("python.exe" if os.name == "nt" else "bin/python3"))


def test_the_exit_code_of_the_command_is_returned(world: dict[str, Path]) -> None:
    assert ts.main(["--", _real_python(), "-c", "import sys; sys.exit(7)"]) == 7


def test_usage_error_without_a_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert ts.main([]) == 2 and ts.main(["--"]) == 2


# --- T-TOOLP3: one project-wide slot directory for the canonical script and every worktree copy ----------------------


def load_copy(script: Path) -> ModuleType:
    """A fresh module for one physical copy of test_slot.py (its ROOT follows its own location)."""
    spec = importlib.util.spec_from_file_location(
        "test_slot_copy_" + str(abs(hash(script))), script
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def copy_script(checkout: Path) -> ModuleType:
    folder = checkout / "tools" / "agent-workflow"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "test_slot.py").write_text(
        (TOOLS / "test_slot.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (folder / "hooks").mkdir(exist_ok=True)  # the shared launch-flag helper test_slot.py loads
    (folder / "hooks" / "no_window.py").write_text(
        (TOOLS / "hooks" / "no_window.py").read_text(encoding="utf-8"), encoding="utf-8"
    )
    return load_copy(folder / "test_slot.py")


class Checkouts:
    """A synthetic main checkout (a `.git` directory) and a linked worktree below it (labelled filesystem double)."""

    def __init__(self, tmp: Path) -> None:
        self.main = (tmp / "main").resolve()
        self.worktree = self.main / ".tmp" / "worktrees" / "wt"
        self.gitdir = self.main / ".git" / "worktrees" / "wt"
        self.gitdir.mkdir(parents=True)
        self.worktree.mkdir(parents=True)
        (self.main / ".agents").mkdir()
        (self.main / ".agents" / "project.json").write_text("{}", encoding="utf-8")
        self.pointer = self.worktree / ".git"
        self.pointer.write_text(f"gitdir: {self.gitdir.as_posix()}\n", encoding="utf-8")
        # What `git worktree add` writes: the worktree's own `.git` file, named from the main repository.
        self.back = self.gitdir / "gitdir"
        self.back.write_text(self.pointer.as_posix() + "\n", encoding="utf-8")
        self.canonical = copy_script(self.main)
        self.copy = copy_script(self.worktree)
        self.slots = self.main / ".tmp" / "pm-state" / "test-slots"
        self.locks = self.slots / "locks"


class Waited(Exception):
    """Raised by a patched `time.sleep`: the caller was still waiting for a slot."""


def stop_waiting(_seconds: float) -> None:
    raise Waited


@pytest.fixture
def checkouts(tmp_path: Path) -> Checkouts:
    return Checkouts(tmp_path)


def test_a_worktree_copy_and_the_canonical_script_share_one_directory_one_max_and_one_lock(
    checkouts: Checkouts, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert checkouts.canonical.slots_dir() == checkouts.slots == checkouts.copy.slots_dir()
    checkouts.slots.mkdir(parents=True)
    (checkouts.slots / "max").write_text("1\n", encoding="ascii")
    assert (
        checkouts.canonical._limit() == 1 == checkouts.copy._limit()
    )  # one `max`, not the private default 2
    held = checkouts.canonical._acquire()
    assert held == checkouts.locks / "slot-0.lock" and held.exists()
    assert not (
        checkouts.locks / "max"
    ).exists()  # `max` stays in the parent a Codex worker cannot write
    patch_module_sleep(monkeypatch, checkouts.copy, stop_waiting)
    with pytest.raises(Waited):  # the worktree copy sees the canonical lock and waits
        checkouts.copy._acquire()
    held.unlink()
    assert checkouts.copy._acquire() == held  # and takes it once it is free
    assert not (checkouts.worktree / ".tmp" / "pm-state").exists()  # no private lock directory


def test_a_relative_gitdir_pointer_resolves_to_the_same_main_checkout(checkouts: Checkouts) -> None:
    relative = os.path.relpath(checkouts.main / ".git" / "worktrees" / "wt", checkouts.worktree)
    checkouts.pointer.write_text(f"gitdir: {relative}\n", encoding="utf-8")
    assert checkouts.copy.slots_dir() == checkouts.slots


@pytest.mark.parametrize(
    "content",
    [
        None,
        "",
        "nothing useful\n",
        "gitdir:\n",
        "gitdir: ../elsewhere\n",
        "gitdir: ../../.git/modules/x\n",
    ],
)
def test_an_unresolvable_main_checkout_is_refused_not_replaced_by_a_private_lock(
    checkouts: Checkouts, capsys: pytest.CaptureFixture[str], content: str | None
) -> None:
    if content is None:
        checkouts.pointer.unlink()
    else:
        checkouts.pointer.write_text(content, encoding="utf-8")
    with pytest.raises(checkouts.copy.SlotRootError):
        checkouts.copy.slots_dir()
    assert checkouts.copy.main(["--", sys.executable, "-c", "raise SystemExit(0)"]) == 2
    err = capsys.readouterr().err
    assert "refusing to run" in err and str(checkouts.main) not in err
    assert not (checkouts.worktree / ".tmp" / "pm-state").exists() and not checkouts.slots.exists()


def test_a_gitdir_pointing_at_a_missing_main_repository_is_refused(checkouts: Checkouts) -> None:
    checkouts.back.unlink()
    (checkouts.main / ".git" / "worktrees" / "wt").rmdir()
    (checkouts.main / ".git" / "worktrees").rmdir()
    (checkouts.main / ".git").rmdir()
    with pytest.raises(checkouts.copy.SlotRootError):
        checkouts.copy.slots_dir()


FIXED_ROOT_MESSAGES = {
    "the checkout has no .git entry",
    "the .git entry cannot be inspected",
    "the .git entry is a link",
    "the .git entry is neither a directory nor a file",
    "a git pointer file is unreadable",
    "the .git file is not a gitdir pointer",
    "a git pointer cannot be resolved",
    "the checkout is not a linked worktree of a main checkout",
    "the main repository does not list this checkout as its worktree",
    "the main checkout is not this project",
}


def test_any_git_pointer_text_resolves_to_a_main_checkout_or_is_refused_with_a_fixed_text(
    tmp_path: Path,
) -> None:
    (tmp_path / "outer" / ".git").mkdir(parents=True)  # lets a `../` pointer reach a real directory
    checkout = tmp_path / "outer" / "inner"
    checkout.mkdir()

    @given(st.text(max_size=60))
    def check(content: str) -> None:
        (checkout / ".git").write_bytes(content.encode("utf-8"))
        try:
            main = ts.main_checkout(checkout)
        except ts.SlotRootError as exc:
            assert str(exc) in FIXED_ROOT_MESSAGES
        else:  # only a `<main>/.git/worktrees/<name>` pointer to an existing `.git` directory resolves
            assert (main / ".git").is_dir()

    check()


# --- T-TOOLP3 fix round 1: fail-safe liveness, verified pointer, no linked .git, locks/ subfolder ----------------------


class Kernel32Double:
    """Labelled double of the three kernel32 calls `_windows_alive` makes."""

    def __init__(self, handle: int, exit_code: int | None) -> None:
        self.handle, self.exit_code, self.closed = handle, exit_code, 0

    def OpenProcess(self, *args: object) -> int:  # noqa: N802
        return self.handle

    def GetExitCodeProcess(self, _handle: int, ref: object) -> int:  # noqa: N802
        if self.exit_code is None:
            return 0
        ref._obj.value = self.exit_code  # type: ignore[attr-defined]
        return 1

    def CloseHandle(self, _handle: int) -> int:  # noqa: N802
        self.closed += 1
        return 1


@pytest.mark.parametrize(
    ("handle", "exit_code", "error", "alive"),
    [
        (0, None, 5, True),  # ERROR_ACCESS_DENIED: another account or sandbox owns it
        (0, None, 87, False),  # ERROR_INVALID_PARAMETER: no such process
        (0, None, 1314, True),  # any other failure is unknown, so alive
        (7, 259, 0, True),  # STILL_ACTIVE
        (7, 0, 0, False),  # exited
        (7, None, 0, True),  # opened but the exit code cannot be read: unknown, so alive
    ],
)
def test_windows_liveness_treats_denied_and_unknown_as_alive(
    handle: int, exit_code: int | None, error: int, alive: bool
) -> None:
    double = Kernel32Double(handle, exit_code)
    assert ts._windows_alive(double, lambda: error, 1234) is alive
    assert double.closed == (1 if handle else 0)  # an opened handle is always closed


@pytest.mark.skipif(not ts.NATIVE_WINDOWS, reason="needs the real Windows System process")
def test_a_process_this_user_cannot_open_is_alive_on_real_windows() -> None:
    assert ts._alive(4) is True  # PID 4 (System): OpenProcess is denied, the process runs


@pytest.mark.parametrize(
    ("error", "alive"),
    [
        (PermissionError(1, "EPERM"), True),
        (OSError(5, "unknown"), True),
        (ProcessLookupError(3, "ESRCH"), False),
    ],
)
def test_posix_liveness_only_a_missing_process_is_dead(
    monkeypatch: pytest.MonkeyPatch, error: OSError, alive: bool
) -> None:
    monkeypatch.setattr(ts, "NATIVE_WINDOWS", False)

    def kill(_pid: int, _signal: int) -> None:
        raise error

    monkeypatch.setattr(os, "kill", kill)
    assert ts._alive(99999) is alive


def finished_pid() -> int:
    child = subprocess.Popen([sys.executable, "-c", "raise SystemExit(0)"])
    child.wait(timeout=60)
    return child.pid


def test_a_live_lock_the_checker_cannot_query_is_never_deleted(
    checkouts: Checkouts, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1: two runners across a sandbox boundary must not both run under a limit of 1."""
    mod = checkouts.canonical
    checkouts.locks.mkdir(parents=True)
    (checkouts.slots / "max").write_text("1\n", encoding="ascii")
    lock = checkouts.locks / "slot-0.lock"
    lock.write_text("424242 2026-11-21T00:00:00 elsewhere\n", encoding="ascii")
    monkeypatch.setattr(mod, "NATIVE_WINDOWS", False)
    patch_module_sleep(monkeypatch, mod, stop_waiting)

    def denied(_pid: int, _signal: int) -> None:
        raise PermissionError(1, "EPERM")

    monkeypatch.setattr(os, "kill", denied)
    with pytest.raises(Waited):
        mod._acquire()
    assert lock.read_text(encoding="ascii").startswith("424242")  # still the other runner's lock

    def gone(_pid: int, _signal: int) -> None:
        raise ProcessLookupError(3, "ESRCH")

    monkeypatch.setattr(os, "kill", gone)
    assert mod._acquire() == lock  # provably gone: reclaimed


def test_a_live_lock_of_the_older_flat_layout_still_counts_until_it_ends(
    checkouts: Checkouts, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Migration: a runner started with the old script holds `test-slots/slot-0.lock`; the new one waits for it."""
    mod = checkouts.copy
    checkouts.slots.mkdir(parents=True)
    (checkouts.slots / "max").write_text("1\n", encoding="ascii")
    legacy = checkouts.slots / "slot-0.lock"
    legacy.write_text(f"{os.getpid()} 2026-11-21T00:00:00 old-runner\n", encoding="ascii")
    patch_module_sleep(monkeypatch, mod, stop_waiting)
    with pytest.raises(Waited):
        mod._acquire()
    legacy.write_text(f"{finished_pid()} 2026-11-21T00:00:00 old-runner\n", encoding="ascii")
    assert (
        mod._acquire() == checkouts.locks / "slot-0.lock"
    )  # the old owner ended: its lock is dropped
    assert not legacy.exists()


def test_a_codex_sandbox_that_cannot_write_the_parent_still_takes_a_slot(
    checkouts: Checkouts, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The unlink of a dead legacy lock may be refused (grant is `locks/` only); that must not stop the run."""
    mod = checkouts.copy
    checkouts.slots.mkdir(parents=True)
    legacy = checkouts.slots / "slot-0.lock"
    legacy.write_text(f"{finished_pid()} 2026-11-21T00:00:00 old-runner\n", encoding="ascii")
    real_unlink = Path.unlink

    def refuse(self: Path, *args: object, **kwargs: object) -> None:
        if self == legacy:
            raise PermissionError(13, "sandbox")
        real_unlink(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "unlink", refuse)
    assert mod._acquire() == checkouts.locks / "slot-0.lock"


@pytest.mark.parametrize("which", ["missing", "elsewhere", "unrelated-repository"])
def test_the_git_back_pointer_must_name_this_checkout(checkouts: Checkouts, which: str) -> None:
    """F2: a crafted `gitdir:` line alone cannot redirect the lock to another repository."""
    if which == "missing":
        checkouts.back.unlink()
    elif which == "elsewhere":
        checkouts.back.write_text(
            (checkouts.main / "other" / ".git").as_posix() + "\n", encoding="utf-8"
        )
    else:
        other = checkouts.main.parent / "unrelated"
        (other / ".git").mkdir(parents=True)
        checkouts.pointer.write_text(
            f"gitdir: {(other / '.git' / 'worktrees' / 'never-created').as_posix()}\n",
            encoding="utf-8",
        )
    with pytest.raises(checkouts.copy.SlotRootError):
        checkouts.copy.slots_dir()
    assert checkouts.copy.main(["--", sys.executable, "-c", "raise SystemExit(0)"]) == 2


def test_the_resolved_main_checkout_must_be_this_project(checkouts: Checkouts) -> None:
    (checkouts.main / ".agents" / "project.json").unlink()
    with pytest.raises(checkouts.copy.SlotRootError, match="not this project"):
        checkouts.copy.slots_dir()
    with pytest.raises(checkouts.canonical.SlotRootError, match="not this project"):
        checkouts.canonical.slots_dir()


@pytest.mark.parametrize("which", ["worktree", "main"])
def test_a_linked_dot_git_is_refused_not_taken_for_a_main_checkout(
    checkouts: Checkouts, which: str
) -> None:
    """F3: a junction or symlink `.git` must not turn a worktree (or a link to one) into a private-lock main."""
    if which == "worktree":
        checkouts.pointer.unlink()
        target, mod, link = checkouts.main / ".git", checkouts.copy, checkouts.pointer
    else:
        target = checkouts.main / "real-git"
        target.mkdir()
        (checkouts.main / ".git").rename(checkouts.main / "moved-git")
        mod, link = checkouts.canonical, checkouts.main / ".git"
    if not make_link(link, target):
        pytest.skip("host cannot create directory links")
    with pytest.raises(mod.SlotRootError, match="is a link"):
        mod.slots_dir()


def test_a_bom_in_the_git_pointer_files_is_ignored(checkouts: Checkouts) -> None:
    """A Windows tool may save the pointer (or git's back-pointer) with a UTF-8 BOM."""
    for path in (checkouts.pointer, checkouts.back):
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert checkouts.copy.slots_dir() == checkouts.slots


# --- T-SEMODE: no modal error dialog from a crashing child (Windows) ---------------------------------------------

WINDOWS_ONLY = pytest.mark.skipif(
    os.name != "nt", reason="the Windows error mode exists only on Windows"
)
READ_MODE = "import ctypes; print(ctypes.windll.kernel32.GetErrorMode())"
CRASH = "import ctypes; ctypes.memset(0, 0, 1)"  # an access violation at address 0
CRASH_TIMEOUT_SECONDS = 60


def kernel_mode() -> int:
    import ctypes

    return int(ctypes.windll.kernel32.GetErrorMode())


@WINDOWS_ONLY
def test_the_child_inherits_the_dialog_suppressing_error_mode_and_the_slot_restores_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ts, "SLOTS", tmp_path / "slots")
    before = kernel_mode()
    assert ts.main(["--", _real_python(), "-c", READ_MODE]) == 0
    child = int(capfd.readouterr().out.strip())
    assert child & ts.ERROR_MODE_FLAGS == ts.ERROR_MODE_FLAGS == 0x8003
    assert kernel_mode() == before  # restored in `finally`


@WINDOWS_ONLY
def test_an_existing_error_mode_bit_is_kept_not_cleared() -> None:
    import ctypes

    before = kernel_mode()
    ctypes.windll.kernel32.SetErrorMode(
        before | 0x0004
    )  # SEM_NOALIGNMENTFAULTEXCEPT: cannot be cleared once set
    try:
        previous = ts._suppress_error_dialogs()
        assert previous is not None and previous & 0x0004
        assert kernel_mode() & (0x0004 | ts.ERROR_MODE_FLAGS) == 0x0004 | ts.ERROR_MODE_FLAGS
        ts._restore_error_mode(previous)
        assert kernel_mode() & 0x0004
    finally:
        ctypes.windll.kernel32.SetErrorMode(before)


@WINDOWS_ONLY
def test_a_crashing_child_returns_a_nonzero_code_within_a_timeout_without_a_dialog(
    tmp_path: Path,
) -> None:
    """The slot runs in its own process, so this passes whether or not pytest itself was started through a slot."""
    import subprocess

    runner = (
        "import importlib.util, sys\n"
        "from pathlib import Path\n"
        "spec = importlib.util.spec_from_file_location('slot', sys.argv[1])\n"
        "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)\n"
        "mod.SLOTS = Path(sys.argv[2])\n"
        "raise SystemExit(mod.main(['--', sys.executable, '-c', sys.argv[3]]))\n"
    )
    outer = subprocess.Popen(
        [_real_python(), "-c", runner, str(TOOLS / "test_slot.py"), str(tmp_path / "slots"), CRASH],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        code = outer.wait(timeout=CRASH_TIMEOUT_SECONDS)
    except (
        subprocess.TimeoutExpired
    ):  # a dialog is holding the child: stop the tree by the recorded PID
        subprocess.run(
            ["taskkill", "/PID", str(outer.pid), "/T", "/F"], capture_output=True, check=False
        )
        outer.wait(timeout=30)
        pytest.fail("the crashed child did not end: an error dialog is probably holding it")
    assert code != 0


def test_off_windows_the_error_mode_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ts, "NATIVE_WINDOWS", False)
    assert ts._suppress_error_dialogs() is None
    ts._restore_error_mode(None)  # a no-op, no ctypes.windll needed


# --- T-P3B: both lock layouts count, an unreadable old lock is live, an impossible PID never crashes ----------------------


def test_live_locks_of_both_layouts_together_never_exceed_max(
    checkouts: Checkouts, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One old flat lock plus two `locks/` locks (one above the index range of `max` 3 minus the old one) fill 3 slots."""
    mod = checkouts.copy
    checkouts.locks.mkdir(parents=True)
    (checkouts.slots / "max").write_text("3\n", encoding="ascii")
    mine = f"{os.getpid()} 2026-11-21T00:00:00 holder\n"
    (checkouts.slots / "slot-0.lock").write_text(mine, encoding="ascii")  # old layout
    (checkouts.locks / "slot-1.lock").write_text(mine, encoding="ascii")
    (checkouts.locks / "slot-2.lock").write_text(mine, encoding="ascii")  # outside range(3 - 1)
    patch_module_sleep(monkeypatch, mod, stop_waiting)
    with pytest.raises(Waited):
        mod._acquire()
    assert not (checkouts.locks / "slot-0.lock").exists()  # the lock it took was given back
    (checkouts.locks / "slot-2.lock").unlink()  # one holder ends: a slot is free
    assert mod._acquire() == checkouts.locks / "slot-0.lock"


def test_an_unreadable_old_lock_counts_as_live(
    checkouts: Checkouts, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = checkouts.copy
    checkouts.slots.mkdir(parents=True)
    (checkouts.slots / "max").write_text("1\n", encoding="ascii")
    legacy = checkouts.slots / "slot-0.lock"
    patch_module_sleep(monkeypatch, mod, stop_waiting)
    for text in ("", "not-a-pid\n"):  # no owner text, no integer
        legacy.write_text(text, encoding="ascii")
        assert mod._legacy_live() == 1
        with pytest.raises(Waited):
            mod._acquire()
        assert legacy.read_text(encoding="ascii") == text  # never deleted as stale


@pytest.mark.parametrize("pid", [0, -1, 2**32, 2**64])
def test_a_pid_no_process_can_own_is_not_provably_gone_and_never_crashes(
    monkeypatch: pytest.MonkeyPatch, pid: int
) -> None:
    double = Kernel32Double(7, 0)  # would say "exited" if it were asked
    assert ts._windows_alive(double, lambda: 87, pid) is True
    assert double.closed == 0
    if (
        pid != 2**32
    ):  # 2**32 is a valid `pid_t` on 64-bit Windows: only the double is asked there, never the OS
        monkeypatch.setattr(ts, "NATIVE_WINDOWS", False)
        assert ts._alive(pid) is True


def test_stopping_the_wait_of_one_module_leaves_the_process_wide_sleep_alone(
    checkouts: Checkouts, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CI 44933629366: `monkeypatch.setattr(mod.time, "sleep", ...)` patched the global module, and on POSIX
    `Popen.wait(timeout)` polls with `time.sleep`, so `finished_pid()` raised `Waited`. Windows waits on a handle and hid it;
    the identity check below fails on every platform, and the waits after it are what failed on POSIX."""
    mod = checkouts.copy
    real_sleep = time.sleep
    patch_module_sleep(monkeypatch, mod, stop_waiting)
    assert time.sleep is real_sleep and mod.time.strftime("%Y") == time.strftime("%Y")
    with pytest.raises(Waited):
        mod.time.sleep(1)  # the module under test still sees the stop
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.2)"])
    assert child.wait(timeout=60) == 0  # a timed wait polls with the real sleep on POSIX
    assert isinstance(finished_pid(), int)


def test_a_lock_naming_an_impossible_pid_is_kept_not_a_crash(
    checkouts: Checkouts, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = checkouts.copy
    checkouts.locks.mkdir(parents=True)
    (checkouts.slots / "max").write_text("1\n", encoding="ascii")
    lock = checkouts.locks / "slot-0.lock"
    lock.write_text(f"{2**70} 2026-11-21T00:00:00 corrupt\n", encoding="ascii")
    patch_module_sleep(monkeypatch, mod, stop_waiting)
    with pytest.raises(Waited):
        mod._acquire()
    assert lock.exists()
