"""CPU-only judge pilot tests; every client is an explicitly labelled double, never a live backend."""

import json
import os
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from PIL import Image

import experiments.aesthetic.judge_pilot as pilot_module
from experiments.aesthetic.__main__ import main
from experiments.aesthetic.judge_pilot import judge_pilot
from experiments.aesthetic.locking import StaleLockWarning, owned_lock
from experiments.aesthetic.profile import load_profile
from experiments.aesthetic.qjudger_client import JudgeResult
from experiments.aesthetic.test_profile import _ready_profile


def _setup(
    tmp_path: Path, *, items: int = 2, repeats: int = 3, **runtime: int
) -> tuple[Path, dict[str, Any]]:
    data = _ready_profile()
    data["qjudger"].update(pilot_items=items, pilot_repeats=repeats)
    data["runtime"].update(runtime)
    root = tmp_path / "data/datasets/TAD66K/images"
    root.mkdir(parents=True)
    records = []
    for index in range(items):
        Image.new("RGB", (2 + index, 2)).save(root / f"{index}.png")
        records.append(
            {
                "identity": str(index),
                "relative_path": f"{index}.png",
                "score": float(index),
                "split": "test",
                "group": "synthetic",
            }
        )
    dataset = tmp_path / data["paths"]["dataset_table"]
    dataset.parent.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(records), dataset)
    (tmp_path / data["paths"]["evidence_report"]).parent.mkdir(parents=True)
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps(data), encoding="utf-8")
    return profile, data


