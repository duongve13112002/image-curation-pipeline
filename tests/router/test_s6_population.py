"""T-S6POP (R-031, R-001): S6 refuses a representative table that S5 did not build for THIS profile.

The table (`dedup_rep/all`) is data-root wide. After S5 was rebuilt for source b in the data root of sources a and b, the
router for source a used to route every representative as an orphan (warning only) and S7 queued nothing; with S5 built for
a only and the profile a+b, the clusters of b vanished with no orphan and no warning at all. The decode pass and S5 are the
real stages; the only labelled double is `S5Memory` (the S5 numeric inputs, singleton clusters)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from s6_helpers import s6_settings

from c_helpers import s3_settings
from curation.decode import DecodeSettings
from curation.flags import rep_hash, run_s5
from curation.router import (
    RouterInputError,
    RouterPopulationError,
    StorageInputs,
    read_routing,
    run_router,
)
from curation.router.tables import INDEX_SHARD, INDEX_STAGE
from curation.storage import Storage
from s5_helpers import S5Image, S5Memory, s5_inputs, s5_settings
from stage_helpers import jpeg, open_store, profile_values, run_inline, write_tree

NAMES = {"a": ["a1", "a2"], "b": ["b1", "b2", "b3"]}
ORDER = ["folder_mode_first", "not_rejected", "resolution", "iqa", "file_bytes"]
OTHER_ORDER = ["resolution", "file_bytes", "iqa"]


def source(root: Path, sid: str) -> dict[str, Any]:
    return {"id": sid, "root": str(root / "in" / sid), "mode": "free_style", "info_root": None}


def sources(root: Path, ids: list[str]) -> dict[str, Any]:
    return {"input.sources": [source(root, s) for s in ids]}


@pytest.fixture
def world(root: Path) -> Storage:
    """Two sources decoded in one data root (a: 2 images, b: 3 images)."""
    seed = 0
    for sid, names in NAMES.items():
        for n in names:
            seed += 1
            write_tree(root / "in" / sid, {f"{n}.jpg": jpeg(seed=seed)})
    values = profile_values(root, root / "in")
    values["input"]["sources"] = [source(root, s) for s in NAMES]
    store = open_store(root)
    run_inline(store, DecodeSettings.from_values(values))
    return store


def s5_for(root: Path, ids: list[str], order: list[str]) -> Any:
    return s5_settings(root, **sources(root, ids), **{"dedup.representative_order": order})


def build_s5(
    root: Path, ids: list[str], order: list[str] = ORDER, digest: str = "sha256:test-inputs-1"
) -> None:
    """The real S5 stages over the images of `ids`, every image its own cluster (the S4 double of `S5Memory`). Another
    `digest` is another S5 input state: the representative table is committed again as a new attempt."""
    images = [
        S5Image(n, width=900 - i, height=900, files=((sid, f"{n}.jpg", "ok"),))
        for sid in ids
        for i, n in enumerate(NAMES[sid])
    ]
    clusters = {img.name: img.name for img in images}
    summary = run_s5(
        open_store(root),
        s5_for(root, ids, order),
        provider=S5Memory(s5_inputs(images, clusters=clusters), digest=digest),
    )
    assert [p.status for p in summary.phases][1] in ("done", "resumed")


def route(root: Path, ids: list[str], order: list[str] = ORDER) -> Any:
    """S6 for the profile `ids` (free-style sources: no S3 chain, no calibrator)."""
    store = open_store(root)
    inputs = StorageInputs(store, s3_settings(root, **sources(root, ids)), rep_hash(s5_for(root, ids, order)))
    rs = s6_settings(**{"input.sources": [{"id": s, "mode": "free_style"} for s in ids]})
    try:
        return run_router(store, rs, inputs, relations=None)
    finally:
        store.close()


def nothing_routed(root: Path) -> bool:
    store = open_store(root)
    try:
        return store.read_state(INDEX_STAGE, INDEX_SHARD) is None
    finally:
        store.close()


def test_t014_a_table_built_for_the_other_source_is_refused_before_any_routing(
    root: Path, world: Storage
) -> None:
    build_s5(root, ["b"])  # S4/S5 rebuilt for b; the router runs for a
    with pytest.raises(RouterPopulationError) as err:
        route(root, ["a"])
    text = str(err.value)
    assert "profile sources: a" in text and "sources in the table: b (3 clusters)" in text
    assert "python -m curation score" in text and str(root) not in text  # the next command; no path
    assert nothing_routed(root)  # refused before any shard work


def test_a_table_built_for_a_subset_of_the_sources_is_refused(root: Path, world: Storage) -> None:
    """S5 for a only, profile a+b: before the check the clusters of b were lost with no orphan and no warning."""
    build_s5(root, ["a"])
    with pytest.raises(RouterPopulationError) as err:
        route(root, ["a", "b"])
    assert "profile sources: a, b" in str(err.value) and "sources in the table: a (2 clusters)" in str(
        err.value
    )
    assert nothing_routed(root)


def test_a_table_built_for_a_superset_of_the_sources_is_refused(root: Path, world: Storage) -> None:
    build_s5(root, ["a", "b"])
    with pytest.raises(RouterPopulationError):
        route(root, ["a"])


def test_the_same_sources_with_another_representative_order_are_refused(root: Path, world: Storage) -> None:
    build_s5(root, ["a", "b"])
    with pytest.raises(RouterPopulationError, match="the sources match"):
        route(root, ["a", "b"], OTHER_ORDER)


def test_a_table_built_for_the_profile_is_routed_and_every_cluster_has_a_row(
    root: Path, world: Storage
) -> None:
    """Non-default override: the profile's own source set (a+b, then a alone after S5 was rebuilt) is accepted."""
    build_s5(root, ["a", "b"])
    both = route(root, ["a", "b"])
    assert both.unrouted == [] and "REPRESENTATIVE_UNROUTED" not in both.warnings
    build_s5(root, ["a"])
    only_a = route(root, ["a"])
    assert only_a.unrouted == [] and "REPRESENTATIVE_UNROUTED" not in only_a.warnings
    store = open_store(root)
    assert sorted(r["cluster_id"] for t in read_routing(store, ["a"])[0] for r in t.to_pylist()) == [
        "sha256:a1",
        "sha256:a2",
    ]
    store.close()


