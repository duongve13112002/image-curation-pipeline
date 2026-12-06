"""T-AGYVER6 round 8 (decision 687): automatic adoption of a new agy version whose measured hook contract is unchanged.

TEST DOUBLES (labelled): the capture and hookfail probes (`probe.capture`, `probe.hookfail`) write the summary files a
live job would; `ab.query_version` and `ab.measure_pins` stand in for the installed binary and its custody checks; the
backend of `cli_worker.agy_version_gate` is a namespace. The adoption record, its digest and the guard are real. No
live agy: the live adoption probes are recorded in the task file."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
sys.path.insert(0, str(TOOLS))
import agy_backend as ab  # noqa: E402  (the module the probe imports by name)


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


probe = _load("agy_probe_t8", TOOLS / "agy_probe.py")
cw = _load("cli_worker_t8", TOOLS / "cli_worker.py")
G1 = _load("t_agy_ver8_guard", HERE / "test_agy_guard.py")
CW1 = _load("t_agy_ver8_cwagy", HERE / "test_cli_worker_agy.py")
g, CONV = G1.g, G1.CONV
GUARD = probe.load_guard()

ROW = {"pre": ["rootConversationId"], "post": ["error", "result", "rootConversationId"]}
TOOLS_MEASURED = {
    "read_file": [["Path"], ["EndLine", "Path", "StartLine"]],
    "write_file": [["Content", "Path"]],
}
GOOD = {
    "diffs": [],
    "unmeasured": [],
    "denied_tool_ran": [],
    "pre_extra_keys": ROW["pre"],
    "post_extra_keys": ROW["post"],
    "tools": TOOLS_MEASURED,
}


# ---- the guard takes the row of an adopted version from the policy ---------------------------------------------


def policy_world(tmp_path: Path, version: str, row: Any) -> dict[str, Any]:
    w = G1.make_world(tmp_path, agy_version="1.5.22")
    data = json.loads(w["policy_path"].read_text(encoding="utf-8"))
    data["agy_version"] = version
    if row is not None:
        data["hook_input_extra"] = row
    w["policy_path"].write_text(json.dumps(data), encoding="utf-8")
    return w


@pytest.mark.parametrize(
    ("mode", "extra", "allowed"),
    [
        ("pre", {"rootConversationId": CONV}, True),
        ("pre", {}, True),  # a measured key stays optional in the guard
        ("pre", {"rootConversationId": CONV, "subagentId": "x"}, False),
        ("post", {"rootConversationId": CONV, "error": "", "result": "r"}, True),
        ("post", {"rootConversationId": CONV, "overwriteResult": "x"}, False),
    ],
)
def test_an_adopted_version_runs_on_the_carried_row(
    tmp_path: Path, mode: str, extra: dict[str, Any], allowed: bool
) -> None:
    w = policy_world(tmp_path, "1.5.99", ROW)
    raw = G1.event(w["ws"], "read_file", {"Path": str(w["ws"] / "code.py")}, mode=mode, **extra)
    G1.reply(w, raw, mode)
    assert G1.last_row(w)["decision"] == ("allow" if allowed else "deny")


def test_a_version_without_a_row_and_without_a_carried_row_is_denied(tmp_path: Path) -> None:
    with pytest.raises(g.Denied, match="no measured hook contract"):
        g.load_policy(policy_world(tmp_path, "1.5.99", None)["policy_path"])


def test_a_carried_row_may_not_contradict_a_source_row(tmp_path: Path) -> None:
    other = {"pre": [], "post": ["error"]}
    with pytest.raises(g.Denied, match="differs from the measured source row"):
        g.load_policy(policy_world(tmp_path, "1.5.22", other)["policy_path"])
    # the equal row is accepted (an adopted version later given a source row)
    (tmp_path / "eq").mkdir()
    assert g.load_policy(policy_world(tmp_path / "eq", "1.5.22", ROW)["policy_path"])


@pytest.mark.parametrize(
    "bad",
    [
        [],
        None,
        {"pre": []},
        {"pre": [], "post": [], "x": []},
        {"pre": "a", "post": []},
        {"pre": [1], "post": []},
        {"pre": ["a b"], "post": []},
        {"pre": ["", "a"], "post": []},
        {"pre": ["a", "a"], "post": []},
        {"pre": ["conversationId"], "post": []},  # already a required key
        {"pre": ["modelName"], "post": []},  # already an optional key
        {"pre": [f"k{i}" for i in range(17)], "post": []},
        {"pre": ["x" * 65], "post": []},
    ],
)
def test_a_malformed_carried_row_is_denied(tmp_path: Path, bad: Any) -> None:
    with pytest.raises(g.Denied):
        g.load_policy(policy_world(tmp_path, "1.5.99", bad)["policy_path"])


# ---- configuration: the four new keys ----------------------------------------------------------------------


def _cfg(tmp_path: Path, **agy: Any) -> dict[str, Any]:
    data = json.loads((TOOLS / "agy_profiles.json").read_text(encoding="utf-8"))
    data["agy"].update(agy)
    path = tmp_path / "p.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return ab.load_agy_config(path)


def test_tracked_profile_holds_the_adoption_keys() -> None:
    cfg = ab.load_agy_config()
    assert cfg["adoption_record"] == ".tmp/pm-state/agy-adoption.json"
    assert cfg["adopt_model"] in cfg["allowed_models"]
    assert cfg["adopt_probe_minutes"] >= 1 and cfg["adopt_timeout_seconds"] >= 60


@pytest.mark.parametrize(
    "key",
    [
        "adoption_record",
        "adopt_model",
        "adopt_probe_minutes",
        "adopt_timeout_seconds",
        "adopt_lock_wait_seconds",
    ],
)
def test_a_missing_adoption_key_is_refused(tmp_path: Path, key: str) -> None:
    data = json.loads((TOOLS / "agy_profiles.json").read_text(encoding="utf-8"))
    del data["agy"][key]
    path = tmp_path / "p.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit, match="agy: exactly"):
        ab.load_agy_config(path)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("adoption_record", "/abs/path.json"),
        ("adoption_record", ".tmp/worktrees/x.json"),
        ("adoption_record", ""),
        ("adopt_model", "no-such-model"),
        ("adopt_model", None),
        ("adopt_probe_minutes", 0),
        ("adopt_probe_minutes", True),
        ("adopt_timeout_seconds", 59),
        ("adopt_timeout_seconds", "60"),
        ("adopt_lock_wait_seconds", 0),
        ("adopt_lock_wait_seconds", 14401),
        ("adopt_lock_wait_seconds", "60"),
        ("adopt_lock_wait_seconds", True),
    ],
)
def test_a_bad_adoption_value_is_refused(tmp_path: Path, key: str, bad: Any) -> None:
    with pytest.raises(SystemExit, match=f"agy.{key}"):
        _cfg(tmp_path, **{key: bad})


def test_adoption_overrides_load(tmp_path: Path) -> None:
    cfg = _cfg(
        tmp_path,
        adoption_record=".tmp/pm-state/other.json",
        adopt_model="gemini-4-carbon-low",
        adopt_probe_minutes=3,
        adopt_timeout_seconds=600,
        adopt_lock_wait_seconds=7,
    )
    assert cfg["adopt_lock_wait_seconds"] == 7  # T-AGYFAST: a non-default wait budget loads
    assert (cfg["adoption_record"], cfg["adopt_model"]) == (
        ".tmp/pm-state/other.json",
        "gemini-4-carbon-low",
    )
    assert (cfg["adopt_probe_minutes"], cfg["adopt_timeout_seconds"]) == (3, 600)


# ---- the adoption command --------------------------------------------------------------------------------------


class Adopt:
    """A project root with a pins file for a fake agy binary, the probe doubles and the capture of its calls."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed: str = "1.5.99"):
        self.root = tmp_path / "root"
        (self.root / ".tmp" / "pm-state").mkdir(parents=True)
        self.ws = tmp_path / "ws"
        self.ws.mkdir()
        self.base = tmp_path / "scratch"
        self.exe = tmp_path / "bin" / "agy.exe"
        self.exe.parent.mkdir()
        self.old_sha = hashlib.sha256(b"agy-old-binary").hexdigest()  # what the pins recorded
        self.exe.write_bytes(b"agy-new-binary")  # the auto-updated binary
        self.pins_path = self.root / ".tmp" / "pm-state" / "agy-pins.json"
        self.fixed = {
            "interpreter": {"path": "I", "size": 1, "sha256": "a" * 64},
            "codex": {"path": "C", "size": 2, "sha256": "b" * 64},
        }
        self.pins_path.write_text(json.dumps(self.pins("old")), encoding="utf-8")
        self.cfg = ab.load_agy_config()
        self.installed = installed
        self.calls: list[str] = []
        self.capture_summary: dict[str, Any] = dict(GOOD)
        self.capture_rc = 0
        self.hookfail_rc = 0
        self.mutate_binary = False
        self.fail_capture: BaseException | None = None
        monkeypatch.setattr(ab, "query_version", lambda *a, **k: self.installed)
        monkeypatch.setattr(ab, "measure_pins", self.measure)
        monkeypatch.setattr(probe, "capture", self.capture)
        monkeypatch.setattr(probe, "hookfail", self.hookfail)

    def pins(self, which: str) -> dict[str, Any]:
        sha = self.old_sha if which == "old" else hashlib.sha256(self.exe.read_bytes()).hexdigest()
        return {**self.fixed, "agy": {"path": str(self.exe), "size": 1, "sha256": sha}}

    def measure(self, paths: dict[str, Any], root: Path, ws: Path) -> dict[str, Any]:
        return self.pins("now")

    def capture(self, folder: Path, *a: Any, **k: Any) -> int:
        self.calls.append("capture")
        assert k["candidate"] == GUARD.HOOK_INPUT_EXTRA[self.cfg["tested_version"]]
        if self.fail_capture is not None:
            raise self.fail_capture
        folder.mkdir(parents=True)
        for name in ("capture.jsonl", "stream.jsonl"):
            (folder / name).write_text("x\n", encoding="utf-8")
        (folder / "summary.json").write_text(json.dumps(self.capture_summary), encoding="utf-8")
        if self.mutate_binary:
            self.exe.write_bytes(b"agy-changed-during-probes")
        return self.capture_rc

    def hookfail(self, folder: Path, kind: str, *a: Any, **k: Any) -> int:
        self.calls.append(f"hookfail-{kind}")
        folder.mkdir(parents=True)
        (folder / "summary.json").write_text(json.dumps({"kind": kind}), encoding="utf-8")
        return self.hookfail_rc

    def run(self) -> int:
        return probe.adopt(
            self.base, self.ws, root=self.root, now=lambda: (2026, 12, 3, 9, 0, 0, 0, 0, 0)
        )

    def record(self) -> list[dict[str, Any]]:
        return ab.load_adoption(self.cfg, self.root, self.ws)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Adopt:
    return Adopt(tmp_path, monkeypatch)


