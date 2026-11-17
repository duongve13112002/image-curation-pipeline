"""T-ROOTFREE (decision 307) in S8 and the review export's own-concept lookup, over the labelled `MemInputs` double: an
occurrence directly in a folder-mode root is decided exactly like the same occurrence of a free-style source (general
filters only, a plain keep, no tag), never as an unrouted folder item. Differential columns that may differ: the
occurrence id and the representative's occurrence id (source id and path) only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from s8_helpers import (
    MemInputs,
    cluster_row,
    feature_row,
    file_row,
    flag_row,
    route_row,
    routing_table,
    settings,
)

from curation.decision import run_decisions
from curation.decision.run import shard_id
from curation.decision.tables import DECISIONS_FILE, STAGE
from stage_helpers import open_store

S = settings()
OCC_KEYS = ("occurrence_id", "rep_occurrence_id")


def _world(source: str) -> MemInputs:
    """Three root files of `source`: a general-only representative, one with a `review` flag and one routed `uncertain`
    with a member-folder candidate (S6's free-style row); concept 0 of source `a` exists, so a tag could be given."""
    w = MemInputs()
    w.keywords = {("a", 0): ("Cat", "Feline")}
    w.folders = {("a", 0): ("cats", "cats")}
    files = [file_row(source, f"r{i}.jpg", f"c{i}") for i in (1, 2, 3)]
    w.add_shard(source, "s1", files, [feature_row(f"c{i}", offset=10 * i) for i in (1, 2, 3)])
    for i in (1, 2, 3):
        w.cluster_rows.append(cluster_row(source, f"r{i}.jpg", f"c{i}", f"C{i}", (source, f"r{i}.jpg"), True))
    w.flag_rows.append(flag_row("c2", "blur", "review"))
    w.routing_tables = [
        routing_table(
            [
                route_row("C1", "c1", source, "r1.jpg", "general_only", None, priority=None),
                route_row("C2", "c2", source, "r2.jpg", "general_only", None, priority=None),
                route_row(
                    "C3", "c3", source, "r3.jpg", "uncertain", None, candidates=[("a", 0, None)], priority=1.0
                ),
            ]
        )
    ]
    return w


def _decided(root: Path, source: str) -> dict[str, dict[str, Any]]:
    store, w = open_store(root), _world(source)
    run_decisions(store, S, w, run_id="r1")
    (ref,) = w.shards()
    state = store.read_state(STAGE, shard_id(ref))
    assert state is not None
    key = next(f.key for f in state.files if f.key.rpartition("/")[2] == DECISIONS_FILE)
    return {r["occurrence_id"]["relative_path"]: r for r in store.read_table(state, key).to_pylist()}


def test_a_root_occurrence_is_decided_exactly_as_a_free_style_one(root: Path) -> None:
    in_root = _decided(root / "a", "a")
    as_free = _decided(root / "f", "f")
    assert set(in_root) == set(as_free) == {"r1.jpg", "r2.jpg", "r3.jpg"}
    for path in in_root:
        a = {k: v for k, v in in_root[path].items() if k not in OCC_KEYS}
        f = {k: v for k, v in as_free[path].items() if k not in OCC_KEYS}
        assert a == f, path
        assert in_root[path]["occurrence_id"]["source_id"] == "a"
    assert in_root["r1.jpg"]["outcome"] == "keep" and in_root["r1.jpg"]["tags"] == []
    assert "UNCERTAIN_CONCEPT" not in in_root["r1.jpg"]["reasons"]  # never an unrouted folder item
    assert in_root["r3.jpg"]["tags"] == []  # a member-folder candidate gives no tag to a free-style file


def test_the_review_export_gives_a_root_item_no_own_concept() -> None:
    """An unrouted folder-mode item takes its folder's concept as `own`; a root item has none (decision 307)."""
    from curation.review.export import _own_folder_concept

    by_folder = {("a", "cats"): 0, ("a", ""): 9}  # a stale root entry must not be found either
    folders: dict[tuple[str, int], tuple[str, str | None]] = {
        ("a", 0): ("cats", "cats"),
        ("a", 9): ("", None),
    }
    keywords: dict[tuple[str, int], tuple[str, ...]] = {("a", 0): ("Cat",), ("a", 9): ("photos",)}
    own = _own_folder_concept(
        {"source_id": "a", "relative_path": "cats/1.jpg"}, S, by_folder, folders, keywords
    )
    assert own is not None and own["concept_ordinal"] == 0
    assert (
        _own_folder_concept({"source_id": "a", "relative_path": "1.jpg"}, S, by_folder, folders, keywords)
        is None
    )


def test_the_occurrence_mode_is_free_style_only_in_a_folder_mode_root() -> None:
    assert S.occurrence_mode("a", "top.jpg") == "free_style"
    assert S.occurrence_mode("a", "cats/1.jpg") == "folder"
    assert S.occurrence_mode("a", "a/b/c.jpg") == "folder"
    assert S.occurrence_mode("f", "x/y.jpg") == "free_style"