def test_s5_and_s6_rerun_with_the_same_profile_resume_and_are_accepted(root: Path, world: Storage) -> None:
    build_s5(root, ["a", "b"])
    first = route(root, ["a", "b"])
    build_s5(root, ["a", "b"])  # S5 resumes: the same attempt, the same hash
    again = route(root, ["a", "b"])
    assert {s.status for s in first.shards} == {"done"} and {s.status for s in again.shards} == {"resumed"}


def test_the_reader_refuses_on_every_entry_point_not_only_the_digest(root: Path, world: Storage) -> None:
    build_s5(root, ["b"])
    store = open_store(root)
    inputs = StorageInputs(
        store, s3_settings(root, **sources(root, ["a"])), rep_hash(s5_for(root, ["a"], ORDER))
    )
    with pytest.raises(RouterPopulationError):
        inputs.representatives()
    with pytest.raises(RouterPopulationError):
        inputs.digest()
    store.close()


def swapped_after_digest(root: Path, ids: list[str], swap: Any) -> tuple[StorageInputs, Any]:
    """A reader for the profile `ids` whose `digest()` is followed by `swap()` (S5 commits a state in between), and the
    router settings; the stage then reads the representative data after the swap (the Codex probe of F1)."""
    store = open_store(root)
    inputs = StorageInputs(store, s3_settings(root, **sources(root, ids)), rep_hash(s5_for(root, ids, ORDER)))
    digest = inputs.digest

    def digest_then_swap() -> str:
        value = digest()
        swap()
        return value

    inputs.digest = digest_then_swap  # type: ignore[method-assign]  # test hook: the replacement point
    return inputs, s6_settings(**{"input.sources": [{"id": s, "mode": "free_style"} for s in ids]})


def test_f1_a_state_for_other_sources_committed_after_the_digest_is_refused(
    root: Path, world: Storage
) -> None:
    build_s5(root, ["a"])
    inputs, rs = swapped_after_digest(root, ["a"], lambda: build_s5(root, ["b"]))
    with pytest.raises(RouterPopulationError, match="sources in the table: b"):
        run_router(inputs.store, rs, inputs, relations=None)
    inputs.store.close()
    assert nothing_routed(root)  # no shard was written from the replaced table


def test_f1_a_new_attempt_for_the_same_sources_committed_after_the_digest_is_refused(
    root: Path, world: Storage
) -> None:
    """The hash still matches, but the rows would not be those of the attempt in the S6 input digest."""
    build_s5(root, ["a"])
    inputs, rs = swapped_after_digest(
        root, ["a"], lambda: build_s5(root, ["a"], digest="sha256:test-inputs-2")
    )
    with pytest.raises(RouterInputError, match="changed during this run"):
        run_router(inputs.store, rs, inputs, relations=None)
    inputs.store.close()
    assert nothing_routed(root)


def test_the_pinned_attempt_is_read_again_without_refusal_when_nothing_changed(
    root: Path, world: Storage
) -> None:
    build_s5(root, ["a"])
    inputs, _ = swapped_after_digest(root, ["a"], lambda: None)
    inputs.digest()
    assert inputs.representatives().num_rows == 2 and inputs.representatives().num_rows == 2
    inputs.store.close()


def test_none_reads_the_table_unchecked_for_the_read_only_collectors(root: Path, world: Storage) -> None:
    """`None` is only for the fit collectors that route nothing; it does not refuse a table of another population."""
    build_s5(root, ["b"])
    store = open_store(root)
    reps = StorageInputs(store, s3_settings(root, **sources(root, ["a"])), None).representatives()
    store.close()
    assert sorted(reps["source_id"].to_pylist()) == ["b", "b", "b"]