class Double:
    """Labelled test double of the judge client: score equals the item index unless told otherwise."""

    def __init__(
        self,
        fail_after: int | None = None,
        parse_fail: set[str] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.keys: list[str] = []
        self.batches: list[int] = []
        self.fail_after, self.parse_fail = fail_after, parse_fail or set()
        self.error = error or TimeoutError("double timeout")

    def score(
        self, images: dict[str, Any], *, on_result: Callable[[str, JudgeResult], None]
    ) -> dict[str, JudgeResult]:
        self.batches.append(len(images))
        results = {}
        for key in images:
            if self.fail_after is not None and len(self.keys) >= self.fail_after:
                raise self.error
            self.keys.append(key)
            failed = key in self.parse_fail
            results[key] = JudgeResult(
                None if failed else float(key.split(":")[0]),
                failed,
                (),
                1,
                f"raw<{key}>é",  # unique per call so a lost or duplicated text is visible
                None if failed else '{"k": 1}',
                (4 + int(key.split(":")[0]), 3),
            )
            on_result(key, results[key])
        return results

    def close(self) -> None:
        raise AssertionError("an injected client is never closed by the pilot")


def _run(tmp_path: Path, profile: Path, client: Any) -> dict[str, Any]:
    return judge_pilot(load_profile(profile, tmp_path), profile, tmp_path, client=client)


def _paths(tmp_path: Path, data: dict[str, Any]) -> tuple[Path, Path, Path]:
    table = tmp_path / data["paths"]["score_table"]
    return table, table.with_name(table.name + ".journal"), tmp_path / data["paths"]["evidence_report"]


def test_judge_pilot_cli_with_synthetic_client_double(tmp_path: Path, monkeypatch: Any, capsys: Any) -> None:
    profile, data = _setup(tmp_path)

    class CliDouble(Double):
        def __init__(self, *_args: Any) -> None:
            super().__init__()

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr("experiments.aesthetic.judge_pilot.QJudgerClient", CliDouble)
    monkeypatch.setattr(
        sys, "argv", ["aesthetic", "--project-root", str(tmp_path), "--profile", str(profile), "judge-pilot"]
    )
    main()
    report = json.loads(capsys.readouterr().out)
    assert (report["items"], report["repeats"], report["parse_rate"], report["repeat_consistency"]) == (
        2,
        3,
        1,
        1,
    )
    assert (report["journaled_attempts"], report["resumed_units"]) == (6, 0)
    assert "attempts" not in report and (report["ledger_calls_before"], report["ledger_calls_after"]) == (
        0,
        0,
    )
    assert report["rank_correlation"] == pytest.approx(1)
    table, _, output = _paths(tmp_path, data)
    assert json.loads(output.read_text(encoding="utf-8")) == report
    assert pq.read_table(table).num_rows == 6
    with pytest.raises(ValueError, match="outputs"):
        main()


def test_malformed_answer_is_a_finished_unit_and_is_not_retried_on_resume(tmp_path: Path) -> None:
    profile, data = _setup(tmp_path, items=2, repeats=2)
    table, journal, output = _paths(tmp_path, data)
    first = Double(fail_after=3, parse_fail={"0:1"})
    with pytest.raises(TimeoutError):
        _run(tmp_path, profile, first)
    assert not table.exists() and not output.exists()
    assert len(list(journal.glob("u*.json"))) == 3
    second = Double(parse_fail={"0:1"})
    report = _run(tmp_path, profile, second)
    assert second.keys == ["1:1"]
    assert (report["resumed_units"], report["journaled_attempts"]) == (3, 4)
    assert report["parse_rate"] == pytest.approx(0.75)
    rows = pq.read_table(table).to_pylist()
    assert [row["parse_failed"] for row in rows] == [False, True, False, False]
    assert [row["score"] for row in rows] == [0.0, None, 1.0, 1.0]
    # The unscored repeat keeps item 0 out of the consistency count; item 1 is consistent.
    assert report["repeat_consistency"] == pytest.approx(0.5)


def test_report_links_every_item_and_repeat_to_its_raw_text_and_sent_size(tmp_path: Path) -> None:
    profile, data = _setup(tmp_path, items=2, repeats=2)
    table, journal, _ = _paths(tmp_path, data)
    report = _run(tmp_path, profile, Double(parse_fail={"1:0"}))
    assert report["per_item_table"] == table.name
    rows = pq.read_table(table).to_pylist()
    assert set(report["per_item_columns"]) <= set(rows[0])
    assert [(r["image_key"], r["repeat"], r["raw_text"]) for r in rows] == [
        ("0.png", 0, "raw<0:0>é"),
        ("0.png", 1, "raw<0:1>é"),
        ("1.png", 0, "raw<1:0>é"),
        ("1.png", 1, "raw<1:1>é"),
    ]
    assert [(r["prepared_width"], r["prepared_height"]) for r in rows] == [(4, 3), (4, 3), (5, 3), (5, 3)]
    assert [r["checklist_json"] for r in rows] == ['{"k": 1}', '{"k": 1}', None, '{"k": 1}']
    # The same text sits in the journal file of its unit (the resume source).
    unit = json.loads((journal / "u00000001-0000.json").read_text(encoding="utf-8"))
    assert (unit["raw_text"], unit["image_size"]) == ("raw<1:0>é", [5, 3])


def test_resume_after_interruption_keeps_each_raw_text_exactly_once(tmp_path: Path) -> None:
    profile, data = _setup(tmp_path, items=2, repeats=2)
    table, journal, _ = _paths(tmp_path, data)
    with pytest.raises(TimeoutError):
        _run(tmp_path, profile, Double(fail_after=3))
    before = {p.name: p.read_text(encoding="utf-8") for p in journal.glob("u*.json")}
    second = Double()
    _run(tmp_path, profile, second)
    assert second.keys == ["1:1"]  # finished units are not called again
    assert all((journal / name).read_text(encoding="utf-8") == text for name, text in before.items())
    texts = [r["raw_text"] for r in pq.read_table(table).to_pylist()]
    assert sorted(texts) == sorted(f"raw<{i}:{r}>é" for i in range(2) for r in range(2))


def test_journal_entry_without_evidence_fields_or_with_bad_size_is_refused(tmp_path: Path) -> None:
    profile, data = _setup(tmp_path, items=2, repeats=2)
    _, journal, _ = _paths(tmp_path, data)
    with pytest.raises(TimeoutError):
        _run(tmp_path, profile, Double(fail_after=1))
    unit = journal / "u00000000-0000.json"
    record = json.loads(unit.read_text(encoding="utf-8"))
    for bad in ({"image_size": [0, 3]}, {"raw_text": 5}):
        unit.write_text(json.dumps({**record, **bad}), encoding="utf-8")
        with pytest.raises(ValueError, match="does not match"):
            _run(tmp_path, profile, Double())
    del record["raw_text"]
    unit.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="does not match"):
        _run(tmp_path, profile, Double())


