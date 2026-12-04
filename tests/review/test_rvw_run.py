"""The agent review runner (T-013c): export -> runner -> import -> S8 rerun on a tiny synthetic run, resume, budgets,
`exclude_agents`, a timed-out child stopped by PID, failed answers. Every CLI is `cli_double.py`, a labelled TEST DOUBLE: no
real agent CLI, network or GPU is touched."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from cli_double import recorded
from hypothesis import given
from hypothesis import strategies as st
from process_doubles import Stubborn
from s8_helpers import MemInputs, jpeg, set_in, settings, values, world

import curation.decode
import curation.review.process as process
from curation.decision import run_decisions
from curation.review import (
    AgentSettings,
    ReviewRunError,
    ReviewSettings,
    RunReport,
    export_review,
    import_verdicts,
    run_review,
)
from curation.review.agent_settings import PLACEHOLDERS
from curation.review.export import VERDICT_FILE, numbered, read_parquet
from curation.review.process import is_same_process, own_start, process_start
from curation.review.run import (
    BUDGET_SPENT,
    CROSS_FAMILY_CHECK_PENDING,
    NO_ELIGIBLE_PROVIDER,
    PROVIDER_STOPPED,
    TEARDOWN_FAILED,
    expand_command,
    load_attempts,
)
from curation.storage import Storage
from stage_helpers import open_store

REPO = Path(__file__).resolve().parents[2]
DOUBLE = Path(__file__).with_name("cli_double.py")
D = settings()
FIXED = datetime(2026, 11, 12, 10, 0, tzinfo=UTC)
PREFIX = "review/run-a"


@pytest.fixture(autouse=True)
def thumbnails(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST DOUBLE of `curation.decode.read_thumbnail`."""
    monkeypatch.setattr(curation.decode, "read_thumbnail", lambda store, shard, offset: ("m.jpg", jpeg()))


def project(root: Path) -> Path:
    """A project root holding the repository's real schema and prompt (the runner reads both from the root)."""
    (root / "contracts" / "schemas").mkdir(parents=True, exist_ok=True)
    (root / "prompts").mkdir(exist_ok=True)
    shutil.copy(
        REPO / "contracts" / "schemas" / "agent_review.v0.schema.json", root / "contracts" / "schemas"
    )
    shutil.copy(REPO / "prompts" / "review_batch_v0.md", root / "prompts")
    return root


def provider(who: str, mode: str, log: Path, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "agent": who,
        "annotator_aliases": [],
        "command": [
            sys.executable,
            str(DOUBLE),
            "--mode",
            mode,
            "--log",
            str(log),
            "--who",
            who,
            "--prompt-file",
            "{prompt_file}",
        ],
        "stdin": "none",
        "answer_key": None,
        "envelope": None,
        "stderr_fail_text": None,
        "model": f"model-{who}",
        "effort": "low",
        "timeout_s": 60,
        "concurrency": 1,
        "call_budget": 10,
        "retries": 0,
    }
    base.update(over)
    return base


def agents(root: Path, providers: dict[str, dict[str, Any]], **over: Any) -> AgentSettings:
    vals = values()
    block = {
        "prompt_id": "review_batch_v0",
        "work_dir": "work",
        "max_capture_bytes": 100000,
        "kill_wait_s": 10,
        "providers": providers,
    }
    block.update(over)
    return AgentSettings.from_values(set_in(vals, "review.agents", block), root)


def rs(batch_size: int = 1, **over: Any) -> ReviewSettings:
    vals = set_in(values(), "review.batch_size", batch_size)
    for path, value in over.items():
        vals = set_in(vals, path.replace("__", "."), value)
    return ReviewSettings.from_values(vals)


