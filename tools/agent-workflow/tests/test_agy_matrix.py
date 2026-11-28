"""T-AGYMATRIX: the open items that block enabling the agy-dev test grant (decisions 559, 560).

P3-2 a blind hook denies; P3-1 a file tool and a command of one turn exclude each other whatever the hook order;
P3-5 `agy.command_slot`; the agy 1.5.18 `checkpoint` step; the import closure of the pinned files. Hook inputs are
synthetic (the measured stdin shape); the Job list and the slot lock are labelled doubles. No agy runs.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent
AW_DIR = HERE.parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


B1 = _load("t_agy_build_m", HERE / "test_agy_build.py")
TG = _load("t_agy_guard_m", HERE / "test_agy_guard.py")
ab, cw, g = B1.ab, B1.cw, B1.guard
SlotDouble = B1.AW.SlotDouble

# --- the import closure of pinned files ---------------------------------------------------------------------------

LOADER_CALLS = frozenset({"spec_from_file_location", "import_module", "__import__"})


def _call_name(node: ast.Call) -> str | None:
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None


def _strings(node: ast.AST) -> set[str]:
    return {
        n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }


def project_index(folder: Path = AW_DIR) -> dict[str, str]:
    """Basename -> path relative to `folder` of every project module (top level and `hooks/`)."""
    return {
        p.name: p.relative_to(folder).as_posix()
        for p in [*folder.glob("*.py"), *(folder / "hooks").glob("*.py")]
    }


def loads(path: Path, index: dict[str, str]) -> set[str]:
    """Project modules `path` loads: by path (`spec_from_file_location`, inside a helper that calls it or as an
    argument of a call to such a helper, a module-level name included) or by `import`. A string constant names a
    module when it, or it plus `.py`, is a project basename; over-matching only demands an extra pin."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: dict[str, set[str]] = {}
    for node in tree.body:  # module-level `GUARD = HERE / "hooks" / "agy_guard.py"`
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names[target.id] = _strings(node.value)
    helpers = [
        f
        for f in ast.walk(tree)
        if isinstance(f, ast.FunctionDef)
        and any(isinstance(c, ast.Call) and _call_name(c) in LOADER_CALLS for c in ast.walk(f))
    ]
    loader_names = {f.name for f in helpers} | LOADER_CALLS
    found: set[str] = set()
    for f in helpers:
        found |= _strings(f)
    for item in ast.walk(tree):
        if isinstance(item, ast.Call) and _call_name(item) in loader_names:
            for arg in [*item.args, *(k.value for k in item.keywords)]:
                found |= _strings(arg)
                if isinstance(arg, ast.Name):
                    found |= names.get(arg.id, set())
        elif isinstance(item, ast.Import):
            found |= {a.name for a in item.names}
        elif isinstance(item, ast.ImportFrom):
            # `from hooks import guard_config` loads the imported names too
            found |= {item.module} if item.module else set()
            found |= {a.name for a in item.names}
    hits = set()
    for text in found:
        base = text.replace("\\", "/").rsplit("/", 1)[-1]
        for cand in (base, base + ".py"):
            if cand in index:
                hits.add(index[cand])
    return hits


def closure(pins: set[str], folder: Path = AW_DIR) -> set[str]:
    index = project_index(folder)
    seen, todo = set(), [p for p in pins if p.endswith(".py")]
    while todo:
        rel = todo.pop()
        if rel in seen:
            continue
        seen.add(rel)
        todo += sorted(loads(folder / rel, index) - seen)
    return seen


def matrix_pins() -> set[str]:
    return set(ab.MATRIX_FILES)


def trust_pins() -> set[str]:
    return set(B1.cb.hook_module().TRUST_FILES)


@pytest.mark.parametrize("pins", [matrix_pins, trust_pins], ids=["MATRIX_FILES", "TRUST_FILES"])
def test_every_module_a_pinned_module_loads_is_pinned(pins: Any) -> None:
    pinned = pins()
    missing = sorted(closure(pinned) - pinned)
    assert not missing, f"pinned modules load unpinned project modules: {missing}"


