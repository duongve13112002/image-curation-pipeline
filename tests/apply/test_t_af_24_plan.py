"""T-AF-24 PF-009: apply planning streams operations through a Parquet spool and execution streams it in chunks.

Measured (tracemalloc peak, 2000 -> 20000 rows, one tag each, Windows, pyarrow 26.0.1): old bytes 5834937 -> 60384842
(3030.6 bytes/row); new bytes 781384 -> 5284437 (250.2 bytes/row). The remainder is the compact collision keys (16-byte
digests, one per destination), an accepted per-row limit; the check below is the measured fall, not a constant bound.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import tracemalloc
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from apply_helpers import apply_settings, make_world

from curation.apply import ApplyRefused, CurrentExport, build_plan, run_apply
from curation.apply.errors import ApplyConfigError
from curation.apply.plan import PLAN_SCHEMA, Plan
from curation.apply.settings import MAX_CHUNK_OPS
from curation.export.manifest import manifest_schema

SCHEMA = manifest_schema(("content_id",))
TAGS = ["cat", "dog", "bird", "fish", "frog"]
# Old bytes measured 3030.6 bytes/row and new 250.2 on the sizes below; the bound sits between with room for the
# platform's container growth points, so the old planner fails it by about 5x and the new passes by about 2.4x.
MAX_BYTES_PER_ROW = 600


def _current(n: int) -> CurrentExport:
    table = pa.Table.from_pylist(
        [
            {
                "relative_path": f"d{i % 7}/{i}.jpg",
                "remove": i % 10 == 0,
                "tags": [TAGS[i % 5]],
                "content_id": "x",
            }
            for i in range(n)
        ],
        schema=SCHEMA,
    )
    return CurrentExport(latest={"attempt_id": "a"}, manifests={"a": table}, manifest_sha256={"a": "h"})


def test_planning_memory_per_row_fell_from_the_old_list_of_operations(root: Path) -> None:
    settings = apply_settings(root, **{"apply.chunk_ops": 256})

    def peak(n: int) -> int:
        current = _current(n)
        tracemalloc.start()
        try:
            plan = build_plan(settings, current)
            top = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        assert plan.table().num_rows == n  # outside the trace; also runs on the old bytes for the red check
        getattr(plan, "discard", lambda: None)()
        return top

    small, large = peak(2000), peak(20000)
    slope = (large - small) / 18000
    assert slope <= MAX_BYTES_PER_ROW, (small, large, slope)


def test_the_spool_holds_every_operation_and_is_removed_when_not_published(root: Path) -> None:
    settings = apply_settings(root, **{"apply.chunk_ops": 3})
    plan = build_plan(settings, _current(10))
    assert plan.path.parent == settings.journal and plan.path.exists()
    # written batch by batch: one row group per `apply.chunk_ops` rows
    with pq.ParquetFile(plan.path) as reader:
        meta = reader.metadata
        assert [meta.row_group(i).num_rows for i in range(meta.num_row_groups)] == [3, 3, 3, 1]
    assert [len(b) for b in plan.batches(3)] == [3, 3, 3, 1]  # and read back in the same chunks
    assert plan.table().num_rows == 10 == plan.rows
    assert reader.closed
    plan.discard()
    assert not plan.path.exists()


def test_table_closes_its_reader_before_discard(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plan = build_plan(apply_settings(root), _current(3))
    original = pq.ParquetFile
    readers: list[Any] = []

    def tracked(*args: Any, **kwargs: Any) -> Any:
        reader = original(*args, **kwargs)
        readers.append(reader)
        return reader

    monkeypatch.setattr(pq, "ParquetFile", tracked)
    table = plan.table()
    assert len(readers) == 1 and readers[0].closed
    plan.discard()
    assert table.num_rows == 3 and not plan.path.exists()


def test_discard_retries_a_transient_sharing_error(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Labelled double for an outside Windows handle releasing its sharing restriction."""
    plan = build_plan(apply_settings(root, **{"apply.spool_unlink_timeout_s": 0.5}), _current(3))
    unlink = os.unlink
    attempts = 0

    def transient(path: Any) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            error = PermissionError("sharing double")
            cast(Any, error).winerror = 32
            raise error
        unlink(path)

    monkeypatch.setattr(os, "unlink", transient)
    plan.discard()
    assert attempts == 2 and not plan.path.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows file sharing semantics")
