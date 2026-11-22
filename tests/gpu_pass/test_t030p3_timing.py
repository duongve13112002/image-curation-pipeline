"""T-030 Part 3, item 5 (N3, N5): the timing report by schedule mode.

The mode is the profile's (`timing.Schedule`), never inferred from which rows exist: a resumed pass wrote no row for
the new run id. Lazy: the late pass is a stage of its own, each model's share is over the wall of its pass, no lazy
bound, and each pass prints its count of shards timed by an earlier run. Eager: the lines it printed before, after the
schedule line; `gpu_pass_late` states of an earlier lazy run are ignored. S2 runs with the LABELLED model doubles."""

from __future__ import annotations

import importlib.util
import os
import re
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
import t030p3_fixture as fx

from curation import timing
from curation.flags import FlagsSettings
from curation.flags.chain import late_wanted
from curation.gpu_pass.plan import LATE_STAGE, STAGE
from curation.gpu_pass.reader import schedule_verified
from curation.gpu_pass.run import run_late_pass
from curation.timing import Schedule, report_lines, stages_of, summarize, timing_table
from gp_doubles import factory_for
from gp_helpers import IDLE_GPU, FixedProbe, ThreadLauncher

RUN = "run-g"  # the run id of the fixture's S2 passes
OLD = "run-old"  # test-only: an earlier run


def _table() -> pa.Table:
    """A hand-made evidence table: one decode shard, one early S2 shard with one model, one late shard with another."""
    early = {
        "wall_s": 10.0,
        "items": 20,
        "read_s": 1.0,
        "decode_wait_s": 2.5,
        "models": {"m1": {"load_s": 1.0, "forward_s": 4.0, "batches": 2, "items": 20, "slots": ["a"]}},
    }
    late = {
        "wall_s": 4.0,
        "items": 8,
        "read_s": 0.5,
        "decode_s": 1.0,
        "models": {"m2": {"load_s": 0.5, "forward_s": 2.0, "batches": 1, "items": 8, "slots": ["b"]}},
    }
    return pa.concat_tables(
        [
            timing_table("decode", "d0", "a0", {"wall_s": 5.0, "items": 20}),
            timing_table(STAGE, "g0", "a1", early),
            timing_table(LATE_STAGE, "g0", "a2", late),
        ]
    )


EAGER_LINES = [
    "decode: 1 shard(s), 20 item(s), 5.0 s, 4.0 items/s per worker",
    "gpu_pass: 1 shard(s), 20 item(s), 10.0 s, 2.0 items/s per worker",
    "gpu_pass decode-bound share (decode_wait_s / wall_s): 0.250",
    "model m1: forward 4.0 s (0.400 of S2 wall), load 1.0 s, lazy bound 0.100",
    "non-representative content share: 0.250",
]


def test_the_late_stage_name_and_the_stage_sets_follow_the_mode() -> None:
    assert timing.LATE_STAGE == LATE_STAGE and timing.PASS_STAGES == (STAGE, LATE_STAGE)
    assert stages_of("eager") == timing.STAGES and LATE_STAGE not in timing.STAGES
    lazy = ("decode", "gpu_pass", "gpu_pass_late", "concept_scores", "flags", "dedup_rep")
    assert stages_of("lazy") == lazy
    with pytest.raises(ValueError, match="unknown schedule mode 'auto'"):
        stages_of("auto")
    with pytest.raises(ValueError, match="unknown schedule mode"):
        report_lines(_table(), None, schedule=Schedule("auto", True))


def test_eager_prints_the_lines_it_printed_before_after_the_schedule_line_and_no_late_stage() -> None:
    lines = report_lines(_table(), 0.25, schedule=Schedule("eager", True))
    assert lines == ["schedule mode: eager (profile), verified", *EAGER_LINES]
    # a root not made under the profile: the mode line says so and no bound is printed
    lines = report_lines(_table(), 0.25, schedule=Schedule("eager", False, "shard g0: stage_hash_mismatch"))
    assert lines[0] == "schedule mode: eager (profile), not verified: shard g0: stage_hash_mismatch"
    assert lines[4] == (
        "model m1: forward 4.0 s (0.400 of S2 wall), load 1.0 s, lazy bound n/a (schedule mode not verified)"
    )
    assert lines[1:4] == EAGER_LINES[:3] and lines[5:] == EAGER_LINES[4:]


