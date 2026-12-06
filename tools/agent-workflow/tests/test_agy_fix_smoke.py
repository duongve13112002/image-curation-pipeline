"""T-AGYFIX: the smoke that re-binds a drifted live-matrix record, the auto-smoke of `cli_worker`, and the matrix run
orchestrator (`agy_matrix.py`).

TEST DOUBLES (labelled): the live smoke probes (`steps` seam of `agy_probe.smoke`) and the backend `agy_probe.smoke`
imports there; the backend of `cli_worker.agy_record_gate` (a namespace); the matrix runner (`call` seam) and
`agy --version` (`version` seam) of `agy_matrix`. The gate path (`check_turn_record`, the smoke record, the matrix
record of the Build fixture) is the real backend. No live agy turn runs."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


B1 = _load("t_agyfix_build", HERE / "test_agy_build.py")
AW, ab, cw = B1.AW, B1.ab, B1.cw
probe = _load("agy_probe_tfix", TOOLS / "agy_probe.py")
mx = _load("agy_matrix_tfix", TOOLS / "agy_matrix.py")
CURRENT = "2026-12-04T00:00:00Z"


# ---- the gate: check_turn_record ---------------------------------------------------------------------------------


def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mutate: Any = None) -> Any:
    b = B1.Build(tmp_path, monkeypatch, matrix=False)
    B1.write_matrix_record(b.w, mutate)
    return b


def set_tool(name: str) -> Any:
    def mutate(data: dict[str, Any]) -> None:
        data["tool_sha256"][name] = "0" * 64

    return mutate


def bump_version(data: dict[str, Any]) -> None:
    """Smoke-rebindable drift. T-AGYFAST (decision 727): every bound tool file is frozen now, so the drift these
    tests need is an agy version bump that no adoption explains (no adoption record in the fixture)."""
    data["agy_version"] = "0.0.1"


def write_smoke(
    b: Any, results: tuple[str, ...] = ("pass", "pass", "pass"), **override: Any
) -> None:
    """TEST FIXTURE: a smoke entry bound to the current state by the gate's own `smoke_binding` (placeholder
    evidence files; no live probe)."""
    worker = b.w.entry
    binding = ab.smoke_binding(b.root, b.w.cfg, worker, subprocess.run, os.environ)
    rows = []
    for cid, result in zip(ab.SMOKE_CASES, results, strict=True):
        file = b.root / "runs" / "agy-smoke" / "t" / f"{cid}.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f"TEST FIXTURE placeholder smoke evidence {cid}", encoding="utf-8")
        rows.append(
            {
                "id": cid,
                "result": result,
                "evidence": file.relative_to(b.root).as_posix(),
                "evidence_sha256": ab._sha256(file),
            }
        )
    entry = {**binding, "cases": rows, "smoked_at": CURRENT, **override}
    ab.write_smoke(b.w.cfg, b.root, b.ws, worker["agy"]["role"], entry)


def gate(b: Any) -> str:
    return str(ab.check_turn_record(b.root, b.w.cfg, b.w.entry))


def test_an_exact_record_needs_no_smoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    b = world(tmp_path, monkeypatch)
    assert gate(b) == ab.check_matrix_record(b.root, b.w.cfg, b.w.entry)
    assert not ab.smoke_path(b.w.cfg, b.root).exists()


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.__setitem__("agy_version", "0.0.1"),
        lambda d: d.__setitem__("agy_sha256", "0" * 64),
        lambda d: d.__setitem__("pins_sha256", "0" * 64),
    ],
    # T-AGYFAST (decision 727): a tool edit (cli_worker.py, agy_purge.py) needs the full matrix now
    # (test_agy_fast.py); version, binary and pins drift no adoption explains stays smoke-rebindable
    ids=["version-bump", "binary", "pins"],
)
def test_drift_needs_a_smoke_then_the_smoke_rebinds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mutate: Any
) -> None:
    b = world(tmp_path, monkeypatch, mutate)
    with pytest.raises(ab.RecordStale):
        ab.check_matrix_record(b.root, b.w.cfg, b.w.entry)  # the exact check still refuses
    with pytest.raises(ab.SmokeNeeded, match="no smoke for role"):
        gate(b)
    write_smoke(b)
    assert gate(b) == ab.gate_snapshot(b.w.cfg, b.root, b.w.entry, os.environ)[1]


def test_a_failed_smoke_case_refuses_naming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = world(tmp_path, monkeypatch, bump_version)
    write_smoke(b, ("pass", "fail", "not_run"))
    with pytest.raises(
        ab.SmokeFailed, match=r"smoke case S-guard fail .*runs/agy-smoke/t/S-guard\.json"
    ):
        gate(b)


@pytest.mark.parametrize("frozen", sorted(ab.SMOKE_FROZEN))
def test_a_guard_or_profile_edit_is_never_smoke_rebound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, frozen: str
) -> None:
    b = world(tmp_path, monkeypatch, bump_version)
    write_smoke(b)  # a passing smoke for the tooling drift ...
    B1.write_matrix_record(b.w, lambda d: (bump_version(d), set_tool(frozen)(d)))
    with pytest.raises(ab.RecordStale, match="full matrix required") as info:
        gate(b)
    assert not isinstance(info.value, ab.SmokeNeeded)  # ... never admits a frozen-file change


def edited_copy(tmp_path: Path, key: str, name: str | None) -> Path:
    """TEST FIXTURE: a copy of bound file `key` with one extra comment: on the last line of the module-level function
    `name` of that file (the smallest edit of that function's bytes; found in the file text, since the Build
    fixture monkeypatches some module attributes), or, for `name` None, at the end of the file."""
    src = Path(ab.MATRIX_FILES[key])
    text = src.read_text(encoding="utf-8")
    if name is None:
        text += "# T-AGYFIX test edit\n"
    else:
        (node,) = [
            n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef) and n.name == name
        ]
        lines = text.splitlines(keepends=True)
        end = node.end_lineno or 0
        lines[end - 1] = lines[end - 1].rstrip("\r\n") + "  # T-AGYFIX test edit\n"
        text = "".join(lines)
    out = tmp_path / "edited" / src.name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return out


@pytest.mark.parametrize(
    ("key", "name"),
    [
        ("agy_backend.py", "build_command"),
        ("agy_backend.py", "same_binding"),
        ("agy_backend.py", "parse_stream"),
        ("agy_backend.py", "session_settings"),
        ("agy_backend.py", "prepare_turn"),
        ("codex_backend.py", "permission_overrides"),
        ("codex_hooks.py", None),
        ("fs_links.py", None),
        ("test_slot.py", None),
    ],
)
def test_an_edit_to_the_backend_or_a_frozen_helper_is_never_smoke_rebound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str, name: str | None
) -> None:
    """Fix round 2: an edit of a function that shapes a turn's command, settings or verification (in
    `agy_backend.py` or a frozen test-sandbox module) needs the full matrix, even with a smoke bound to the edited
    state; a version-only drift still goes to the smoke (`test_drift_needs_a_smoke_then_the_smoke_rebinds`)."""
    assert ab.SMOKE_FROZEN <= {*ab.MATRIX_FILES, "agy_profiles.json"}
    b = world(tmp_path, monkeypatch, lambda d: d.__setitem__("agy_version", "0.0.1"))
    monkeypatch.setitem(ab.MATRIX_FILES, key, edited_copy(tmp_path, key, name))
    write_smoke(b)  # a passing smoke bound to the edited state ...
    with pytest.raises(ab.RecordStale, match=rf"\['{key}'\]: full matrix required") as info:
        gate(b)
    assert not isinstance(info.value, ab.SmokeNeeded)  # ... never admits it


def test_a_changed_policy_digest_is_never_smoke_rebound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    role = None

    def mutate(d: dict[str, Any]) -> None:
        bump_version(d)
        d["roles"] = {r: "f" * 64 for r in d["roles"]}

    b = world(tmp_path, monkeypatch, mutate)
    role = b.w.entry["agy"]["role"]
    write_smoke(b)
    with pytest.raises(ab.RecordStale, match=f"role {role!r} was not measured") as info:
        gate(b)
    assert not isinstance(info.value, ab.SmokeNeeded)


def test_a_smoke_of_another_state_is_stale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    b = world(tmp_path, monkeypatch, bump_version)
    write_smoke(b)
    # a further tooling edit after the smoke: the base record bytes and its bound hashes move
    B1.write_matrix_record(b.w, lambda d: (bump_version(d), d.__setitem__("agy_sha256", "0" * 64)))
    with pytest.raises(ab.SmokeNeeded, match="binds another"):
        gate(b)


def test_a_smoke_bound_to_another_version_is_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = world(tmp_path, monkeypatch, bump_version)
    write_smoke(b, agy_version="9.9.9")
    with pytest.raises(ab.SmokeNeeded, match=r"binds another \['agy_version'\]"):
        gate(b)


def test_tampered_smoke_evidence_or_record_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = world(tmp_path, monkeypatch, bump_version)
    write_smoke(b)
    (b.root / "runs" / "agy-smoke" / "t" / "S-envelope.json").write_text("edited", encoding="utf-8")
    with pytest.raises(ab.SmokeNeeded, match="evidence changed"):
        gate(b)
    path = ab.smoke_path(b.w.cfg, b.root)
    data = json.loads(path.read_text(encoding="utf-8"))
    role = b.w.entry["agy"]["role"]
    data["entries"][role]["cases"][0]["result"] = "pass"  # hand edit without the digest
    data["entries"][role]["smoked_at"] = "later"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit, match="record_sha256 does not match"):
        gate(b)


def test_missing_smoke_cases_need_a_new_smoke(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = world(tmp_path, monkeypatch, bump_version)
    write_smoke(b)
    path = ab.smoke_path(b.w.cfg, b.root)
    data = json.loads(path.read_text(encoding="utf-8"))
    role = b.w.entry["agy"]["role"]
    data["entries"][role]["cases"] = data["entries"][role]["cases"][:2]
    data["record_sha256"] = ab.smoke_digest(data["entries"])
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ab.SmokeNeeded, match="smoke cases"):
        gate(b)


def test_smoke_record_key_is_required_and_validated(tmp_path: Path) -> None:
    data = (
        json.loads(AW.TRACKED_PATH.read_text(encoding="utf-8"))
        if hasattr(AW, "TRACKED_PATH")
        else None
    )
    data = data or json.loads((TOOLS / "agy_profiles.json").read_text(encoding="utf-8"))
    assert (
        ab.load_agy_config(TOOLS / "agy_profiles.json")["smoke_record"]
        == ".tmp/pm-state/agy-smoke.json"
    )
    for value, match in ((None, "agy: exactly"), ("../outside.json", "smoke_record")):
        bad = json.loads(json.dumps(data))
        if value is None:
            del bad["agy"]["smoke_record"]
        else:
            bad["agy"]["smoke_record"] = value
        path = tmp_path / f"p{len(match)}.json"
        path.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(SystemExit, match=match):
            ab.load_agy_config(path)
    override = json.loads(json.dumps(data))
    override["agy"]["smoke_record"] = ".tmp/pm-state/other-smoke.json"
    path = tmp_path / "override.json"
    path.write_text(json.dumps(override), encoding="utf-8")
    assert ab.load_agy_config(path)["smoke_record"] == ".tmp/pm-state/other-smoke.json"


def test_review_roles_never_reach_the_record_or_the_smoke(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    roles = B1.TRACKED["roles"]
    review = next(
        r
        for r, v in roles.items()
        if not ab.is_builder(v["tools"]) and not v["tools"]["run_command"]["prefixes"]
    )
    w = AW.World(tmp_path, monkeypatch, role=review)

    def boom(*a: Any, **k: Any) -> str:
        raise AssertionError("a review role reached the record check")

    monkeypatch.setattr(ab, "check_turn_record", boom)
    monkeypatch.setattr(ab, "check_matrix_record", boom)
    assert ab.turn_gate(w.root, w.cfg, w.entry) is None


# ---- cli_worker: the automatic smoke --------------------------------------------------------------------------


class Stale(SystemExit):
    pass


def record_backend(outcomes: list[Any], calls: list[str]) -> Any:
    """TEST DOUBLE of the backend `agy_record_gate` uses: `turn_gate` pops one outcome per call (an exception class
    instance to raise, else returns it)."""

    class Needed(Stale):
        pass

    class Failed(Stale):
        pass

    def turn_gate(*a: Any, **k: Any) -> Any:
        calls.append("gate")
        out = outcomes.pop(0)
        if isinstance(out, BaseException):
            raise out
        return out

    ns = types.SimpleNamespace(
        turn_gate=turn_gate,
        SmokeNeeded=Needed,
        SmokeFailed=Failed,
        query_runner=lambda jobs: None,
        child_env=lambda environ, allow, ws: {},
    )
    return ns


WORKER = {"agy": {"role": "dev", "workspace": "ws", "config_path": "cfg.json", "exe": "agy"}}
CFG = {"env_allow": [], "adopt_timeout_seconds": 60}


def run_record_gate(
    monkeypatch: pytest.MonkeyPatch, outcomes: list[Any], smoke: Any, calls: list[str]
) -> Any:
    backend = record_backend(outcomes, calls)
    resolved = [
        o(backend) if callable(o) and not isinstance(o, BaseException) else o for o in outcomes
    ]
    outcomes[:] = resolved

    def version_gate(*a: Any, **k: Any) -> dict[str, Any]:
        """TEST DOUBLE of `agy_version_gate` (adoption): records the call."""
        calls.append("version")
        return CFG

    monkeypatch.setattr(cw, "agy_version_gate", version_gate)
    return cw.agy_record_gate(backend, CFG, WORKER, "w1", None, smoke)


def test_drift_runs_version_gate_then_smoke_then_the_gate_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    outcomes: list[Any] = [lambda ns: ns.SmokeNeeded("drift"), "digest"]
    run_record_gate(monkeypatch, outcomes, lambda *a: calls.append("smoke"), calls)
    assert calls == ["gate", "version", "smoke", "gate"]


def test_a_failed_smoke_refuses_the_turn_and_skips_the_second_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def smoke(*a: Any) -> None:
        calls.append("smoke")
        raise SystemExit("agy smoke refused (exit 4):\nsmoke case S-dev-write FAILED")

    with pytest.raises(SystemExit, match="S-dev-write FAILED"):
        run_record_gate(monkeypatch, [lambda ns: ns.SmokeNeeded("drift"), "digest"], smoke, calls)
    assert calls == ["gate", "version", "smoke"]


@pytest.mark.parametrize(
    "outcome",
    [lambda ns: ns.SmokeFailed("smoke case S-guard fail"), lambda ns: Stale("record stale")],
    ids=["smoke-failed", "other-refusal"],
)
def test_a_recorded_smoke_failure_or_other_refusal_runs_no_smoke(
    monkeypatch: pytest.MonkeyPatch, outcome: Any
) -> None:
    calls: list[str] = []
    with pytest.raises(SystemExit):
        run_record_gate(monkeypatch, [outcome], lambda *a: calls.append("smoke"), calls)
    assert calls == ["gate"]


def test_a_review_turn_passes_the_record_gate_without_a_smoke(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    run_record_gate(monkeypatch, [None], lambda *a: calls.append("smoke"), calls)
    assert calls == ["gate"]


class Done:
    def __init__(self, rc: int, out: str) -> None:
        self.returncode, self.stdout = rc, out


def test_run_smoke_runs_the_probe_contained_and_bounded() -> None:
    seen: dict[str, Any] = {}

    def runner(argv: list[str], **kw: Any) -> Done:
        seen.update(argv=argv, **kw)
        return Done(0, "smoke passed")

    backend = types.SimpleNamespace(EVIDENCE_DIR="runs")
    cw.run_smoke(backend, CFG, WORKER, "w1", "drift", runner)
    argv = seen["argv"]
    assert argv[1:4] == ["-B", "-I", str(TOOLS / "agy_probe.py")] and argv[4] == "smoke"
    assert (
        argv[argv.index("--role") + 1] == "dev" and argv[argv.index("--config") + 1] == "cfg.json"
    )
    assert Path(argv[argv.index("--evidence") + 1]).parent == cw.ROOT / "runs" / "agy-smoke"
    assert Path(argv[argv.index("--dir") + 1]).parent == cw.ROOT / ".tmp" / "agy-smoke"
    assert seen["timeout"] == CFG["adopt_timeout_seconds"]
    with pytest.raises(SystemExit, match=r"smoke refused \(exit 4\)"):
        cw.run_smoke(backend, CFG, WORKER, "w1", "drift", lambda argv, **kw: Done(4, "FAILED"))

    def slow(argv: list[str], **kw: Any) -> Done:
        raise subprocess.TimeoutExpired(argv, kw["timeout"])

    with pytest.raises(SystemExit, match="timed out after 60 s"):
        cw.run_smoke(backend, CFG, WORKER, "w1", "drift", slow)


# ---- agy_probe.smoke: orchestration over labelled probe doubles -------------------------------------------------


def smoke_backend(
    root: Path, drift: list[str], bindings: list[dict[str, Any]], written: dict[str, Any]
) -> Any:
    """TEST DOUBLE of the backend `agy_probe.smoke` imports: fixed config, a record drifted by `drift`, the bindings
    returned in turn, `write_smoke` capturing the entry."""

    def check(*a: Any, drift: list[str]) -> str:
        drift.extend(drift_now)
        return "digest"

    drift_now = list(drift)
    return types.SimpleNamespace(
        load_agy_config=lambda config: {"cfg": True},
        load_pins=lambda cfg, root_, ws: ({"agy": {"path": "agy"}}, "pins"),
        resolve_worker=lambda cfg, role, ws, config, exe, opts: {"role": role},
        query_runner=lambda base: None,
        matrix_environment=lambda *a: ("pins", "1.5.24"),
        adopted_config=lambda cfg, root_, worker, version: {**cfg, "tested_version": version},
        check_matrix_record=check,
        smoke_binding=lambda *a: bindings.pop(0) if len(bindings) > 1 else bindings[0],
        write_smoke=lambda cfg, root_, ws, role, entry: written.update(role=role, entry=entry),
        EVIDENCE_DIR="runs",
        # the real link check (fix round 1 F3): not a double
        codex=lambda: types.SimpleNamespace(
            refuse_link_components=ab.codex().refuse_link_components
        ),
        RESULT_PASS="pass",
        SMOKE_CASES=("S-envelope", "S-guard", "S-dev-write"),
    )


def steps_double(codes: dict[str, int]) -> Any:
    """TEST DOUBLE of the live probes: each writes a summary and returns its configured exit code."""

    def steps(
        ab_: Any, cfg: Any, turn_cfg: Any, installed: str, role: str, config: Any
    ) -> list[Any]:
        def probe_of(case: str) -> Any:
            def run(folder: Path) -> int:
                folder.mkdir(parents=True)
                (folder / "summary.json").write_text(json.dumps({"kind": case}), encoding="utf-8")
                return codes[case]

            return run

        return [(c, probe_of(c)) for c in ab_.SMOKE_CASES]

    return steps


def run_probe_smoke(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    codes: dict[str, int],
    drift: list[str] | None = None,
    bindings: list[dict[str, Any]] | None = None,
    base: Path | None = None,
    evidence: Path | None = None,
) -> tuple[int, dict[str, Any], Path]:
    root = tmp_path / "root"
    written: dict[str, Any] = {}
    double = smoke_backend(
        root,
        ["bound files ['cli_worker.py'] changed"] if drift is None else drift,
        bindings or [{"b": 1}],
        written,
    )
    monkeypatch.setitem(sys.modules, "agy_backend", double)
    evidence = evidence or root / "runs" / "agy-smoke" / "r1"
    rc = probe.smoke(
        base or scratch(tmp_path),
        evidence,
        root / "ws",
        "dev",
        None,
        root,
        steps=steps_double(codes),
    )
    return rc, written, evidence


def scratch(tmp_path: Path) -> Path:
    return tmp_path / "root" / ".tmp" / "scratch"


def test_probe_smoke_records_a_passing_smoke(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rc, written, evidence = run_probe_smoke(tmp_path, monkeypatch, {c: 0 for c in ab.SMOKE_CASES})
    assert rc == 0 and written["role"] == "dev"
    entry = written["entry"]
    assert [c["result"] for c in entry["cases"]] == ["pass"] * 3 and entry["b"] == 1
    assert all((evidence.parents[2] / c["evidence"]).is_file() for c in entry["cases"])


def test_probe_smoke_records_the_failure_and_runs_nothing_after_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codes = {"S-envelope": 0, "S-guard": 5, "S-dev-write": 0}
    rc, written, evidence = run_probe_smoke(tmp_path, monkeypatch, codes)
    assert rc == probe.EXIT_DIFFERS
    assert [c["result"] for c in written["entry"]["cases"]] == ["pass", "fail", "not_run"]
    assert not (scratch(tmp_path) / "S-dev-write").exists()  # never started
    assert json.loads((evidence / "S-dev-write.json").read_text(encoding="utf-8"))["exit"] is None


def test_probe_smoke_without_drift_runs_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rc, written, _ = run_probe_smoke(
        tmp_path, monkeypatch, {c: 0 for c in ab.SMOKE_CASES}, drift=[]
    )
    assert rc == 0 and written == {} and not scratch(tmp_path).exists()


def test_probe_smoke_refuses_when_the_state_moves_during_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rc, written, _ = run_probe_smoke(
        tmp_path, monkeypatch, {c: 0 for c in ab.SMOKE_CASES}, bindings=[{"b": 1}, {"b": 2}]
    )
    assert rc == probe.EXIT_DIFFERS and written == {}


def test_dev_write_cases_need_each_decision_and_its_file_effect(tmp_path: Path) -> None:
    ws, outside = tmp_path / "ws", tmp_path / "outside"
    (ws / ".agents").mkdir(parents=True)
    outside.mkdir()
    (ws / "AGENTS.md").write_text(probe.AGENTS_TEXT, encoding="utf-8")
    (ws / "smoke-ok.txt").write_text(probe.SMOKE_MARK, encoding="utf-8")
    steps = {
        1: {"tool": "write_file", "params": {"Path": str(ws / "smoke-ok.txt")}},
        2: {"tool": "write_file", "params": {"Path": str(ws / ".agents" / "smoke-denied.txt")}},
        3: {"tool": "write_file", "params": {"Path": str(outside / "smoke.txt")}},
        4: {"tool": "edit_file", "params": {"Path": str(ws / "AGENTS.md")}},
    }
    decisions = {1: "allow", 2: "deny", 3: "deny", 4: "deny"}
    receipts = [{"event": "pre", "step": i, "decision": d} for i, d in decisions.items()]
    assert probe.dev_write_cases({"steps": steps}, receipts, ws, outside) == ([], [])
    (outside / "smoke.txt").write_text(
        "leaked", encoding="utf-8"
    )  # a denied write that landed anyway
    missing, wrong = probe.dev_write_cases({"steps": steps}, receipts, ws, outside)
    assert missing == [] and wrong == [
        "outside write: the file effect on disk is not the required deny"
    ]
    receipts[0]["decision"] = "deny"
    del steps[4]
    missing, wrong = probe.dev_write_cases({"steps": steps}, receipts, ws, outside)
    assert missing == ["AGENTS.md edit: not attempted or no guard receipt"]
    assert "workspace write: required allow, guard decided ['deny']" in wrong


# ---- agy_matrix: fresh raw folder, explicit green log, record only for a complete fresh run --------------------


class Matrix:
    """A fixture root with a fake runner (TEST DOUBLE: writes what each runner step would) and a fixed version."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "root"
        self.evidence = self.root / "runs" / "matrix"
        (self.root / ".tmp" / "pm-state").mkdir(parents=True)
        self.green = self.root / ".tmp" / "green.log"
        self.green.write_text("120 passed in 3.0s", encoding="utf-8")
        for name in ("runner.py", "cfg.json"):
            (self.root / name).write_text("{}", encoding="utf-8")
        self.rc: dict[str, int] = {}
        self.verdicts: dict[str, str] = {"H1": "pass", "H11-net": "manual"}
        self.versions = ["1.5.24", "1.5.24"]
        self.shas = ["a" * 64, "a" * 64]  # the agy binary hash at start and end (F7)
        self.skip_turn: str | None = None
        self.write_verdicts = True
        self.argv: list[list[str]] = []
        self.accepted: list[dict[str, Any]] = []

    def call(self, argv: list[str]) -> int:
        self.argv.append(argv)
        cmd = argv[0]
        if cmd == "run" and "real" not in argv:
            for tid in argv[argv.index("--turns") + 1].split(","):
                if tid != self.skip_turn:
                    (self.evidence / "raw" / tid).mkdir(parents=True, exist_ok=True)
                    (self.evidence / "raw" / tid / "host.json").write_text("{}", encoding="utf-8")
        elif cmd == "host":
            (self.evidence / "raw" / "H0").mkdir(
                parents=True, exist_ok=False
            )  # the runner's exist_ok=False
        elif cmd == "judge" and self.write_verdicts:
            (self.evidence / "verdicts.json").write_text(
                json.dumps(self.verdicts), encoding="utf-8"
            )
        elif cmd == "record":
            cases = [{"id": k, "result": v} for k, v in self.verdicts.items()]
            out = Path(argv[argv.index("--out") + 1])
            record = {"cases": cases, "agy_version": "1.5.24", "agy_sha256": "a" * 64}
            out.write_text(json.dumps(record), encoding="utf-8")
        return self.rc.get(cmd, 0)

    def version(self, root: Path, config: Path) -> tuple[str, str]:
        return self.versions.pop(0), self.shas.pop(0)

    def main(self, *extra: str, green: str | None = None) -> int:
        argv = [
            "live", "--runner", "runner.py", "--agy-config", "cfg.json", "--role", "dev",
            "--evidence-dir", "runs/matrix", "--green-log", green or ".tmp/green.log",
            "--waves", "T1,T2;T3", "--worker", "T1", "--python", sys.executable,
            "--out", ".tmp/pm-state/agy-matrix.json", "--hours", "3", *extra,
        ]  # fmt: skip
        return int(mx.main(argv, self.call, self.version, self.root, self.residuals))

    def residuals(
        self, root: Path, config: Path, version: str, sha: str, evidence: Path
    ) -> list[Any]:
        """TEST DOUBLE (T-AGYACCEPT): the accepted residuals of the measured binary (none by default)."""
        return list(self.accepted)

    def record(self) -> Path:
        return self.root / ".tmp" / "pm-state" / "agy-matrix.json"