@pytest.fixture(autouse=True)
def close_prepared_stores(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    # A retained failure traceback can keep the store reachable past session teardown.
    acquire = open_store

    def open_owned(root: Path) -> Storage:
        store = acquire(root)
        request.addfinalizer(store.close)
        return store

    monkeypatch.setattr(sys.modules[__name__], "open_store", open_owned)


def prepared(
    root: Path, batch_size: int = 1, labels: pa.Table | None = None, **over: Any
) -> tuple[Storage, MemInputs]:
    """The synthetic run exported: two items (a/dogs/2.jpg with the concept `Dog`, f/free/2.jpg free-style), one or two batches."""
    store, w = open_store(root), world()
    run_decisions(store, D, w, run_id="r1")
    over = {"review__cross_family_check_fraction": 0.0, **over}  # no second judge unless a test asks for one
    export_review(store, D, rs(batch_size, **over), w, "run-a", labels_gt=labels)
    return store, w


def go(
    store: Storage, w: MemInputs, root: Path, providers: dict[str, dict[str, Any]], **over: Any
) -> RunReport:
    return run_review(
        store, D, agents(root, providers, **over), w, "run-a", project_root=project(root), now=lambda: FIXED
    )


def called(log: Path) -> list[str]:
    return recorded(log)


def silver(path: str, who: str) -> dict[str, Any]:
    source = "a" if path.startswith("dogs") else "f"
    return {"occurrence_id": {"source_id": source, "relative_path": path}, "tier": "silver", "annotator": who}


def verdict_rows(store: Storage, n: int) -> list[dict[str, Any]]:
    return list(read_parquet(store, f"{PREFIX}/verdicts-{n}.parquet").to_pylist())


# ---- the loop ---------------------------------------------------------------------------------------------------------


def test_the_loop_export_run_import_decide_resolves_the_queue(root: Path) -> None:
    store, w = prepared(root)
    log = root / "calls.log"
    report = go(store, w, root, {"A": provider("A", "ok", log)})
    assert (report.answered, report.already_answered, report.failed, report.not_run) == ([1, 2], [], {}, {})
    assert report.calls == {"A": 2} and report.spent == {"A": 2}
    assert sorted(called(log)) == ["A 1", "A 2"]
    rows = verdict_rows(store, 1) + verdict_rows(store, 2)
    assert [
        (
            r["occurrence_id"]["relative_path"],
            r["verdict"],
            r["tags"],
            r["source"],
            r["agent"],
            r["model"],
            r["effort"],
        )
        for r in rows
    ] == [
        ("dogs/2.jpg", "keep", ["Dog"], "agent", "A", "model-A", "low"),
        ("free/2.jpg", "keep", [], "agent", "A", "model-A", "low"),
    ]
    assert {r["prompt_id"] for r in rows} == {"review_batch_v0"}  # from the profile, never from the answer
    assert {r["reviewed_at"] for r in rows} == {FIXED.isoformat()}  # from the clock
    imported = import_verdicts(store, D, rs(), w, "run-a")
    assert imported.committed and imported.n_rows == 2
    assert export_review(store, D, rs(), w, "run-a").items == 0  # answered batches are never re-sent
    # the records of the call
    attempts = load_attempts(store, PREFIX)
    assert sorted(attempts) == [(1, 1), (2, 1)]
    first = attempts[(1, 1)]
    assert first.started and first.started["provider"] == "A" and first.child and first.done
    assert first.done["outcome"] == "answered" and first.done["tree_stopped"] is False
    assert (
        not (root / "work" / "run-a").exists() or list((root / "work" / "run-a").iterdir()) == []
    )  # job folders removed


def test_the_s8_rerun_uses_the_verdicts_of_the_runner(root: Path) -> None:
    store, w = prepared(root)
    go(store, w, root, {"A": provider("A", "ok", root / "c.log")})
    import_verdicts(store, D, rs(), w, "run-a")
    from curation.decision.run import shard_id
    from curation.storage import shard_id_for

    state = store.read_state("agent_reviews", shard_id_for("agent_reviews", "all"))
    assert state is not None
    key = next(f.key for f in state.files if f.key.endswith("agent_reviews.parquet"))
    w.verdict_rows, w.digest = list(store.read_table(state, key).to_pylist()), "g1+v"
    run_decisions(store, D, w, run_id="r2")
    out = {}
    for ref in w.shards():
        shard = store.read_state("decisions", shard_id(ref))
        assert shard is not None
        table = store.read_table(
            shard, next(f.key for f in shard.files if f.key.endswith("decisions.parquet"))
        )
        for r in table.to_pylist():
            out[r["occurrence_id"]["relative_path"]] = (r["outcome"], r["tags"])
    assert out["dogs/2.jpg"] == ("keep", ["Dog"]) and out["free/2.jpg"][0] == "keep"


@pytest.mark.parametrize(
    ("mode", "extra"),
    [("prose", {}), ("envelope", {"answer_key": "result"})],
)
def test_the_answer_is_found_in_text_or_in_an_envelope(root: Path, mode: str, extra: dict[str, Any]) -> None:
    store, w = prepared(root)
    report = go(store, w, root, {"A": provider("A", mode, root / "c.log", **extra)})
    assert report.answered == [1, 2] and report.failed == {}


def test_the_prompt_can_come_by_standard_input(root: Path) -> None:
    store, w = prepared(root)
    command = [
        sys.executable,
        str(DOUBLE),
        "--mode",
        "ok",
        "--log",
        str(root / "c.log"),
        "--who",
        "A",
        "--stdin",
    ]
    report = go(store, w, root, {"A": provider("A", "ok", root / "c.log", command=command, stdin="prompt")})
    assert report.answered == [1, 2]


# ---- failed answers ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "code"),
    [
        ("no_json", "no_json"),
        ("exit1", "nonzero_exit"),
        # T-P3B item 3: the `codex exec` shape (no answer key, no envelope, so no status or denial field to read): a refused
        # tool shows only as a non-zero exit, an empty output or an unparsable one, and each is a failed attempt
        ("empty", "no_json"),
        ("bad_numbers", "answer_mismatch"),
        ("bad_tag", "import_refused"),
        ("bad_verdict", "schema_invalid"),
        # review round 1, F2: an answer that is cut short, given twice or ambiguous is never a verdict
        ("truncated", "malformed_json"),
        ("two_answers", "ambiguous_answer"),
        ("dup_key", "duplicate_key"),
        # review round 2, F2: an unfinished structure after a complete answer, or an array wrapper after prose
        ("open_tail", "ambiguous_answer"),
        ("array_wrapped", "ambiguous_answer"),
    ],
)
def test_a_failed_answer_is_retried_then_reported_and_no_verdict_is_written(
    root: Path, mode: str, code: str
) -> None:
    store, w = prepared(root, batch_size=2)
    log = root / "c.log"
    report = go(store, w, root, {"A": provider("A", mode, log, retries=1)})
    assert report.failed == {1: code} and report.answered == [] and report.not_run == {}
    assert len(called(log)) == 2  # one call and one retry, both counted
    assert numbered(store, PREFIX, VERDICT_FILE) == {}  # a failure never becomes a (final) verdict
    done = [a.done for a in load_attempts(store, PREFIX).values()]
    assert [d["outcome"] for d in done if d] == [code, code]
    if mode == "exit1":
        first = done[0]
        assert first is not None and "failing on purpose" in first["stderr"]


def test_a_provider_that_fails_hands_the_batch_to_the_next_one(root: Path) -> None:
    store, w = prepared(root)
    log = root / "c.log"
    report = go(store, w, root, {"A": provider("A", "exit1", log), "B": provider("B", "ok", log)})
    assert sorted(report.answered) == [1, 2] and report.failed == {}
    assert {r["agent"] for n in (1, 2) for r in verdict_rows(store, n)} == {"B"}
    assert [line for line in called(log) if line.startswith("A")] == [
        "A 1"
    ]  # A tried batch 1 once and is not retried


def test_the_profile_order_is_the_priority(root: Path) -> None:
    store, w = prepared(root, batch_size=2)  # one batch: the first provider takes it, the second never starts
    log = root / "c.log"
    go(store, w, root, {"A": provider("A", "ok", log), "B": provider("B", "ok", log)})
    assert called(log) == ["A 1"]


def test_two_providers_run_at_the_same_time(root: Path) -> None:
    store, w = prepared(root)  # two batches: each provider starts with one of them
    log = root / "c.log"
    meet = ["--meet", "2"]  # each call answers only once both are running: a success proves the overlap
    both = {
        who: provider(who, "ok", log, command=[*provider(who, "ok", log)["command"], *meet]) for who in "AB"
    }
    report = go(store, w, root, both)
    assert sorted(called(log)) == ["A 1", "B 2"] and sorted(report.answered) == [1, 2] and report.failed == {}


# ---- budget, resume --------------------------------------------------------------------------------------------------


def test_a_spent_budget_leaves_the_batches_not_run_and_a_resume_sends_only_those(root: Path) -> None:
    store, w = prepared(root)
    log = root / "c.log"
    first = go(store, w, root, {"A": provider("A", "ok", log, call_budget=1)})
    assert first.answered == [1] and first.not_run == {BUDGET_SPENT: [2]} and first.calls == {"A": 1}
    second = go(store, w, root, {"A": provider("A", "ok", log, call_budget=5)})
    assert (second.already_answered, second.answered, second.not_run) == ([1], [2], {})
    assert called(log) == ["A 1", "A 2"]  # the batch with verdicts was never sent again
    assert second.spent == {"A": 2}  # the budget counts the calls of every session


def test_a_failed_call_spends_budget_and_a_zero_budget_sends_nothing(root: Path) -> None:
    store, w = prepared(root)
    log = root / "c.log"
    report = go(store, w, root, {"A": provider("A", "exit1", log, call_budget=1, retries=5)})
    assert called(log) == ["A 1"] and report.failed == {} and report.not_run == {BUDGET_SPENT: [1, 2]}
    none = go(store, w, root, {"A": provider("A", "ok", log, call_budget=0)})
    assert none.calls == {} and none.not_run == {BUDGET_SPENT: [1, 2]} and called(log) == ["A 1"]