def test_the_closure_scan_sees_every_loader_form(tmp_path: Path) -> None:
    """The scan itself (red check): each load form the pinned files use is found, a plain string is not."""
    (tmp_path / "hooks").mkdir()
    for name in ("a.py", "b.py", "c.py", "d.py", "e.py", "hooks/f.py", "unused.py"):
        (tmp_path / name).write_text("", encoding="utf-8")
    (tmp_path / "a.py").write_text(
        "import importlib.util\nfrom pathlib import Path\nHERE = Path('.')\nF = HERE / 'hooks' / 'f.py'\n"
        "NOTE = 'unused.py'\n"
        "def sibling(name):\n    return importlib.util.spec_from_file_location(name, HERE / f'{name}.py')\n"
        "def load_module(name, path):\n    return importlib.util.spec_from_file_location(name, path)\n"
        "def fixed():\n    n = 'e'\n    return importlib.util.spec_from_file_location(n, HERE / (n + '.py'))\n"
        "sibling('b')\nload_module('c', HERE / 'c.py')\nload_module('f', F)\nimport d\n",
        encoding="utf-8",
    )
    assert closure({"a.py"}, tmp_path) == {"a.py", "b.py", "c.py", "d.py", "e.py", "hooks/f.py"}
    # fix round 1 finding 8: `import_module`, `__import__` and the names of `from pkg import mod`
    for name in ("g.py", "h.py", "hooks/i.py"):
        (tmp_path / name).write_text("", encoding="utf-8")
    (tmp_path / "z.py").write_text(
        "import importlib\nimportlib.import_module('g')\n__import__('h')\nfrom hooks import i\n",
        encoding="utf-8",
    )
    assert closure({"z.py"}, tmp_path) == {"z.py", "g.py", "h.py", "hooks/i.py"}


# --- P3-2: the blind hook ------------------------------------------------------------------------------------------

# a live process id that is not this one (the pytest or limiter parent): a lock naming it is never reclaimed
LIVE = f"{os.getppid()} {'a' * 32}"  # an owner record (PID and nonce, fix round 2)
AGY = "C:/agy/agy.exe" if sys.platform == "win32" else "/opt/agy/agy"


def _cmd_policy() -> tuple[dict[str, Any], str]:
    venv = "C:/ws/.venv/Scripts/python.exe" if sys.platform == "win32" else "/ws/.venv/bin/python"
    policy: dict[str, Any] = {
        "agy_image": AGY,
        "tools": {
            "write_file": True,
            "edit_file": True,
            "run_command": {"prefixes": [f"{venv} -B -I x/agy_contain.py -- {venv} -m pytest"]},
        },
    }
    return policy, venv


def test_a_hook_whose_job_lacks_agy_denies_file_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    policy, venv = _cmd_policy()
    # TEST SEAM (labelled): the Job check on any host; the Job list is a double
    monkeypatch.setattr(g, "JOB_QUERY_PLATFORMS", (sys.platform,))
    for blind in ([], [sys.executable]):  # only the hook, or a launcher's own Job
        monkeypatch.setattr(g, "job_images", lambda blind=blind: blind)
        with pytest.raises(g.Denied, match="not in this hook's Job"):
            g.no_live_command(policy)
    monkeypatch.setattr(g, "job_images", lambda: [AGY.upper() if sys.platform == "win32" else AGY])
    g.no_live_command(policy)  # agy seen, no command image: passes
    monkeypatch.setattr(g, "job_images", lambda: [AGY, venv])
    with pytest.raises(g.Denied, match="still running"):
        g.no_live_command(policy)
    # a role without a prefix cannot run a command: no Job query at all
    no_cmd = {**policy, "tools": {**policy["tools"], "run_command": {"prefixes": []}}}
    monkeypatch.setattr(g, "job_images", lambda: [])
    g.no_live_command(no_cmd)


def test_the_policy_carries_the_agy_pin_and_refuses_a_relative_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w, prepared = B1.prepared_world(tmp_path, monkeypatch)
    pins = prepared["pins_check"]["pins"]
    assert prepared["policy"]["agy_image"] == pins["agy"]["path"]
    assert prepared["policy"]["command_slot"] == "turn"  # the shipped scope
    (tmp_path / "g").mkdir()
    world = TG.make_world(tmp_path / "g")
    data = json.loads(world["policy_path"].read_text(encoding="utf-8"))
    for bad in ({"agy_image": "agy.exe"}, {"agy_image": None}, {"command_slot": "never"}):
        world["policy_path"].write_text(json.dumps({**data, **bad}), encoding="utf-8")
        with pytest.raises(g.Denied):
            g.load_policy(world["policy_path"])
    del data["agy_image"]
    world["policy_path"].write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(g.Denied, match="unexpected shape"):
        g.load_policy(world["policy_path"])


# --- P3-1: one model step asks for a command and a write -----------------------------------------------------------


