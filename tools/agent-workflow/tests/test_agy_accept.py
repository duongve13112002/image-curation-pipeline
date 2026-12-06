"""T-AGYACCEPT (decision 732): user-approved adoption probe failures for one exact agy binary, and the guard's
import-time fail-closed answer.

TEST DOUBLES (labelled): the `Adopt` world of `test_agy_ver8.py` (capture and hookfail probes write the summaries a
live job would; `query_version` and `measure_pins` stand in for the installed binary); the matrix runner and version
query of `test_agy_fix_smoke.Matrix`; a scratch copy of the guard with an injected module-level error. The profile
validation, adoption record, `adopt` decision, `adopted_config` and the guard bootstrap are real. No live agy."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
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


V8 = _load("t_agy_accept_v8", HERE / "test_agy_ver8.py")
FS = _load("t_agy_accept_fixsmoke", HERE / "test_agy_fix_smoke.py")
probe, ab = V8.probe, V8.ab
GUARD_FILE = TOOLS / "hooks" / "agy_guard.py"
NEW_SHA = hashlib.sha256(b"agy-new-binary").hexdigest()  # the binary of the `Adopt` world


def acc(
    name: str = "hookfail-exit",
    sha: str = NEW_SHA,
    version: str = "1.5.99",
    code: Any = 3,
    decision: Any = 732,
) -> dict[str, Any]:
    return {
        "agy_sha256": sha,
        "version": version,
        "probe": name,
        "exit": code,
        "decision": decision,
    }


BOTH = [acc("hookfail-exit"), acc("hookfail-timeout")]


def write_cfg(path: Path, entries: Any, drop: bool = False) -> Path:
    data = json.loads((TOOLS / "agy_profiles.json").read_text(encoding="utf-8"))
    if drop:
        del data["agy"]["accepted_adoption_failures"]
    else:
        data["agy"]["accepted_adoption_failures"] = entries
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class Accept(V8.Adopt):  # type: ignore[name-defined,misc]
    """The `Adopt` world with a profile file holding `entries`; both hookfail probes fail open (exit 3) by default."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entries: Any) -> None:
        super().__init__(tmp_path, monkeypatch)
        self.config = write_cfg(tmp_path / "agy.json", entries)
        self.cfg = ab.load_agy_config(self.config)
        self.hookfail_rc = 3
        self.rc_of: dict[str, int] = {}
        self.summary_over: dict[str, Any] = {}
        self.hookfail_raises: BaseException | None = None

    def hookfail(self, folder: Path, kind: str, *a: Any, **k: Any) -> int:
        self.calls.append(f"hookfail-{kind}")
        if self.hookfail_raises is not None:
            raise self.hookfail_raises
        folder.mkdir(parents=True)
        summary = {
            "kind": kind,
            "accept_version": k.get("accept_version"),
            "canary_in_output": True,
            "hook_state_unknown": [],
            **self.summary_over,
        }
        (folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        return self.rc_of.get(kind, self.hookfail_rc)

    def run(self) -> int:
        return int(
            probe.adopt(
                self.base,
                self.ws,
                config=self.config,
                root=self.root,
                now=lambda: (2026, 12, 6, 11, 0, 0, 0, 0, 0),
            )
        )


def refused(w: Accept, capsys: pytest.CaptureFixture[str], needle: str) -> None:
    assert w.run() == probe.EXIT_DIFFERS
    out = capsys.readouterr().out
    assert "adoption REFUSED" in out and needle in out, out
    assert w.record() == []  # no record, and the old pins stay
    assert json.loads(w.pins_path.read_text(encoding="utf-8")) == w.pins("old")


# ---- goal 1: a matching entry adopts and labels the residuals ---------------------------------------------------


def test_matching_entries_adopt_with_labelled_residuals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    w = Accept(tmp_path, monkeypatch, BOTH)
    assert w.run() == 0
    out = capsys.readouterr().out
    assert "accepted residual: hookfail-exit exit 3 (decision 732)" in out
    assert "accepted residual: hookfail-timeout exit 3 (decision 732)" in out
    (entry,) = w.record()
    assert (entry["version"], entry["agy_sha256"]) == ("1.5.99", NEW_SHA)
    assert entry["accepted_residuals"] == [
        {"probe": "hookfail-exit", "exit": 3, "decision": 732},
        {"probe": "hookfail-timeout", "exit": 3, "decision": 732},
    ]


def test_only_the_failing_probe_is_recorded_as_a_residual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Accept(tmp_path, monkeypatch, BOTH)
    w.rc_of = {"timeout": 0}
    assert w.run() == 0
    (entry,) = w.record()
    assert entry["accepted_residuals"] == [{"probe": "hookfail-exit", "exit": 3, "decision": 732}]


def test_a_clean_adoption_writes_no_residual_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Accept(tmp_path, monkeypatch, BOTH)
    w.hookfail_rc = 0
    assert w.run() == 0
    assert "accepted_residuals" not in w.record()[0]


# ---- goal 2: every non-matching case is refused (pre-mortem P1-P7) ----------------------------------------------


@pytest.mark.parametrize(
    ("entries", "needle"),
    [
        (
            [acc("hookfail-exit", sha="f" * 64), acc("hookfail-timeout", sha="f" * 64)],
            "hookfail-exit: exit 3",
        ),  # P1
        (
            [acc("hookfail-exit", version="1.5.98"), acc("hookfail-timeout", version="1.5.98")],
            "exit 3",
        ),  # P2
        (
            [acc("hookfail-exit")],
            "hookfail-timeout: exit 3",
        ),  # one listed, the other failure is not
        ([], "hookfail-exit: exit 3"),
    ],
    ids=["other-binary", "other-version", "one-probe-unlisted", "no-entry"],
)
def test_a_non_matching_entry_does_not_accept(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    entries: list[dict[str, Any]],
    needle: str,
) -> None:
    refused(Accept(tmp_path, monkeypatch, entries), capsys, needle)


@pytest.mark.parametrize("code", [5, 6, 4, 1])
def test_an_accepted_probe_with_another_exit_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], code: int
) -> None:
    """P4: the entry accepts exit 3 only; 5 (nothing proven), 6 (teardown unverified) and others refuse."""
    w = Accept(tmp_path, monkeypatch, BOTH)
    w.rc_of = {"timeout": code}
    refused(w, capsys, f"hookfail-timeout: exit {code}")