def test_an_equal_contract_is_adopted_with_its_evidence(world: Adopt) -> None:
    assert world.run() == 0
    assert world.calls == ["capture", "hookfail-exit", "hookfail-timeout"]
    (entry,) = world.record()
    new_sha = hashlib.sha256(world.exe.read_bytes()).hexdigest()
    assert (entry["version"], entry["agy_sha256"]) == ("1.5.99", new_sha)
    assert entry["hook_extra"] == ROW and entry["tools"] == TOOLS_MEASURED
    assert entry["adopted_at"] == "2026-12-03T09:00:00Z"
    assert set(entry["evidence"]) == {
        "capture/capture.jsonl",
        "capture/summary.json",
        "capture/stream.jsonl",
        "hookfail-exit/summary.json",
        "hookfail-timeout/summary.json",
    }
    assert (
        entry["evidence"]["capture/summary.json"]
        == hashlib.sha256((world.base / "capture" / "summary.json").read_bytes()).hexdigest()
    )
    # the pins now describe the new binary (the agy entry only)
    pins = json.loads(world.pins_path.read_text(encoding="utf-8"))
    assert pins["agy"]["sha256"] == new_sha and pins["interpreter"] == world.fixed["interpreter"]


def test_an_adopted_record_survives_a_restart_and_is_not_probed_again(
    world: Adopt, tmp_path: Path
) -> None:
    assert world.run() == 0
    fresh = _load("agy_backend_restarted", TOOLS / "agy_backend.py")  # a new process's module state
    assert fresh.load_adoption(world.cfg, world.root, world.ws) == world.record()
    world.calls.clear()
    world.base = tmp_path / "scratch2"
    assert world.run() == 0
    assert world.calls == []  # already adopted for this binary: no probe