def test_journal_entry_with_inconsistent_evidence_is_refused_not_repaired_qj_1(tmp_path: Path) -> None:
    """QJ-1. The writer always records the sent image size, and a checklist exists exactly when the answer parsed (which
    needs the assistant text). A hand-edited unit breaking one of those is refused on resume, and nothing is rewritten."""
    profile, data = _setup(tmp_path, items=2, repeats=2)
    table, journal, output = _paths(tmp_path, data)
    with pytest.raises(TimeoutError):
        _run(tmp_path, profile, Double(fail_after=1, parse_fail={"0:0"}))
    unit = journal / "u00000000-0000.json"
    failed = json.loads(unit.read_text(encoding="utf-8"))  # the genuine unit of a malformed answer
    assert (failed["parse_failed"], failed["checklist_json"]) == (True, None)
    genuine = {**failed, "parse_failed": False, "score": 3.0, "checklist_json": '{"k": 1}'}
    for bad in (
        {**genuine, "image_size": None, "checklist_json": None},  # the review probe
        {**genuine, "image_size": None},  # a scored answer with no sent size
        {**genuine, "checklist_json": None},  # parsed, but no checklist
        {**genuine, "raw_text": None},  # parsed, but no assistant text
        {**failed, "checklist_json": '{"k": 1}'},  # malformed, but with a checklist
        {**failed, "image_size": None},  # malformed, with no sent size
    ):
        unit.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(ValueError, match="does not match"):
            _run(tmp_path, profile, Double())
        assert json.loads(unit.read_text(encoding="utf-8")) == bad  # refused, never repaired
    for good in (
        genuine,
        failed,
        {**failed, "raw_text": None},
    ):  # a body without text is a legal malformed unit
        unit.write_text(json.dumps(good), encoding="utf-8")
        second = Double(parse_fail={"0:0"})
        _run(tmp_path, profile, second)
        assert "0:0" not in second.keys  # a valid finished unit is resumed, not asked again
        output.unlink()
        table.unlink()
        for name in ("u00000000-0001.json", "u00000001-0000.json", "u00000001-0001.json"):
            (journal / name).unlink(missing_ok=True)


def test_resumed_result_equals_uninterrupted_result(tmp_path: Path) -> None:
    whole, whole_data = _setup(tmp_path / "whole", items=3, repeats=2, shard_size=2)
    resumed, resumed_data = _setup(tmp_path / "resumed", items=3, repeats=2, shard_size=2)
    _run(tmp_path / "whole", whole, Double())
    killed = Double(fail_after=4, error=RuntimeError("killed between rows"))
    with pytest.raises(RuntimeError, match="between rows"):
        _run(tmp_path / "resumed", resumed, killed)
    _run(tmp_path / "resumed", resumed, Double())
    left = pq.read_table(_paths(tmp_path / "whole", whole_data)[0]).to_pylist()
    right = pq.read_table(_paths(tmp_path / "resumed", resumed_data)[0]).to_pylist()
    assert left == right


def test_kill_leftovers_are_recovered_or_refused(tmp_path: Path) -> None:
    profile, data = _setup(tmp_path, items=2, repeats=2)
    table, journal, output = _paths(tmp_path, data)
    with pytest.raises(TimeoutError):
        _run(tmp_path, profile, Double(fail_after=1))
    # A write killed before its rename leaves a temporary file; a kill after the table leaves a table.
    # The leftover names a finished unit, so only the loader (not a later rewrite) can remove it.
    (journal / "u00000000-0000.json.tmp").write_text("{", encoding="utf-8")
    table.write_bytes(b"stale")
    lock = journal.with_name(journal.name + ".lock")
    lock.write_text('{"pid": 1}', encoding="utf-8")  # a dead owner's record; no process holds the lock
    double = Double()
    with pytest.warns(StaleLockWarning, match="dead process"):
        report = _run(tmp_path, profile, double)
    assert any("recovered stale lock" in warning for warning in report["warnings"])
    assert double.keys == ["0:1", "1:0", "1:1"]
    assert not list(journal.glob("*.tmp")) and report["resumed_units"] == 1
    assert pq.read_table(table).num_rows == 4 and output.is_file()
    with pytest.raises(ValueError, match="outputs"):
        _run(tmp_path, profile, Double())


@pytest.mark.parametrize("damage", ["torn", "foreign", "other-run", "unknown-name", "no-identity"])
def test_damaged_journal_is_refused_not_silently_discarded(tmp_path: Path, damage: str) -> None:
    profile, data = _setup(tmp_path, items=2, repeats=2)
    _, journal, _ = _paths(tmp_path, data)
    with pytest.raises(TimeoutError):
        _run(tmp_path, profile, Double(fail_after=2))
    unit = journal / "u00000000-0000.json"
    record = json.loads(unit.read_text(encoding="utf-8"))
    if damage == "torn":
        unit.write_text(unit.read_text(encoding="utf-8")[:10], encoding="utf-8")
    elif damage == "foreign":
        unit.write_text(json.dumps({**record, "identity_sha256": "0" * 64}), encoding="utf-8")
    elif damage == "other-run":
        unit.write_text(json.dumps({**record, "repeat": 1}), encoding="utf-8")
    elif damage == "unknown-name":
        (journal / "notes.txt").write_text("x", encoding="utf-8")
    else:
        (journal / "identity.json").unlink()
    with pytest.raises(ValueError, match="journal"):
        _run(tmp_path, profile, Double())