def test_an_interrupted_call_keeps_counting_and_its_recorded_child_is_stopped_by_pid(root: Path) -> None:
    store, w = prepared(root)
    log = root / "c.log"
    go(store, w, root, {"A": provider("A", "ok", log, call_budget=1)})  # batch 1 answered, batch 2 waiting
    stub = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    try:
        created = own_start(stub.pid)
        assert created is not None
        a = agents(root, {"A": provider("A", "ok", log, call_budget=5)})
        records = {
            "started": {"provider": "A", "agent": "A", "config_hash": a.config_hash, "started_at": "x"},
            "child": {"pid": stub.pid, "created": created},
        }
        for kind, body in records.items():  # a run that died after it started the child of batch 2
            writer = store.open_writer(f"{PREFIX}/dispatch/attempt-2-1-{kind}.json")
            writer.write(json.dumps(body).encode())
            writer.commit()
        report = go(store, w, root, {"A": provider("A", "ok", log, call_budget=5)})
        assert stub.wait(timeout=10) is not None  # stopped
        assert report.recovered == ["attempt 2-1: stopped"]
        assert report.answered == [2] and called(log) == ["A 1", "A 2"]
        attempts = load_attempts(store, PREFIX)
        closed = attempts[(2, 1)].done
        assert closed is not None and closed["outcome"] == "interrupted"
        assert report.spent == {"A": 3}  # the interrupted call counts against the budget
    finally:
        if stub.poll() is None:
            stub.kill()
            stub.wait(timeout=10)


def test_a_closed_interrupted_attempt_spends_budget_but_is_not_a_failed_try(root: Path) -> None:
    store, w = prepared(root)
    log = root / "c.log"
    providers = {
        "A": provider("A", "ok", log, call_budget=5, retries=0)
    }  # the same config in the record and the run
    a = agents(root, providers)
    for kind, body in {  # the record a previous session closed after its run died during batch 2
        "started": {"provider": "A", "agent": "A", "config_hash": a.config_hash, "started_at": "x"},
        "done": {"outcome": "interrupted", "child": "unrecorded", "at": "x"},
    }.items():
        writer = store.open_writer(f"{PREFIX}/dispatch/attempt-2-1-{kind}.json")
        writer.write(json.dumps(body).encode())
        writer.commit()
    report = go(store, w, root, providers)
    # no retries are configured (0), yet batch 2 is still tried: the run dying is not an answer that failed
    assert report.answered == [1, 2] and report.failed == {} and report.not_run == {}
    assert called(log) == ["A 1", "A 2"] and report.spent == {
        "A": 3
    }  # but the interrupted call counts in the budget


def test_a_recorded_pid_with_another_creation_time_is_never_touched(root: Path) -> None:
    store, w = prepared(root, batch_size=2)
    stub = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    try:
        created = own_start(stub.pid)
        assert created is not None
        a = agents(root, {"A": provider("A", "ok", root / "c.log")})
        for kind, body in {
            "started": {"provider": "A", "agent": "A", "config_hash": a.config_hash, "started_at": "x"},
            "child": {
                "pid": stub.pid,
                "created": created + 1000
                if isinstance(created, float)
                else created.rsplit(":", 1)[0] + ":999999999999",
            },  # a reused PID: not the process the run started
        }.items():
            writer = store.open_writer(f"{PREFIX}/dispatch/attempt-1-1-{kind}.json")
            writer.write(json.dumps(body).encode())
            writer.commit()
        report = go(store, w, root, {"A": provider("A", "ok", root / "c.log")})
        assert report.recovered == ["attempt 1-1: gone"] and stub.poll() is None
        assert is_same_process(stub.pid, created)
    finally:
        stub.kill()
        stub.wait(timeout=10)


def test_a_damaged_record_is_refused_not_guessed(root: Path) -> None:
    store, w = prepared(root)
    writer = store.open_writer(f"{PREFIX}/dispatch/attempt-1-1-started.json")
    writer.write(b"{not json")
    writer.commit()
    with pytest.raises(ReviewRunError, match="not readable JSON"):
        go(store, w, root, {"A": provider("A", "ok", root / "c.log")})


# ---- R-007 -------------------------------------------------------------------------------------------------------------


def test_a_provider_never_gets_a_batch_whose_answer_key_it_wrote(root: Path) -> None:
    labels = pa.Table.from_pylist([silver("dogs/2.jpg", "A")])
    store, w = prepared(root, labels=labels)
    log = root / "c.log"
    report = go(store, w, root, {"A": provider("A", "ok", log), "B": provider("B", "ok", log)})
    assert sorted(report.answered) == [1, 2]
    assert "A 1" not in called(log)  # batch 1 holds the item A annotated
    assert {r["agent"] for r in verdict_rows(store, 1)} == {"B"}


def test_an_alias_bars_the_provider_too_and_a_batch_nobody_may_judge_is_not_run(root: Path) -> None:
    labels = pa.Table.from_pylist([silver("dogs/2.jpg", "claude-opus-annotator")])
    store, w = prepared(root, labels=labels)
    log = root / "c.log"
    report = go(store, w, root, {"A": provider("A", "ok", log, annotator_aliases=["claude-opus-annotator"])})
    assert report.answered == [2] and report.not_run == {NO_ELIGIBLE_PROVIDER: [1]}
    assert called(log) == ["A 2"]
    assert numbered(store, PREFIX, VERDICT_FILE).keys() == {
        2
    }  # the batch stays open, nothing is invented for it


# ---- timeout and cancel ------------------------------------------------------------------------------------------------


def test_a_timed_out_child_and_its_child_are_stopped_by_pid_and_recorded(root: Path) -> None:
    store, w = prepared(root, batch_size=2)
    pids = root / "grandchild.pid"
    cmd = [sys.executable, str(DOUBLE), "--mode", "sleep", "--log", str(root / "c.log"), "--pids", str(pids)]
    cmd += ["--prompt-file", "{prompt_file}"]
    started = time.monotonic()
    try:
        report = go(store, w, root, {"A": provider("A", "sleep", root / "c.log", command=cmd, timeout_s=1.5)})
        assert time.monotonic() - started < 30
        assert report.failed == {1: "timeout"} and report.answered == []
        done = load_attempts(store, PREFIX)[(1, 1)]
        assert done.done is not None and done.child is not None
        assert (
            done.done["outcome"] == "timeout"
            and done.done["tree_stopped"] is True
            and done.done["gone"] is True
        )
        assert process_start(int(done.child["pid"])) is None  # the child is gone
        grandchild = int(pids.read_text(encoding="utf-8").split()[0])
        deadline = time.monotonic() + 10
        while process_start(grandchild) is not None and time.monotonic() < deadline:
            time.sleep(0.1)
        assert process_start(grandchild) is None  # and so is its own child: no orphan
    finally:
        if pids.exists():
            leftover = int(pids.read_text(encoding="utf-8").split()[0])
            if (
                process_start(leftover) is not None
            ):  # a failed test must not leave a sleeper behind (PID the double recorded)
                if sys.platform == "win32":
                    subprocess.run(
                        ["taskkill", "/F", "/PID", str(leftover)], capture_output=True, check=False
                    )
                else:
                    os.kill(leftover, signal.SIGKILL)