def test_the_profile_version_needs_no_adoption(world: Adopt) -> None:
    world.installed = world.cfg["tested_version"]
    assert world.run() == 0
    assert (
        world.calls == [] and not (world.root / ".tmp" / "pm-state" / "agy-adoption.json").exists()
    )


@pytest.mark.parametrize(
    ("change", "needle"),
    [
        ({"pre_extra_keys": [*ROW["pre"], "newKey"]}, "pre extra keys: measured"),
        ({"post_extra_keys": [*ROW["post"], "newKey"]}, "post extra keys: measured"),
        (
            {"post_extra_keys": ["error", "rootConversationId"]},
            "post extra keys: measured",
        ),  # one missing
        ({"pre_extra_keys": []}, "pre extra keys: measured"),
        ({"diffs": ["pre: new stdin keys ['newKey']"]}, "capture: pre: new stdin keys"),
        ({"unmeasured": ["search_web"]}, "tools never measured"),
        ({"denied_tool_ran": ["write_file"]}, "denied tool ran"),
        ({"pre_extra_keys": None}, "pre extra keys were not measured"),
    ],
)
def test_a_changed_contract_is_refused_with_the_difference(
    world: Adopt, change: dict[str, Any], needle: str, capsys: pytest.CaptureFixture[str]
) -> None:
    world.capture_summary = {**GOOD, **change}
    assert world.run() == probe.EXIT_DIFFERS
    out = capsys.readouterr().out
    assert "adoption REFUSED for agy 1.5.99" in out and needle in out
    assert world.record() == []  # no record, and the old pins stay
    assert json.loads(world.pins_path.read_text(encoding="utf-8")) == world.pins("old")