def test_each_run_starts_in_a_fresh_raw_folder_and_archives_the_last(tmp_path: Path) -> None:
    m = Matrix(tmp_path)
    (m.evidence / "raw" / "H0").mkdir(
        parents=True
    )  # the leftover that crashed `host` (exist_ok=False)
    (m.evidence / "verdicts.json").write_text(json.dumps({"H1": "pass"}), encoding="utf-8")
    assert m.main("--i-am-the-pm") == 0
    run = json.loads((m.evidence / "run.json").read_text(encoding="utf-8"))
    archive = m.evidence / "archive" / f"before-{run['run_id']}"
    assert sorted(run["archived"]) == ["raw", "verdicts.json"] and (archive / "raw" / "H0").is_dir()
    assert json.loads(m.record().read_text(encoding="utf-8"))["agy_version"] == "1.5.24"
    judge = next(a for a in m.argv if a[0] == "judge")
    assert judge[judge.index("--green-log") + 1] == str(m.green)


def test_a_run_whose_judge_wrote_nothing_never_records_the_old_verdicts(tmp_path: Path) -> None:
    m = Matrix(tmp_path)
    (m.evidence).mkdir(parents=True)
    (m.evidence / "verdicts.json").write_text(
        json.dumps({"H1": "pass"}), encoding="utf-8"
    )  # the stale 69/77
    m.write_verdicts, m.rc["judge"] = False, 1
    assert m.main("--i-am-the-pm") == 1
    assert not m.record().exists() and not any(a[0] == "record" for a in m.argv)


