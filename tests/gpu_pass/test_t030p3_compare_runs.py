"""T-030 Part 3, item 6 (D5): the B2 harness `tools/bench/compare_runs.py` on the lazy fixture and its eager twin.

The arms are real roots made by the real stages (`t030p3_fixture`: LABELLED model doubles, thread workers). The
failure cases edit the rows an arm has read (in memory, labelled in each test): a committed table cannot be edited in
place. The test lives here, not under a tool-test tree, because it needs that fixture."""

from __future__ import annotations

import importlib.util
import json
import math
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import t030p3_fixture as fx

from curation.gpu_pass.plan import LATE_STAGE, STAGE

# T030_COMPARE_TOOL: a scratch copy of the tool (targeted mutation runs never edit the tool in place)
TOOL = Path(
    os.environ.get("T030_COMPARE_TOOL")
    or Path(__file__).resolve().parents[2] / "tools" / "bench" / "compare_runs.py"
)
SCORE_CHECKS = ("P0", "E0", "E1", "E2", "E3a", "E3b", "E5a")


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("t030_compare_runs", TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cr = _load()


@pytest.fixture(scope="module")
def roots(
    tmp_path_factory: pytest.TempPathFactory, request: pytest.FixtureRequest
) -> dict[str, tuple[Any, dict[str, Any]]]:
    """name -> (store, profile values): one lazy root and two eager roots of the same tree."""
    base = tmp_path_factory.mktemp("b2")
    for name in ("l", "e", "e2"):
        (base / name).mkdir()
    lz = fx.Lazy(base / "l").run_all()
    request.addfinalizer(lz.store.close)
    arms = {"lazy": (lz.store, lz.vals)}
    for name, folder in (("eager", "e"), ("eager2", "e2")):
        arms[name] = fx.eager_twin(base / folder)
        request.addfinalizer(arms[name][0].close)
    return arms


# LABELLED DOUBLE of the S3 settings: the fixture profile has no `concepts` block and no folder-mode source, so the
# S3 reader has no shard to pin (the S3 path is covered on the full chain, `tests/concepts/test_t030p3_lazy_full.py`)
NO_S3 = SimpleNamespace(sources=())


def _arm(roots: dict[str, Any], name: str, **kw: Any) -> Any:
    store, vals = roots[name]
    return cr.Arm(name, store, vals, concepts=NO_S3, **kw)


def _results(report: dict[str, Any]) -> dict[str, str]:
    return {name: check["result"] for name, check in report["checks"].items()}


def test_an_eager_and_a_lazy_run_of_one_tree_pass_every_score_check(
    roots: dict[str, Any], tmp_path: Path
) -> None:
    eager, lazy = _arm(roots, "eager"), _arm(roots, "lazy")
    report = cr.compare(eager, lazy, arm_b=False, examples=3)
    checks = report["checks"]
    assert _results(report) == {
        **dict.fromkeys(SCORE_CHECKS, "pass"),
        **dict.fromkeys(cr.ARM_B_CHECKS, "not_run"),
    }, json.dumps(checks, indent=1, default=str)
    assert report["verdict"] == {"score_tables": "pass", "decisions": "not_run"}
    # the deferred signal comes from the configured partition of the lazy arm
    assert report["arms"]["lazy"]["deferred_signals"] == ["watermark_p"]
    assert report["arms"]["eager"]["deferred_signals"] == [] and report["arms"]["eager"]["mode"] == "eager"
    assert lazy.late_models == {s.model.model_ref for s in lazy.gpu.late} and len(lazy.late_models) == 1
    assert checks["E5a"]["b"]["late_signals_in_rows"] == ["watermark_p"]
    assert checks["E5a"]["b"]["late_models_in_rows"] == sorted(lazy.late_models)
    # the fixture: 10 contents, 8 with a representative occurrence, 3 image shards
    assert checks["E1"]["representative_contents"] == [8, 8] and checks["P0"]["image_shards"] == [3, 3]
    e3a = checks["E3a"]
    assert e3a["deferred_signals"] == ["watermark_p"] and e3a["duplicate_keys"] == [0, 0]
    assert e3a["a_deferred_rows_not_compared"] == 2  # the work lazy skipped: 2 contents are no representative
    assert e3a["b_deferred_rows_outside_representatives"] == 0
    assert e3a["a_keys"] == e3a["b_keys"] > 0 and e3a["only_a"] == e3a["only_b"] == e3a["unequal"] == 0
    late = [r for stage, _, r in lazy.scores if stage == LATE_STAGE]
    assert len(late) == 9 and {r["content_id"] for r in late} == lazy.reps  # one content lies in 2 shards
    assert checks["E3b"]["a_keys"] == checks["E3b"]["b_keys"] < e3a["a_keys"]
    # the report is evidence: written once, never replaced
    out = tmp_path / "runs" / "compare.json"
    cr.write_report(report, out)
    assert json.loads(out.read_text(encoding="utf-8"))["layout"] == "b2_compare.v1"
    with pytest.raises(cr.CompareError, match="never overwritten"):
        cr.write_report(report, out)


def test_two_eager_runs_are_the_noise_floor_and_the_pair_order_does_not_matter(roots: dict[str, Any]) -> None:
    report = cr.compare(_arm(roots, "eager"), _arm(roots, "eager2"), arm_b=False, examples=3)
    assert report["verdict"]["score_tables"] == "pass", json.dumps(report["checks"], indent=1, default=str)
    assert report["checks"]["E3a"]["a_deferred_rows_not_compared"] == 0
    assert report["checks"]["E3a"]["deferred_signals"] == []
    swapped = cr.compare(_arm(roots, "lazy"), _arm(roots, "eager"), arm_b=False, examples=3)
    assert swapped["verdict"]["score_tables"] == "pass"
    assert swapped["checks"]["E3a"]["b_deferred_rows_not_compared"] == 2


def test_a_score_that_differs_in_its_last_bit_fails_e3a_and_e3b(roots: dict[str, Any]) -> None:
    eager, lazy = _arm(roots, "eager"), _arm(roots, "lazy")
    row = lazy.scores[0][2]  # IN-MEMORY EDIT of a row the arm read
    row["value"] = math.nextafter(row["value"], math.inf)
    report = cr.compare(eager, lazy, arm_b=False, examples=1)
    assert _results(report)["E3a"] == _results(report)["E3b"] == "fail"
    assert report["checks"]["E3a"]["unequal"] == 1 and report["checks"]["E3b"]["unequal"] == 1
    assert len(report["checks"]["E3a"]["examples"]["unequal"]) == 1
    assert report["verdict"]["score_tables"] == "fail"
    assert {k: v for k, v in _results(report).items() if v == "fail"} == {"E3a": "fail", "E3b": "fail"}


def test_one_signal_in_two_passes_and_a_deferred_row_outside_the_representatives_fail(
    roots: dict[str, Any],
) -> None:
    eager, lazy = _arm(roots, "eager"), _arm(roots, "lazy")
    stage, state_hash, row = next(s for s in lazy.scores if s[0] == STAGE)
    # IN-MEMORY EDIT: the late pass wrote an early signal
    lazy.scores.append((LATE_STAGE, state_hash, dict(row)))
    checks = cr.compare(eager, lazy, arm_b=False, examples=2)["checks"]
    assert checks["E3a"]["result"] == "fail" and checks["E3a"]["duplicate_keys"] == [0, 1]
    assert checks["E5a"]["result"] == "fail" and checks["E5a"]["a"]["result"] == "pass"
    assert any("the partition keeps early" in p for p in checks["E5a"]["b"]["problems"])

    lazy = _arm(roots, "lazy")
    other = sorted({r["content_id"] for _, _, r in lazy.scores} - lazy.reps)[0]
    stage, state_hash, row = next(s for s in lazy.scores if s[0] == LATE_STAGE)
    lazy.scores.append((stage, state_hash, {**row, "content_id": other}))  # IN-MEMORY EDIT
    checks = cr.compare(eager, lazy, arm_b=False, examples=2)["checks"]
    assert checks["E3a"]["result"] == "fail" and checks["E3a"]["b_deferred_rows_outside_representatives"] == 1
    assert checks["E3b"]["result"] == "fail"


def test_the_deferred_signals_come_from_the_profile_and_not_from_the_rows_found(
    roots: dict[str, Any],
) -> None:
    eager, lazy = _arm(roots, "eager"), _arm(roots, "lazy")
    lazy.scores[:] = [s for s in lazy.scores if s[0] != LATE_STAGE]  # IN-MEMORY EDIT: no late row was read
    assert lazy.deferred == {"watermark_p"}
    checks = cr.compare(eager, lazy, arm_b=False, examples=2)["checks"]
    assert checks["E3a"]["result"] == "fail" and checks["E3a"]["only_a"] == 9 and checks["E3a"]["only_b"] == 0
    assert checks["E5a"]["b"]["deferred_signals_without_rows"] == ["watermark_p"]
    # a lazy root read under an eager profile: nothing is deferred by that profile, and its states are not its own
    stale = cr.Arm("lazy-as-eager", roots["lazy"][0], roots["eager"][1])
    assert stale.deferred == frozenset() and stale.mode == "eager"
    report = cr.compare(eager, stale, arm_b=False, examples=2)
    assert report["checks"]["E5a"]["result"] == "fail" and report["verdict"]["score_tables"] == "fail"
    assert any("stage_hash_mismatch" in p for p in report["checks"]["E5a"]["b"]["problems"])
    with pytest.raises(cr.CompareError, match="gpu_pass.schedule.mode is None"):
        cr.Arm("no-mode", roots["lazy"][0], {"gpu_pass": {}})


def test_a_flag_row_missing_on_one_side_fails_e2_and_an_unreadable_arm_fails_its_checks(
    roots: dict[str, Any],
) -> None:
    eager, lazy = _arm(roots, "eager"), _arm(roots, "lazy")
    assert len(lazy.flag_rows) > 0 and lazy.late_filters == {"watermark"}
    assert eager.late_filters == frozenset()
    dropped = lazy.flag_rows.pop()  # IN-MEMORY EDIT
    checks = cr.compare(eager, lazy, arm_b=False, examples=2)["checks"]
    assert checks["E2"]["result"] == "fail" and checks["E2"]["only_a"] == 1 and checks["E2"]["only_b"] == 0
    assert dropped["content_id"] in checks["E2"]["examples"]["only_a"][0]
    assert checks["E2"]["late_filters"] == ["watermark"]

    class NoStates:  # LABELLED DOUBLE: a store with no committed state
        def __getattr__(self, name: str) -> Any:
            return getattr(roots["eager"][0], name)

        def read_state(self, stage: str, shard: str) -> None:
            return None

    broken = cr.Arm("broken", NoStates(), roots["eager"][1])
    report = cr.compare(eager, broken, arm_b=False, examples=2)
    assert set(_results(report).values()) == {"fail", "not_run"}
    assert report["verdict"]["score_tables"] == "fail"
    assert "error" in report["checks"]["E1"] and "no committed state" in report["checks"]["E1"]["error"]


def test_values_are_compared_by_their_bits() -> None:
    assert cr._canon(math.nan) == cr._canon(math.nan)
    assert cr._canon(0.0) != cr._canon(-0.0) and cr._canon(1) == 1 and cr._canon(True) is True
    assert cr._canon([0.5, 1.0]) == cr._canon((0.5, 1.0)) != cr._canon([0.5, math.nextafter(1.0, 2.0)])
    assert cr._canon({"b": [1, None], "a": 2.0}) == (("a", (2.0).hex()), ("b", (1, None)))
    with pytest.raises(cr.CompareError, match="x table: no column 'missing'"):
        cr._index([{"k": 1}], ("k",), ("missing",), "x table")


def test_main_writes_the_report_and_its_exit_code_follows_the_verdict(
    roots: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    closed: list[str] = []

    class Open:  # LABELLED DOUBLE: the shared store of the fixture, whose `close` is only recorded
        def __init__(self, store: Any) -> None:
            self._store = store

        def __getattr__(self, name: str) -> Any:
            return getattr(self._store, name)

        def close(self, run_id: str | None = None) -> None:
            closed.append(str(run_id))

    opened: list[bool] = []

    def open_arm(
        name: str, profile: Path, root: str, run_id: str, project_root: Path, *, arm_b: bool = False
    ) -> Any:
        store, vals = roots[profile.name]  # the "profile" argument names the fixture arm
        opened.append(arm_b)
        return cr.Arm(name, Open(store), vals, run_id=run_id, concepts=NO_S3)

    monkeypatch.setattr(cr, "open_arm", open_arm)

    def argv(b: str, out: Path, *more: str) -> list[str]:
        base = ["--project-root", str(tmp_path), "--a", "ra", "--a-profile", "eager", "--a-run-id", "run-a"]
        return [*base, "--b", "rb", "--b-profile", b, "--b-run-id", "run-b", "--out", str(out), *more]

    out = tmp_path / "ok.json"
    assert cr.main(argv("lazy", out)) == 0
    printed = capsys.readouterr().out
    assert "E3a: pass" in printed and "E4a: not_run" in printed and f"report: {out}" in printed
    assert json.loads(out.read_text(encoding="utf-8"))["verdict"]["score_tables"] == "pass"
    assert closed == ["None", "None"]  # closed with no run id: a read-only layer stores no run record
    assert cr.main(argv("lazy", out)) == 2 and "never overwritten" in capsys.readouterr().err
    assert cr.main(argv("lazy", tmp_path / "n.json", "--examples", "-1")) == 2
    assert not (tmp_path / "n.json").exists()
    assert opened == [False, False]  # without `--arm-b` no `route` or `decide` reader is composed
    # arm B without its readers (fix round 2, P3R1-1): no table is taken from a listing of the registry instead, so
    # every arm B check fails (nothing is reported as equal), exit 1
    bad = tmp_path / "bad.json"
    assert cr.main(argv("lazy", bad, "--arm-b")) == 1
    report = json.loads(bad.read_text(encoding="utf-8"))
    assert report["verdict"] == {"score_tables": "pass", "decisions": "fail"}
    assert opened[2:] == [True, True]  # `--arm-b` asks `open_arm` for the readers of both arms
    assert [report["checks"][name]["result"] for name in cr.ARM_B_CHECKS] == ["fail"] * 5
    assert not hasattr(cr.Arm, "stage_rows") and not hasattr(cr, "_shards")


def test_the_given_root_must_be_the_data_root_of_the_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cr._same_root("a", "data/x", "data/x", tmp_path)
    cr._same_root("a", str(tmp_path / "data" / "x"), "data/x", tmp_path)
    with pytest.raises(cr.CompareError, match="storage.data_root is 'data/x'"):
        cr._same_root("a", str(tmp_path / "data" / "y"), "data/x", tmp_path)
    # fix round 1 (Gemini P3): a relative `--a` is a path under the project root, whatever the working directory
    elsewhere = tmp_path / "cwd"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    cr._same_root("a", "data/x", str(tmp_path / "data" / "x"), tmp_path)
    with pytest.raises(cr.CompareError, match="--a is 'data/x'"):
        cr._same_root("a", "data/x", str(elsewhere / "data" / "x"), tmp_path)


def _files(root: Path) -> dict[str, tuple[int, int]]:
    return {
        p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_p3c5_an_arm_is_opened_read_only_and_nothing_is_written_under_its_root(
    roots: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fix round 1 (review finding P3C5): `open_arm` writes no probe object and no run record under a compared root,
    creates no missing root, and its layer refuses a commit."""
    import dataclasses

    import curation.profile as profile_mod
    from curation.storage import CapabilityError, ReadOnlyError, Storage, StorageConfigError, StorageSettings

    store, vals = roots["lazy"]
    data_root = Path(store.backend.root)

    class Loaded:  # LABELLED DOUBLE of a loaded profile: the fixture's values and the storage settings of its store
        values = vals

        def config_hash(self) -> str:
            return "sha256:fixture"

    monkeypatch.setattr(profile_mod, "load_profile", lambda path, project_root: Loaded())
    monkeypatch.setattr(StorageSettings, "from_config", classmethod(lambda cls, config: store.settings))
    before = _files(data_root)
    assert len(before) > 0
    arm = cr.open_arm("b", tmp_path / "profile.yaml", str(data_root), "run-b", store.project_root)
    try:
        assert len(arm.jobs) > 0 and len(arm.rep_rows) > 0  # real reads through the read-only layer
        assert arm.store.run_id is None and arm.store.process_id == ""
        with pytest.raises(CapabilityError):
            arm.store.require(arm.store.commit_capability)
        # fix round 2 (P3R1-2): the arm's layer holds a read-only backend; a write is refused before the root
        assert arm.store.read_only is True
        with pytest.raises(ReadOnlyError):
            arm.store.open_writer("review-probe/report.bin")
        writer = arm.store.shard_writer("probe_stage", "shard-0", "sha256:s", "sha256:i")
        with pytest.raises(ReadOnlyError):
            writer.write_bytes("f.bin", b"x")
    finally:
        arm.store.close()
    assert _files(data_root) == before  # no `registry/storage` record, no `registry/probes` object
    absent = tmp_path / "absent"
    with pytest.raises(StorageConfigError, match="not an existing directory"):
        Storage.open_read_only(dataclasses.replace(store.settings, data_root=str(absent)), store.project_root)
    assert not absent.exists()