@pytest.mark.parametrize("kill_point", ["staging-created", "identity-write", "before-publish"])
def test_a_kill_while_creating_the_journal_leaves_nothing_to_clean_by_hand(
    tmp_path: Path, monkeypatch: Any, kill_point: str
) -> None:
    profile, data = _setup(tmp_path, items=2, repeats=2)
    table, journal, output = _paths(tmp_path, data)
    staging = journal.with_name(journal.name + ".new")
    real_write, real_replace = pilot_module._atomic_write, os.replace

    def killed_write(path: Path, write: Any, *, binary: bool = False) -> None:
        if path.name == "identity.json" and kill_point == "staging-created":
            raise KeyboardInterrupt  # killed after mkdir, before any identity byte
        if path.name == "identity.json" and kill_point == "identity-write":
            path.with_name(path.name + ".tmp").write_text("{", encoding="utf-8")  # torn temporary
            raise KeyboardInterrupt
        real_write(path, write, binary=binary)

    def killed_replace(source: Any, target: Any) -> None:
        if Path(source) == staging and kill_point == "before-publish":
            raise KeyboardInterrupt  # identity complete, final rename not done
        real_replace(source, target)

    monkeypatch.setattr(pilot_module, "_atomic_write", killed_write)
    monkeypatch.setattr(os, "replace", killed_replace)
    with pytest.raises(KeyboardInterrupt):
        _run(tmp_path, profile, Double())
    monkeypatch.undo()
    assert not journal.exists() and staging.is_dir()  # no journal that a rerun would have to refuse
    double = Double()
    report = _run(tmp_path, profile, double)  # the same command, no manual cleanup
    assert not staging.exists() and report["resumed_units"] == 0 and len(double.keys) == 4
    assert pq.read_table(table).num_rows == 4 and output.is_file()


def test_report_separates_journaled_attempts_from_ledger_spend(tmp_path: Path) -> None:
    profile, data = _setup(tmp_path, items=2, repeats=2)
    ledger = tmp_path / data["qjudger"]["ledger"]
    ledger.write_text(json.dumps({"calls": 7}), encoding="utf-8")  # spend of an earlier, killed run

    class Charging(Double):
        def score(self, images: dict[str, Any], **kw: Any) -> dict[str, JudgeResult]:
            ledger.write_text(json.dumps({"calls": 12}), encoding="utf-8")  # 5 charged, 4 journaled
            return super().score(images, **kw)

    report = _run(tmp_path, profile, Charging())
    assert report["journaled_attempts"] == 4
    assert (report["ledger_calls_before"], report["ledger_calls_after"]) == (7, 12)


def test_pilot_reads_the_ledger_under_its_lock_and_refuses_while_another_run_holds_it(
    tmp_path: Path,
) -> None:
    """T-CIFIX5: an unlocked read beside another run's replace fails that run on Windows; the read waits its turn."""
    profile, data = _setup(tmp_path, items=2, repeats=2)
    data["qjudger"]["timeout_seconds"] = 1.0  # the wait for the ledger lock is the profile's request timeout
    profile.write_text(json.dumps(data), encoding="utf-8")
    ledger = tmp_path / data["qjudger"]["ledger"]
    ledger.write_text(json.dumps({"calls": 7}), encoding="utf-8")
    client = Double()
    with owned_lock(ledger.with_name(ledger.name + ".lock")):  # another run is mid-admission
        with pytest.raises(FileExistsError, match="held by a running process"):
            _run(tmp_path, profile, client)
    assert client.keys == []  # refused before any call
    held = threading.Event()

    def other_run() -> None:  # holds the lock briefly, well inside the wait
        with owned_lock(ledger.with_name(ledger.name + ".lock")):
            held.set()
            time.sleep(0.2)

    holder = threading.Thread(target=other_run)
    holder.start()
    assert held.wait(30)
    report = _run(tmp_path, profile, client)  # waits for the lock, then reads
    holder.join(30)
    assert not holder.is_alive() and report["ledger_calls_before"] == 7