def test_discard_waits_for_an_open_windows_handle(root: Path) -> None:
    plan = build_plan(apply_settings(root, **{"apply.spool_unlink_timeout_s": 2}), _current(3))
    handle = plan.path.open("rb")
    released = threading.Event()

    def release() -> None:
        time.sleep(0.15)
        handle.close()
        released.set()

    thread = threading.Thread(target=release)
    thread.start()
    try:
        plan.discard()
        assert released.is_set() and not plan.path.exists()
    finally:
        thread.join(timeout=2)
        handle.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows file sharing semantics")
def test_discard_reports_a_held_windows_handle_after_the_budget(root: Path) -> None:
    plan = build_plan(apply_settings(root, **{"apply.spool_unlink_timeout_s": 0.1}), _current(3))
    try:
        with plan.path.open("rb"):
            started = time.monotonic()
            with pytest.raises(PermissionError) as caught:
                plan.discard()
            assert 0.1 <= time.monotonic() - started < 2
            assert str(plan.path) in caught.value.filename and "0.1" in str(caught.value)
            assert str(caught.value).count("WinError 32") == 1
            assert str(caught.value).count(repr(caught.value.filename)) == 1
    finally:
        plan.discard()


def _plan_of(root: Path, rows: list[dict[str, object]]) -> Plan:
    current = CurrentExport(
        latest={"attempt_id": "a"},
        manifests={"a": pa.Table.from_pylist(rows, schema=SCHEMA)},
        manifest_sha256={},
    )
    return build_plan(apply_settings(root, **{"apply.chunk_ops": 2}), current)


def test_one_row_reaching_a_folder_twice_is_not_a_collision(root: Path) -> None:
    row = {"relative_path": "d/1.jpg", "remove": False, "tags": ["Cat", "Cat"], "content_id": "x"}
    plan = _plan_of(root, [row])
    try:
        assert [d.name for d in plan.ops[0].destinations] == ["1.jpg", "1.jpg"] and plan.suffixed == 0
    finally:
        plan.discard()


def test_a_suffixed_name_that_meets_a_natural_name_refuses_the_plan(root: Path) -> None:
    def untagged(*paths: str) -> list[dict[str, object]]:
        return [{"relative_path": p, "remove": False, "tags": [], "content_id": "x"} for p in paths]

    probe = _plan_of(root, untagged("a/x.jpg", "b/x.jpg"))
    taken = probe.ops[0].destinations[0].name  # x~<8 hex>.jpg of the first row
    probe.discard()
    with pytest.raises(ApplyRefused, match="after the collision suffix"):
        _plan_of(root, untagged("a/x.jpg", "b/x.jpg", f"c/{taken}"))
    assert not list(apply_settings(root).journal.glob(".plan-spool-*"))  # the refused plan left no spool


def test_pending_chunks_are_exact_skip_free_and_count_earlier_work(root: Path) -> None:
    from curation.apply.execute import _pending_chunks  # here, so the module also imports on the old bytes

    settings = apply_settings(root, **{"apply.chunk_ops": 4})
    rows = [{"relative_path": f"d/{i}.jpg", "remove": False, "tags": [], "content_id": "x"} for i in range(9)]
    rows.append({"relative_path": "../bad", "remove": False, "tags": [], "content_id": "x"})  # a skip
    current = CurrentExport(
        latest={"attempt_id": "a"},
        manifests={"a": pa.Table.from_pylist(rows, schema=SCHEMA)},
        manifest_sha256={},
    )
    plan = build_plan(settings, current)
    try:
        ids = [op.op_id for op in plan.ops]
        earlier: set[str] = set()
        chunks = list(_pending_chunks(plan, settings, {ids[0], "not-in-plan"}, earlier))
        assert [len(c) for c in chunks] == [4, 4]  # 9 rows - 1 done earlier = 8; the skip is never pending
        assert earlier == {ids[0]}
        assert all(op.kind != "skip" for c in chunks for op in c)
    finally:
        plan.discard()