@pytest.mark.parametrize(
    "failure",
    ["capture_rc", "hookfail_rc", "capture_raises", "binary_changes", "version_changes"],
)
def test_a_probe_failure_or_a_moving_binary_is_refused(
    world: Adopt, monkeypatch: pytest.MonkeyPatch, failure: str, capsys: pytest.CaptureFixture[str]
) -> None:
    if failure == "capture_rc":
        world.capture_rc = 4
    elif failure == "hookfail_rc":
        world.hookfail_rc = 3
    elif failure == "capture_raises":
        world.fail_capture = SystemExit("agy not on PATH")
    elif failure == "binary_changes":
        world.mutate_binary = True
    else:
        answers = iter(["1.5.99", "1.5.100"])  # before, after the probes
        monkeypatch.setattr(ab, "query_version", lambda *a, **k: next(answers, "1.5.100"))
    assert world.run() == probe.EXIT_DIFFERS
    assert "adoption REFUSED" in capsys.readouterr().out
    assert world.record() == []
    assert json.loads(world.pins_path.read_text(encoding="utf-8")) == world.pins("old")


def test_a_changed_interpreter_pin_is_not_repaired_by_an_adoption(
    world: Adopt, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        ab,
        "measure_pins",
        lambda *a, **k: {
            **world.pins("now"),
            "interpreter": {"path": "I", "size": 1, "sha256": "c" * 64},
        },
    )
    assert world.run() == probe.EXIT_DIFFERS
    assert world.record() == []


