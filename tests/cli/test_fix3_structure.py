"""Fix round 3 (T-030PP) structural guards, one per class. Each fails when a new member bypasses the shared mechanism.

a: every wait-shaped call in the stop and teardown modules is `cancel.wait_due` or a reviewed non-owner lane below.
b: the command wave appends only `settle_terminal` results to its terminals.
c: no stored exception attribute or subscript is raised or handed to a future; custody stores and raises copies.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fix3_scan import SRC, source, stored_raises, wait_calls  # noqa: E402

# (module, enclosing function, call) -> why it is not an owner wait (reviewed in fix round 3)
LANE_WAITS = {
    ("cancel.py", "wait_due", "condition.wait"): "the shared mechanism itself",
    ("cancel.py", "Child._observe", "self.handle.wait"): "disposable status observer lane (D09)",
    ("cancel.py", "Child._observe", "self.handle.join"): "disposable status observer lane (D09)",
    ("cancel.py", "Child._signal", "self.ticket.wait"): "signal lane waits for its pre-armed ticket (D09)",
    ("cancel.py", "Completion.wait"): "read-only public completion API for a library caller",
    ("cancel.py", "Notices._write", "self._lock.wait"): "notice writer lane waits for lines",
    ("cancel.py", "Notices.wait", "ended.wait"): "public completion API (tests, pending_notices)",
    ("cancel.py", "shield.watch", "parent.join"): "worker-side parent-death watcher in the child",
    ("decode/pool.py", "worker_main.watch_parent", "parent.join"): "worker-side parent-death watcher",
    ("decode/generation.py", "Generation._serve"): "generation I/O lane (D01, D02)",
    ("decode/run.py", "_run_pass.consume", "plans.get"): "consumer body pacing (B03); owner waits in _pace",
    ("decode/run.py", "_run_pass.produce", "plans.put"): "producer body pacing (B03); owner waits in _pace",
    ("external.py", "ExternalCommand._start", "child.observed.wait"): "starter lane",
    ("gpu_pass/channel.py", "ResultChannel._receive"): "private result reader lane (D06)",
    ("gpu_pass/custody.py", "WorkerLane.join"): "Worker protocol method; 0 owner callers",
    ("gpu_pass/stdio.py", "Process.join", "self.proc.wait"): "native process call on its observer lane (D09)",
    ("gpu_pass/stdio.py", "Process.wait", "self.proc.wait"): "native process call on its observer lane (D09)",
    ("gpu_pass/devices.py", "_run", "end.wait"): "ExternalCommand.wait, itself on cancel.wait_due",
    ("timing.py", "UtilizationSampler.stop"): "ExternalCommand.wait, itself on cancel.wait_due",
    ("gpu_pass/run.py", "drive", "results.get"): "ResultChannel.get, itself on cancel.wait_due",
    ("concepts/schedule.py", "_Scheduler.run"): "ResultChannel.get, itself on cancel.wait_due",
    ("storage/layer.py", "Storage._release_backend"): "close lane waits for the last lease (D14)",
    ("storage/layer.py", "Storage.prefetch.produce"): "prefetch producer lane (D14)",
    ("storage/pool.py", "BoundedPool.wait_released"): "close lane step (`_finish_close`, D14)",
    ("storage/pool.py", "_Workers.serve"): "storage worker lane",
    ("storage/pool.py", "call_with_retries", "policy.sleep"): "retry backoff on a disposable storage worker",
    # extra round 1 (RR3-5): waits reached through an alias, each reviewed like a direct call
    (
        "storage/pool.py",
        "RetryPolicy",
        "alias time.sleep",
    ): "default of `policy.sleep`, the worker backoff above",
    (
        "storage/layer.py",
        "Storage.open",
        "alias time.sleep",
    ): "object backend retry sleep, on storage workers",
    (
        "storage/layer.py",
        "Storage.open_read_only",
        "alias time.sleep",
    ): "object backend retry sleep, as above",
    (
        "gpu_pass/devices.py",
        "wait_for_free",
        "alias time.sleep",
    ): "default of the unclocked pacing below; a clocked caller pauses on cancel.wait_due (B07)",
    (
        "gpu_pass/devices.py",
        "wait_for_free",
        "call sleep",
    ): "unclocked branch only (`stop_s` None: unit tests)",
    (
        "gpu_pass/custody.py",
        "WorkerLane._serve",
        "call join",
    ): "feeder release on the worker's sender lane (D08)",
    (
        "gpu_pass/stdio.py",
        "start.stop_child",
        "process.wait",
    ): "the launcher reaps an unadopted child after kill",
    ("gpu_pass/run.py", "run_gpu_pass", "alias time.sleep"): "forwarded to wait_for_free on the stage body",
    ("gpu_pass/run.py", "run_late_pass", "alias time.sleep"): "forwarded to wait_for_free on the stage body",
    ("dedup/vram.py", "vram_guard", "alias time.sleep"): "forwarded to wait_for_free on the stage body",
    ("concepts/schedule.py", "_Scheduler._prepare", "alias ex.sleep"): "forwarded to wait_for_free (S3 body)",
    ("external.py", "ExternalCommand._start", "getattr getattr(proc, name)"): "stream attribute of the child",
    ("external.py", "ExternalCommand._start", "getattr getattr(proc, name, None)"): "stream attribute",
    (
        "gpu_pass/channel.py",
        "_value",
        "getattr getattr(obj, f.name)",
    ): "dataclass field copy of a value report",
}


def _allowed(row: tuple[str, str, str]) -> bool:
    module, function, call = row
    return (module, function, call) in LANE_WAITS or (module, function) in LANE_WAITS


def _is_text_join(call: str) -> bool:
    return call.endswith(".join") and (call[0] in "'\"" or call == "os.pathsep.join")


def test_every_stop_path_wait_uses_wait_due() -> None:
    rows = {row for row in wait_calls() if not _is_text_join(row[2])}
    bypass = sorted(row for row in rows if not _allowed(row))
    assert bypass == [], f"owner waits outside cancel.wait_due: {bypass}"
    stale = sorted(key for key in LANE_WAITS if not any(row[: len(key)] == key for row in rows))
    assert stale == [], f"allowlisted waits no longer present: {stale}"


_WAVE_WAIT = "            if not cancel.wait_due(cancel.publications, due, heartbeat=cancel.POLL_S):"


@pytest.mark.parametrize(
    "replacement",
    [
        "            unbounded = cancel.publications.wait\n            if not unbounded():",
        "            if not partial(cancel.publications.wait)():",
        "            if not getattr(cancel.publications, 'wait')():",
        "            from time import sleep\n            if sleep(1) or True:",
    ],
    ids=["name-alias", "partial", "getattr", "imported"],
)
def test_aliased_wait_is_detected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replacement: str) -> None:
    """Alias-negative control (design line 1131, RR3-5): the wave's wait reached through an alias is a bypass."""
    code = (SRC / "cli" / "compose.py").read_text(encoding="utf-8")
    assert code.count(_WAVE_WAIT) == 1
    mutant = tmp_path / "compose_alias.py"
    mutant.write_text(code.replace(_WAVE_WAIT, replacement), encoding="utf-8")
    monkeypatch.setenv("FIX3_OVERRIDE", f"cli/compose.py={mutant}")
    with pytest.raises(AssertionError, match="owner waits outside cancel.wait_due"):
        test_every_stop_path_wait_uses_wait_due()