def test_the_eager_lines_equal_the_report_of_the_baseline_source() -> None:
    base = os.environ.get("T030_BASELINE_SRC")
    if not base:
        pytest.skip("T030_BASELINE_SRC is not set: the baseline source of the eager identity test is needed")
    path = Path(base) / "curation" / "timing.py"
    spec = importlib.util.spec_from_file_location("t030_baseline_timing", path)
    assert spec is not None and spec.loader is not None
    old = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = old  # its dataclasses look their module up by name
    try:
        spec.loader.exec_module(old)
    finally:
        del sys.modules[spec.name]
    eager_only = _table().filter(pa.compute.not_equal(_table()["stage"], LATE_STAGE))
    unreadable = [("timings/r/gpu_pass/x.parquet", "torn")]
    for share in (None, 0.25):
        before = old.report_lines(eager_only, share, unreadable)
        assert report_lines(eager_only, share, unreadable, schedule=Schedule("eager", True))[1:] == before
        assert report_lines(_table(), share, unreadable, schedule=Schedule("eager", True))[1:] == before


def test_lazy_reports_each_pass_on_its_own_wall_with_no_bound_and_the_resumed_counts() -> None:
    resumed = {"gpu_pass": 0, "gpu_pass_late": 2}
    lines = report_lines(_table(), 0.25, schedule=Schedule("lazy", True), resumed=resumed)
    assert lines == [
        "schedule mode: lazy (profile), verified",
        "decode: 1 shard(s), 20 item(s), 5.0 s, 4.0 items/s per worker",
        "gpu_pass: 1 shard(s), 20 item(s), 10.0 s, 2.0 items/s per worker",
        "gpu_pass decode-bound share (decode_wait_s / wall_s): 0.250",
        "gpu_pass: resumed from an earlier run: 0",
        "gpu_pass_late: 1 shard(s), 8 item(s), 4.0 s, 2.0 items/s per worker",
        "gpu_pass_late phases: load 0.5 s, read 0.5 s, decode 1.0 s",
        "gpu_pass_late: resumed from an earlier run: 2",
        "model m1 (gpu_pass): forward 4.0 s (0.400 of gpu_pass wall), load 1.0 s, lazy bound n/a (lazy run)",
        "model m2 (gpu_pass_late): forward 2.0 s (0.500 of gpu_pass_late wall), load 0.5 s, lazy bound n/a (lazy run)",
        "non-representative content share: 0.250",
    ]
    # a root not made under this lazy profile: still no bound, and the line says the mode is not verified
    lines = report_lines(_table(), None, schedule=Schedule("lazy", False, "other hash"), resumed=resumed)
    models = [line for line in lines if line.startswith("model ")]
    assert lines[0] == "schedule mode: lazy (profile), not verified: other hash" and len(models) == 2
    assert all(m.endswith("lazy bound n/a (schedule mode not verified)") for m in models)
    # no row of either pass (everything resumed): the two counts are still printed, from the registry
    empty = timing.SUMMARY_SCHEMA.empty_table()
    resumed = {"gpu_pass": 3, "gpu_pass_late": 3}
    lines = report_lines(empty, None, schedule=Schedule("lazy", True), resumed=resumed)
    assert lines == [
        "schedule mode: lazy (profile), verified",
        "gpu_pass: resumed from an earlier run: 3",
        "gpu_pass_late: resumed from an earlier run: 3",
    ]


def _late(lz: fx.Lazy, run_id: str) -> Any:
    wanted = late_wanted(lz.store, lz.flags_settings, lz.s4)
    return run_late_pass(
        lz.store,
        lz.gpu,
        wanted,
        run_id=run_id,
        adapter_factory=factory_for(lz.plan),
        launcher=ThreadLauncher(),
        probe=FixedProbe(IDLE_GPU),
        sleep=lambda s: None,
    )


