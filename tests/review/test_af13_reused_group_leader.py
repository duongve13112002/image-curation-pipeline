"""F-065: a reused POSIX group-leader PID does not block recovery."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from curation.review import process
from curation.review import run as review_run


def test_linux_identity_uses_boot_id_and_raw_ticks(monkeypatch, tmp_path):
    monkeypatch.setattr(process.sys, "platform", "linux")
    monkeypatch.setattr(process, "PROC_ROOT", tmp_path, raising=False)
    monkeypatch.setattr(process, "Path", lambda path: tmp_path if path == "/proc" else Path(path))
    monkeypatch.setattr(process.os, "sysconf", lambda name: 100, raising=False)
    (tmp_path / "123").mkdir()
    (tmp_path / "sys/kernel/random").mkdir(parents=True)
    (tmp_path / "stat").write_text("btime 100\n")
    (tmp_path / "sys/kernel/random/boot_id").write_text("boot-a\n")
    (tmp_path / "123/stat").write_text("123 (a) S " + "0 " * 18 + "42\n")
    first = process.process_start(123)
    (tmp_path / "stat").write_text("btime 200\n")
    assert process.process_start(123) == first
    (tmp_path / "123/stat").write_text("123 (a) S " + "0 " * 18 + "43\n")
    assert process.process_start(123) != first
    (tmp_path / "123/stat").write_text("123 (a) S " + "0 " * 18 + "42\n")
    (tmp_path / "sys/kernel/random/boot_id").write_text("boot-b\n")
    assert process.process_start(123) != first
    (tmp_path / "sys/kernel/random/boot_id").unlink()
    with pytest.raises(process.IdentityUnavailable):
        process.process_start(123)


def test_unreadable_stat_with_real_group_enumeration_refuses(monkeypatch, tmp_path):
    monkeypatch.setattr(process.sys, "platform", "linux")
    monkeypatch.setattr(process, "PROC_ROOT", tmp_path, raising=False)
    monkeypatch.setattr(process, "Path", lambda path: tmp_path if path == "/proc" else Path(path))
    (tmp_path / "stat").write_text("btime 100\n")
    (tmp_path / "123").mkdir()
    (tmp_path / "123/stat").mkdir()
    assert process.stop_recorded(123, "linux:boot:42", 0) == process.STILL_RUNNING


def test_legacy_linux_identity_is_never_used(monkeypatch):
    monkeypatch.setattr(process.sys, "platform", "linux")
    monkeypatch.setattr(process, "_group_members", lambda pid: [])
    monkeypatch.setattr(process, "is_same_process", lambda pid, created: False)
    monkeypatch.setattr(process, "process_start", lambda pid: "linux:boot:3")
    assert process.stop_recorded(123, 123.0, 0) == process.STILL_RUNNING


def test_unproven_identity_recovery_message_names_pid_and_record(monkeypatch):
    monkeypatch.setattr(review_run, "stop_recorded", lambda *args: process.STILL_RUNNING)
    runner = SimpleNamespace(
        ags=SimpleNamespace(kill_wait_s=1),
        _record_key=lambda n, k, kind: f"reviews/attempt-{n}-{k}-{kind}.json",
    )
    attempt = review_run._Attempt(3, 4, started={}, child={"pid": 123, "created": None})
    with pytest.raises(review_run.ReviewRunError) as error:
        review_run._Runner._recover(runner, attempt)
    assert "123" in str(error.value)
    assert "reviews/attempt-3-4-child.json" in str(error.value)
    assert "identity is unproven" in str(error.value)
    assert "manually" in str(error.value)


def test_reused_group_leader_is_gone(monkeypatch, tmp_path):
    monkeypatch.setattr(process.sys, "platform", "linux")
    monkeypatch.setattr(process, "is_same_process", lambda pid, created: False)
    monkeypatch.setattr(process, "process_start", lambda pid: "linux:boot:2")
    monkeypatch.setattr(process, "_group_members", lambda pid: {pid})
    assert process.stop_recorded(12345, "linux:boot:1", 0.0) == process.GONE


def test_orphan_group_without_leader_still_refused(monkeypatch):
    monkeypatch.setattr(process.sys, "platform", "linux")
    monkeypatch.setattr(process, "is_same_process", lambda pid, created: False)
    monkeypatch.setattr(process, "_group_members", lambda pid: {pid + 1})
    monkeypatch.setattr(process, "process_start", lambda pid: None)
    assert process.stop_recorded(12345, "linux:boot:1", 0.0) == process.ORPHANS


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_nearby_creation_time_does_not_identify_same_process(monkeypatch, platform):
    monkeypatch.setattr(process.sys, "platform", platform)
    monkeypatch.setattr(process, "process_start", lambda pid: 100.5)
    assert not process.is_same_process(12345, 100.0)
    assert not process.is_same_process(12345, None)
    assert process.is_same_process(12345, 100.5)


def test_unreadable_group_leader_identity_is_refused(monkeypatch):
    def unavailable(pid):
        raise process.IdentityUnavailable("unreadable")

    monkeypatch.setattr(process.sys, "platform", "linux")
    monkeypatch.setattr(process, "is_same_process", lambda pid, created: False)
    monkeypatch.setattr(process, "_group_members", lambda pid: {pid})
    monkeypatch.setattr(process, "process_start", unavailable)
    assert process.stop_recorded(12345, "linux:boot:1", 0.0) == process.STILL_RUNNING


def test_unreadable_windows_identity_is_refused(monkeypatch):
    def unavailable(pid):
        raise process.IdentityUnavailable("unreadable")

    monkeypatch.setattr(process.sys, "platform", "win32")
    monkeypatch.setattr(process, "is_same_process", lambda pid, created: False)
    monkeypatch.setattr(process, "process_start", unavailable)
    assert process.stop_recorded(12345, 1.0, 0.0) == process.STILL_RUNNING


def test_unreadable_nonleader_prevents_absent_group(monkeypatch, tmp_path):
    monkeypatch.setattr(process.sys, "platform", "linux")
    monkeypatch.setattr(process, "PROC_ROOT", tmp_path)
    (tmp_path / "stat").write_text("btime 1\n")
    (tmp_path / "456").mkdir()
    (tmp_path / "456/stat").mkdir()
    monkeypatch.setattr(process, "process_start", lambda pid: None)
    assert process.stop_recorded(123, "linux:boot:42", 0) != process.GONE
    assert not process._group_empty(123, 0)


@pytest.mark.parametrize("created", [None, 123.0])
def test_absent_legacy_child_can_recover(monkeypatch, created):
    monkeypatch.setattr(process.sys, "platform", "linux")
    monkeypatch.setattr(process, "process_start", lambda pid: None)
    monkeypatch.setattr(process, "_group_members", lambda pid: [])
    assert process.stop_recorded(123, created, 0) == process.GONE


def test_malformed_windows_identity_is_never_claimed_gone(monkeypatch):
    monkeypatch.setattr(process.sys, "platform", "win32")
    monkeypatch.setattr(process, "process_start", lambda pid: 5.0)
    assert process.stop_recorded(123, "invalid", 0) == process.STILL_RUNNING