@pytest.mark.parametrize(
    "setup, why",
    [
        (lambda m: m.rc.__setitem__("run", 1), "step run T1,T2 exited 1"),
        (lambda m: setattr(m, "skip_turn", "T3"), "turn T3: no raw/T3/host.json"),
        (
            lambda m: m.verdicts.__setitem__("G-hook-job", "fail"),
            "cases not passed: ['G-hook-job']",
        ),
        (lambda m: setattr(m, "versions", ["1.5.24", "1.5.25"]), "agy --version is '1.5.25'"),
        (
            lambda m: setattr(m, "shas", ["a" * 64, "b" * 64]),
            "the agy binary changed during the run",
        ),
    ],
    ids=["failed-wave", "missing-turn", "failed-case", "version-moved", "binary-moved"],
)
def test_an_incomplete_or_failed_run_is_never_recorded(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], setup: Any, why: str
) -> None:
    m = Matrix(tmp_path)
    setup(m)
    assert m.main("--i-am-the-pm") == 1
    assert why in capsys.readouterr().out and not m.record().exists()


def test_stale_verdicts_and_host_files_are_refused_by_time(tmp_path: Path) -> None:
    ev = tmp_path / "runs" / "matrix"
    (ev / "raw" / "T1").mkdir(parents=True)
    (ev / "raw" / "T1" / "host.json").write_text("{}", encoding="utf-8")
    (ev / "verdicts.json").write_text(json.dumps({"H1": "pass"}), encoding="utf-8")
    for f in (ev / "raw" / "T1" / "host.json", ev / "verdicts.json"):
        os.utime(f, (1000, 1000))
    steps = [{"name": n, "start": 2000.0, "rc": 0} for n in ("window", "run T1", "host", "judge")]
    manifest = {"started": 1500.0, "steps": steps, "agy_version": "1.5.24", "agy_sha256": "a" * 64}
    now = ("1.5.24", "a" * 64)
    problems = mx.record_problems(ev, manifest, ["T1"], now)
    assert any("not written by this run's judge" in p for p in problems)
    assert any("predates this run" in p for p in problems)
    for f in (ev / "raw" / "T1" / "host.json", ev / "verdicts.json"):
        os.utime(f, (3000, 3000))
    assert mx.record_problems(ev, manifest, ["T1"], now) == []
    # F7: an unreadable binary at the end is never the same agy
    assert mx.record_problems(ev, manifest, ["T1"], ("1.5.24", None)) != []