def test_the_next_version_is_compared_with_the_tool_arguments_of_the_last_adoption(
    world: Adopt, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.run() == 0
    world.exe.write_bytes(b"agy-next-binary")
    world.installed = "1.5.100"
    world.base = tmp_path / "scratch2"
    changed = {**TOOLS_MEASURED, "write_file": [["Content", "Overwrite", "Path"]]}
    world.capture_summary = {**GOOD, "tools": changed}
    assert world.run() == probe.EXIT_DIFFERS
    assert "tool write_file arguments" in capsys.readouterr().out
    assert [e["version"] for e in world.record()] == ["1.5.99"]
    # shapes may vary between runs: the same argument names in other shapes are equal
    world.capture_summary = {
        **GOOD,
        "tools": {
            "read_file": [["EndLine", "Path", "StartLine"], ["Path"]],
            "write_file": [["Content", "Path"]],
        },
    }
    world.base = tmp_path / "scratch3"
    assert world.run() == 0
    assert [e["version"] for e in world.record()] == ["1.5.99", "1.5.100"]


# ---- the record: digest, shape, binary hash --------------------------------------------------------------------


def entry(version: str = "1.5.99", sha: str = "d" * 64) -> dict[str, Any]:
    return {
        "version": version,
        "agy_sha256": sha,
        "hook_extra": ROW,
        "tools": TOOLS_MEASURED,
        "evidence": {"capture/summary.json": "e" * 64},
        "adopted_at": "2026-12-03T09:00:00Z",
    }


def written(world: Adopt, **over: Any) -> Path:
    ab.write_adoption(world.cfg, world.root, world.ws, {**entry(), **over})
    return ab.adoption_path(world.cfg, world.root)


def rewrite(path: Path, edit: Any, redigest: bool = False) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    edit(data)
    if redigest:
        data["record_sha256"] = ab.adoption_digest(data["entries"])
    path.write_text(json.dumps(data), encoding="utf-8")


def test_a_hand_edited_record_is_refused(world: Adopt) -> None:
    path = written(world)
    rewrite(path, lambda d: d["entries"][0]["hook_extra"]["pre"].append("sneaky"))
    with pytest.raises(SystemExit, match="record_sha256 does not match"):
        ab.load_adoption(world.cfg, world.root, world.ws)


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d["entries"][0].update(version="x"),
        lambda d: d["entries"][0].update(agy_sha256="ABC"),
        lambda d: d["entries"][0].pop("tools"),
        lambda d: d["entries"][0].update(hook_extra={"pre": ["conversationId"], "post": []}),
        lambda d: d["entries"][0].update(evidence={"a": "short"}),
        lambda d: d["entries"].append(dict(d["entries"][0])),  # a version listed twice
        lambda d: d.update(schema=2),
        lambda d: d.update(extra=1),
    ],
)
def test_a_malformed_record_is_refused_even_with_a_matching_digest(world: Adopt, edit: Any) -> None:
    path = written(world)
    rewrite(path, edit, redigest=True)
    with pytest.raises(SystemExit):
        ab.load_adoption(world.cfg, world.root, world.ws)


def test_a_non_json_record_is_refused(world: Adopt) -> None:
    path = written(world)
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(SystemExit, match="not strict JSON"):
        ab.load_adoption(world.cfg, world.root, world.ws)


def test_an_absent_record_is_empty(world: Adopt) -> None:
    assert world.record() == []


def worker_of(world: Adopt) -> dict[str, Any]:
    return {"agy": {"workspace": str(world.ws), "exe": str(world.exe)}}


def test_adopted_config_carries_the_row_only_for_the_adopted_binary(
    world: Adopt, monkeypatch: pytest.MonkeyPatch
) -> None:
    written(world, agy_sha256="d" * 64)
    monkeypatch.setattr(ab, "pinned_agy", lambda *a, **k: {"agy": {"sha256": "d" * 64}})
    cfg = ab.adopted_config(world.cfg, world.root, worker_of(world), "1.5.99")
    assert cfg["tested_version"] == "1.5.99" and cfg["hook_input_extra"] == ROW
    assert (
        ab.adopted_config(world.cfg, world.root, worker_of(world), world.cfg["tested_version"])
        is world.cfg
    )
    with pytest.raises(SystemExit, match="1.5.98 is not adopted"):
        ab.adopted_config(world.cfg, world.root, worker_of(world), "1.5.98")
    # the binary behind the pins is another one than the adopted bytes
    monkeypatch.setattr(ab, "pinned_agy", lambda *a, **k: {"agy": {"sha256": "f" * 64}})
    with pytest.raises(SystemExit, match="adopted for another agy binary"):
        ab.adopted_config(world.cfg, world.root, worker_of(world), "1.5.99")