def test_cancel_stops_the_running_child_and_leaves_the_batch_not_run(root: Path) -> None:
    store, w = prepared(root, batch_size=2)
    log = root / "c.log"
    cmd = [
        sys.executable,
        str(DOUBLE),
        "--mode",
        "sleep",
        "--log",
        str(log),
        "--prompt-file",
        "{prompt_file}",
    ]
    cancel = threading.Event()

    def stop_when_started() -> None:
        deadline = time.monotonic() + 30
        while not log.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        cancel.set()

    thread = threading.Thread(target=stop_when_started)
    thread.start()
    report = run_review(
        store,
        D,
        agents(root, {"A": provider("A", "sleep", log, command=cmd, timeout_s=120, retries=3)}),
        w,
        "run-a",
        project_root=project(root),
        now=lambda: FIXED,
        cancel=cancel,
    )
    thread.join(timeout=30)
    assert report.answered == [] and report.not_run == {"cancelled": [1]} and report.failed == {}
    attempt = load_attempts(store, PREFIX)[(1, 1)]
    assert attempt.done is not None and attempt.done["outcome"] == "cancelled" and attempt.child is not None
    assert process_start(int(attempt.child["pid"])) is None


# ---- review round 1: ownership of the tree (F1), teardown that fails (F3), one-pass placeholders (F4) --------------------


def double_command(mode: str, log: Path, pids: Path | None = None, who: str = "A") -> list[str]:
    cmd = [sys.executable, str(DOUBLE), "--mode", mode, "--log", str(log), "--who", who]
    cmd += ["--prompt-file", "{prompt_file}"]
    return cmd + (["--pids", str(pids)] if pids is not None else [])


def end_by_pid(pid: int) -> None:
    """Cleanup of a process of the double that the test knows by PID only (identity-checked, that one process or group)."""
    created = own_start(pid)
    if created is None:
        return
    if sys.platform == "win32":
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)  # `TerminateProcess` of exactly that PID
    else:
        process.kill_tree(pid, created, 10)


def test_a_process_the_cli_leaves_behind_does_not_outlive_the_call(root: Path) -> None:
    """F1: the CLI answers and exits at once, leaving a background process; the call must not end with it running."""
    store, w = prepared(root, batch_size=2)
    log, pids = root / "c.log", root / "leftover.pid"
    leftover = 0
    try:
        report = go(
            store, w, root, {"A": provider("A", "leave", log, command=double_command("leave", log, pids))}
        )
        leftover = int(pids.read_text(encoding="utf-8").split()[0])
        assert report.answered == [1] and report.failed == {}  # the answer was valid and is kept
        done = load_attempts(store, PREFIX)[(1, 1)].done
        assert done is not None and done["outcome"] == "answered"
        assert done["gone"] is True and done["tree_stopped"] is True  # something was left, and was ended
        deadline = time.monotonic() + 10
        while process_start(leftover) is not None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert process_start(leftover) is None
    finally:
        if leftover:
            end_by_pid(leftover)