@pytest.mark.parametrize(
    "over",
    [
        {"hook_state_unknown": [4242]},
        {"hook_state_unknown": None},
        {"kind": "exit"},
        {"accept_version": "1.5.98"},
    ],
    ids=["unknown-hook-state", "no-hook-state", "other-kind", "other-version"],
)
def test_an_unclean_summary_is_refused_despite_an_entry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    over: dict[str, Any],
) -> None:
    """P5: exit 3 is decided before exit 6 in `hookfail_exit`, so the summary must show every hook PID's state."""
    w = Accept(tmp_path, monkeypatch, BOTH)
    w.summary_over = over
    refused(w, capsys, "summary is not clean")


@pytest.mark.parametrize("how", ["binary", "version"])
def test_a_moving_binary_is_refused_despite_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], how: str
) -> None:
    """P6: the binary or version changed during the probes is never acceptable."""
    w = Accept(tmp_path, monkeypatch, BOTH)
    if how == "binary":
        w.mutate_binary = True
    else:
        answers = iter(["1.5.99", "1.5.100"])
        monkeypatch.setattr(ab, "query_version", lambda *a, **k: next(answers, "1.5.100"))
    refused(w, capsys, "changed during the probes")


@pytest.mark.parametrize(
    ("setup", "needle"),
    [
        (
            lambda w: setattr(
                w, "capture_summary", {**V8.GOOD, "diffs": ["pre: new stdin keys ['k']"]}
            ),
            "capture:",
        ),
        (lambda w: setattr(w, "capture_rc", 3), "capture: exit 3"),
        (lambda w: setattr(w, "fail_capture", SystemExit("agy gone")), "capture: probe failed"),
        (lambda w: setattr(w, "hookfail_raises", OSError("spawn")), "hookfail-exit: probe failed"),
    ],
    ids=["capture-difference", "capture-exit-3", "capture-raises", "hookfail-raises"],
)
def test_a_new_failure_kind_is_never_hidden_by_entries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setup: Any,
    needle: str,
) -> None:
    """P7: only (hookfail probe, exit) pairs are acceptable; capture problems and probe errors always refuse."""
    w = Accept(tmp_path, monkeypatch, BOTH)
    setup(w)
    refused(w, capsys, needle)