def test_the_guard_normalises_the_carried_row(tmp_path: Path) -> None:
    w = policy_world(tmp_path, "1.5.99", ROW)
    assert g.load_policy(w["policy_path"])["hook_input_extra"] == {
        "pre": frozenset(ROW["pre"]),
        "post": frozenset(ROW["post"]),
    }


@pytest.mark.parametrize("adopted", [True, False])
def test_prepare_turn_writes_the_carried_row_only_for_an_adopted_cfg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, adopted: bool
) -> None:
    """Real `prepare_turn` (the `World` of `test_cli_worker_agy.py`): the policy carries the adopted row, and the real
    guard loads it; the profile's own version writes no such key."""
    w = CW1.World(tmp_path, monkeypatch)
    cfg = {**w.cfg, "tested_version": "1.5.99", "hook_input_extra": ROW} if adopted else w.cfg
    prepared = CW1.ab.prepare_turn(
        w.entry, tmp_path / "jobs", 1, "brief", w.root, cfg, *CW1.TIMEOUT
    )
    try:
        policy = json.loads(prepared["policy_file"].read_text(encoding="utf-8"))
        assert ("hook_input_extra" in policy) is adopted
        if adopted:
            assert policy["agy_version"] == "1.5.99" and policy["hook_input_extra"] == ROW
        assert g.load_policy(prepared["policy_file"])
    finally:
        assert CW1.ab.finish_turn(prepared) == []


# ---- cli_worker: the gate before the turn ----------------------------------------------------------------------


def backend_double(installed: str | None, adopted: set[str]) -> types.SimpleNamespace:
    """TEST DOUBLE of the `agy_backend` calls `agy_version_gate` makes."""

    def check_version(exe: str, tested: str, *a: Any, **k: Any) -> None:
        if installed != tested:
            raise ab.VersionMismatch("mismatch", installed)

    def adopted_config(cfg: dict[str, Any], root: Path, worker: dict[str, Any], v: str) -> Any:
        if v == cfg["tested_version"]:
            return cfg
        if v not in adopted:
            raise SystemExit(f"agy version {v} is not adopted")
        return {**cfg, "tested_version": v, "hook_input_extra": ROW}

    return types.SimpleNamespace(
        VersionMismatch=ab.VersionMismatch,
        query_runner=lambda scratch: None,
        check_version=check_version,
        adopted_config=adopted_config,
    )


CFG = {"tested_version": "1.5.23", "version_timeout_seconds": 5, "adopt_timeout_seconds": 60}
WORKER = {"agy": {"exe": "agy", "workspace": "ws", "config_path": "cfg.json"}}


def gate(installed: str | None, adopted: set[str], adopt: Any) -> dict[str, Any]:
    return cw.agy_version_gate(backend_double(installed, adopted), CFG, WORKER, "w1", {}, adopt)


def test_the_profile_version_runs_unchanged_and_adopts_nothing() -> None:
    calls: list[str] = []
    assert gate("1.5.23", set(), lambda *a: calls.append("adopt")) is CFG
    assert calls == []


def test_an_already_adopted_version_runs_on_its_row_without_a_probe() -> None:
    calls: list[str] = []
    cfg = gate("1.5.99", {"1.5.99"}, lambda *a: calls.append("adopt"))
    assert (cfg["tested_version"], cfg["hook_input_extra"]) == ("1.5.99", ROW) and calls == []


def test_a_new_version_is_adopted_once_then_the_turn_runs() -> None:
    adopted: set[str] = set()

    def adopt(*a: Any) -> None:
        adopted.add("1.5.99")

    assert gate("1.5.99", adopted, adopt)["tested_version"] == "1.5.99"


def test_a_refused_adoption_refuses_the_turn() -> None:
    def adopt(*a: Any) -> None:
        raise SystemExit("agy version adoption refused (exit 4)")

    with pytest.raises(SystemExit, match="adoption refused"):
        gate("1.5.99", set(), adopt)


def test_an_adoption_that_adopts_nothing_still_refuses_the_turn() -> None:
    with pytest.raises(SystemExit, match="1.5.99 is not adopted"):
        gate("1.5.99", set(), lambda *a: None)


