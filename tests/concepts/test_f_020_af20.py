"""F-020, R-031: an older failed block must not override the newly committed successful retry."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest
from test_ctxgen_stage import Rig, writer

from c_helpers import build_project, tinted_jpeg
from curation.concepts import context


@pytest.mark.parametrize("reverse", [False, True])
def test_old_partition_does_not_override_retry(monkeypatch: pytest.MonkeyPatch, reverse: bool) -> None:
    h = "sha256:test"
    blocks = [
        [{"stage_hash": h, "folder_key": "B", "status": "ok", "reasks": 0, "attempts": 1}],
        [{"stage_hash": h, "folder_key": "B", "status": "schema_invalid", "reasks": 0, "attempts": 1}],
    ]
    if reverse:
        blocks.reverse()

    # test double: isolate the reader with the actual block history after repartition and successful retry.
    class Store:
        def read_state(self, stage: str, shard: str) -> Any:
            for i in range(len(blocks)):
                if shard == context.block_shard_id("source", i):
                    return SimpleNamespace(stage_hash=h, index=i)
            return None

    monkeypatch.setattr(
        context, "read_listed_table", lambda store, state, name: pa.Table.from_pylist(blocks[state.index])
    )
    store: Any = Store()
    assert context.committed_rows(store, "source", h)["B"]["status"] == "ok"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    (
        "stale_status",
        "stale_reasks",
        "stale_attempts",
        "current_status",
        "current_reasks",
        "current_attempts",
    ),
    [
        ("not_asked", 0, 0, "schema_invalid", 0, 1),
        ("schema_invalid", 0, 1, "schema_invalid", 1, 2),
        ("schema_invalid", 0, 9, "schema_invalid", 1, 2),
        ("schema_invalid", 1, 2, "schema_invalid", 1, 3),
        ("image_error", 0, 0, "schema_invalid", 0, 1),
        ("schema_invalid", 3, 4, "no_usable_image", 0, 0),
    ],
)
def test_merge_keeps_progress_in_both_block_orders(
    monkeypatch: pytest.MonkeyPatch,
    reverse: bool,
    stale_status: str,
    stale_reasks: int,
    stale_attempts: int,
    current_status: str,
    current_reasks: int,
    current_attempts: int,
) -> None:
    h = "sha256:test"
    stale = dict(
        stage_hash=h, folder_key="B", status=stale_status, reasks=stale_reasks, attempts=stale_attempts
    )
    current = dict(
        stage_hash=h, folder_key="B", status=current_status, reasks=current_reasks, attempts=current_attempts
    )
    blocks = [[current], [stale]]
    if reverse:
        blocks.reverse()

    class Store:
        def read_state(self, stage: str, shard: str) -> Any:
            return next(
                (
                    SimpleNamespace(stage_hash=h, index=i)
                    for i in range(2)
                    if shard == context.block_shard_id("source", i)
                ),
                None,
            )

    monkeypatch.setattr(
        context, "read_listed_table", lambda store, state, name: pa.Table.from_pylist(blocks[state.index])
    )
    store: Any = Store()
    assert context.committed_rows(store, "source", h)["B"] == current


def test_interrupted_repartition_matches_uninterrupted(
    root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory
) -> None:
    files = {
        f"{name}/one.jpg": tinted_jpeg((40 + i * 30, 80, 120), i + 30)
        for i, name in enumerate(("a", "b", "c", "d"))
    }
    bad = writer(lambda name: [f"bad|{name}" if name == "c" else f"good-{name}"])
    interrupted = Rig(build_project(root, files), make_double(bad), tmp_path_factory.mktemp("v"))
    full_root = tmp_path_factory.mktemp("p") / "project"
    full_root.mkdir()
    full = Rig(build_project(full_root, files), make_double(bad), tmp_path_factory.mktemp("v"))
    interrupted.run(block_folders=2, max_calls=3, failed_reasks=1)
    interrupted.run(block_folders=3, max_calls=1, failed_reasks=1)
    settings, _ = interrupted.parts(block_folders=3, failed_reasks=1)
    h = context.stage_hash(interrupted.p.store.project_root, settings.create_context)
    partial = context.committed_rows(interrupted.p.store, "main", h).values()
    c_row = next(row for row in partial if row["folder"] == "c")
    assert (c_row["status"], c_row["reasks"], c_row["attempts"]) == ("unserializable", 1, 2)
    interrupted.run(block_folders=3, max_calls=20, failed_reasks=1)
    full.run(block_folders=3, max_calls=20, failed_reasks=1)

    def result(rig: Rig) -> dict[str, tuple[Any, ...]]:
        settings, _ = rig.parts(block_folders=3, failed_reasks=1)
        h = context.stage_hash(rig.p.store.project_root, settings.create_context)
        rows = context.committed_rows(rig.p.store, "main", h).values()
        return {r["folder"]: (r["status"], r["reasks"], r["attempts"]) for r in rows}

    assert result(interrupted) == result(full)
    assert (
        interrupted.concepts(block_folders=3, failed_reasks=1).keys()
        == full.concepts(block_folders=3, failed_reasks=1).keys()
    )
