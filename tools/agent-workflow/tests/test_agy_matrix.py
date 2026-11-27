"""T-AGYMATRIX: the open items that block enabling the agy-dev test grant (decisions 559, 560).

P3-2 a blind hook denies; P3-1 a file tool and a command of one turn exclude each other whatever the hook order;
P3-5 `agy.command_slot`; the agy 1.5.18 `checkpoint` step; the import closure of the pinned files. Hook inputs are
synthetic (the measured stdin shape); the Job list and the slot lock are labelled doubles. No agy runs.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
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

LOADER_CALLS = frozenset({"spec_from_file_location"})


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
        elif isinstance(item, ast.ImportFrom) and item.module:
            found.add(item.module)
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


# --- P3-2: the blind hook ------------------------------------------------------------------------------------------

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


def _world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, slot: str = "turn") -> dict[str, Any]:
    w: dict[str, Any] = TG.make_world(tmp_path, write=True, commands=[TG.PREFIX], slot=slot)
    # TEST DOUBLE (labelled): the hook's Job lists agy and no command image
    monkeypatch.setattr(g, "job_images", lambda: [TG.AGY_IMAGE])
    return w


def _call(w: dict[str, Any], tool: str, step: int, mode: str = "pre") -> dict[str, Any]:
    ws = w["ws"]
    args = {
        "run_command": {"CommandLine": f"{TG.PREFIX} tests/test_x.py", "WaitMsBeforeAsync": 0},
        "write_file": {"Path": str(ws / "out.py"), "Content": "x", "Overwrite": True},
        "edit_file": {"Path": str(ws / "code.py"), "Target": "1", "Replacement": "2"},
    }[tool]
    raw = TG.event(ws, tool, args, step=step, mode=mode)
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
    (w["state"] / g.DECIDE_LOCK).write_text("1", encoding="ascii")
    for tool in ("write_file", "run_command"):
        out = _call(w, tool, 3 if tool == "write_file" else 4)
        assert out["decision"] == "deny" and "being decided" in out["reason"]
    _call(w, "run_command", 5, mode="post")  # PostToolUse takes no lock: its re-check still allows
    posts = [r for r in g.load_receipts(w["state"]) if r["event"] == "post"]
    assert [(r["step"], r["decision"]) for r in posts] == [(5, "allow")]
    # a role without a command grant takes no lock: parallel writes never deny each other
    (tmp_path / "plain").mkdir()
    plain = TG.make_world(tmp_path / "plain", write=True)
    (plain["state"] / g.DECIDE_LOCK).write_text("1", encoding="ascii")
    assert _call(plain, "write_file", 3)["decision"] == "allow"


# --- P3-5: agy.command_slot -------------------------------------------------------------------------------------------


def test_with_command_scope_a_command_waits_for_the_host_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = _world(tmp_path, monkeypatch, slot="command")
    out = _call(w, "run_command", 3)
    assert out["decision"] == "deny" and "test slot" in out["reason"]
    assert (w["state"] / g.SLOT_WANTED).is_file()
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
    holder = cw.CommandSlotHolder(SlotDouble(events), w["state"], g)  # labelled lock double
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
    (w["state"] / g.DECIDE_LOCK).write_text("1", encoding="ascii")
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
    ],
)
def test_other_checkpoint_shapes_and_unknown_types_stay_malformed(body: dict[str, Any]) -> None:
    parsed = ab.parse_stream(_stream(body))
    assert len(parsed["malformed"]) == 1 and parsed["usage"] is None