def _world(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, slot: str = "turn", deadline: int = 10
) -> dict[str, Any]:
    w: dict[str, Any] = TG.make_world(
        tmp_path, write=True, commands=[TG.PREFIX], slot=slot, deadline=deadline
    )
    # TEST DOUBLE (labelled): the hook's Job lists agy and no command image
    monkeypatch.setattr(g, "job_images", lambda: [TG.AGY_IMAGE])
    return w


def _call(
    w: dict[str, Any], tool: str, step: int, mode: str = "pre", call_id: str | None = None
) -> dict[str, Any]:
    ws = w["ws"]
    args = {
        "run_command": {"CommandLine": f"{TG.PREFIX} tests/test_x.py", "WaitMsBeforeAsync": 0},
        "bad_command": {"CommandLine": f"{TG.PREFIX} --rootdir=x", "WaitMsBeforeAsync": 0},
        "write_file": {"Path": str(ws / "out.py"), "Content": "x", "Overwrite": True},
        "edit_file": {"Path": str(ws / "code.py"), "Target": "1", "Replacement": "2"},
    }[tool]
    raw = TG.event(ws, "run_command" if tool == "bad_command" else tool, args, step=step, mode=mode)
    if call_id is not None:  # two calls of one model step: one stepIdx, distinct call ids
        data = json.loads(raw)
        data["toolCall"]["id"] = call_id
        raw = json.dumps(data).encode("utf-8")
    out: dict[str, Any] = g.run(mode, w["policy_path"], raw)
    return out


@pytest.mark.parametrize("file_tool", ["write_file", "edit_file"])
def test_a_file_tool_waits_for_a_pending_command_of_the_same_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file_tool: str
) -> None:
    w = _world(tmp_path, monkeypatch)
    assert _call(w, "run_command", 3)["decision"] == "allow"
    # the command's process may not exist yet: its receipt says pending
    out = _call(w, file_tool, 4)
    assert out["decision"] == "deny" and "step 3" in out["reason"]
    _call(w, "run_command", 3, mode="post")  # the command returned
    assert _call(w, file_tool, 5)["decision"] == "allow"
    assert not (w["state"] / g.DECIDE_LOCK).exists()  # released after every decision


def test_a_command_waits_for_a_pending_write_of_the_same_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = _world(tmp_path, monkeypatch)
    assert _call(w, "write_file", 3)["decision"] == "allow"  # the write's hook ran first
    out = _call(w, "run_command", 4)
    assert out["decision"] == "deny" and "step 3" in out["reason"]
    _call(w, "write_file", 3, mode="post")
    assert _call(w, "run_command", 5)["decision"] == "allow"


def test_a_decision_in_progress_denies_the_other_hook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = _world(tmp_path, monkeypatch)
    # another hook of the step decides
    (w["state"] / g.DECIDE_LOCK).write_text(LIVE, encoding="ascii")
    for tool in ("write_file", "run_command"):
        out = _call(w, tool, 3 if tool == "write_file" else 4)
        assert out["decision"] == "deny" and "being decided" in out["reason"]
    _call(w, "run_command", 5, mode="post")  # PostToolUse takes no lock: its re-check still allows
    posts = [r for r in g.load_receipts(w["state"]) if r["event"] == "post"]
    assert [(r["step"], r["decision"]) for r in posts] == [(5, "allow")]
    # a role without a command grant takes no lock: parallel writes never deny each other
    (tmp_path / "plain").mkdir()
    plain = TG.make_world(tmp_path / "plain", write=True)
    (plain["state"] / g.DECIDE_LOCK).write_text(LIVE, encoding="ascii")
    assert _call(plain, "write_file", 3)["decision"] == "allow"


# --- P3-5: agy.command_slot -------------------------------------------------------------------------------------------


def test_with_command_scope_a_command_waits_for_the_host_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the hook waits a quarter of its deadline: 0.25 s
    w = _world(tmp_path, monkeypatch, slot="command", deadline=1)
    out = _call(w, "run_command", 3)
    assert out["decision"] == "deny" and "test slot" in out["reason"]
    assert (w["state"] / g.SLOT_WANTED).is_file()
    assert [r.get("wait") for r in g.load_receipts(w["state"])] == [g.SLOT_WAIT]
    assert not (w["state"] / g.DECIDE_LOCK).exists()
    (w["state"] / g.SLOT_HELD).write_text("1", encoding="ascii")  # the host took it
    assert _call(w, "run_command", 4)["decision"] == "allow"
    # scope `turn`: the host holds the slot around the whole turn, the guard asks nothing
    (tmp_path / "t").mkdir()
    t = _world(tmp_path / "t", monkeypatch)
    assert _call(t, "run_command", 3)["decision"] == "allow"
    assert not (t["state"] / g.SLOT_WANTED).exists()