def test_a_teardown_that_fails_stops_the_provider_keeps_the_attempt_open_and_a_resume_recovers_it(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F3: the kill does not take effect. The call must not be closed as done, its slot stays taken (no second live call of
    the provider), the other provider goes on, and the next run stops the child by its recorded identity."""
    store, w = prepared(root)  # two batches
    log, pids = root / "c.log", root / "child.pid"
    holder: list[Stubborn] = []
    real = process.open_container

    def stubborn() -> process.Container:
        holder.append(Stubborn(real()))
        return holder[-1]

    monkeypatch.setattr(process, "open_container", stubborn)
    child = 0
    try:
        report = go(
            store,
            w,
            root,
            {
                "A": provider(
                    "A", "sleep", log, command=double_command("sleep", log, pids), timeout_s=0.5, retries=3
                ),
                "B": provider("B", "ok", log),
            },
            kill_wait_s=0.5,
        )
        attempt = load_attempts(store, PREFIX)[(1, 1)]
        assert attempt.child is not None and attempt.done is None  # open: not closed as done
        child = int(attempt.child["pid"])
        assert is_same_process(child, attempt.child["created"])  # it still runs, as the report says
        assert called(log).count("A 1") == 1 and not [
            c for c in called(log) if c.startswith("A") and c != "A 1"
        ]
        assert report.failed == {1: TEARDOWN_FAILED} and len(report.unstopped) == 1
        assert report.answered == [2] and report.calls["A"] == 1  # provider B took the other batch
        assert report.spent["A"] == 1
        monkeypatch.undo()  # a real scope again: the next run recovers by identity
        again = go(store, w, root, {"A": provider("A", "ok", log)})
        assert again.recovered == ["attempt 1-1: stopped"] and again.answered == [1]
        assert process_start(child) is None or not is_same_process(child, attempt.child["created"])
    finally:
        if child:
            end_by_pid(child)
        for scope in holder:
            scope.inner.close()


def test_a_provider_stopped_by_a_failed_teardown_leaves_its_other_batches_not_run(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, w = prepared(root)
    log, pids = root / "c.log", root / "child.pid"
    holder: list[Stubborn] = []
    real = process.open_container

    def stubborn() -> process.Container:
        holder.append(Stubborn(real()))
        return holder[-1]

    monkeypatch.setattr(process, "open_container", stubborn)
    try:
        report = go(
            store,
            w,
            root,
            {"A": provider("A", "sleep", log, command=double_command("sleep", log, pids), timeout_s=0.5)},
            kill_wait_s=0.5,
        )
        assert report.failed == {1: TEARDOWN_FAILED} and report.not_run == {PROVIDER_STOPPED: [2]}
        assert called(log) == ["A 1"]  # batch 2 was never sent: its provider is stopped for this run
    finally:
        attempt = load_attempts(store, PREFIX).get((1, 1))
        if attempt is not None and attempt.child is not None:
            end_by_pid(int(attempt.child["pid"]))
        for scope in holder:
            scope.inner.close()


@given(
    prompt=st.text(max_size=60),
    model=st.text(max_size=20),
    sheet=st.text(max_size=20),
    inject=st.sampled_from(["{" + name + "}" for name in PLACEHOLDERS]),
)
def test_property_a_value_put_into_a_command_is_never_expanded_again(
    prompt: str, model: str, sheet: str, inject: str
) -> None:
    """F4: the prompt holds the user's text verbatim, including literal `{model}` tokens; it must reach the CLI unchanged."""
    values_ = {name: f"<{name}>" for name in PLACEHOLDERS}
    values_.update({"prompt": prompt + inject, "model": model, "sheet": sheet})
    argv = expand_command(["tool", "{prompt}", "--m={model}", "{sheet}:{prompt_file}"], values_)
    assert argv == ["tool", prompt + inject, f"--m={model}", f"{sheet}:<prompt_file>"]


# ---- review round 2: bounded output (F2), command lines through a shim (S1), the temp folders (P3) ------------------------


@pytest.mark.parametrize("capture", [3000])
def test_a_standard_output_longer_than_the_bound_is_never_read_as_an_answer(root: Path, capture: int) -> None:
    """A complete answer, a long gap, a conflicting answer past the bound: the kept prefix is one complete object, and used
    to be taken as the answer while the second one was cut off unseen."""
    store, w = prepared(root, batch_size=2)
    log = root / "c.log"
    report = go(store, w, root, {"A": provider("A", "padded_two_answers", log)}, max_capture_bytes=capture)
    assert report.answered == [] and report.not_run == {}
    assert report.failed[1] in (
        "output_truncated",
        "output_limit",
    )  # the call is ended at the bound or has already exited
    assert numbered(store, PREFIX, VERDICT_FILE) == {}


def test_a_cli_that_floods_standard_output_is_stopped_at_the_bound_and_fails_the_try(root: Path) -> None:
    store, w = prepared(root, batch_size=2)
    log = root / "c.log"
    started = time.monotonic()
    report = go(store, w, root, {"A": provider("A", "flood", log)}, max_capture_bytes=100000)
    assert report.failed == {1: "output_limit"} and report.answered == []
    assert time.monotonic() - started < 60  # not the 60 s timeout of the provider
    done = [a.done for a in load_attempts(store, PREFIX).values()]
    assert [d["outcome"] for d in done if d] == ["output_limit"]
    assert all(d["gone"] is True and d["stdout_truncated"] is True for d in done if d)


def test_the_child_gets_its_own_temp_folders_inside_the_job_folder(root: Path) -> None:
    """Review round 2 (P3): nothing proved that TEMP, TMP and TMPDIR are redirected."""
    store, w = prepared(root, batch_size=2)
    log = root / "c.log"
    report = go(store, w, root, {"A": provider("A", "env", log)})
    assert report.answered == [1]
    line = next(entry for entry in called(log) if entry.startswith("ENV "))
    seen = line.removeprefix("ENV ").split("|")
    assert len(seen) == 3 and len(set(seen)) == 1 and seen[0] != ""
    job = Path(seen[0]).parent
    assert job.parts[-3] == "work" and job.parts[-2] == "run-a" and job.name.startswith("1-1-")
    assert Path(seen[0]).name == "tmp"
    started = load_attempts(store, PREFIX)[(1, 1)].started
    assert started is not None  # the record names the folder the attempt made, before it exists
    assert started["scratch"] == job.relative_to(root.resolve()).as_posix()
    assert job.name == f"1-1-{started['scratch_token']}" and started["record_version"] == 2
    assert os.path.normcase(seen[0]) != os.path.normcase(os.environ.get("TEMP", os.environ.get("TMPDIR", "")))


def shim(root: Path, body: str) -> Path:
    """TEST DOUBLE of an npm-style launcher shim: a `.cmd` script (executable bit set for the POSIX run of the same test)."""
    path = root / "agent-shim.cmd"
    path.write_text(body, encoding="utf-8", newline="\r\n")
    path.chmod(0o755)
    return path


def test_the_prompt_on_the_command_line_of_a_cmd_shim_is_refused_before_anything_runs(root: Path) -> None:
    """Review round 2, S1: a description `x" & echo pwned> INJECTED.txt & rem "` ran a command through cmd.exe."""
    store, w = prepared(root)
    path = shim(root, "@echo off\r\necho started> started.txt\r\n")
    with pytest.raises(ReviewRunError, match=r"providers\.A\.command.*cmd\.exe.*prompt"):
        go(store, w, root, {"A": provider("A", "ok", root / "c.log", command=[str(path), "-p", "{prompt}"])})
    assert not (root / "started.txt").exists() and not (root / "work").exists()


def test_a_value_with_a_cmd_metacharacter_fails_the_try_without_starting_a_shim(root: Path) -> None:
    store, w = prepared(root)
    path = shim(root, "@echo off\r\necho started> started.txt\r\n")
    hostile = 'x" & echo pwned> INJECTED.txt & rem "'
    command = [str(path), "--model", "{model}", "{prompt_file}"]
    report = go(store, w, root, {"A": provider("A", "ok", root / "c.log", command=command, model=hostile)})
    assert report.failed == {1: "unsafe_argument", 2: "unsafe_argument"} and report.answered == []
    assert not list(root.rglob("started.txt")) and not list(root.rglob("INJECTED.txt"))
    done = [a.done for a in load_attempts(store, PREFIX).values()]
    assert {d["outcome"] for d in done if d} == {"unsafe_argument"}


@pytest.mark.skipif(sys.platform != "win32", reason="a .cmd script runs through cmd.exe on Windows only")
def test_a_cmd_shim_that_gets_the_prompt_by_file_runs_and_its_arguments_arrive_whole(root: Path) -> None:
    store, w = prepared(root, batch_size=2)
    path = shim(root, '@echo off\r\necho %~1> "%~dp0arg.txt"\r\necho not json\r\n')
    report = go(
        store, w, root, {"A": provider("A", "ok", root / "c.log", command=[str(path), "{prompt_file}"])}
    )
    assert report.failed == {
        1: "no_json"
    }  # the shim ran and printed text: the answer check, not the launch, failed
    assert (root / "arg.txt").read_text(encoding="utf-8").strip().endswith("prompt.txt")


# ---- review round 3: the scratch folder of a dead call ---------------------------------------------------------------------


TOKEN = "0123456789abcdef"


def interrupted_attempt(
    store: Storage, root: Path, *, work: str = "work", marker: bool = True, **over: Any
) -> Path:
    """TEST SETUP: what an interrupted attempt 1-1 left behind: its `started` record (version 2, naming its scratch folder)
    and the folder with the ownership marker the attempt writes first. `over` replaces record fields."""
    name = f"1-1-{TOKEN}"
    dead = root / work / "run-a" / name
    (dead / "tmp").mkdir(parents=True)
    (dead / "stdout.txt").write_text("left behind", encoding="utf-8")
    if marker:
        (dead / ".scratch-owner.json").write_text(
            json.dumps({"run_id": "run-a", "attempt": "1-1", "token": TOKEN}), encoding="utf-8"
        )
    record: dict[str, Any] = {
        "record_version": 2,
        "provider": "A",
        "agent": "A",
        "config_hash": agents(root, {"A": provider("A", "ok", root / "c.log")}).config_hash,
        "started_at": "x",
        "scratch": f"{work}/run-a/{name}",
        "scratch_token": TOKEN,
    }
    record.update(over)
    writer = store.open_writer(f"{PREFIX}/dispatch/attempt-1-1-started.json")
    writer.write(json.dumps(record).encode())
    writer.commit()
    return dead


def resume(store: Storage, w: MemInputs, root: Path, **over: Any) -> RunReport:
    return go(store, w, root, {"A": provider("A", "ok", root / "c.log", call_budget=5)}, **over)


def test_the_scratch_folder_of_a_recovered_attempt_is_removed_and_no_other_is_touched(root: Path) -> None:
    """The folder (sheet copy, prompt, captured output) is kept while a child may still run; once the next run has stopped
    the recorded child nothing else would ever remove it."""
    store, w = prepared(root, batch_size=2)
    dead = interrupted_attempt(store, root)
    stranger = root / "work" / "run-a" / "9-9"
    stranger.mkdir(parents=True)
    report = resume(store, w, root)
    assert report.recovered == ["attempt 1-1: unrecorded"] and report.answered == [1]
    assert not dead.exists() and stranger.exists() and not report.warnings


def test_a_changed_work_dir_neither_redirects_the_deletion_nor_spares_the_recorded_folder(root: Path) -> None:
    """Review round 4, F6: the path came from the CURRENT profile, so after a `work_dir` change the resume deleted a same-name
    tree under the new root (not the attempt's) and left the original one."""
    store, w = prepared(root, batch_size=2)
    dead = interrupted_attempt(store, root, work="old-jobs")
    unowned = (
        root / "new-jobs" / "run-a" / f"1-1-{TOKEN}"
    )  # the very name the old attempt used, under the new root
    (unowned / "mine").mkdir(parents=True)
    plain = root / "new-jobs" / "run-a" / "1-1"
    plain.mkdir()
    report = resume(store, w, root, work_dir="new-jobs")
    assert report.recovered == ["attempt 1-1: unrecorded"]
    assert not dead.exists()  # the recorded tree, proved by its marker, is released
    assert (unowned / "mine").exists() and plain.exists()  # nothing derived from the new profile was deleted


@pytest.mark.parametrize(
    ("label", "over", "marker"),
    [
        ("an older record without a scratch location", {"record_version": 1}, True),
        ("no version at all", {"record_version": None}, True),
        ("no marker in the folder", {}, False),
        ("a location outside the project", {"scratch": "../elsewhere/run-a/1-1-" + TOKEN}, True),
        ("an absolute location", {"scratch": "/abs/run-a/1-1-" + TOKEN}, True),
        ("a location that names another attempt", {"scratch": "work/run-a/2-1-" + TOKEN}, True),
        ("a location of another run", {"scratch": "work/run-b/1-1-" + TOKEN}, True),
        ("a token that is not the folder's", {"scratch_token": "ffffffffffffffff"}, True),
        ("a location that is a single name", {"scratch": f"1-1-{TOKEN}"}, True),
        ("a location that is not text", {"scratch": ["work"]}, True),
        # review round 5, F7: strings a POSIX reading accepts and a Windows reading turns into another place
        ("backslash separators", {"scratch": "work\\run-a\\1-1-" + TOKEN}, True),
        ("a drive component", {"scratch": "work/D:\\x/run-a/1-1-" + TOKEN}, True),
        ("a bare drive component", {"scratch": "work/D:/run-a/1-1-" + TOKEN}, True),
        ("a drive-relative first component", {"scratch": "C:work/run-a/1-1-" + TOKEN}, True),
        ("a rooted component", {"scratch": "work/\\run-a/1-1-" + TOKEN}, True),
        ("a rooted text", {"scratch": "\\work/run-a/1-1-" + TOKEN}, True),
    ],
)
def test_a_scratch_folder_that_the_record_does_not_prove_is_left_in_place_and_reported(
    root: Path, label: str, over: dict[str, Any], marker: bool
) -> None:
    store, w = prepared(root, batch_size=2)
    dead = interrupted_attempt(store, root, marker=marker, **over)
    decoy = root / "work" / "run-b" / f"1-1-{TOKEN}"
    (decoy / "tmp").mkdir(parents=True)
    (decoy / ".scratch-owner.json").write_text("{}", encoding="utf-8")
    report = resume(store, w, root)
    assert report.recovered == ["attempt 1-1: unrecorded"], label
    assert dead.exists() and decoy.exists(), label  # never deleted on a guess
    assert len(report.warnings) == 1 and "scratch left in place" in report.warnings[0], label


@pytest.mark.skipif(
    sys.platform != "win32", reason="the joined absolute path is how Windows reads the record"
)
def test_a_recorded_windows_absolute_component_never_deletes_outside_the_project(root: Path) -> None:
    """Review round 5, F7 (Codex form): `prefix/<absolute Windows path>` is a relative path to POSIX and an absolute one to
    Windows, where the join discarded the project root and a matching marker let recovery delete a folder outside it."""
    store, w = prepared(root, batch_size=2)
    victim = root.parent / "victim" / "run-a" / f"1-1-{TOKEN}"
    (victim / "tmp").mkdir(parents=True)
    (victim / ".scratch-owner.json").write_text(
        json.dumps({"run_id": "run-a", "attempt": "1-1", "token": TOKEN}), encoding="utf-8"
    )
    dead = interrupted_attempt(store, root, scratch=f"prefix/{victim}")
    report = resume(store, w, root)
    assert victim.exists() and (victim / "tmp").exists() and dead.exists()
    assert len(report.warnings) == 1 and "scratch left in place" in report.warnings[0]


def test_the_joined_and_the_resolved_path_must_both_lie_inside_the_project(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review round 5, F7 (Sonnet form): the boundary is checked on its own, whatever the text grammar let through. The
    grammar is bypassed here (a labelled double returns the components of an absolute path)."""
    outside = root.parent / "victim" / "run-a" / f"1-1-{TOKEN}"
    (outside / "tmp").mkdir(parents=True)
    (outside / ".scratch-owner.json").write_text(
        json.dumps({"run_id": "run-a", "attempt": "1-1", "token": TOKEN}), encoding="utf-8"
    )
    store, w = prepared(root, batch_size=2)
    interrupted_attempt(store, root)
    monkeypatch.setattr("curation.review.run.recorded_parts", lambda text: outside.parts)
    report = resume(store, w, root)
    assert (outside / "tmp").exists()
    assert len(report.warnings) == 1 and "leaves the project root" in report.warnings[0]


def link_to(target: Path, link: Path) -> None:
    """TEST SETUP: a symlink, or a directory junction where the host refuses symlinks; skips when neither can be made."""
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            pytest.skip("this host cannot create a symbolic link")
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        if made.returncode != 0:
            pytest.skip("this host can create neither a symbolic link nor a junction")


def resume_at(store: Storage, w: MemInputs, root: Path, project_root: Path) -> RunReport:
    a = agents(root, {"A": provider("A", "ok", root / "c.log", call_budget=5)})
    return run_review(store, D, a, w, "run-a", project_root=project_root, now=lambda: FIXED)


@pytest.mark.parametrize(
    "how", ["relative root", "root through a link", "other case", "dotted and spaced names"]
)
def test_a_valid_recorded_path_is_still_released_whatever_way_the_project_root_is_named(
    root: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    """Pre-mortem of the new check: it must not refuse the legitimate cases."""
    store, w = prepared(root, batch_size=2)
    project(root)
    work = "my jobs.v1" if how == "dotted and spaced names" else "work"
    dead = interrupted_attempt(store, root, work=work)
    given = root
    if how == "relative root":
        monkeypatch.chdir(root.parent)
        given = Path(root.name)
    elif how == "root through a link":
        given = root.parent / "root-link"
        link_to(root, given)
    elif how == "other case":
        if sys.platform != "win32":
            pytest.skip("paths are case-sensitive here")
        given = Path(str(root).swapcase())
    report = resume_at(store, w, root, given)
    assert not dead.exists() and not report.warnings, how


@pytest.mark.parametrize(
    "text",
    [
        json.dumps({"run_id": "run-a", "attempt": "9-9", "token": TOKEN}),
        json.dumps({"run_id": "run-z", "attempt": "1-1", "token": TOKEN}),
        json.dumps({"run_id": "run-a", "attempt": "1-1", "token": "ffffffffffffffff"}),
        "{not json",
    ],
)
def test_a_marker_that_names_another_attempt_or_cannot_be_read_keeps_the_folder(
    root: Path, text: str
) -> None:
    store, w = prepared(root, batch_size=2)
    dead = interrupted_attempt(store, root)
    (dead / ".scratch-owner.json").write_text(text, encoding="utf-8")
    report = resume(store, w, root)
    assert dead.exists() and len(report.warnings) == 1


def test_a_recorded_folder_that_is_a_link_is_not_followed(root: Path) -> None:
    store, w = prepared(root, batch_size=2)
    target = root / "elsewhere"
    (target / "keep").mkdir(parents=True)
    (target / ".scratch-owner.json").write_text(
        json.dumps({"run_id": "run-a", "attempt": "1-1", "token": TOKEN}), encoding="utf-8"
    )
    link = root / "work" / "run-a" / f"1-1-{TOKEN}"
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            pytest.skip("this host cannot create a symbolic link")
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        if made.returncode != 0:  # a directory junction needs no privilege on Windows
            pytest.skip("this host can create neither a symbolic link nor a junction")
    interrupted_attempt_record_only(store, root)
    report = resume(store, w, root)
    assert (target / "keep").exists() and link.exists()
    assert (
        len(report.warnings) == 1 and "not the plain folder" in report.warnings[0]
    )  # refused by the check, not by luck


def interrupted_attempt_record_only(store: Storage, root: Path) -> None:
    """TEST SETUP: the `started` record of attempt 1-1 for the default scratch name, without creating any folder."""
    record = {
        "record_version": 2,
        "provider": "A",
        "agent": "A",
        "config_hash": agents(root, {"A": provider("A", "ok", root / "c.log")}).config_hash,
        "started_at": "x",
        "scratch": f"work/run-a/1-1-{TOKEN}",
        "scratch_token": TOKEN,
    }
    writer = store.open_writer(f"{PREFIX}/dispatch/attempt-1-1-started.json")
    writer.write(json.dumps(record).encode())
    writer.commit()


def test_a_folder_that_is_already_gone_is_not_a_leftover(root: Path) -> None:
    store, w = prepared(root, batch_size=2)
    interrupted_attempt_record_only(store, root)
    report = resume(store, w, root)
    assert report.recovered == ["attempt 1-1: unrecorded"] and not report.warnings


def test_a_new_call_never_deletes_or_adopts_a_folder_it_did_not_create(root: Path) -> None:
    """Review round 4, sweep (b): the call used to `rmtree` its `<work_dir>/<run>/<n>-<k>` path before creating it."""
    store, w = prepared(root, batch_size=2)
    foreign = root / "work" / "run-a" / "1-1"
    foreign.mkdir(parents=True)
    (foreign / "theirs.txt").write_text("not the runner's", encoding="utf-8")
    report = resume(store, w, root)
    assert report.answered == [1]
    assert (foreign / "theirs.txt").read_text(encoding="utf-8") == "not the runner's"
    assert sorted(p.name for p in (root / "work" / "run-a").iterdir()) == ["1-1"]  # its own folders are gone


def test_a_folder_that_exists_under_the_name_of_a_new_call_is_refused_and_survives(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The name is exclusive: an existing path (a token collision, or a planted folder) is an error, never adopted, emptied or
    removed by the failed call's own cleanup."""
    monkeypatch.setattr("curation.review.run.secrets.token_hex", lambda nbytes: TOKEN)
    store, w = prepared(root, batch_size=2)
    planted = root / "work" / "run-a" / f"1-1-{TOKEN}"
    planted.mkdir(parents=True)
    (planted / "theirs.txt").write_text("not the runner's", encoding="utf-8")
    with pytest.raises(FileExistsError):
        resume(store, w, root)
    assert (planted / "theirs.txt").read_text(encoding="utf-8") == "not the runner's"


# ---- start-up refusals and the cross-family report ------------------------------------------------------------------


def test_a_missing_executable_is_refused_before_anything_runs(root: Path) -> None:
    store, w = prepared(root)
    with pytest.raises(ReviewRunError, match=r"providers\.A\.command"):
        go(
            store,
            w,
            root,
            {"A": provider("A", "ok", root / "c.log", command=["no-such-agent-cli-xyz", "{prompt_file}"])},
        )
    assert not (root / "work").exists() or not any((root / "work").rglob("*.txt"))


def test_a_missing_prompt_or_schema_is_refused(root: Path) -> None:
    store, w = prepared(root)
    a = agents(root, {"A": provider("A", "ok", root / "c.log")}, prompt_id="no_such_prompt")
    with pytest.raises(ReviewRunError, match="prompt_id"):
        run_review(store, D, a, w, "run-a", project_root=project(root))
    bare = root / "bare"
    bare.mkdir()
    with pytest.raises(ReviewRunError, match="verdict_schema"):
        run_review(
            store, D, agents(root, {"A": provider("A", "ok", root / "c.log")}), w, "run-a", project_root=bare
        )


def test_the_verdict_schema_key_names_the_schema_the_runner_validates_with(root: Path) -> None:
    store, w = prepared(root)
    p = project(root)
    schemas = p / "contracts" / "schemas"
    (schemas / "other_review.v0.schema.json").write_bytes(
        (schemas / "agent_review.v0.schema.json").read_bytes()
    )
    (schemas / "agent_review.v0.schema.json").unlink()  # only the configured name exists
    vals = set_in(values(), "review.verdict_schema", "other_review.v0")
    a = AgentSettings.from_values(
        set_in(
            vals,
            "review.agents",
            {
                "prompt_id": "review_batch_v0",
                "work_dir": "work",
                "max_capture_bytes": 100000,
                "kill_wait_s": 10,
                "providers": {"A": provider("A", "ok", root / "c.log")},
            },
        ),
        root,
    )
    report = run_review(store, D, a, w, "run-a", project_root=p, now=lambda: FIXED)
    assert report.answered == [1, 2]
    (schemas / "other_review.v0.schema.json").unlink()
    with pytest.raises(ReviewRunError, match="verdict_schema"):
        run_review(store, D, a, w, "run-a", project_root=p, now=lambda: FIXED)


def test_cross_family_without_an_independent_provider_stays_pending(root: Path) -> None:
    store, w = prepared(root, review__cross_family_check_fraction=1.0)
    report = go(store, w, root, {"A": provider("A", "ok", root / "c.log")})
    assert report.answered == [1, 2]
    assert report.not_run[CROSS_FAMILY_CHECK_PENDING] == [1, 2]
    assert report.not_run[NO_ELIGIBLE_PROVIDER] == [3, 4]
    keys = [i.key for page in store.list_pages(PREFIX) for i in page.items]
    assert not [k for k in keys if "verdicts-3" in k or "verdicts-4" in k]


def test_a_run_with_nothing_to_do_calls_nobody(root: Path) -> None:
    store, w = prepared(root)
    log = root / "c.log"
    go(store, w, root, {"A": provider("A", "ok", log)})
    again = go(store, w, root, {"A": provider("A", "ok", log)})
    assert again.calls == {} and again.already_answered == [1, 2] and len(called(log)) == 2


# ---- T-P3B: stderr_fail_text -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("mode", "text", "capture", "code"),
    [
        ("stderr_partial", "partial output", 100000, "stderr_reported"),  # matched case-insensitively
        (
            "stderr_long",
            "partial output",
            4000,
            "stderr_unchecked",
        ),  # the text lies past the kept bytes: fail closed
        ("stderr_long", "partial output", 100000, "stderr_reported"),
    ],
)
def test_a_stderr_text_named_by_the_provider_fails_the_attempt_and_writes_no_verdict(
    root: Path, mode: str, text: str, capture: int, code: str
) -> None:
    store, w = prepared(root, batch_size=2)
    log = root / "c.log"
    report = go(
        store,
        w,
        root,
        {"A": provider("A", mode, log, stderr_fail_text=text)},
        max_capture_bytes=capture,
    )
    assert report.failed == {1: code} and report.answered == []
    assert numbered(store, PREFIX, VERDICT_FILE) == {}  # the answer on stdout was valid, and is not used


@pytest.mark.parametrize(
    ("mode", "text"),
    [
        ("stderr_partial", None),  # null: stderr is not checked
        ("stderr_partial", "never written"),  # another text does not match this stderr
        ("ok", "partial output"),  # a clean stderr never matches
    ],
)
def test_a_stderr_that_does_not_match_leaves_the_answer_in_force(
    root: Path, mode: str, text: str | None
) -> None:
    store, w = prepared(root, batch_size=2)
    report = go(store, w, root, {"A": provider("A", mode, root / "c.log", stderr_fail_text=text)})
    assert report.answered == [1] and report.failed == {}


# ---- T-REVRUN: the CLI's own envelope status and refused tool calls (decision 372) ------------------------------------------
AGY_ENVELOPE = {
    "status_key": "status",
    "ok_values": ["SUCCESS"],
    "denied_key": "denied_actions",
    "denied_absent": "ignore",
}


def enveloped(who: str, mode: str, log: Path, **over: Any) -> dict[str, Any]:
    return provider(who, mode, log, answer_key="response", envelope=AGY_ENVELOPE, **over)


def test_an_envelope_that_reports_success_is_read(root: Path) -> None:
    store, w = prepared(root)
    report = go(store, w, root, {"A": enveloped("A", "env_ok", root / "c.log")})
    assert report.answered == [1, 2] and report.failed == {}


@pytest.mark.parametrize(
    ("mode", "code"),
    [
        ("env_denied", "envelope_denied"),
        ("env_error", "envelope_status"),
        ("env_nostatus", "envelope_status"),
    ],
)
def test_a_denied_read_or_a_bad_status_fails_the_attempt_and_writes_no_verdict(
    root: Path, mode: str, code: str
) -> None:
    store, w = prepared(root)
    report = go(store, w, root, {"A": enveloped("A", mode, root / "c.log")})
    assert report.failed == {1: code, 2: code} and report.answered == []
    assert numbered(store, PREFIX, VERDICT_FILE) == {}  # a guessed answer never becomes a verdict
    # the same answer passes when the profile configures no envelope check: the setting is what stops it
    free = go(store, w, root, {"A": provider("A", mode, root / "c.log", answer_key="response")})
    assert free.answered == [1, 2]


def test_an_envelope_failure_is_retried_per_retries_and_then_ends(root: Path) -> None:
    store, w = prepared(root)
    log = root / "c.log"
    report = go(store, w, root, {"A": enveloped("A", "env_denied", log, retries=2)})
    assert report.failed == {1: "envelope_denied", 2: "envelope_denied"}
    assert report.calls == {"A": 6} and len(called(log)) == 6  # (retries + 1) calls per batch, never more


def test_a_failed_envelope_hands_the_batch_to_the_next_eligible_provider(root: Path) -> None:
    store, w = prepared(root)
    log = root / "c.log"
    report = go(store, w, root, {"A": enveloped("A", "env_denied", log), "B": provider("B", "ok", log)})
    assert sorted(report.answered) == [1, 2] and report.failed == {}
    assert {r["agent"] for n in (1, 2) for r in verdict_rows(store, n)} == {"B"}


def test_a_provider_with_no_budget_needs_no_executable_and_is_listed_as_skipped(root: Path) -> None:
    store, w = prepared(root)
    log = root / "c.log"
    idle = provider("Z", "ok", log, call_budget=0, command=["no-such-agent-cli", "{prompt_file}"])
    report = go(store, w, root, {"Z": idle, "A": provider("A", "ok", log)})
    assert report.skipped_providers == ["Z"] and report.answered == [1, 2] and report.calls == {"A": 2}
    only = go(store, w, root, {"Z": idle})  # every batch answered, one idle provider: still no PATH lookup
    assert only.skipped_providers == ["Z"] and only.already_answered == [1, 2]


def test_a_provider_with_a_budget_still_needs_its_executable(root: Path) -> None:
    store, w = prepared(root)
    bad = provider("Z", "ok", root / "c.log", call_budget=1, command=["no-such-agent-cli", "{prompt_file}"])
    with pytest.raises(ReviewRunError, match="Z.command: executable 'no-such-agent-cli' is not on PATH"):
        go(store, w, root, {"Z": bad})


def test_a_provider_without_a_resolved_executable_is_never_started(root: Path) -> None:
    from curation.review.run import _S8Runner

    store, w = prepared(root)
    idle = provider("Z", "ok", root / "c.log", call_budget=0)
    ags = agents(root, {"Z": idle})
    runner = _S8Runner(store, D, ags, w, "run-a", project(root), lambda: FIXED, threading.Event())
    runner.resolve_executables()
    with pytest.raises(ReviewRunError, match="no executable was resolved"):
        runner._argv(ags.provider("Z"), {})