def test_pilot_reads_the_final_ledger_after_a_sharing_run_finishes_its_admission(tmp_path: Path) -> None:
    profile, data = _setup(tmp_path, items=2, repeats=2)
    ledger = tmp_path / data["qjudger"]["ledger"]
    ledger.write_text(json.dumps({"calls": 7}), encoding="utf-8")
    lock_path = ledger.with_name(ledger.name + ".lock")
    threads: list[threading.Thread] = []

    class Sharing(Double):
        def score(self, images: dict[str, Any], **kw: Any) -> dict[str, JudgeResult]:
            held, release = threading.Event(), threading.Event()

            def other_run() -> None:  # another run charges the shared ledger inside its critical section
                with owned_lock(lock_path):
                    held.set()
                    release.wait(30)
                    ledger.write_text(json.dumps({"calls": 9}), encoding="utf-8")

            thread = threading.Thread(target=other_run)
            thread.start()
            threads.append(thread)
            assert held.wait(30)
            threading.Timer(0.3, release.set).start()
            return super().score(images, **kw)

    report = _run(tmp_path, profile, Sharing())
    threads[0].join(30)
    assert not threads[0].is_alive()
    assert (report["ledger_calls_before"], report["ledger_calls_after"]) == (
        7,
        9,
    )  # the read waited for the write


def test_changed_image_or_profile_refuses_resume(tmp_path: Path) -> None:
    profile, data = _setup(tmp_path, items=2, repeats=2)
    with pytest.raises(TimeoutError):
        _run(tmp_path, profile, Double(fail_after=1))
    Image.new("RGB", (9, 9)).save(tmp_path / "data/datasets/TAD66K/images/0.png")
    with pytest.raises(ValueError, match="different inputs"):
        _run(tmp_path, profile, Double())
    Image.new("RGB", (2, 2)).save(tmp_path / "data/datasets/TAD66K/images/0.png")
    data["qjudger"]["pilot_repeats"] = 3
    profile.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="different inputs"):
        _run(tmp_path, profile, Double())


def test_finished_journal_needs_no_client(tmp_path: Path) -> None:
    profile, data = _setup(tmp_path, items=2, repeats=2)
    table, _, output = _paths(tmp_path, data)
    _run(tmp_path, profile, Double())
    table.unlink()
    output.unlink()
    report = _run(tmp_path, profile, Double())
    assert report["resumed_units"] == 4 and report["journaled_attempts"] == 4


def test_memory_and_decode_concurrency_follow_the_profile(tmp_path: Path, monkeypatch: Any) -> None:
    profile, _ = _setup(tmp_path, items=5, repeats=2, shard_size=2, decode_workers=2)
    live = peak = 0
    lock = threading.Lock()
    real = pilot_module._decode

    def counted(path: Path, digest: str) -> Image.Image:
        nonlocal live, peak
        with lock:
            live += 1
            peak = max(peak, live)
        time.sleep(0.05)
        try:
            return real(path, digest)
        finally:
            with lock:
                live -= 1

    monkeypatch.setattr(pilot_module, "_decode", counted)
    double = Double()
    _run(tmp_path, profile, double)
    assert peak == 2
    assert double.batches == [4, 4, 2]  # shard_size items per call, each with `repeats` units
    profile2, _ = _setup(tmp_path / "single", items=3, repeats=2, shard_size=3, decode_workers=1)
    peak = 0
    double = Double()
    _run(tmp_path / "single", profile2, double)
    assert peak == 1 and double.batches == [6]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("big_image", "pixel limit"),
        ("escape", "escapes"),
        # A link that resolves outside evidence/aesthetic fails profile validation (paths are
        # resolved there); a link that stays inside reaches the pilot's own link refusal.
        ("linked_report_outside", "evidence report must be directly under"),
        ("linked_report_inside", "outputs must not exist or be links"),
    ],
)
def test_pilot_refusals(tmp_path: Path, change: str, message: str) -> None:
    profile, data = _setup(tmp_path, items=2, repeats=2)
    table, _, output = _paths(tmp_path, data)
    if change == "big_image":
        data["runtime"]["max_image_pixels"] = 4
        profile.write_text(json.dumps(data), encoding="utf-8")
    elif change == "escape":
        dataset = tmp_path / data["paths"]["dataset_table"]
        rows = pq.read_table(dataset).to_pylist()
        rows[0]["relative_path"] = "../x.png"
        pq.write_table(pa.Table.from_pylist(rows), dataset)
        Image.new("RGB", (2, 2)).save(tmp_path / "data/datasets/TAD66K/x.png")
    else:
        if change == "linked_report_outside":
            target = tmp_path / "profile.json"
        else:
            target = output.with_name("other-report.json")
            target.write_text("{}", encoding="utf-8")
        try:
            output.symlink_to(target)
        except OSError:
            pytest.skip("symbolic links are unavailable")
    with pytest.raises(ValueError, match=message):
        _run(tmp_path, profile, Double())
    assert not table.exists()
