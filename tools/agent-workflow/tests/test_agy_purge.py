"""agy_purge.py (decision 91): deletes one finished Antigravity job's conversation by exact ID, and nothing else.

Every test builds its own fake account home, store and project root under `tmp_path`; the real home is never read
(the account-home source is replaced by one function). Windows paths run here; POSIX twins are "proven by next CI
run".
"""

from __future__ import annotations

import errno
import importlib.util
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from aw_helpers import make_link
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st
from test_anchored_fs import NO_LINK, swap_for_link

TOOLS = Path(__file__).resolve().parents[1]
if "agy_purge" in sys.modules:
    ap = sys.modules["agy_purge"]
else:
    spec = importlib.util.spec_from_file_location("agy_purge", TOOLS / "agy_purge.py")
    assert spec is not None and spec.loader is not None
    ap = importlib.util.module_from_spec(spec)
    sys.modules["agy_purge"] = ap
    spec.loader.exec_module(ap)
anchored = ap.anchored

CID = "75e025ce-694e-4c75-91b1-3dbf6e12d54d"
NEIGHBOUR = "75e025ce-694e-4c75-91b1-3dbf6e12d54e"  # shares a 35-character prefix with CID
JOB = "premortem-d91-01"
STARTED = "2026-11-11T10:00:00+00:00"
real_lstat, real_stat, real_listdir, real_open, real_unlink = (
    os.lstat,
    os.stat,
    os.listdir,
    os.open,
    os.unlink,
)


class World(NamedTuple):
    base: Path
    root: Path
    home: Path
    store: Path

    @property
    def ledger(self) -> Path:
        return self.root / ".tmp" / "pm-state" / "agy-ledger"

    def events(self) -> list[dict[str, Any]]:
        if not self.ledger.is_dir():
            return []
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.ledger.iterdir())]