def test_a_failed_version_query_is_the_old_refusal_and_adopts_nothing() -> None:
    calls: list[str] = []
    with pytest.raises(
        SystemExit, match="mismatch"
    ):  # the double's refusal text, re-raised unchanged
        gate(None, set(), lambda *a: calls.append("adopt"))
    assert calls == []


class Done:
    def __init__(self, rc: int, out: str) -> None:
        self.returncode, self.stdout = rc, out


def test_run_adoption_runs_the_probe_contained_and_bounded(tmp_path: Path) -> None:
    seen: dict[str, Any] = {}

    def runner(argv: list[str], **kw: Any) -> Done:
        seen.update(argv=argv, **kw)
        return Done(0, "adopted agy 1.5.99")

    # T-AGYFAST: the probe step of `run_adoption` (the lock and refusal record: test_agy_fast.py)
    assert cw.probe_adoption(None, CFG, WORKER, "w1", runner) is None
    argv = seen["argv"]
    assert argv[1:4] == ["-B", "-I", str(TOOLS / "agy_probe.py")] and argv[4] == "adopt"
    assert (
        argv[argv.index("--workspace") + 1] == "ws"
        and argv[argv.index("--config") + 1] == "cfg.json"
    )
    assert Path(argv[argv.index("--dir") + 1]).parent == cw.ROOT / ".tmp" / "agy-adopt"
    assert seen["timeout"] == CFG["adopt_timeout_seconds"] and seen["cwd"] == str(cw.ROOT)


def test_run_adoption_refuses_on_exit_and_on_timeout() -> None:
    reason = cw.probe_adoption(
        None, CFG, WORKER, "w1", lambda argv, **kw: Done(4, "adoption REFUSED for agy 1.5.99")
    )
    assert reason == "refused (exit 4):\nadoption REFUSED for agy 1.5.99"

    def slow(argv: list[str], **kw: Any) -> Done:
        raise cw.subprocess.TimeoutExpired(argv, kw["timeout"])

    assert "timed out after 60 s" in str(cw.probe_adoption(None, CFG, WORKER, "w1", slow))

    def broken(argv: list[str], **kw: Any) -> Done:
        raise OSError("no such file")

    assert "probe failed to run (OSError" in str(cw.probe_adoption(None, CFG, WORKER, "w1", broken))


# ---- item (f): the bootstrap role list at the early admission --------------------------------------------------


@pytest.mark.parametrize(
    ("name", "role", "match"),
    [("w1", "agy-dev", "must start with"), ("mx1", "agy-review", "only roles")],
)
def test_the_early_bootstrap_admission_applies_the_profile_role_list(
    name: str, role: str, match: str
) -> None:
    import argparse

    a = argparse.Namespace(matrix_bootstrap=True, cmd="start", name=name, tests_file=None)
    start = {"role": role, "config_path": str(TOOLS / "agy_profiles.json")}
    with pytest.raises(SystemExit, match=match):
        cw.agy_gates(a, start)


# ---- the admission adopts a drifted agy pin before the pins are loaded -----------------------------------------


def _raise(text: str) -> Any:
    def fail(*a: Any, **k: Any) -> Any:
        raise SystemExit(text)

    return fail


@pytest.mark.parametrize(
    ("drift", "reached"),
    [(["agy"], "adoption run"), ([], "preflight reached")],
)
def test_a_drifted_agy_pin_is_adopted_before_preflight_loads_the_pins(
    monkeypatch: pytest.MonkeyPatch, drift: list[str], reached: str
) -> None:
    """Doubles: `pins_drift`, `run_adoption` and `preflight` only mark which comes first; `agy_gates` is real."""
    import argparse

    be = cw.sibling("agy_backend")
    monkeypatch.setattr(be, "pins_drift", lambda *a, **k: drift)
    monkeypatch.setattr(cw, "run_adoption", _raise("adoption run"))
    monkeypatch.setattr(be, "preflight", _raise("preflight reached"))
    a = argparse.Namespace(matrix_bootstrap=False, cmd="start", name="w1", tests_file=None)
    start = {
        "role": "agy-review",
        "workspace": str(TOOLS),
        "config_path": str(TOOLS / "agy_profiles.json"),
    }
    with pytest.raises(SystemExit, match=reached):
        cw.agy_gates(a, start)