def test_a_lazy_resume_with_early_rows_and_no_late_row_counts_the_late_shards_from_the_registry(
    root: Path,
) -> None:
    lz = fx.Lazy(root)
    lz.decode_early()
    lz.dedup()
    lz.election()
    assert len(_late(lz, OLD).shards) == 3  # the late shards were made by an earlier run
    lz.flags()
    assert schedule_verified(lz.store, lz.gpu) == (True, "")
    schedule = Schedule("lazy", True)
    key, lines = summarize(lz.store, RUN, schedule)
    assert key == f"timings/{RUN}/timings.parquet" and lines[0] == "schedule mode: lazy (profile), verified"
    assert "gpu_pass: resumed from an earlier run: 0" in lines
    assert "gpu_pass_late: resumed from an earlier run: 3" in lines
    assert not [line for line in lines if line.startswith(("gpu_pass_late: 3", "gpu_pass_late phases"))]
    models = [line for line in lines if line.startswith("model ")]
    assert models and all("(gpu_pass)" in m and m.endswith("lazy bound n/a (lazy run)") for m in models)
    assert not [line for line in lines if line.startswith("timing missing")]
    # the earlier run's own report: the late pass has rows, the early pass is the resumed one
    lines = summarize(lz.store, OLD, schedule)[1]
    assert "gpu_pass: resumed from an earlier run: 3" in lines
    assert "gpu_pass_late: resumed from an earlier run: 0" in lines
    assert [line for line in lines if line.startswith("gpu_pass_late: 3 shard(s), 9 item(s)")]
    models = [line for line in lines if line.startswith("model ")]
    assert len(models) == 1 and "(gpu_pass_late)" in models[0] and "of gpu_pass_late wall" in models[0]
    # N5: evidence that is gone is `timing missing`; it is never counted as resumed from an earlier run
    keys = [e.key for page in lz.store.list_pages(f"timings/{OLD}/{LATE_STAGE}") for e in page.items]
    assert len(keys) == 1
    lz.store.delete(keys[0])
    lines = summarize(lz.store, OLD, schedule)[1]
    assert "gpu_pass_late: resumed from an earlier run: 0" in lines
    missing = [line for line in lines if line.startswith("timing missing")]
    assert missing and all(LATE_STAGE in line for line in missing), lines
    assert not [line for line in lines if line.startswith("model ")]


def test_an_eager_profile_on_a_lazy_root_is_not_verified_and_prints_no_bound(root: Path) -> None:
    lz = fx.Lazy(root).run_all()
    overrides: dict[str, Any] = {"filters.watermark.actions.watermark_obvious": fx.LATE_OVERRIDE}
    eager = FlagsSettings.from_values(fx.values(root, **overrides)).gpu_pass
    verified, why = schedule_verified(lz.store, eager)
    assert not verified and "stage_hash_mismatch" in why
    lines = summarize(lz.store, RUN, Schedule("eager", verified, why))[1]
    assert lines[0].startswith("schedule mode: eager (profile), not verified: ") and why in lines[0]
    models = [line for line in lines if line.startswith("model ")]
    assert models and all(m.endswith("lazy bound n/a (schedule mode not verified)") for m in models)
    assert not [line for line in lines if LATE_STAGE in line]


def test_an_eager_run_on_a_root_with_old_late_states_ignores_them_and_prints_the_bound(root: Path) -> None:
    store, vals = fx.eager_twin(root)
    gpu = FlagsSettings.from_values(vals).gpu_pass
    # what an earlier lazy run left: a committed late shard and its timing file (labelled leftovers, made by hand)
    with store.shard_writer(LATE_STAGE, "old-shard", "sha256:old", "sha256:old") as w:
        w.write_bytes("gpu_meta.json", b"{}")
    model = {"load_s": 0.5, "forward_s": 2.0, "slots": ["b"]}
    late_doc = {"wall_s": 4.0, "items": 8, "models": {"m2": model}}
    timing.record_pass(store, LATE_STAGE, [("old-shard", w.result.attempt_id, late_doc)], RUN)
    assert schedule_verified(store, gpu) == (True, "")
    key, lines = summarize(store, RUN, Schedule("eager", True))
    assert lines[0] == "schedule mode: eager (profile), verified"
    assert not [line for line in lines if LATE_STAGE in line or "m2" in line]
    models = [line for line in lines if line.startswith("model ")]
    assert models and all(re.search(r"lazy bound \d\.\d{3}$", m) for m in models)
    assert lines[-1] == "non-representative content share: 0.200"  # 2 of 10 contents are not a representative
    written = pa.parquet.read_table(pa.BufferReader(store.backend.read(key)))
    assert LATE_STAGE not in set(written["stage"].to_pylist())
    # the control: under a lazy profile the same root lists the late shard (and is not this profile's root)
    lazy_lines = summarize(store, RUN, Schedule("lazy", False, "made under eager"))[1]
    assert [line for line in lazy_lines if line.startswith("gpu_pass_late: 1 shard(s), 8 item(s)")]
