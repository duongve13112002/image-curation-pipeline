"""S4 over the REAL readers: a synthetic tree decoded by the real S0/S1 pass and described by the GPU pass with the
labelled model doubles (`gp_doubles.py`, thread workers), then `run_dedup` with the default `StorageInputs`.

Platform note: the storage layer, the decode pass and the GPU pass are the ones their own tests run on Linux; nothing
here uses a GPU, spawn or a 3.12-only call."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from curation.decode import DecodeSettings
from curation.dedup import DedupInputError, DedupSettings, StorageInputs, run_dedup
from curation.dedup.tables import CENTER_STAGE, CLUSTERS_STAGE
from curation.gpu_pass import GpuPassSettings
from curation.storage import Storage
from dd_helpers import committed, dd_values, fresh_store, settings_of
from gp_doubles import FaultPlan
from gp_helpers import gp_values, rewrite_decode_column, run_pass
from stage_helpers import jpeg, profile_values, run_inline, write_tree


def test_pairs_input_digest_default_pin() -> None:
    from curation.dedup.run import digest_of

    assert digest_of("dedup_pairs.input.v1", "center", 0, 64, 100) == (
        "sha256:007487e236e916f3a7bcc64d8377b993e35b49e506d642eec4f51da11c788742"
    )


def prepared(root: Path) -> tuple[Storage, GpuPassSettings]:
    """Seven distinct images, one of them also stored in a second folder (the same bytes, two occurrences)."""
    files = {f"c1/img{i}.jpg": jpeg(seed=i + 1) for i in range(7)}
    files["c2/copy_of_img0.jpg"] = files["c1/img0.jpg"]
    write_tree(root / "in", files)
    store = fresh_store(root)
    run_inline(store, DecodeSettings.from_values(profile_values(root, root / "in")))
    gpu = GpuPassSettings.from_values(gp_values(root))
    log = root / "events"
    log.mkdir()
    run_pass(store, gpu, FaultPlan(str(log)))
    return store, gpu


@pytest.mark.parametrize(
    ("filename", "column", "change"),
    [
        ("features.parquet", "phash144", lambda value: bytes([value[0] ^ 1]) + value[1:]),
        ("files.parquet", "relative_path", lambda value: value + ".changed"),
    ],
)
def test_decode_columns_invalidate_center_without_s2_recompute(
    root: Path, filename: str, column: str, change: Callable[[Any], Any]
) -> None:
    store, gpu = prepared(root)
    settings = settings_of(root)
    assert run_dedup(store, settings).phases[0].status == "done"
    rewrite_decode_column(store, filename, column, change)
    from curation.gpu_pass import check_current

    check_current(store, gpu, "main")
    assert run_dedup(store, settings).phases[0].status == "done"


def test_the_stage_reads_the_decode_and_gpu_pass_tables_and_counts_the_occurrences(root: Path) -> None:
    store, _ = prepared(root)
    summary = run_dedup(store, settings_of(root))
    assert [p.status for p in summary.phases] == ["done", "done", "done"]
    assert summary.phases[0].counts["nodes"] == 7  # eight files, seven contents
    rows = committed(store, CLUSTERS_STAGE, "all", "clusters.parquet")
    assert len(rows) == 7 and sum(r["n_occurrences"] for r in rows) == 8
    assert {r["n_occurrences"] for r in rows} == {1, 2}
    nodes = committed(store, CENTER_STAGE, "corpus", "nodes.parquet")
    twice = [r for r in nodes if r["n_occurrences"] == 2]
    assert len(twice) == 1 and twice[0]["first_relative_path"] == "c1/img0.jpg"  # listing order: c1 before c2
    assert all(r["thumb_shard"] and r["thumb_offset"] is not None for r in nodes)
    again = run_dedup(fresh_store(root), settings_of(root))
    assert [p.status for p in again.phases] == ["resumed", "resumed", "resumed"]


def test_a_recommitted_gpu_pass_shard_changes_the_input_digest_and_recenters(root: Path) -> None:
    store, gpu = prepared(root)
    settings = settings_of(root)
    first = StorageInputs(store, settings).digest()
    assert run_dedup(store, settings).phases[0].status == "done"
    assert run_dedup(fresh_store(root), settings).phases[0].status == "resumed"  # same inputs: nothing to do
    # the same pass runs again with resume off: the same decode inputs, the same stage hash and the same descriptors,
    # but a new attempt on every shard (the only thing that differs)
    log = root / "events2"
    log.mkdir()
    run_pass(fresh_store(root, resume=False), gpu, FaultPlan(str(log)))
    assert StorageInputs(fresh_store(root), settings).digest() != first
    summary = run_dedup(fresh_store(root), settings)
    assert [p.status for p in summary.phases] == [
        "done",
        "done",
        "done",
    ]  # recentred, every pairs block redone


def test_a_missing_gpu_pass_is_refused_with_the_stage_to_run_first(root: Path) -> None:
    write_tree(root / "in", {"c1/a.jpg": jpeg(seed=1)})
    store = fresh_store(root)
    run_inline(store, DecodeSettings.from_values(profile_values(root, root / "in")))
    with pytest.raises(DedupInputError, match="run the earlier stage first"):
        run_dedup(store, settings_of(root))


def test_a_decode_pass_that_changed_after_the_gpu_pass_is_refused(root: Path) -> None:
    store, _ = prepared(root)
    write_tree(root / "in", {"c1/img9.jpg": jpeg(seed=99)})
    run_inline(store, DecodeSettings.from_values(profile_values(root, root / "in")))
    with pytest.raises(DedupInputError, match="run the earlier stage first"):
        run_dedup(store, settings_of(root))


def test_the_memory_budget_applies_to_the_real_reader(root: Path) -> None:
    store, _ = prepared(root)
    tiny = settings_of(root, **{"dedup.candidate_search.max_resident_gb": 1e-9})
    with pytest.raises(DedupInputError, match="max_resident_gb"):
        run_dedup(store, tiny)


def test_a_changed_descriptor_model_makes_the_gpu_pass_stale_for_the_stage(root: Path) -> None:
    store, _ = prepared(root)
    values = dd_values(root)
    values["models"]["sscd-disc-mixup"]["revision"] = "rev-b"  # the committed descriptors name rev-a
    with pytest.raises(
        DedupInputError, match="run the earlier stage first"
    ):  # the S2 reader refuses the changed hash
        run_dedup(store, DedupSettings.from_values(values))


def test_descriptors_of_another_model_inside_the_committed_tables_are_refused(root: Path) -> None:
    store, _ = prepared(root)
    s = settings_of(root)
    other = dataclasses.replace(s, descriptor=dataclasses.replace(s.descriptor, revision="rev-z"))
    with pytest.raises(DedupInputError, match="expected only"):
        run_dedup(store, other)


# ---- T-CROP (decision 213): the main-model embeddings through the real reader -------------------------------------
CROP_ON: dict[str, Any] = {
    "dedup.crop_copies.enabled": True,
    "dedup.crop_copies.band": {"sscd_cosine_min": 0.7, "semantic_cosine_min": 0.5},
    "dedup.near_dup.start.sscd_cosine_min": 0.6,
}


def test_the_crop_option_reads_the_stored_main_embeddings_and_writes_the_semantic_cosine(root: Path) -> None:
    store, _ = prepared(root)
    summary = run_dedup(store, settings_of(root, **CROP_ON))
    assert [p.status for p in summary.phases] == ["done", "done", "done"]
    from curation.dedup import read_audit

    audit = read_audit(store, settings_of(root, **CROP_ON))
    assert "sem_cos" in audit.column_names
    assert all(v is None or -1.0 <= v <= 1.0 for v in audit["sem_cos"].to_pylist())


def test_the_corpus_digest_follows_the_semantic_model_only_while_the_option_is_on(root: Path) -> None:
    store, _ = prepared(root)
    off, on = settings_of(root), settings_of(root, **CROP_ON)
    assert StorageInputs(store, on).digest() != StorageInputs(store, off).digest()
    assert on.semantic is not None
    other = dataclasses.replace(on, semantic=dataclasses.replace(on.semantic, revision="rev-z"))
    assert StorageInputs(store, other).digest() != StorageInputs(store, on).digest()


def test_main_embeddings_of_another_model_inside_the_committed_tables_are_refused(root: Path) -> None:
    store, _ = prepared(root)
    s = settings_of(root, **CROP_ON)
    assert s.semantic is not None
    other = dataclasses.replace(s, semantic=dataclasses.replace(s.semantic, revision="rev-z"))
    with pytest.raises(DedupInputError, match="main embeddings of .* expected only"):
        run_dedup(store, other)


def test_the_memory_budget_counts_the_main_embeddings_too(root: Path) -> None:
    store, _ = prepared(root)
    descriptors = 7 * 8 * 2  # seven contents, the double's descriptor width 8, float16
    budget = {"dedup.candidate_search.max_resident_gb": (descriptors + 8) / 2**30}
    run_dedup(store, settings_of(root, **budget))  # the option is off: the descriptors alone fit
    with pytest.raises(DedupInputError, match="main-embedding matrices exceed"):
        run_dedup(store, settings_of(root, **budget, **CROP_ON))