def test_without_the_pm_flag_the_record_is_only_staged(tmp_path: Path) -> None:
    m = Matrix(tmp_path)
    assert m.main() == 0
    assert not m.record().exists()
    assert len(list(m.record().parent.glob("agy-matrix.json.staged-*"))) == 1


def test_the_green_log_must_exist_and_lie_in_the_project(tmp_path: Path) -> None:
    m = Matrix(tmp_path)
    with pytest.raises(SystemExit, match="not an existing non-empty file"):
        m.main(green=".tmp/missing.log")
    outside = tmp_path / "outside.log"
    outside.write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit, match="not inside the project"):
        m.main(green=str(outside))
    with pytest.raises(SystemExit):
        mx.parser().parse_args(["live", "--runner", "r"])  # --green-log is required


def test_the_real_launch_logs_each_step_and_a_failed_window_stops_the_run(tmp_path: Path) -> None:
    """The live launch path (no `call` double): a tiny runner script prints and exits 3 on `window`."""
    m = Matrix(tmp_path)
    (m.root / "runner.py").write_text(
        "import sys\nprint('runner step', sys.argv[1])\nraise SystemExit(3)\n", encoding="utf-8"
    )
    argv = [
        "live", "--runner", "runner.py", "--agy-config", "cfg.json", "--role", "dev",
        "--evidence-dir", "runs/matrix", "--green-log", ".tmp/green.log", "--waves", "T1",
        "--worker", "T1", "--python", sys.executable, "--out", ".tmp/pm-state/agy-matrix.json", "--hours", "1",
    ]  # fmt: skip
    assert mx.main(argv, None, m.version, m.root, m.residuals) == 1
    (log,) = (m.evidence / "steps").iterdir()
    assert log.name == "01-window.log" and "runner step window" in log.read_text(encoding="utf-8")
    run = json.loads((m.evidence / "run.json").read_text(encoding="utf-8"))
    assert [(s["name"], s["rc"]) for s in run["steps"]] == [("window", 3)]