def test_the_holder_takes_the_slot_per_command_and_gives_it_back(tmp_path: Path) -> None:
    w = TG.make_world(tmp_path, write=True, commands=[TG.PREFIX], slot="command")
    events: list[str] = []
    holder = cw.CommandSlotHolder(SlotDouble(events), w["state"], g, 60)  # labelled lock double
    holder.step()
    assert events == []  # nothing wanted: no slot
    (w["state"] / g.SLOT_WANTED).write_text("", encoding="ascii")
    holder.step()
    assert events == [f"acquire:{cw.ROOT}"] and (w["state"] / g.SLOT_HELD).is_file()
    assert not (w["state"] / g.SLOT_WANTED).exists()
    pre = {"event": "pre", "step": 4, "call_id": "c4", "decision": "allow", "tool": "run_command"}
    g.write_receipt(w["state"], pre)
    holder.step()
    assert events == [f"acquire:{cw.ROOT}"]  # the command is pending: kept
    (w["state"] / g.DECIDE_LOCK).write_text(LIVE, encoding="ascii")
    g.write_receipt(w["state"], {**pre, "event": "post"})
    holder.step()
    assert len(events) == 1  # a hook decides: never released under it
    (w["state"] / g.DECIDE_LOCK).unlink()
    holder.step()
    assert events[-1] == "release:slot-0" and not (w["state"] / g.SLOT_HELD).exists()
    (w["state"] / g.SLOT_WANTED).write_text("", encoding="ascii")
    holder.step()
    holder.close()  # after the drain: a held slot goes back once
    assert events[-2:] == [f"acquire:{cw.ROOT}", "release:slot-0"]
    holder.close()
    assert events.count("release:slot-0") == 2


def test_the_command_scope_turn_runs_the_holder_not_the_turn_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, agy={"command_slot": "command"}, dev_command=B1.GRANT)
    started: list[Path] = []
    monkeypatch.setattr(
        cw.CommandSlotHolder, "start", lambda self: started.append(self.state)
    )  # labelled: the thread is unit-tested above
    assert b.turn() == 0, b.problems()
    assert len(started) == 1 and b.w.slot_events == []  # no turn-long slot


@pytest.mark.parametrize("bad", ["", "per-command", None, 1])
def test_command_slot_values_are_validated(tmp_path: Path, bad: Any) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["agy"]["command_slot"] = bad

    with pytest.raises(SystemExit, match="agy.command_slot"):
        ab.load_agy_config(B1.AW.write_config(tmp_path / "p.json", mutate))
    tracked = json.loads((AW_DIR / "agy_profiles.json").read_text(encoding="utf-8"))
    del tracked["agy"]["command_slot"]
    path = tmp_path / "missing.json"
    path.write_text(json.dumps(tracked), encoding="utf-8")
    with pytest.raises(SystemExit, match="agy: exactly"):
        ab.load_agy_config(path)


