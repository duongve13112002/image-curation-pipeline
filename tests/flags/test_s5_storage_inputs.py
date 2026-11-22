"""S5 over the REAL readers: a synthetic tree decoded by the real S0/S1 pass and described by the GPU pass with the
labelled model doubles (`gp_doubles.py`, thread workers); the S4 tables are written by this test straight into S4's stage
(TEST DOUBLE of S4: faiss is not needed to test S5), then `run_s5` with the default `StorageFlagInputs`.

Platform note: the storage layer, the decode pass and the GPU pass are the ones their own tests run on Linux; nothing here
uses a GPU, spawn or a 3.12-only call."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from curation.decode import DecodeSettings, read_current_rows
from curation.dedup.tables import CLUSTERS_FILE, CLUSTERS_SCHEMA, CLUSTERS_STAGE, EDGES_FILE, EDGES_SCHEMA
from curation.flags import FlagsInputError, StorageFlagInputs, run_s5
from curation.flags.tables import FLAGS_FILE, FLAGS_STAGE, REP_FILE, REP_STAGE
from curation.gpu_pass import GpuPassSettings
from curation.storage import ShardState, Storage, shard_id_for
from gp_doubles import FaultPlan
from gp_helpers import gp_values, run_pass
from s5_helpers import s5_settings, s5_store
from stage_helpers import jpeg, profile_values, run_inline, write_tree

CLUSTER_SHARD = shard_id_for(CLUSTERS_STAGE, "all")


def s4_double(store: Storage) -> Callable[[], ShardState]:
    """Currency check double for the synthetic S4 commit written by this test."""

    def checked() -> ShardState:
        state = store.read_state(CLUSTERS_STAGE, CLUSTER_SHARD)
        assert state is not None
        return state

    return checked


def prepared(root: Path) -> tuple[Storage, GpuPassSettings]:
    """Seven distinct images (96 x 64), one of them also stored in a second folder (the same bytes, two occurrences)."""
    files = {f"c1/img{i}.jpg": jpeg(seed=i + 1) for i in range(7)}
    files["c2/copy_of_img0.jpg"] = files["c1/img0.jpg"]
    write_tree(root / "in", files)
    store = s5_store(root)
    run_inline(store, DecodeSettings.from_values(profile_values(root, root / "in")))
    gpu = GpuPassSettings.from_values(gp_values(root))
    log = root / "ev"
    log.mkdir()
    run_pass(store, gpu, FaultPlan(str(log)))
    return store, gpu


def content_ids(store: Storage) -> list[str]:
    out: list[str] = []
    for row in read_current_rows(store, "main", "files"):
        if row["content_id"] not in out:
            out.append(row["content_id"])
    return out


def write_s4(store: Storage, ids: list[str], *, drop: int = 0) -> None:
    """Clusters: images 0 and 1 form one cluster, every other image is alone; one `possible` edge joins images 2 and 3."""
    keep = ids[: len(ids) - drop]
    leader = {ids[1]: ids[0]}
    clusters = pa.table(
        {
            "content_id": keep,
            "cluster_id": [leader.get(c, c) for c in keep],
            "cluster_size": [2 if c in (ids[0], ids[1]) else 1 for c in keep],
            "n_occurrences": [1] * len(keep),
            "guard": ["none"] * len(keep),
            "embedding_status": ["ok"] * len(keep),
        },
        schema=CLUSTERS_SCHEMA,
    )
    a, b = sorted((ids[2], ids[3]))
    edges = pa.table(
        {
            "a": [a],
            "b": [b],
            "kind": ["possible"],
            "phash_dist": pa.array([9], type=pa.int16()),
            "sscd_cos": pa.array([0.85], type=pa.float32()),  # inside the band (12, 0.8): both signals close
            "via": pa.array([1], type=pa.int8()),
            "in_cluster": [False],
        },
        schema=EDGES_SCHEMA,
    )
    with store.shard_writer(CLUSTERS_STAGE, CLUSTER_SHARD, "sha256:s4-test", "sha256:s4-in") as w:
        w.write_parquet(CLUSTERS_FILE, clusters)
        w.write_parquet(EDGES_FILE, edges)


def rows(store: Storage, stage: str, name: str) -> list[dict[str, Any]]:
    state = store.read_state(stage, shard_id_for(stage, "all"))
    assert state is not None
    return list(
        store.read_table(state, next(f.key for f in state.files if f.key.endswith("/" + name))).to_pylist()
    )


def settings_for(root: Path) -> Any:
    # 96 x 64 images: the shorter side 64 is below 80; every score head of the doubles exists
    return s5_settings(root, **{"filters.min_side.flag_below": 80, "filters.blur.threshold": 0.5})


def test_s5_reads_the_decode_gpu_pass_and_s4_tables_and_writes_flags_and_the_representatives(
    root: Path,
) -> None:
    store, _ = prepared(root)
    write_s4(store, content_ids(store))
    summary = run_s5(store, settings_for(root), s4=s4_double(store))
    assert [(p.name, p.status) for p in summary.phases] == [("flags", "done"), ("dedup_rep", "done")]
    ran = {line.split()[0]: line.split()[1].rstrip(":") for line in summary.phases[0].lines}
    assert ran["min_side"] == "ran" and ran["blur"] == "ran" and ran["possible_dup"] == "ran"
    assert ran["nsfw"] == "ran" and ran["watermark"] == "ran" and ran["text_heavy"] == "not_run"
    flags = rows(store, FLAGS_STAGE, FLAGS_FILE)
    low = [r for r in flags if r["flag"] == "low_quality"]
    assert (
        len(low) == 7
        and {r["level"] for r in low} == {"below"}
        and {r["signal_value"] for r in low} == {64.0}
    )
    ids = content_ids(store)
    dup = sorted(r["content_id"] for r in flags if r["flag"] == "possible_dup")
    assert dup == sorted([ids[2], ids[3]])
    reps = rows(store, REP_STAGE, REP_FILE)
    assert len(reps) == 8 and sum(r["is_rep"] for r in reps) == 6  # eight files, six clusters
    first = next(
        r for r in reps if r["content_id"] == ids[0] and r["occurrence_id"]["relative_path"] == "c1/img0.jpg"
    )
    assert first["cluster_id"] == ids[0] and first["rep_occurrence_id"]["source_id"] == "main"
    again = run_s5(store, settings_for(root), s4=s4_double(store))
    assert [p.status for p in again.phases] == ["resumed", "resumed"]


def test_s5_a_recommitted_gpu_pass_changes_the_input_digest_and_reruns_both_stages(root: Path) -> None:
    store, gpu = prepared(root)
    write_s4(store, content_ids(store))
    settings = settings_for(root)
    first = StorageFlagInputs(store, settings, s4=s4_double(store)).digest()
    run_s5(store, settings, s4=s4_double(store))
    log = root / "ev2"
    log.mkdir()
    run_pass(
        s5_store(root, resume=False), gpu, FaultPlan(str(log))
    )  # same inputs, new attempts on every shard
    assert StorageFlagInputs(store, settings, s4=s4_double(store)).digest() != first
    assert [p.status for p in run_s5(store, settings, s4=s4_double(store)).phases] == ["done", "done"]


def test_s5_a_new_s4_commit_reruns_the_stages(root: Path) -> None:
    store, _ = prepared(root)
    ids = content_ids(store)
    write_s4(store, ids)
    settings = settings_for(root)
    run_s5(store, settings, s4=s4_double(store))
    write_s4(s5_store(root), ids)  # S4 committed again: a new attempt, the same content
    assert [p.status for p in run_s5(store, settings, s4=s4_double(store)).phases] == ["done", "done"]


def test_s5_without_s4_flags_commits_and_the_representative_stage_is_not_run(root: Path) -> None:
    store, _ = prepared(root)
    summary = run_s5(store, settings_for(root))
    assert [(p.name, p.status) for p in summary.phases] == [("flags", "done"), ("dedup_rep", "not_run")]
    assert [r["flag"] for r in rows(store, FLAGS_STAGE, FLAGS_FILE) if r["flag"] == "possible_dup"] == []


def test_s5_s4_clusters_that_do_not_cover_the_images_are_refused(root: Path) -> None:
    store, _ = prepared(root)
    write_s4(store, content_ids(store), drop=1)
    with pytest.raises(FlagsInputError, match="run S4 again"):
        run_s5(store, settings_for(root), s4=s4_double(store))


def test_s5_a_missing_gpu_pass_or_decode_pass_is_refused_with_the_stage_to_run_first(root: Path) -> None:
    write_tree(root / "in", {"c1/a.jpg": jpeg(seed=1)})
    store = s5_store(root)
    with pytest.raises(FlagsInputError, match="run the earlier stage first"):
        run_s5(store, settings_for(root))  # nothing decoded yet
    run_inline(store, DecodeSettings.from_values(profile_values(root, root / "in")))
    with pytest.raises(FlagsInputError, match="run the earlier stage first"):
        run_s5(store, settings_for(root))  # decoded, no GPU pass


def test_s5_a_decode_pass_that_changed_after_the_gpu_pass_is_refused(root: Path) -> None:
    store, _ = prepared(root)
    write_tree(root / "in", {"c1/img9.jpg": jpeg(seed=99)})
    run_inline(store, DecodeSettings.from_values(profile_values(root, root / "in")))
    with pytest.raises(FlagsInputError, match="run the earlier stage first"):
        run_s5(store, settings_for(root))


def test_s5_the_stage_names_are_the_documented_ones() -> None:
    assert (FLAGS_STAGE, REP_STAGE) == ("flags", "dedup_rep") and CLUSTERS_STAGE == "dedup_clusters"