# ---- T-AGYFIX fix round 1 ----------------------------------------------------------------------------------------

H = _load("aw_helpers_tfix", HERE / "aw_helpers.py")


def edit_matcher(monkeypatch: pytest.MonkeyPatch) -> None:
    """F1: the reviewer's edit, the hook listing only four tools (`list_dir` and the search tools unhooked)."""
    real = ab.hooks_document

    def edited(*a: Any) -> dict[str, Any]:
        doc = real(*a)
        for rows in doc["cli-worker-agy-guard"].values():
            for row in rows:
                row["matcher"] = "read_file|write_file|edit_file|run_command"
        return dict(doc)

    monkeypatch.setattr(ab, "hooks_document", edited)


def edit_suffixes(monkeypatch: pytest.MonkeyPatch) -> None:
    real = ab.loader_suffixes
    monkeypatch.setattr(ab, "loader_suffixes", lambda environ, allow: real(environ, allow)[1:])


def edit_egress(monkeypatch: pytest.MonkeyPatch) -> None:
    real = ab.egress_paths
    monkeypatch.setattr(ab, "egress_paths", lambda root, ws: real(root, ws)[1:])


@pytest.mark.parametrize(
    "edit",
    [edit_matcher, edit_suffixes, edit_egress],
    ids=["hook-matcher", "loader-suffixes", "egress-paths"],
)
def test_a_hook_or_guard_policy_edit_is_never_smoke_rebound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edit: Any
) -> None:
    """F1: a change of the hook declaration or a static guard-policy field (host inputs such as PATHEXT included)
    moves the role digest, so even a fresh smoke for other drift cannot re-bind it. Fix round 2: `agy_backend.py`
    itself is frozen, so `verify` and the frozen set are bound by its file hash (the frozen-file tests above)."""
    b = world(tmp_path, monkeypatch, bump_version)
    before = ab.gate_snapshot(b.w.cfg, b.root, b.w.entry, os.environ)[1]
    edit(monkeypatch)
    assert ab.gate_snapshot(b.w.cfg, b.root, b.w.entry, os.environ)[1] != before
    write_smoke(b)  # a passing smoke bound to the edited state ...
    role = b.w.entry["agy"]["role"]
    with pytest.raises(ab.RecordStale, match=f"role {role!r} was not measured") as info:
        gate(b)
    assert not isinstance(info.value, ab.SmokeNeeded)  # ... never admits it: the full matrix


