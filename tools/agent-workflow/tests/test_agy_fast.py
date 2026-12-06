"""T-AGYFAST (decision 727): an agy version bump needs only its adoption probe; the full live matrix only when our own
guard or worker code (a bound tool file) changes; one adoption at a time under a lock; a refused, erroring or
timed-out adoption refuses agy and is not probed again for the same binary and tool bytes.

TEST DOUBLES (labelled): the adoption probe subprocess (`runner` seam of `cli_worker.probe_adoption`); in the
`run_adoption` tests the backend's binary hash, adoption-record read, pins re-measure and `agy --version` query (a
namespace over the real lock, refusal-record and tool-hash functions). The gate tests use the real backend on the
Build fixture of test_agy_build.py. No live agy turn runs."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import threading
import time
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


FS = _load("t_agyfast_smoke", HERE / "test_agy_fix_smoke.py")
V8 = _load("t_agyfast_ver8", HERE / "test_agy_ver8.py")
B1, ab, cw = FS.B1, FS.ab, FS.cw


# ---- the gate: a version bump explained by an adoption, and the tool-bytes rule -----------------------------------


def bumped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extra: Any = None) -> Any:
    """A matrix record measured on another agy (version, binary and pins digest all differ from now)."""

    def mutate(d: dict[str, Any]) -> None:
        d.update(agy_version="0.0.1", agy_sha256="0" * 64, pins_sha256="0" * 64)
        if extra is not None:
            extra(d)

    return FS.world(tmp_path, monkeypatch, mutate)


def adopt_now(b: Any, **over: Any) -> None:
    """TEST FIXTURE: the adoption entry a passing `agy_probe.py adopt` writes for the installed binary and pins."""
    binary = ab._sha256(Path(b.w.entry["agy"]["exe"]))
    pins_digest = ab.load_pins(b.w.cfg, b.root, b.ws)[1]
    entry = {**V8.entry("1.5.99", binary), "pins_sha256": pins_digest, **over}
    entry = {k: v for k, v in entry.items() if v is not None}
    ab.write_adoption(b.w.cfg, b.root, b.ws, entry)


def test_a_version_bump_with_a_passed_adoption_needs_no_smoke_and_no_matrix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = bumped(tmp_path, monkeypatch)
    with pytest.raises(ab.SmokeNeeded):
        FS.gate(b)  # before the adoption: drift
    adopt_now(b)
    assert FS.gate(b) == ab.gate_snapshot(b.w.cfg, b.root, b.w.entry, ab.os.environ)[1]
    assert not ab.smoke_path(b.w.cfg, b.root).exists()  # no smoke ran or was needed


@pytest.mark.parametrize(
    "over",
    [{"pins_sha256": "1" * 64}, {"pins_sha256": None}, {"agy_sha256": "2" * 64}],
    ids=["pins-re-measured-since", "entry-before-T-AGYFAST", "another-binary"],
)
def test_an_adoption_that_does_not_explain_the_drift_admits_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, over: dict[str, Any]
) -> None:
    b = bumped(tmp_path, monkeypatch)
    adopt_now(b, **over)
    with pytest.raises(ab.SmokeNeeded):
        FS.gate(b)


@pytest.mark.parametrize("tool", ["cli_worker.py", "agy_purge.py", "hooks/agy_guard.py"])
def test_a_tool_bytes_change_still_needs_the_full_matrix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tool: str
) -> None:
    b = bumped(tmp_path, monkeypatch, FS.set_tool(tool))
    adopt_now(b)  # even a passed adoption ...
    with pytest.raises(ab.RecordStale, match="full matrix required") as info:
        FS.gate(b)
    assert not isinstance(info.value, ab.SmokeNeeded)  # ... and no smoke admits our own code change


def test_every_bound_file_is_frozen() -> None:
    assert {*ab.MATRIX_FILES, "agy_profiles.json"} == ab.SMOKE_FROZEN


def test_the_adoption_entry_binds_the_pins_it_wrote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real `agy_probe.adopt` on the test_agy_ver8 world (its labelled probe doubles)."""
    w = V8.Adopt(tmp_path, monkeypatch)
    assert w.run() == 0
    (entry,) = w.record()
    pins = w.root.joinpath(*w.cfg["pins_file"].split("/"))
    assert entry["pins_sha256"] == hashlib.sha256(pins.read_bytes()).hexdigest()


def test_an_adoption_entry_pins_digest_is_validated() -> None:
    entry = {**V8.entry(), "pins_sha256": "XYZ"}
    with pytest.raises(SystemExit, match="pins_sha256"):
        ab.validate_adoption_entry(entry, 0)
    with pytest.raises(SystemExit, match="optionally pins_sha256"):
        ab.validate_adoption_entry({**V8.entry(), "other": 1}, 0)


# ---- run_adoption: the lock, the refusal record ------------------------------------------------------------------

BINARY = "a" * 64
REFUSED_OUT = (
    "adoption REFUSED for agy 1.5.25 (baseline agy 1.5.24):\n"
    "  - hookfail-exit: exit 3\n  - hookfail-timeout: exit 3"
)


class Done:
    def __init__(self, rc: int, out: str) -> None:
        self.returncode, self.stdout = rc, out