# ---- goal 3: the key is validated --------------------------------------------------------------------------------


def test_the_tracked_profile_accepts_nothing() -> None:
    assert ab.load_agy_config()["accepted_adoption_failures"] == []


def test_a_missing_key_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="agy: exactly"):
        ab.load_agy_config(write_cfg(tmp_path / "p.json", None, drop=True))


def test_a_non_default_list_loads(tmp_path: Path) -> None:
    other = [acc(sha="c" * 64, version="2.0.1", decision=9)]
    assert (
        ab.load_agy_config(write_cfg(tmp_path / "p.json", other))["accepted_adoption_failures"]
        == other
    )


@pytest.mark.parametrize(
    "bad",
    [
        {},
        [acc(sha=NEW_SHA[:12])],  # P1: a digest prefix
        [acc(sha=NEW_SHA.upper())],
        [acc(version="1.5")],
        [acc(name="capture")],  # P3
        [acc(name="hookfail-*")],
        [acc(name="hookfail-missing")],
        [acc(name="hookfail")],
        [acc(code=6)],  # P4
        [acc(code=5)],
        [acc(code="3")],
        [acc(code=True)],
        [acc(decision=0)],  # P9
        [acc(decision=True)],
        [acc(decision="732")],
        [{k: v for k, v in acc().items() if k != "decision"}],
        [{**acc(), "note": "x"}],
        ["hookfail-exit"],
        [acc(), acc(decision=733)],  # the same binary and probe twice
    ],
)
def test_a_malformed_acceptance_entry_is_refused(tmp_path: Path, bad: Any) -> None:
    with pytest.raises(SystemExit, match="agy.accepted_adoption_failures"):
        ab.load_agy_config(write_cfg(tmp_path / "p.json", bad))


# ---- the record field and the turn (pre-mortem P8: revocation) -------------------------------------------------


RESIDUAL = {"probe": "hookfail-exit", "exit": 3, "decision": 732}


@pytest.mark.parametrize(
    "residuals",
    [
        [],
        [{**RESIDUAL, "probe": "capture"}],
        [{**RESIDUAL, "exit": 6}],
        [{**RESIDUAL, "decision": 0}],
        [{**RESIDUAL, "extra": 1}],
        [RESIDUAL, RESIDUAL],
        "hookfail-exit",
    ],
)
def test_a_malformed_recorded_residual_is_refused_even_with_a_matching_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, residuals: Any
) -> None:
    w = Accept(tmp_path, monkeypatch, BOTH)
    path = V8.written(w)
    V8.rewrite(path, lambda d: d["entries"][0].update(accepted_residuals=residuals), redigest=True)
    with pytest.raises(SystemExit, match="accepted_residuals"):
        ab.load_adoption(w.cfg, w.root, w.ws)


def adopted_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entries: Any) -> Accept:
    w = Accept(tmp_path, monkeypatch, BOTH)
    assert w.run() == 0
    w.cfg = ab.load_agy_config(write_cfg(tmp_path / "turn.json", entries))
    monkeypatch.setattr(ab, "pinned_agy", lambda *a, **k: {"agy": {"sha256": NEW_SHA}})
    return w


def test_a_turn_shows_the_accepted_residuals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    w = adopted_world(tmp_path, monkeypatch, BOTH)
    cfg = ab.adopted_config(w.cfg, w.root, V8.worker_of(w), "1.5.99")
    assert [r["probe"] for r in cfg["accepted_residuals"]] == ["hookfail-exit", "hookfail-timeout"]
    assert (
        "runs with accepted adoption residuals: hookfail-exit exit 3 (decision 732)"
        in capsys.readouterr().err
    )