def put(path: Path, text: str = "x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def add_conversation(store: Path, cid: str) -> None:
    put(store / "brain" / cid / "sub" / "notes.md")
    put(store / "brain" / cid / "overview.txt")
    for suffix in ("", "-wal", "-shm", "-journal"):
        put(store / "conversations" / f"{cid}.db{suffix}")
    put(store / "presence" / f"{cid}.lock")


def add_job(root: Path, job: str, cid: Any, *, done: bool = True, raw: str | None = None) -> None:
    results = root / ".tmp" / "agy-work" / "_results"
    body = raw if raw is not None else json.dumps({"conversation_id": cid, "status": "SUCCESS"})
    put(results / f"{job}.json", body)
    if done:
        put(results / f"{job}.done", "exit 0\n")


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    root, home = tmp_path / "proj", tmp_path / "home"
    store = home / ".gemini" / "antigravity-cli"
    add_conversation(store, CID)
    add_conversation(store, NEIGHBOUR)
    add_job(root, JOB, CID)
    # The operating-system account record is the only source of the home; tests replace exactly that source.
    monkeypatch.setattr(anchored, "os_account_home", lambda: str(home))
    monkeypatch.delenv(ap.WORKER_ENV_FLAG, raising=False)
    return World(tmp_path, root, home, store)


def snapshot(base: Path) -> list[str]:
    """Every directory, file and link below `base`, never following a link."""
    found = []
    for folder, dirs, files in os.walk(base, followlinks=False):
        found += [os.path.join(folder, n) for n in dirs + files]
    return sorted(found)


def run(
    w: World, *args: str, job: str = JOB, cid: str = CID, env: dict[str, str] | None = None
) -> int:
    # `--name=value` so a fuzzed value that starts with `-` reaches the tool's own checks, not argparse
    argv = ["purge", f"--job-id={job}", f"--conversation-id={cid}", *args]
    return ap.main(argv, root=w.root, env=env or {})


def record(w: World, job: str = JOB, workspace: str = "ws1", started: str = STARTED) -> int:
    argv = ["record", f"--job-id={job}", f"--workspace={workspace}", f"--started={started}"]
    return ap.main(argv, root=w.root, env={})


def hook_on(monkeypatch: pytest.MonkeyPatch, stage: str, match: Any, action: Any) -> list[Any]:
    """Run `action` once, at the first `anchored.checkpoint(stage, path)` whose path satisfies `match`."""
    fired: list[Any] = []

    def checkpoint(got_stage: str, path: str) -> None:
        if got_stage == stage and match(path) and not fired:
            fired.append(action())

    monkeypatch.setattr(anchored, "checkpoint", checkpoint)
    return fired


# ---------------------------------------------------------------------------------------------------------------
# Deletion, dry run, exact artifacts


def test_dry_run_is_the_default_and_deletes_nothing(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    before = snapshot(world.base)
    assert run(world) == ap.EXIT_DONE
    out = capsys.readouterr().out
    assert str(world.store / "brain" / CID) in out
    assert str(world.store / "presence" / f"{CID}.lock") in out
    assert "dry run" in out
    assert snapshot(world.base) == before


def test_delete_removes_exactly_the_conversation(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    neighbour_before = snapshot(world.store / "brain" / NEIGHBOUR)
    assert run(world, "--delete") == ap.EXIT_DONE
    assert not (world.store / "brain" / CID).exists()
    for suffix in ("", "-wal", "-shm", "-journal"):
        assert not (world.store / "conversations" / f"{CID}.db{suffix}").exists()
    assert not (world.store / "presence" / f"{CID}.lock").exists()
    # the neighbour sharing a prefix, and the three folders themselves, stay
    assert snapshot(world.store / "brain" / NEIGHBOUR) == neighbour_before
    assert (world.store / "conversations" / f"{NEIGHBOUR}.db-wal").is_file()
    assert (world.store / "presence" / f"{NEIGHBOUR}.lock").is_file()
    assert (world.store / "brain").is_dir()
    assert [e["event"] for e in world.events()] == ["purged"]
    assert world.events()[0]["job_id"] == JOB
    capsys.readouterr()
    assert run(world, "--delete") == ap.EXIT_NOTHING  # second run: absent is not an error


def test_longer_sqlite_names_are_not_touched(world: World) -> None:
    extra = world.store / "conversations" / f"{CID}.db-wal.extra"
    put(extra)
    assert run(world, "--delete") == ap.EXIT_DONE
    assert extra.is_file()


def test_absent_artifacts_are_reported_one_by_one(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    (world.store / "conversations" / f"{CID}.db-shm").unlink()
    (world.store / "presence" / f"{CID}.lock").unlink()
    assert run(world, "--delete") == ap.EXIT_DONE
    out = capsys.readouterr().out
    assert f"absent {world.store / 'conversations' / f'{CID}.db-shm'}" in out
    assert f"absent {world.store / 'presence' / f'{CID}.lock'}" in out
    assert not (world.store / "brain" / CID).exists()


def test_missing_store_is_nothing_to_do(world: World) -> None:
    for child in sorted((world.home / ".gemini").rglob("*"), reverse=True):
        child.unlink() if child.is_file() else child.rmdir()
    (world.home / ".gemini").rmdir()
    assert run(world, "--delete") == ap.EXIT_NOTHING


# ---------------------------------------------------------------------------------------------------------------
# Name checks: IDs, job ids, records


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "not-a-uuid",
        CID.upper(),
        "{" + CID + "}",
        "urn:uuid:" + CID,
        CID.replace("-", ""),
        CID[:8],
        CID[:-1],
        CID + "/",
        CID + "/../" + NEIGHBOUR,
        "..",
        "../" + CID,
        CID + "*",
        "*",
        f"{CID}\x00",
        CID + "\n",
        " " + CID,
    ],
)
def test_non_canonical_conversation_ids_are_refused(world: World, bad: str) -> None:
    before = snapshot(world.base)
    assert run(world, "--delete", cid=bad) == ap.EXIT_REFUSED
    assert snapshot(world.base) == before


def test_another_valid_conversation_than_the_recorded_one_is_refused(world: World) -> None:
    before = snapshot(world.base)
    assert run(world, "--delete", cid=NEIGHBOUR) == ap.EXIT_REFUSED
    assert snapshot(world.base) == before


@pytest.mark.parametrize("bad", ["", "..", ".", "a/b", "a\\b", "x" * 65, "no-such-job", "job*"])
def test_bad_or_unknown_job_ids_are_refused(world: World, bad: str) -> None:
    before = snapshot(world.base)
    assert run(world, "--delete", job=bad) == ap.EXIT_REFUSED
    assert snapshot(world.base) == before


def test_job_id_must_match_the_record_name_exactly_in_case(world: World) -> None:
    # Windows resolves `PREMORTEM-D91-01` to `premortem-d91-01.json`; the tool must not.
    before = snapshot(world.base)
    assert run(world, "--delete", job=JOB.upper()) == ap.EXIT_REFUSED
    assert snapshot(world.base) == before


def test_unfinished_job_without_done_marker_is_refused(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    add_job(world.root, "running", CID, done=False)
    assert run(world, "--delete", job="running") == ap.EXIT_REFUSED
    assert "no .done marker" in capsys.readouterr().out
    assert (world.store / "brain" / CID).is_dir()


@pytest.mark.parametrize("dots", [".", ".."])
def test_dot_only_job_ids_are_refused_even_with_a_matching_record(
    world: World, dots: str, capsys: pytest.CaptureFixture[str]
) -> None:
    add_job(world.root, dots, CID)  # files `...json` / `..json` and their `.done` markers
    assert run(world, "--delete", job=dots) == ap.EXIT_REFUSED
    assert "not a valid job id" in capsys.readouterr().out
    assert (world.store / "brain" / CID).is_dir()


@pytest.mark.parametrize(
    "record_text",
    [
        json.dumps({"conversation_id": NEIGHBOUR}),
        json.dumps({"conversation_id": ""}),
        json.dumps({"conversation_id": None}),
        json.dumps({"conversation_id": 7}),
        json.dumps({"status": "SUCCESS"}),
        json.dumps({"conversation_id": CID.upper()}),
        json.dumps([CID]),
        "not json at all",
        "",
    ],
)
def test_unusable_result_record_is_refused(world: World, record_text: str) -> None:
    add_job(world.root, "other", None, raw=record_text)
    assert run(world, "--delete", job="other") == ap.EXIT_REFUSED
    assert (world.store / "brain" / CID).is_dir()


def test_result_folder_that_is_a_link_is_refused(world: World) -> None:
    results = world.root / ".tmp" / "agy-work" / "_results"
    moved = world.base / "elsewhere"
    results.rename(moved)
    if not make_link(results, moved):
        pytest.skip(NO_LINK)
    assert run(world, "--delete") == ap.EXIT_REFUSED
    assert (world.store / "brain" / CID).is_dir()


def test_result_file_that_is_a_directory_link_is_refused(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    results = world.root / ".tmp" / "agy-work" / "_results"
    outside = world.base / "outside"
    outside.mkdir()
    put(results / "linked.done", "exit 0\n")
    if not make_link(results / "linked.json", outside):
        pytest.skip(NO_LINK)
    assert run(world, "--delete", job="linked") == ap.EXIT_REFUSED
    assert "not a plain file" in capsys.readouterr().out
    assert (world.store / "brain" / CID).is_dir()


def test_result_file_that_is_a_file_symlink_is_refused(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    results = world.root / ".tmp" / "agy-work" / "_results"
    real = world.base / "real-result.json"
    put(real, json.dumps({"conversation_id": CID}))
    put(results / "linked.done", "exit 0\n")
    try:
        os.symlink(real, results / "linked.json")
    except OSError:
        pytest.skip(NO_LINK)
    assert run(world, "--delete", job="linked") == ap.EXIT_REFUSED
    assert "not a plain file" in capsys.readouterr().out
    assert (world.store / "brain" / CID).is_dir()


def test_done_read_error_names_the_done_file(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def deny(path: Any, *a: Any, **k: Any) -> int:
        if str(path).endswith(f"{JOB}.done"):
            raise PermissionError(13, "denied")
        return real_open(path, *a, **k)

    monkeypatch.setattr(os, "open", deny)
    assert run(world, "--delete") == ap.EXIT_REFUSED
    done_path = world.root / ".tmp" / "agy-work" / "_results" / f"{JOB}.done"
    assert str(done_path) in capsys.readouterr().out
    assert (world.store / "brain" / CID).is_dir()


# ---------------------------------------------------------------------------------------------------------------
# Who may run it


def test_worker_session_is_refused(world: World) -> None:
    before = snapshot(world.base)
    assert run(world, "--delete", env={ap.WORKER_ENV_FLAG: "1"}) == ap.EXIT_REFUSED
    assert snapshot(world.base) == before


def test_worker_marker_of_the_real_environment_is_read(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ap.WORKER_ENV_FLAG, "1")
    argv = ["purge", "--job-id", JOB, "--conversation-id", CID, "--delete"]
    assert ap.main(argv, root=world.root) == ap.EXIT_REFUSED
    assert (world.store / "brain" / CID).is_dir()


# ---------------------------------------------------------------------------------------------------------------
# F1: the store identity


def test_environment_variables_do_not_move_the_store(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    decoy = world.base / "decoy-home"
    add_conversation(decoy / ".gemini" / "antigravity-cli", CID)
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(decoy))
    decoy_before = snapshot(decoy)
    assert run(world, "--delete") == ap.EXIT_DONE
    assert not (world.store / "brain" / CID).exists()  # the account's store was used
    assert snapshot(decoy) == decoy_before  # the redirected one was not


def test_home_function_reads_the_account_record_not_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = ap.account_home()
    fake = tmp_path / "fake-home"
    fake.mkdir()
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(fake))
    assert ap.account_home() == before != fake


@pytest.mark.parametrize(
    "where", [".gemini", "antigravity-cli", "brain", "conversations", "presence"]
)
def test_store_ancestors_and_folders_must_not_be_links(
    world: World, where: str, capsys: pytest.CaptureFixture[str]
) -> None:
    target = {
        ".gemini": world.home / ".gemini",
        "antigravity-cli": world.store,
    }.get(where, world.store / where)
    real = world.base / "real-copy"
    target.rename(real)
    if not make_link(target, real):
        pytest.skip(NO_LINK)
    before = snapshot(real)
    assert run(world, "--delete") == ap.EXIT_REFUSED
    assert "is a link or junction" in capsys.readouterr().out
    assert snapshot(real) == before


def test_brain_folder_of_the_id_that_is_a_link_is_refused(world: World) -> None:
    outside = world.base / "outside"
    put(outside / "keep.txt")
    brain = world.store / "brain" / CID
    for child in sorted(brain.rglob("*"), reverse=True):
        child.unlink() if child.is_file() else child.rmdir()
    brain.rmdir()
    if not make_link(brain, outside):
        pytest.skip(NO_LINK)
    assert run(world, "--delete") == ap.EXIT_REFUSED
    assert (outside / "keep.txt").is_file()
    assert (world.store / "presence" / f"{CID}.lock").is_file()  # nothing was removed


def test_link_inside_the_tree_is_removed_and_its_target_is_untouched(world: World) -> None:
    outside = world.base / "outside"
    put(outside / "keep.txt")
    link = world.store / "brain" / CID / "sub" / "escape"
    if not make_link(link, outside):
        pytest.skip(NO_LINK)
    assert run(world, "--delete") == ap.EXIT_DONE
    assert not (world.store / "brain" / CID).exists()
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "x"


def test_artifact_of_the_wrong_type_is_refused(world: World) -> None:
    lock = world.store / "presence" / f"{CID}.lock"
    lock.unlink()
    lock.mkdir()
    before = snapshot(world.base)
    assert run(world, "--delete") == ap.EXIT_REFUSED
    assert snapshot(world.base) == before


# ---------------------------------------------------------------------------------------------------------------
# F2: swaps between a check and the removal (real renames and links, a deterministic schedule)


def victim(world: World) -> Path:
    outside = world.base / "outside"
    put(outside / CID / "unrelated-data.txt", "victim")
    return outside


def test_parent_swapped_after_the_plan_never_reaches_the_victim(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = victim(world)
    fired = hook_on(
        monkeypatch,
        "planned",
        lambda _p: True,
        lambda: swap_for_link(world.store / "brain", outside),
    )
    assert run(world, "--delete") in (ap.EXIT_DONE, ap.EXIT_REFUSED, ap.EXIT_FAILED)
    assert (outside / CID / "unrelated-data.txt").read_text(encoding="utf-8") == "victim"
    assert fired
    if os.name == "nt":  # a held directory cannot be renamed: the swap itself is impossible
        assert fired == [False]
        assert not (world.store / "brain" / CID).exists()  # the real conversation was removed
    elif fired == [
        True
    ]:  # POSIX: the descriptor still refers to the original directory, now renamed
        assert not (world.store / "brain-aside" / CID).exists()


def test_parent_swapped_before_it_is_opened_is_refused(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = victim(world)
    fired = hook_on(
        monkeypatch,
        "open_dir",
        lambda p: p.endswith("brain"),
        lambda: swap_for_link(world.store / "brain", outside),
    )
    assert run(world, "--delete") == ap.EXIT_REFUSED
    assert fired == [True]
    assert (outside / CID / "unrelated-data.txt").read_text(encoding="utf-8") == "victim"


def test_leaf_swapped_after_the_last_check_is_never_followed(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    outside = victim(world)
    seen: list[str] = []

    def is_second_open_of_the_leaf(path: str) -> bool:
        if path.endswith(CID) and f"{os.sep}brain{os.sep}" in path:
            seen.append(path)
        return len(seen) == 2  # the first open is the plan's count, the second is the removal's

    fired = hook_on(
        monkeypatch,
        "open_dir",
        is_second_open_of_the_leaf,
        lambda: swap_for_link(world.store / "brain" / CID, outside / CID),
    )
    assert run(world, "--delete") == ap.EXIT_FAILED
    assert fired == [True]
    assert str(world.store / "brain" / CID) in capsys.readouterr().out
    assert (outside / CID / "unrelated-data.txt").read_text(encoding="utf-8") == "victim"


def test_tree_entry_swapped_during_the_plan_is_refused(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = victim(world)
    fired = hook_on(
        monkeypatch,
        "open_dir",
        lambda p: p.endswith("sub"),
        lambda: swap_for_link(world.store / "brain" / CID / "sub", outside),
    )
    before = snapshot(world.store / "presence")
    assert run(world, "--delete") == ap.EXIT_REFUSED
    assert fired == [True]
    assert snapshot(world.store / "presence") == before
    assert (outside / CID / "unrelated-data.txt").read_text(encoding="utf-8") == "victim"


def test_an_entry_that_changed_after_planning_is_not_removed(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = world.store / "presence" / f"{CID}.lock"

    def replace_by_directory() -> bool:
        lock.unlink()
        lock.mkdir()
        put(lock / "inner.txt")
        return True

    fired = hook_on(monkeypatch, "planned", lambda _p: True, replace_by_directory)
    assert run(world, "--delete") == ap.EXIT_FAILED
    assert fired == [True]
    assert "changed after planning" in capsys.readouterr().out
    assert (lock / "inner.txt").is_file()


# ---------------------------------------------------------------------------------------------------------------
# F4 and the error boundaries


def deny_names(monkeypatch: pytest.MonkeyPatch, suffix: str, make_error: Any) -> None:
    """Make the real `os.lstat` and `os.stat` fail for names that end with `suffix`."""

    def wrap(real: Any) -> Any:
        def inner(path: Any, *a: Any, **k: Any) -> Any:
            if os.path.basename(str(path)).endswith(suffix):
                raise make_error(path)
            return real(path, *a, **k)

        return inner

    monkeypatch.setattr(os, "lstat", wrap(real_lstat))
    monkeypatch.setattr(os, "stat", wrap(real_stat))


@pytest.mark.parametrize(
    "code", [errno.ELOOP, errno.EBADF, errno.ENOTDIR, errno.EACCES, errno.EIO, errno.EINVAL]
)
def test_inspection_errors_other_than_missing_are_a_refusal_with_the_path(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    code: int,
) -> None:
    lock = world.store / "presence" / f"{CID}.lock"
    deny_names(monkeypatch, ".lock", lambda p: OSError(code, os.strerror(code), str(p)))
    before = snapshot(world.base)
    assert run(world, "--delete") == ap.EXIT_REFUSED  # never 1 "nothing to do"
    assert str(lock) in capsys.readouterr().out
    assert snapshot(world.base) == before


def test_a_true_enoent_is_absent_for_that_artifact_only(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    deny_names(monkeypatch, ".lock", lambda p: FileNotFoundError(errno.ENOENT, "gone", str(p)))
    assert run(world, "--delete") == ap.EXIT_DONE
    assert not (world.store / "brain" / CID).exists()
    real_stat(world.store / "presence" / f"{CID}.lock")  # reported absent, so untouched (real stat)


def test_denied_listing_is_a_refusal_with_the_path(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sub = world.store / "brain" / CID / "sub"
    sub_id = (real_stat(sub).st_dev, real_stat(sub).st_ino)

    def listdir(arg: Any = ".") -> Any:
        hit = (
            (os.fstat(arg).st_dev, os.fstat(arg).st_ino) == sub_id
            if isinstance(arg, int)
            else os.path.normcase(os.path.abspath(arg)) == os.path.normcase(str(sub))
        )
        if hit:
            raise PermissionError(13, "denied")
        return real_listdir(arg)

    monkeypatch.setattr(os, "listdir", listdir)
    before = snapshot(world.base)
    assert run(world, "--delete") == ap.EXIT_REFUSED
    assert str(sub) in capsys.readouterr().out
    assert snapshot(world.base) == before


def test_denied_inspection_is_a_refusal_with_the_path(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = world.store / "presence" / f"{CID}.lock"
    deny_names(monkeypatch, ".lock", lambda p: PermissionError(13, "denied", str(p)))
    before = snapshot(world.base)
    assert run(world, "--delete") == ap.EXIT_REFUSED
    assert str(lock) in capsys.readouterr().out
    assert snapshot(world.base) == before


def test_a_failed_removal_is_reported_and_the_others_go_on(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    wal = world.store / "conversations" / f"{CID}.db-wal"

    def unlink(path: Any, *a: Any, **k: Any) -> None:
        if os.path.basename(str(path)) == wal.name:
            raise PermissionError(13, "in use", str(path))
        real_unlink(path, *a, **k)

    monkeypatch.setattr(os, "unlink", unlink)
    assert run(world, "--delete") == ap.EXIT_FAILED
    out = capsys.readouterr().out
    assert f"NOT removed {wal}" in out
    assert wal.is_file()
    assert not (world.store / "presence" / f"{CID}.lock").exists()
    assert world.events() == []  # a failed purge is not marked as purged


# ---------------------------------------------------------------------------------------------------------------
# F3, F5, F6: the ledger


def test_record_writes_one_bounded_event_file(world: World) -> None:
    assert record(world) == ap.EXIT_DONE
    (event,) = world.events()
    assert event["event"] == "finished" and event["job_id"] == JOB
    assert event["conversation_id"] == CID and event["workspace"] == "ws1"
    assert event["status"] == "SUCCESS" and event["started"] == STARTED and event["ended"]
    assert event["done_code"] == 0
    (path,) = world.ledger.iterdir()
    assert path.stat().st_size < 1024 and path.name.endswith(".json")


def test_record_bounds_what_a_result_may_put_in_an_event(world: World) -> None:
    raw = json.dumps({"conversation_id": "x" * 5000, "status": "S" * 5000})
    add_job(world.root, "wild", None, raw=raw)
    assert record(world, job="wild") == ap.EXIT_DONE
    (event,) = world.events()
    assert event["conversation_id"] == "" and event["status"] == "INVALID"
    assert next(world.ledger.iterdir()).stat().st_size < 1024


def test_record_of_a_job_that_never_ran_is_refused(world: World) -> None:
    assert record(world, job="ghost") == ap.EXIT_REFUSED
    assert not world.ledger.exists()


def test_record_of_a_job_without_done_marker_is_refused(world: World) -> None:
    add_job(world.root, "running", CID, done=False)
    assert record(world, job="running") == ap.EXIT_REFUSED
    assert not world.ledger.exists()


def test_unreadable_result_of_a_finished_job_gets_its_own_event(world: World) -> None:
    add_job(world.root, "broken", None, raw="not json")
    assert record(world, job="broken") == ap.EXIT_DONE
    (event,) = world.events()
    assert event["event"] == "result_unreadable" and event["conversation_id"] == ""
    assert event["status"] == "UNREADABLE"


@pytest.mark.parametrize(
    ("job", "workspace", "started"),
    [
        ("..", "ws", STARTED),
        ("a b", "ws", STARTED),
        (JOB, "", STARTED),
        (JOB, "a b", STARTED),
        (JOB, "w" * 65, STARTED),
        (JOB, "a/b", STARTED),
        (JOB, "ws", ""),
        (JOB, "ws", "yesterday"),
        (JOB, "ws", "9" * 50),
        (JOB, "ws", "2026-11-11T10:00:00\n{}"),
    ],
)
def test_record_refuses_unbounded_or_malformed_fields(
    world: World, job: str, workspace: str, started: str
) -> None:
    assert record(world, job, workspace, started) == ap.EXIT_REFUSED
    assert not world.ledger.exists()


@pytest.mark.parametrize("where", ["pm-state", "agy-ledger"])
def test_ledger_folders_that_are_links_are_refused_and_nothing_is_written_outside(
    world: World, where: str, capsys: pytest.CaptureFixture[str]
) -> None:
    outside = world.base / "outside"
    outside.mkdir()
    state = world.root / ".tmp" / "pm-state"
    if where == "pm-state":
        link = state
    else:
        state.mkdir()
        link = state / "agy-ledger"
    if not make_link(link, outside):
        pytest.skip(NO_LINK)
    assert record(world) == ap.EXIT_REFUSED
    assert str(link) in capsys.readouterr().out
    assert list(outside.iterdir()) == []


def test_tmp_that_is_a_link_is_refused_for_the_ledger(world: World) -> None:
    tmp = world.root / ".tmp"
    moved = world.base / "moved-tmp"
    tmp.rename(moved)
    if not make_link(tmp, moved):
        pytest.skip(NO_LINK)
    assert record(world) == ap.EXIT_REFUSED
    assert not (moved / "pm-state").exists()


def test_event_file_that_is_a_link_is_refused(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    outside = world.base / "outside"
    outside.mkdir()
    world.ledger.mkdir(parents=True)
    link = world.ledger / "fixed.json"
    if not make_link(link, outside):
        pytest.skip(NO_LINK)
    monkeypatch.setattr(ap, "new_event_name", lambda event: "fixed.json")
    assert record(world) == ap.EXIT_REFUSED
    assert str(link) in capsys.readouterr().out
    assert list(outside.iterdir()) == []


def test_purge_whose_ledger_cannot_be_written_reports_failure_after_the_deletion(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    outside = world.base / "outside"
    outside.mkdir()
    if not make_link(world.root / ".tmp" / "pm-state", outside):
        pytest.skip(NO_LINK)
    assert run(world, "--delete") == ap.EXIT_FAILED
    assert "ledger event was not written" in capsys.readouterr().out
    assert not (world.store / "brain" / CID).exists()
    assert list(outside.iterdir()) == []


RECORDER = """
import importlib.util, sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("agy_purge", sys.argv[1])
module = importlib.util.module_from_spec(spec)
sys.modules["agy_purge"] = module
spec.loader.exec_module(module)
root, writer, count = Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
for seq in range(count):
    workspace = f"w{writer}-{seq}-" + "x" * ((seq * 7 + writer * 3) % 40)  # events of varying size
    argv = ["record", "--job-id", "job1", f"--workspace={workspace}", "--started", "2026-11-11T10:00:00Z"]
    code = module.main(argv, root=root, env={})
    if code:
        sys.exit(code)
"""


def test_many_processes_recording_at_once_leave_one_valid_file_per_event(world: World) -> None:
    add_job(world.root, "job1", CID)
    script = world.base / "recorder.py"
    script.write_text(RECORDER, encoding="utf-8")
    writers, count = 6, 12
    procs = [
        subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-X",
                "faulthandler",
                str(script),
                str(TOOLS / "agy_purge.py"),
                str(world.root),
                str(w),
                str(count),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        for w in range(writers)
    ]
    for proc in procs:
        err, _ = proc.communicate(timeout=180)
        assert proc.returncode == 0, err.decode(errors="replace")[-500:]
    files = sorted(world.ledger.iterdir())
    assert len(files) == writers * count
    seen = {json.loads(f.read_text(encoding="utf-8"))["workspace"].rsplit("-", 1)[0] for f in files}
    assert seen == {f"w{w}-{s}" for w in range(writers) for s in range(count)}


# ---------------------------------------------------------------------------------------------------------------
# Command line


def test_command_line_runs_isolated_and_refuses_a_bad_id() -> None:
    cmd = [sys.executable, "-B", "-I", str(TOOLS / "agy_purge.py"), "purge", "--job-id", "x"]
    done = subprocess.run(
        [*cmd, "--conversation-id", "nope"], capture_output=True, text=True, timeout=60
    )
    assert done.returncode == ap.EXIT_REFUSED and "REFUSED" in done.stdout


# ---------------------------------------------------------------------------------------------------------------
# Property: no input other than the recorded canonical ID (and the recorded job) removes anything.

SEEDS = st.sampled_from(
    [CID.upper(), "{" + CID + "}", CID[:8], CID[:-1], CID + "0", NEIGHBOUR, CID + "/.."]
)
FUZZ = settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=150)


@FUZZ
@given(text=st.one_of(st.text(max_size=80), SEEDS, st.uuids().map(str)))
def test_property_only_the_recorded_canonical_id_can_remove(world: World, text: str) -> None:
    assume(text != CID)
    before = snapshot(world.base)
    assert run(world, "--delete", cid=text) in (ap.EXIT_REFUSED, ap.EXIT_NOTHING)
    assert snapshot(world.base) == before


@FUZZ
@given(
    job=st.one_of(
        st.text(max_size=80), st.sampled_from(["..", "../_results/" + JOB, JOB + "x", JOB.upper()])
    )
)
def test_property_only_the_recorded_job_can_remove(world: World, job: str) -> None:
    assume(job != JOB)
    before = snapshot(world.base)
    assert run(world, "--delete", job=job) == ap.EXIT_REFUSED
    assert snapshot(world.base) == before


@FUZZ
@given(
    workspace=st.text(max_size=100),
    started=st.text(max_size=100),
)
def test_property_record_writes_only_bounded_valid_events(
    world: World, workspace: str, started: str
) -> None:
    code = record(world, JOB, workspace, started)
    assert code in (ap.EXIT_DONE, ap.EXIT_REFUSED)
    for path in world.ledger.iterdir() if world.ledger.is_dir() else []:
        assert path.stat().st_size < 1024
        row = json.loads(path.read_text(encoding="utf-8"))
        assert ap.WORKSPACE.fullmatch(row["workspace"]) and ap.STARTED.fullmatch(row["started"])


def test_every_uuid_text_form_other_than_the_canonical_one_is_refused() -> None:
    u = uuid.UUID(CID)
    forms = {str(u).upper(), u.hex, u.urn, "{" + str(u) + "}"}
    assert all(f != CID for f in forms)
    for form in forms:
        with pytest.raises(ap.Refused):
            ap.canonical_uuid(form)