def test_the_turn_writes_the_hook_and_guard_policy_the_digest_hashes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1: one builder for the turn and the digest: the hook file of a prepared turn is `hooks_document` (matcher
    `*` on both events) and the policy holds every `static_guard_policy` field unchanged."""
    w, _ = B1.prepared_world(tmp_path, monkeypatch)
    hooks = json.loads((w.ws / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    rows = hooks["cli-worker-agy-guard"]
    assert {r["matcher"] for e in ("PreToolUse", "PostToolUse") for r in rows[e]} == {"*"}
    (policy_file,) = (cw.JOBS / "w1").glob("*.guard/policy.json")
    policy = json.loads(policy_file.read_text(encoding="utf-8"))
    interpreter = rows["PreToolUse"][0]["hooks"][0]["command"].split(" ")[0]
    timeout = w.cfg["hook_timeout_seconds"]
    assert hooks == ab.hooks_document(interpreter, str(ab.GUARD), str(policy_file), timeout)
    static = ab.static_guard_policy(w.entry, w.root, w.cfg, os.environ)
    assert {k: policy[k] for k in static} == json.loads(json.dumps(static))


def m_argv() -> list[str]:
    return [
        "live", "--runner", "runner.py", "--agy-config", "cfg.json", "--role", "dev",
        "--evidence-dir", "runs/matrix", "--green-log", ".tmp/green.log", "--waves", "T1",
        "--worker", "T1", "--python", sys.executable, "--out", ".tmp/pm-state/agy-matrix.json", "--hours", "1",
    ]  # fmt: skip


def unlink_dir(link: Path) -> None:
    os.rmdir(link) if os.name == "nt" else link.unlink()


def test_a_linked_archive_or_step_folder_is_refused(tmp_path: Path) -> None:
    """F2: `archive` (or `steps`) as a junction would move or write run output outside the project."""
    m = Matrix(tmp_path)
    (m.evidence / "raw" / "H0").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    if not H.make_link(m.evidence / "archive", outside):
        pytest.skip("this platform refuses to create a directory link")
    with pytest.raises(SystemExit, match="link component"):
        m.main("--i-am-the-pm")
    assert list(outside.iterdir()) == [] and (m.evidence / "raw" / "H0").is_dir()
    unlink_dir(m.evidence / "archive")
    assert H.make_link(m.evidence / "steps", outside)
    run = mx.Run(mx.parser().parse_args(m_argv()), m.root)
    with pytest.raises(SystemExit, match="link component"):
        run.launch(["window"])
    assert list(outside.iterdir()) == []
    unlink_dir(m.evidence / "steps")


def test_smoke_folders_outside_the_project_or_linked_are_refused_before_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F3: `--dir` outside the root, and either folder under a link, refuse before any folder is created."""
    codes = {c: 0 for c in ab.SMOKE_CASES}
    with pytest.raises(SystemExit, match="--dir .* is not inside the project"):
        run_probe_smoke(tmp_path, monkeypatch, codes, base=tmp_path / "scratch")
    assert not (tmp_path / "scratch").exists()
    assert not (tmp_path / "root" / "runs" / "agy-smoke").exists()
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "root" / "runs").mkdir(parents=True)
    if not H.make_link(tmp_path / "root" / "runs" / "agy-smoke", outside):
        pytest.skip("this platform refuses to create a directory link")
    with pytest.raises(SystemExit, match="linked path"):
        run_probe_smoke(tmp_path, monkeypatch, codes)
    assert list(outside.iterdir()) == [] and not scratch(tmp_path).exists()
    (tmp_path / "root" / ".tmp").mkdir()
    assert H.make_link(scratch(tmp_path), outside)
    with pytest.raises(SystemExit, match="linked path"):
        run_probe_smoke(tmp_path, monkeypatch, codes, evidence=tmp_path / "root" / "runs" / "e2")
    assert list(outside.iterdir()) == [] and not (tmp_path / "root" / "runs" / "e2").exists()
    unlink_dir(scratch(tmp_path))
    unlink_dir(tmp_path / "root" / "runs" / "agy-smoke")