def test_a_killed_planners_spool_is_swept_by_the_next_run(root: Path) -> None:
    """Codex probe (AF24-C5): a planner that dies inside the Parquet writer leaves an unreadable spool; the next run
    removes it under the journal lock (old bytes: the spool survives the successful run)."""
    w = make_world(root)
    settings = apply_settings(root)
    tests = Path(__file__).parent.parent
    paths = [str(tests.parent / "src"), str(tests), *(str(p) for p in sorted(tests.iterdir()) if p.is_dir())]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(paths), "PYTHONDONTWRITEBYTECODE": "1"}
    child = str(Path(__file__).with_name("spool_child.py"))
    for _ in range(2):  # two killed planners, two leftovers
        done = subprocess.run(
            [sys.executable, "-X", "faulthandler", "-B", child, str(root)],
            env=env,
            capture_output=True,
            timeout=120,
            check=False,
        )
        assert done.returncode == 23, done.stderr.decode(errors="replace")[-600:]
    left = sorted(settings.journal.glob(".plan-spool-*.parquet"))
    assert len(left) == 2 and all(p.stat().st_size > 0 for p in left)
    keep = settings.journal / ".plan-spool-note.txt"  # not a spool name: never touched
    keep.write_text("x", encoding="utf-8")
    run_apply(w.store, settings)
    assert not list(settings.journal.glob(".plan-spool-*.parquet")) and keep.exists()


def test_the_plan_file_keeps_the_plan_schema_with_its_list_child_names(root: Path) -> None:
    plan = build_plan(apply_settings(root), _current(3))
    try:
        # Codex P3: the Parquet round trip renamed list children `item` -> `element` (Schema.equals ignores it)
        assert str(plan.table().schema) == str(PLAN_SCHEMA)
        assert plan.table().schema.field("destinations").type.value_field.name == "item"
    finally:
        plan.discard()


def test_chunk_ops_is_bounded_by_the_arrow_batch_size(root: Path) -> None:
    too_big = {"apply.chunk_ops": MAX_CHUNK_OPS + 1}  # old bytes: accepted, then OverflowError in planning
    with pytest.raises(ApplyConfigError, match="apply.chunk_ops must be an integer from 1 to"):
        apply_settings(root, **too_big)
    plan = build_plan(apply_settings(root, **{"apply.chunk_ops": MAX_CHUNK_OPS}), _current(10))
    try:
        assert plan.rows == 10 and [len(b) for b in plan.batches(MAX_CHUNK_OPS)] == [10]
    finally:
        plan.discard()


def test_a_failing_chunk_closes_the_plan_file_reader_at_once(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.apply import execute

    w = make_world(root)
    closed: list[bool] = []
    real = Plan.batches

    def tracked(self: Plan, size: int) -> Iterator[list[Any]]:
        try:
            yield from real(self, size)
        finally:
            closed.append(True)

    def boom(*args: object) -> list[dict[str, Any]]:
        raise RuntimeError("test: a chunk failed")

    monkeypatch.setattr(Plan, "batches", tracked)
    monkeypatch.setattr(execute, "_run_chunk", boom)
    settings = apply_settings(root, **{"apply.chunk_ops": 1, "apply.workers": 1})
    with pytest.raises(RuntimeError, match="a chunk failed") as info:
        run_apply(w.store, settings, execute=True, s8=w.s8_check())
    assert info.value is not None and closed == [True]  # old bytes: still open while the traceback lives


def test_execute_streams_the_plan_file_and_never_lists_every_operation(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(root)

    def refused(self: Plan) -> list[object]:
        raise AssertionError("execution materialised every operation")

    monkeypatch.setattr(Plan, "ops", property(refused))
    settings = apply_settings(root, **{"apply.chunk_ops": 1, "apply.workers": 2})
    result = run_apply(w.store, settings, execute=True, s8=w.s8_check())
    assert result.counts == {"done_earlier": 0, "done": 9, "conflict": 0, "failed": 0}, result.text()
    assert not list(settings.journal.glob(".plan-spool-*"))  # published as the plan file, no spool left
    again = run_apply(w.store, settings, execute=True, s8=w.s8_check())
    assert again.counts == {"done_earlier": 9, "done": 0, "conflict": 0, "failed": 0}, again.text()
