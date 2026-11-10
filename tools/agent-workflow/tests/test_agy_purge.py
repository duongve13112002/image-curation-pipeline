"""agy_purge.py (decision 91): deletes one finished Antigravity job's conversation by exact ID, and nothing else.

Every test builds its own fake store and project root under `tmp_path`; the real home is never read.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from conftest import make_link
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

TOOLS = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("agy_purge", TOOLS / "agy_purge.py")
assert spec is not None and spec.loader is not None
ap = importlib.util.module_from_spec(spec)
sys.modules["agy_purge"] = ap
spec.loader.exec_module(ap)

CID = "75e025ce-694e-4c75-91b1-3dbf6e12d54d"
NEIGHBOUR = "75e025ce-694e-4c75-91b1-3dbf6e12d54e"  # shares a 35-character prefix with CID
JOB = "premortem-d91-01"
NO_LINK = "link or junction creation is not permitted on this host"
real_lstat = os.lstat
real_scandir = os.scandir


class World(NamedTuple):
    base: Path
    root: Path
    store: Path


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
    put(
        results / f"{job}.json",
        raw if raw is not None else json.dumps({"conversation_id": cid, "status": "SUCCESS"}),
    )
    if done:
        put(results / f"{job}.done", "exit 0\n")


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    root, store = tmp_path / "proj", tmp_path / "home" / ".gemini" / "antigravity-cli"
    add_conversation(store, CID)
    add_conversation(store, NEIGHBOUR)
    add_job(root, JOB, CID)
    monkeypatch.setattr(ap, "store_root", lambda: store)
    monkeypatch.delenv(ap.WORKER_ENV_FLAG, raising=False)
    return World(tmp_path, root, store)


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
    ledger = [
        json.loads(x) for x in ap.ledger_path(world.root).read_text(encoding="utf-8").splitlines()
    ]
    assert ledger[-1]["event"] == "purged" and ledger[-1]["job_id"] == JOB
    capsys.readouterr()
    assert run(world, "--delete") == ap.EXIT_NOTHING  # second run: absent is not an error


def test_absent_artifacts_are_reported_not_failed(world: World) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        (world.store / "conversations" / f"{CID}.db{suffix}").unlink()
    (world.store / "presence" / f"{CID}.lock").unlink()
    assert run(world, "--delete") == ap.EXIT_DONE
    assert not (world.store / "brain" / CID).exists()


def test_missing_store_is_nothing_to_do(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ap, "store_root", lambda: world.base / "no-such-store")
    assert run(world, "--delete") == ap.EXIT_NOTHING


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
    "record",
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
def test_unusable_result_record_is_refused(world: World, record: str) -> None:
    add_job(world.root, "other", None, raw=record)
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


@pytest.mark.parametrize("where", ["store", "brain", "conversations", "presence"])
def test_store_root_and_the_three_folders_must_not_be_links(
    world: World, where: str, capsys: pytest.CaptureFixture[str]
) -> None:
    target = world.store if where == "store" else world.store / where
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


def test_denied_listing_is_a_refusal_with_the_path(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sub = world.store / "brain" / CID / "sub"

    def scandir(path: Any = ".") -> Any:
        if Path(path) == sub:
            raise PermissionError(13, "denied")
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", scandir)
    before = snapshot(world.base)
    assert run(world, "--delete") == ap.EXIT_REFUSED
    assert str(sub) in capsys.readouterr().out
    assert snapshot(world.base) == before


def test_denied_inspection_is_a_refusal_with_the_path(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = world.store / "presence" / f"{CID}.lock"

    def lstat(path: Any, *a: Any, **k: Any) -> Any:
        if Path(path) == lock:
            raise PermissionError(13, "denied")
        return real_lstat(path, *a, **k)

    monkeypatch.setattr(os, "lstat", lstat)
    before = snapshot(world.base)
    assert run(world, "--delete") == ap.EXIT_REFUSED
    assert str(lock) in capsys.readouterr().out
    assert snapshot(world.base) == before


def test_a_failed_removal_is_reported_and_the_others_go_on(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    wal = world.store / "conversations" / f"{CID}.db-wal"
    real_unlink = Path.unlink

    def unlink(self: Path, *a: Any, **k: Any) -> None:
        if self == wal:
            raise PermissionError(13, "in use")
        real_unlink(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", unlink)
    assert run(world, "--delete") == ap.EXIT_FAILED
    out = capsys.readouterr().out
    assert f"NOT removed {wal}" in out
    assert wal.is_file()
    assert not (world.store / "presence" / f"{CID}.lock").exists()
    assert not ap.ledger_path(world.root).exists()  # a failed purge is not marked as purged


def test_an_entry_that_changed_after_planning_is_not_removed(world: World) -> None:
    lock = world.store / "presence" / f"{CID}.lock"
    plan = [ap.Artifact(lock, False, 0)]
    lock.unlink()
    lock.mkdir()
    removed, failed = ap.delete_plan(plan)
    assert removed == [] and "changed after planning" in failed[0]
    assert lock.is_dir()


def test_record_appends_the_finished_job_to_the_ledger(world: World) -> None:
    out: list[str] = []
    assert ap.record(JOB, "ws1", "2026-11-11T10:00:00+00:00", root=world.root, out=out) == 0
    row = json.loads(ap.ledger_path(world.root).read_text(encoding="utf-8").splitlines()[0])
    assert row["job_id"] == JOB and row["conversation_id"] == CID and row["workspace"] == "ws1"
    assert row["status"] == "SUCCESS" and row["started"].startswith("2026-11-11") and row["ended"]


def test_record_of_an_unreadable_result_still_logs_the_job(world: World) -> None:
    assert (
        ap.main(
            ["record", "--job-id", "ghost", "--workspace", "w", "--started", "t"], root=world.root
        )
        == 0
    )
    row = json.loads(ap.ledger_path(world.root).read_text(encoding="utf-8").splitlines()[0])
    assert row["conversation_id"] == "" and row["status"] == "UNKNOWN"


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


def test_property_inputs_include_every_uuid_text_form() -> None:
    u = uuid.UUID(CID)
    forms = {str(u).upper(), u.hex, u.urn, "{" + str(u) + "}"}
    assert all(f != CID for f in forms)
    for form in forms:
        with pytest.raises(ap.Refused):
            ap.canonical_uuid(form)