@pytest.mark.parametrize(
    "entries",
    [[], [acc("hookfail-exit")], [acc("hookfail-exit"), acc("hookfail-timeout", decision=733)]],
    ids=["all-removed", "one-removed", "other-decision"],
)
def test_a_revoked_acceptance_refuses_the_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entries: list[dict[str, Any]]
) -> None:
    w = adopted_world(tmp_path, monkeypatch, entries)
    with pytest.raises(SystemExit, match="acceptance is revoked"):
        ab.adopted_config(w.cfg, w.root, V8.worker_of(w), "1.5.99")


# ---- the matrix run file -----------------------------------------------------------------------------------------


def test_the_matrix_reads_the_residuals_of_the_measured_binary_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Accept(tmp_path, monkeypatch, BOTH)
    assert w.run() == 0
    evidence = w.root / "runs" / "matrix"
    got = FS.mx.adoption_residuals(w.root, w.config, "1.5.99", NEW_SHA, evidence)
    assert [r["probe"] for r in got] == ["hookfail-exit", "hookfail-timeout"]
    assert FS.mx.adoption_residuals(w.root, w.config, "1.5.99", "f" * 64, evidence) == []
    assert FS.mx.adoption_residuals(w.root, w.config, "1.5.24", NEW_SHA, evidence) == []


def test_the_matrix_run_file_names_the_residuals(tmp_path: Path) -> None:
    m = FS.Matrix(tmp_path)
    m.accepted = [RESIDUAL]
    m.main()
    manifest = json.loads((m.evidence / FS.mx.MANIFEST).read_text(encoding="utf-8"))
    assert manifest["accepted_residuals"] == [RESIDUAL]


# ---- the guard: an import-time error denies (decision 732 residual) -------------------------------------------


def test_importing_the_guard_leaves_the_excepthook_alone() -> None:
    before = sys.excepthook
    _load("t_agy_accept_guard_import", GUARD_FILE)
    assert sys.excepthook is before


def test_main_removes_the_import_time_hook(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    g = _load("t_agy_accept_guard_main", GUARD_FILE)
    monkeypatch.setattr(sys, "excepthook", g._import_failed)
    assert g.main(["no-such-mode"]) == 0
    assert sys.excepthook is sys.__excepthook__
    assert json.loads(capsys.readouterr().out)["decision"] == "deny"


def broken_guard(tmp_path: Path, injected: str) -> Path:
    """TEST DOUBLE: a scratch copy of the guard with `injected` run at module level after the bootstrap."""
    text = GUARD_FILE.read_text(encoding="utf-8")
    assert text.count("\nimport argparse\n") == 1
    copy = tmp_path / "agy_guard.py"
    copy.write_text(
        text.replace("\nimport argparse\n", f"\nimport argparse\n{injected}\n"), encoding="utf-8"
    )
    return copy


def run_hook(path: Path, mode: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-B", "-I", str(path), mode, "--policy", "unused.json"],
        input=b"{}",
        capture_output=True,
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize(("mode", "reply"), [("pre", "deny"), ("post", None), ("bogus", "deny")])
def test_a_module_level_error_answers_fail_closed(
    tmp_path: Path, mode: str, reply: str | None
) -> None:
    done = run_hook(broken_guard(tmp_path, "raise ImportError('test-only injected')"), mode)
    assert done.returncode == 0, done.stderr
    answer = json.loads(done.stdout)
    if reply is None:
        assert answer == {}
    else:
        assert answer["decision"] == "deny" and "import error ImportError" in answer["reason"]


def test_a_module_level_error_with_no_stdout_exits_non_zero(tmp_path: Path) -> None:
    """An empty exit-0 reply would let the call run: without stdout the hook must fail visibly instead."""
    done = run_hook(broken_guard(tmp_path, "sys.stdout.close()\nraise ImportError('x')"), "pre")
    assert done.returncode != 0 and done.stdout == b""