def test_wave_terminals_come_from_settle_terminal() -> None:
    tree = ast.parse(source("cli/compose.py"))
    wave = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_run_wave")
    appended = [
        ast.unparse(call.args[0])
        for call in ast.walk(wave)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "append"
        and ast.unparse(call.func.value) == "terminals"
    ]
    sources = {
        ast.unparse(node.value)
        for node in ast.walk(wave)
        if isinstance(node, ast.Assign) and any(ast.unparse(t) == "settled" for t in node.targets)
    }
    assert appended == ["settled"], appended
    assert sources and all(text.startswith("settle_terminal(") for text in sources), sources


# (module, function, expression) -> why the raised object is not shared custody
OWNER_LOCAL_RAISES = {
    ("cli/compose.py", "run_steps", "found[0]"): "wave-local list of settle_terminal results",
    ("cli/compose.py", "execute", "terminals[0]"): "command-local list of settle_terminal results",
    ("cli/compose.py", "run_mode", "terminals[0]"): "command-local list of settle_terminal results",
    ("cli/main.py", "_supervise", "body.error"): "the record is dropped (_pending = None) before the raise",
    ("fit/artifacts.py", "Written.undo", "errors[0]"): "call-local caught undo-step failures",
    ("gpu_pass/channel.py", "ResultChannel.get", "queue.Empty"): "an exception class, not a stored instance",
    ("vlm/client.py", "VlmClient.call", "stopped.error"): "call-local wrapper, raised from None",
}


def test_custody_never_raises_a_stored_instance() -> None:
    rows = stored_raises()
    shared = sorted(row for row in rows if row not in OWNER_LOCAL_RAISES)
    assert shared == [], f"raise copy_diagnostic(...) instead: {shared}"
    stale = sorted(row for row in OWNER_LOCAL_RAISES if row not in rows)
    assert stale == [], stale


def test_pass_settlement_effects_are_copies() -> None:
    tree = ast.parse(source("gpu_pass/run.py"))
    finish = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_finish_stage")
    args = [
        call.args[0]
        for call in ast.walk(finish)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr in ("append", "extend")
        and ast.unparse(call.func.value) == "effects"
    ]
    assert len(args) == 3
    assert all("copy_diagnostic(" in ast.unparse(arg) for arg in args), [ast.unparse(a) for a in args]