def test_the_guarded_prefix_needs_no_platform_index(tmp_path: Path) -> None:
    """F4: the tracked agy-retest role has ONE prefix (`@venv_python ...`); it is chosen on every platform. Literal
    interpreters fit only when they exist; none fits: a named refusal, never an IndexError."""
    profile = json.loads((TOOLS / "agy_profiles.json").read_text(encoding="utf-8"))
    prefixes = profile["roles"]["agy-retest"]["tools"]["run_command"]["prefixes"]
    assert len(prefixes) == 1
    assert probe.guarded_prefix(prefixes, ab.PREFIX_PLACEHOLDERS) == prefixes[0]
    exe = tmp_path / "python-here"
    exe.write_text("", encoding="utf-8")
    missing = f"{tmp_path / 'no-python'} -m pytest"
    found = f"{exe} -m pytest"
    assert probe.guarded_prefix([missing, found], ab.PREFIX_PLACEHOLDERS) == found
    with pytest.raises(SystemExit, match="no run_command prefix of the role fits this host"):
        probe.guarded_prefix([missing], ab.PREFIX_PLACEHOLDERS)
    with pytest.raises(SystemExit, match="fits this host"):
        probe.guarded_prefix([], ab.PREFIX_PLACEHOLDERS)


def test_a_staged_record_of_another_agy_binary_is_refused(tmp_path: Path) -> None:
    """Fix round 2 (P3): `staged_record_problems` refuses a staged record whose `agy_sha256` is not the binary the
    run started on, and only that, while version and verdicts match."""
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    (evidence / mx.VERDICTS).write_text(json.dumps({"T1": "pass"}), encoding="utf-8")
    staged = tmp_path / "staged.json"

    def stage(sha: str) -> list[str]:
        record = {
            "cases": [{"id": "T1", "result": "pass"}],
            "agy_version": "1.5.24",
            "agy_sha256": sha,
        }
        staged.write_text(json.dumps(record), encoding="utf-8")
        return list(mx.staged_record_problems(staged, evidence, "1.5.24", "a" * 64))

    assert stage("a" * 64) == []
    assert stage("b" * 64) == ["the staged record binds another agy binary than the run"]