def test_command_slot_override_is_loaded(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["agy"]["command_slot"] = "command"

    assert ab.load_agy_config(B1.AW.write_config(tmp_path / "p.json", mutate))["command_slot"] == (
        "command"
    )
    assert ab.load_agy_config()["command_slot"] == "turn"


# --- the agy 1.5.18 `checkpoint` step ---------------------------------------------------------------------------------

# measured: `.tmp/cli-jobs/nowrev/001.jsonl:165` (agy 1.5.18), values shortened
CHECKPOINT = {
    "conversation_id": "f67fca86-d002-4a49-8fee-31c621ed08cd",
    "step_index": 90,
    "state": "DONE",
    "step_type": "checkpoint",
    "duration_seconds": 72.05,
    "usage": {"input_tokens": 19171, "output_tokens": 15560, "cache_read_tokens": 509019},
}


def _stream(*bodies: dict[str, Any]) -> str:
    return "\n".join(json.dumps({"event": "step_update", "step_update": b}) for b in bodies)


def test_a_checkpoint_step_is_a_known_no_op_whose_usage_counts() -> None:
    parsed = ab.parse_stream(_stream(CHECKPOINT))
    assert parsed["malformed"] == [] and parsed["untyped"] == [] and parsed["steps"] == {}
    assert parsed["usage"] == {
        "input_tokens": 19171,
        "cache_read_tokens": 509019,
        "output_tokens": 15560,
    }


@pytest.mark.parametrize(
    "body",
    [
        {**CHECKPOINT, "tool_name": "write_file"},  # tool data on it: never bound
        {**CHECKPOINT, "step_type": "checkpoint2"},  # unknown types stay malformed
        {k: v for k, v in CHECKPOINT.items() if k != "state"},
        {**CHECKPOINT, "state": "ACTIVE"},  # fix round 1 finding 6: only the measured DONE
        {**CHECKPOINT, "state": "ERROR"},
    ],
)
def test_other_checkpoint_shapes_and_unknown_types_stay_malformed(body: dict[str, Any]) -> None:
    parsed = ab.parse_stream(_stream(body))
    assert len(parsed["malformed"]) == 1 and parsed["usage"] is None


# --- fix round 1 (review 1) -------------------------------------------------------------------------------------------


class Clock:
    """TEST DOUBLE (labelled): a monotonic clock the test advances."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_the_holder_keeps_a_new_slot_across_polls_until_a_command_used_it(tmp_path: Path) -> None:
    """Finding 1: two rounds with no receipt between keep the slot (the old holder gave it back on the next poll)."""
    w = TG.make_world(tmp_path, write=True, commands=[TG.PREFIX], slot="command")
    events: list[str] = []
    clock = Clock()
    holder = cw.CommandSlotHolder(SlotDouble(events), w["state"], g, 30, clock)  # labelled
    (w["state"] / g.SLOT_WANTED).write_text("", encoding="ascii")
    holder.step()
    holder.step()
    clock.now += 29
    holder.step()
    assert events == [f"acquire:{cw.ROOT}"] and (w["state"] / g.SLOT_HELD).is_file()
    # a request seen while held (a hook asked just before the marker) restarts the window: bounded, never stale
    (w["state"] / g.SLOT_WANTED).write_text("", encoding="ascii")
    holder.step()
    clock.now += 29
    holder.step()
    assert len(events) == 1 and not (w["state"] / g.SLOT_WANTED).exists()
    clock.now += 1  # the grace window passed with no command: given back
    holder.step()
    assert events[-1] == "release:slot-0" and not (w["state"] / g.SLOT_HELD).exists()
    # a command's PostToolUse after the marker gives it back before the window ends
    (w["state"] / g.SLOT_WANTED).write_text("", encoding="ascii")
    holder.step()
    pre = {"event": "pre", "step": 4, "call_id": "c4", "decision": "allow", "tool": "run_command"}
    g.write_receipt(w["state"], pre)
    holder.step()
    assert events[-1] == f"acquire:{cw.ROOT}"
    g.write_receipt(w["state"], {**pre, "event": "post"})
    holder.step()
    assert events[-1] == "release:slot-0"


def test_close_ends_the_holders_wait_for_a_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 5: the holder's wait is bounded by the turn (`stop`); test_slot's wait ends when the event is set."""
    w = TG.make_world(tmp_path, write=True, commands=[TG.PREFIX], slot="command")
    events: list[str] = []
    holder = cw.CommandSlotHolder(SlotDouble(events), w["state"], g, 30)
    holder.close()
    (w["state"] / g.SLOT_WANTED).write_text("", encoding="ascii")
    holder.step()  # the double raises SlotWaitStopped for a set stop event
    assert holder.slot is None and "release:slot-0" not in events
    ts = _load("t_test_slot_m", AW_DIR / "test_slot.py")
    # TEST SEAMS (labelled): an empty pool in a scratch folder, so the wait starts at once
    monkeypatch.setattr(ts, "locks_dir", lambda: tmp_path / "locks")
    monkeypatch.setattr(ts, "_limit", lambda: 0)
    monkeypatch.setattr(ts, "_legacy_live", lambda: 0)
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()
    with pytest.raises(ts.SlotWaitStopped):
        ts._acquire(stop)


def test_a_command_waits_in_the_hook_for_the_slot_and_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Findings 1-2 and the PM lead (a denied call is not retried reliably): the hook gives the lock back, the host
    publishes the slot, the same call is allowed."""
    w = _world(tmp_path, monkeypatch, slot="command", deadline=8)  # waits at most 2 s
    holder = cw.CommandSlotHolder(SlotDouble([]), w["state"], g, 30)  # labelled lock double
    done = threading.Event()

    def host() -> None:
        while not done.is_set():
            holder.step()
            done.wait(0.02)

    thread = threading.Thread(target=host, daemon=True)
    thread.start()
    try:
        out = _call(w, "run_command", 3)
    finally:
        done.set()
        thread.join(5)
    assert out == {"decision": "allow"}
    rows = g.load_receipts(w["state"])
    assert [(r["decision"], r.get("wait")) for r in rows] == [("allow", None)]
    assert not (w["state"] / g.DECIDE_LOCK).exists()


def test_a_forbidden_command_asks_no_slot_and_only_policy_denials_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 2: `decide` runs before the slot request; a slot wait is marked and left out of the denials."""
    w = _world(tmp_path, monkeypatch, slot="command", deadline=1)
    out = _call(w, "bad_command", 3)
    assert out["decision"] == "deny" and "slot" not in out["reason"]
    assert not (w["state"] / g.SLOT_WANTED).exists()
    assert _call(w, "run_command", 4)["decision"] == "deny"  # no host: the bounded wait ends
    rows = g.load_receipts(w["state"])
    assert sorted((r["step"], r.get("wait")) for r in rows) == [(3, None), (4, g.SLOT_WAIT)]
    line = f"{TG.PREFIX} tests/test_x.py"
    parsed: dict[str, Any] = {
        "steps": {
            i: {"tool": "run_command", "states": ["ERROR"], "params": {"CommandLine": line}}
            for i in (3, 4)
        },
        "untyped": [],
    }
    problems, denials = ab.verify(parsed, rows, TG.CONV)
    assert problems == [] and len(denials) == 1 and "slot" not in denials[0]
    # a slot-wait mark never hides a fail open: a completed step stays a problem
    parsed["steps"][4]["states"] = ["DONE"]
    assert any("fail open" in p for p in ab.verify(parsed, rows, TG.CONV)[0])


def test_any_pending_call_of_the_other_class_denies_even_in_the_same_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 4: one stepIdx, two call ids."""
    w = _world(tmp_path, monkeypatch)
    assert _call(w, "run_command", 3, call_id="cmd")["decision"] == "allow"
    out = _call(w, "write_file", 3, call_id="write")
    assert out["decision"] == "deny" and "step 3" in out["reason"]


def test_receipts_and_the_pin_are_published_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 3: a lockless reader sees no file or the whole file; no staged file is left."""
    w = _world(tmp_path, monkeypatch)
    seen: list[tuple[str, bool, str]] = []
    real_link = os.link

    def link(src: Any, dst: Any) -> None:
        # TEST SPY (labelled): the state at the moment of publishing
        seen.append((Path(dst).name, Path(dst).exists(), Path(src).read_text(encoding="ascii")))
        real_link(src, dst)

    monkeypatch.setattr(g.os, "link", link)
    assert _call(w, "write_file", 3)["decision"] == "allow"
    names = [n for n, _, _ in seen]
    assert g.PIN in names and g.DECIDE_LOCK in names and any(n.endswith(".json") for n in names)
    assert not any(existed for _, existed, _ in seen)
    receipt = next(body for n, _, body in seen if n.endswith(".json"))
    assert json.loads(receipt)["decision"] == "allow"
    assert not list(w["state"].glob(f"{g.STAGE_PREFIX}*"))


def _dead_pid() -> str:
    """The owner record of a process that has ended."""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(30)
    return f"{proc.pid} {'b' * 32}"


def test_a_dead_hooks_decision_lock_is_reclaimed_and_a_live_one_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 5: the lock PID is checked; only a provably gone owner's lock is removed, under the reclaim mutex."""
    w = _world(tmp_path, monkeypatch, deadline=1)
    lock = w["state"] / g.DECIDE_LOCK
    lock.write_text(_dead_pid(), encoding="ascii")
    assert _call(w, "write_file", 3)["decision"] == "allow" and not lock.exists()
    # a live owner or an unreadable one: kept, denied
    for step, text in ((4, LIVE), (5, "not-a-pid")):
        lock.write_text(text, encoding="ascii")
        out = _call(w, "write_file", step)
        assert out["decision"] == "deny" and "being decided" in out["reason"]
        assert lock.read_text(encoding="ascii") == text
    lock.write_text(_dead_pid(), encoding="ascii")
    # a reclaim mutex left behind: fail closed
    (w["state"] / g.RECLAIM_LOCK).write_text(LIVE, encoding="ascii")
    assert _call(w, "write_file", 6)["decision"] == "deny" and lock.exists()


def test_a_reclaimer_never_removes_the_fresh_lock_of_a_reused_pid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fix round 2 P1: reclaimer A sees owner P dead and pauses; B reclaims; a new hook with the reused PID P takes
    the lock; A then takes the mutex. The record (PID and nonce) and the re-check keep the live lock."""
    w = _world(tmp_path, monkeypatch)
    lock = g.take_lock(w["state"], 0)  # owner P = this process, read as dead below
    calls: list[int] = []

    # TEST DOUBLE (labelled): P dead at A's first look, alive (reused) after
    def alive(pid: int) -> bool:
        calls.append(pid)
        if len(calls) == 1:
            lock.unlink()  # B reclaimed the dead lock
            g.take_lock(w["state"], 0)  # the new hook, same PID P
            return False
        return True

    monkeypatch.setattr(g, "pid_alive", alive)
    before = lock.read_text(encoding="ascii")
    assert g.reclaim_dead_lock(w["state"], lock) is False
    # the new hook's lock stays
    assert lock.is_file() and lock.read_text(encoding="ascii") != before
    assert not (w["state"] / g.RECLAIM_LOCK).exists()


def test_test_slot_never_reclaims_a_newcomers_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fix round 2 class audit: the same race on the machine test-slot locks (PID-only reclaim without re-check)."""
    ts = _load("t_test_slot_r", AW_DIR / "test_slot.py")
    slot = tmp_path / "slot-0.lock"
    slot.write_text(f"77 t c {'1' * 32}\n", encoding="ascii")
    text = slot.read_text(encoding="ascii")
    monkeypatch.setattr(ts, "_alive", lambda pid: False)  # TEST DOUBLE (labelled): owner 77 gone
    assert ts._reclaim(slot, text, 77) is True and not slot.exists()
    slot.write_text(f"77 t c {'2' * 32}\n", encoding="ascii")  # a newcomer with the reused PID 77
    assert ts._reclaim(slot, text, 77) is False and slot.is_file()
    assert not (tmp_path / "slot-0.lock.reclaim").exists()


def test_a_reader_holding_the_lock_open_never_ends_the_holder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fix round 2 P2: Windows refuses to unlink a file a reader holds open; the holder retries next round."""
    w = TG.make_world(tmp_path, write=True, commands=[TG.PREFIX], slot="command")
    holder = cw.CommandSlotHolder(SlotDouble([]), w["state"], g, 30)  # labelled lock double
    (w["state"] / g.SLOT_WANTED).write_text("", encoding="ascii")
    handles: list[Any] = []
    real = g.load_receipts

    # TEST SPY (labelled): a hook reads the lock owner meanwhile
    def reading(state: Path) -> list[dict[str, Any]]:
        if not handles:
            handles.append(open(state / g.DECIDE_LOCK, encoding="ascii"))  # noqa: SIM115
        rows: list[dict[str, Any]] = real(state)
        return rows

    monkeypatch.setattr(g, "load_receipts", reading)
    try:
        holder.step()  # Windows: the unlink fails while the handle is open
    finally:
        handles[0].close()
    holder.step()
    assert not (w["state"] / g.DECIDE_LOCK).exists() and holder.own_lock is None
    assert holder.slot is not None and (w["state"] / g.SLOT_HELD).is_file()


class FlakyRelease:
    """TEST DOUBLE (labelled) of the test_slot lock API: the first release is refused (a reader holds the lock)."""

    SlotWaitStopped = RuntimeError

    def __init__(self) -> None:
        self.calls = 0

    def release(self, slot: Any) -> bool:
        self.calls += 1
        return self.calls > 1


def test_an_unreleased_slot_is_kept_and_released_next_step(tmp_path: Path) -> None:
    """Review 4 P3-2 (kills mutant M6): a release a reader refuses keeps the slot in `own_slot`; the next round
    releases it before anything else."""
    w = TG.make_world(tmp_path, write=True, commands=[TG.PREFIX], slot="command")
    lock = FlakyRelease()
    holder = cw.CommandSlotHolder(lock, w["state"], g, 0)  # grace 0: give back at once
    holder.slot, holder.published = "slot-0", True
    (w["state"] / g.SLOT_HELD).write_text("1", encoding="ascii")
    holder.step()
    assert lock.calls == 1 and holder.own_slot == "slot-0" and holder.slot is None
    assert not (w["state"] / g.SLOT_HELD).exists()
    holder.step()
    assert lock.calls == 2 and holder.own_slot is None


def test_a_lock_unlink_refused_by_a_reader_keeps_it_for_the_next_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 3 P3-2: the portable twin of the reader test above. `os.unlink` of the decision lock raises
    PermissionError (the Windows sharing error) in the first round on every platform, so the failure path runs."""
    w = TG.make_world(tmp_path, write=True, commands=[TG.PREFIX], slot="command")
    holder = cw.CommandSlotHolder(SlotDouble([]), w["state"], g, 30)  # labelled lock double
    (w["state"] / g.SLOT_WANTED).write_text("", encoding="ascii")
    lock = w["state"] / g.DECIDE_LOCK
    real, refused, failing = os.unlink, [], [True]

    # TEST SPY (labelled): a reader holds the lock open during the first round
    def unlink(path: Any, *args: Any, **kwargs: Any) -> None:
        if failing[0] and Path(path) == lock:
            refused.append(path)
            raise PermissionError(13, "in use by a reader", str(path))
        real(path, *args, **kwargs)

    monkeypatch.setattr(g.os, "unlink", unlink)
    holder.step()
    assert len(refused) == g.UNLINK_TRIES and lock.exists(), (
        "the failure path ran and kept the lock"
    )
    failing[0] = False
    holder.step()
    assert not lock.exists() and holder.own_lock is None
    assert holder.slot is not None and (w["state"] / g.SLOT_HELD).is_file()


def test_a_second_command_after_a_post_gets_a_new_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fix round 2 P3 (reviewer's probe 1): command, its PostToolUse, a second command; real guard and holder."""
    w = _world(tmp_path, monkeypatch, slot="command", deadline=8)
    events: list[str] = []
    holder = cw.CommandSlotHolder(SlotDouble(events), w["state"], g, 30)  # labelled lock double
    done = threading.Event()

    def host() -> None:
        while not done.is_set():
            holder.step()
            done.wait(0.02)

    thread = threading.Thread(target=host, daemon=True)
    thread.start()
    try:
        assert _call(w, "run_command", 3) == {"decision": "allow"}
        _call(w, "run_command", 3, mode="post")
        deadline = threading.Event()
        for _ in range(200):  # the holder gives the slot back after the post
            if "release:slot-0" in events:
                break
            deadline.wait(0.01)
        assert _call(w, "run_command", 4) == {"decision": "allow"}
    finally:
        done.set()
        thread.join(5)
    assert events.count(f"acquire:{cw.ROOT}") == 2 and holder.errors == []
    # deterministic, no thread: the second command returns (slot given back); a third request's slot is kept by
    # rounds with no new PostToolUse, so the baseline was taken anew at each publish
    _call(w, "run_command", 4, mode="post")
    holder.step()
    assert events[-1] == "release:slot-0"
    (w["state"] / g.SLOT_WANTED).write_text("", encoding="ascii")
    for _ in range(3):
        holder.step()
    assert events[-1] == f"acquire:{cw.ROOT}" and (w["state"] / g.SLOT_HELD).is_file()
    holder.close()


def test_command_slot_grace_seconds_is_validated_and_overridden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 5: below agy.hook_deadline_seconds (10)
    for i, bad in enumerate((0, 3601, "30", True, None, 5)):

        def mutate(data: dict[str, Any], bad: Any = bad) -> None:
            data["agy"]["command_slot_grace_seconds"] = bad

        with pytest.raises(SystemExit, match="agy.command_slot_grace_seconds"):
            ab.load_agy_config(B1.AW.write_config(tmp_path / f"p{i}.json", mutate))
    tracked = json.loads((AW_DIR / "agy_profiles.json").read_text(encoding="utf-8"))
    del tracked["agy"]["command_slot_grace_seconds"]
    path = tmp_path / "missing.json"
    path.write_text(json.dumps(tracked), encoding="utf-8")
    with pytest.raises(SystemExit, match="agy: exactly"):
        ab.load_agy_config(path)
    assert ab.load_agy_config()["command_slot_grace_seconds"] == 30
    (tmp_path / "b").mkdir()
    b = B1.Build(
        tmp_path / "b",
        monkeypatch,
        agy={"command_slot": "command", "command_slot_grace_seconds": 45},
        dev_command=B1.GRANT,
    )
    graces: list[float] = []
    monkeypatch.setattr(cw.CommandSlotHolder, "start", lambda self: graces.append(self.grace))
    assert b.turn() == 0, b.problems()
    assert graces == [45]


def test_the_policy_digest_binds_the_slot_scope_and_grace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 7: `policy_sha256` itself, not only `tool_sha256["agy_profiles.json"]`."""
    b = B1.Build(tmp_path, monkeypatch, dev_command=B1.GRANT)
    ag = {"agy": b.w.entry["agy"]}
    base = ab.gate_snapshot(b.w.cfg, b.root, ag, os.environ)[1]
    for change in ({"command_slot": "command"}, {"command_slot_grace_seconds": 31}):
        assert ab.gate_snapshot({**b.w.cfg, **change}, b.root, ag, os.environ)[1] != base