class Host:
    """The project root is `tmp_path` (cw.ROOT patched); the record files are real, the agy facts are doubles."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wait: int = 30) -> None:
        monkeypatch.setattr(cw, "ROOT", tmp_path)
        self.root = tmp_path
        self.entries: list[dict[str, Any]] = []
        self.tools = "t" * 64
        self.probes = 0
        self.cfg = {
            "adoption_record": ".tmp/pm-state/agy-adoption.json",
            "adopt_lock_wait_seconds": wait,
            "adopt_timeout_seconds": 60,
            "version_timeout_seconds": 5,
            "env_allow": [],
        }
        ws = tmp_path / "ws"
        ws.mkdir()
        self.worker = {
            "agy": {
                "exe": "agy",
                "workspace": str(ws),
                "config_path": str(TOOLS / "agy_profiles.json"),
            }
        }
        monkeypatch.setattr(ab, "tools_digest", lambda worker: self.tools)
        self.backend = types.SimpleNamespace(
            adoption_lock_path=ab.adoption_lock_path,
            refusal_path=ab.refusal_path,
            recorded_refusal=ab.recorded_refusal,
            write_refusal=ab.write_refusal,
            _sha256=lambda path: BINARY,
            load_adoption=lambda cfg, root, ws: list(self.entries),
            pins_drift=lambda cfg, root, ws: [],
            query_version=lambda *a, **k: "1.5.25",
            query_runner=lambda jobs: None,
            child_env=lambda *a: {},
        )

    def runner(self, rc: int, out: str = "", delay: float = 0.0) -> Any:
        def run(argv: list[str], **kw: Any) -> Done:
            self.probes += 1
            time.sleep(delay)
            if rc == 0:
                self.entries.append({"agy_sha256": BINARY})  # what a passing adopt writes
            return Done(rc, out)

        return run

    def adopt(self, runner: Any, name: str = "w1") -> None:
        cw.run_adoption(self.backend, self.cfg, self.worker, name, runner)


def test_a_passing_probe_adopts_and_a_second_start_runs_no_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = Host(tmp_path, monkeypatch)
    h.adopt(h.runner(0, "adopted agy 1.5.25"))
    h.adopt(h.runner(0))
    assert h.probes == 1
    assert not ab.adoption_lock_path(h.cfg, tmp_path).exists()  # the lock is released


def test_a_failing_probe_refuses_naming_the_version_and_cells_and_is_not_probed_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = Host(tmp_path, monkeypatch)
    with pytest.raises(
        SystemExit, match=r"(?s)agy 1\.5\.25 .*refused.*hookfail-exit: exit 3"
    ) as info:
        h.adopt(h.runner(4, REFUSED_OUT))
    assert "hookfail-timeout: exit 3" in str(info.value)
    record = json.loads(ab.refusal_path(h.cfg, tmp_path).read_text(encoding="utf-8"))
    assert (record["version"], record["agy_sha256"], record["tool_sha256"]) == (
        "1.5.25",
        BINARY,
        h.tools,
    )
    with pytest.raises(SystemExit, match=r"agy 1\.5\.25 .*is refused: its adoption probe failed"):
        h.adopt(h.runner(0))
    assert h.probes == 1  # the refused binary never reaches a second probe
    assert h.entries == []


def test_a_probe_timeout_or_launch_error_is_a_recorded_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = Host(tmp_path, monkeypatch)

    def slow(argv: list[str], **kw: Any) -> Done:
        h.probes += 1
        raise cw.subprocess.TimeoutExpired(argv, kw["timeout"])

    with pytest.raises(SystemExit, match="timed out after 60 s"):
        h.adopt(slow)
    assert (
        "timed out"
        in ab.load_refusal(h.cfg, tmp_path, Path(h.worker["agy"]["workspace"]))["reason"]
    )
    with pytest.raises(SystemExit, match="is refused"):
        h.adopt(slow)
    assert h.probes == 1


def test_a_refusal_is_probed_again_after_our_tool_bytes_or_the_binary_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = Host(tmp_path, monkeypatch)
    with pytest.raises(SystemExit):
        h.adopt(h.runner(4, REFUSED_OUT))
    h.tools = "u" * 64  # our guard or worker code changed
    h.adopt(h.runner(0, "adopted"))
    assert h.probes == 2 and h.entries


def test_a_malformed_refusal_record_refuses_without_a_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = Host(tmp_path, monkeypatch)
    path = ab.refusal_path(h.cfg, tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text('{"schema": 1}', encoding="utf-8")
    with pytest.raises(SystemExit, match="unexpected shape"):
        h.adopt(h.runner(0))
    assert h.probes == 0


def test_two_concurrent_starts_run_one_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = Host(tmp_path, monkeypatch)
    run = h.runner(0, "adopted", delay=0.5)
    errors: list[BaseException] = []

    def start(name: str) -> None:
        try:
            h.adopt(run, name)
        except BaseException as exc:  # noqa: BLE001 - reported by the assertion below
            errors.append(exc)

    threads = [threading.Thread(target=start, args=(f"w{i}",)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == [] and not any(t.is_alive() for t in threads)
    assert h.probes == 1


def test_two_concurrent_starts_on_a_failing_version_run_one_probe_and_both_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = Host(tmp_path, monkeypatch)
    run = h.runner(4, REFUSED_OUT, delay=0.5)
    errors: list[str] = []

    def start(name: str) -> None:
        try:
            h.adopt(run, name)
        except SystemExit as exc:
            errors.append(str(exc))

    threads = [threading.Thread(target=start, args=(f"w{i}",)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert h.probes == 1 and len(errors) == 2 and all("1.5.25" in e for e in errors)


def test_a_start_waits_only_its_budget_for_another_adoption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = Host(tmp_path, monkeypatch, wait=1)
    holder = cw.RegistryLock(ab.adoption_lock_path(h.cfg, tmp_path), 5, "test holder")
    with holder:  # another start's adoption holds the lock (this process: a live owner)
        began = time.monotonic()
        with pytest.raises(SystemExit, match=r"agy adoption lock .*= 1 s\) busy \(owner pid"):
            h.adopt(h.runner(0))
        assert time.monotonic() - began < 5
    assert h.probes == 0
