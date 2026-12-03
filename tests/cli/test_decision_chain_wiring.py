"""Reproduction and regression tests for CLI decision-chain wiring (F-003, F-062, F-055)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from PIL import Image

import curation.cli.outcome as oc
from cli_helpers import write_ready
from curation.cli import compose
from curation.concepts import ConceptsSettings
from curation.concepts.compute import commit_shard
from curation.concepts.run import prepare_source, run_concepts, text_plan
from curation.concepts.tables import FILE_TEXT, STAGE_CONCEPTS, STAGE_TEXT, text_schema
from curation.concepts.tree import TreeInputs, TreeSettings, locate, open_tree
from curation.concepts.tree.pairs import canonical_pairs
from curation.concepts.tree.plan import (
    backend_identity,
    block_digest,
    block_shard_id,
    pairs_digest,
    pairs_shard_id,
    pairs_stage_hash,
    relations_stage_hash,
    verdicts_shard_id,
)
from curation.concepts.tree.relations import (
    CALLS_SCHEMA,
    FILE_CALLS,
    FILE_PAIRS,
    FILE_RELATIONS,
    FILE_REPORT,
    SOURCE_AGENT,
    SOURCE_MODEL,
    STAGE_PAIRS,
    STAGE_RELATIONS,
    STAGE_VERDICTS,
    Decision,
    relation_rows,
)
from curation.concepts.tree.review import VERDICT_COLUMNS, export_review, review_prefix
from curation.decision import DecisionNotRun, run_decisions
from curation.decode import DecodeSettings, read_index, run_decode_pass
from curation.dedup import DedupSettings, current_clusters, run_dedup
from curation.flags import FlagsSettings, rep_hash, run_dedup_rep, run_flags
from curation.gpu_pass.plan import STAGE as GPU_STAGE
from curation.gpu_pass.plan import plan_jobs
from curation.gpu_pass.stagehash import stage_hash_of as gpu_stage_hash_of
from curation.gpu_pass.tables import (
    DESCRIPTOR_FILE,
    EMBEDDING_FILE,
    INDEX_FILE,
    INDEX_SCHEMA,
    SCORES_FILE,
    SCORES_SCHEMA,
    STATUS_OK,
    vector_schema,
)
from curation.profile import Config, load_profile
from curation.review import ImportReport
from curation.router import RouterInputError, RouterSettings, run_router
from curation.router.artifact import body_sha256, canonical
from curation.router.calibrator import NULLABLE
from curation.router.calibrator import SCHEMA_ID as ROUTER_CAL_SCHEMA
from curation.router.inputs import digest_parts
from curation.storage import ShardState, Storage, StorageSettings
from curation.vlm.chunk_sets import ROUTING_PART, chunk_extent_digest, chunk_extent_shard
from curation.vlm.stage import expected_stage_hash
from curation.vlm.stage_settings import StageSettings
from curation.vlm.stage_tables import STAGE as VLM_STAGE


def _write_images(root: Path, folders: list[str]) -> None:
    """Create distinct tiny PNG images under `root/in/<folder>/img.png`."""
    for idx, folder in enumerate(folders):
        target = root / "in" / folder / f"{idx}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        color = ((idx * 73 + 31) % 255, (idx * 137 + 59) % 255, (idx * 193 + 97) % 255)
        Image.new("RGB", (32, 32), color).save(target)


def _unit_vectors(count: int, dim: int, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    mat = rng.normal(size=(count, dim)).astype(np.float32)
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    out: np.ndarray = (mat / norms).astype(np.float32)
    return out


def _seed_gpu_pass(store: Storage, cs: ConceptsSettings, source_ids: list[str]) -> None:
    """Commit valid GPU-pass shard tables for every planned S2 decode shard without loading ML weights."""
    main_slot = next(sl for sl in cs.gpu.slots if sl.slot == "main_embedding")
    copy_slot = next(sl for sl in cs.gpu.slots if sl.slot == "copy_descriptor")
    main_dim = int(main_slot.model.output_dim or 0)
    copy_dim = int(copy_slot.model.output_dim or 0)
    shash = gpu_stage_hash_of(cs.gpu)

    for source_id in source_ids:
        entry_by_shard = {e.shard_id: e for e in read_index(store, source_id)}
        for job in plan_jobs(store, cs.gpu, [source_id]):
            entry = entry_by_shard[job.shard_id]
            d_state = store.read_state("decode", entry.shard_id)
            assert d_state is not None
            feat_key = next(f.key for f in d_state.files if f.key.rpartition("/")[2] == "features.parquet")
            cids = store.read_table(d_state, feat_key)["content_id"].to_pylist()
            n = len(cids)
            emb = _unit_vectors(n, main_dim, seed=11)
            desc = _unit_vectors(n, copy_dim, seed=29)
            emb_table = pa.table(
                {
                    "content_id": cids,
                    "model_id": [main_slot.model.model_ref] * n,
                    "vector": pa.FixedSizeListArray.from_arrays(
                        pa.array(emb.reshape(-1), pa.float16()), main_dim
                    ),
                    "stage_hash": [shash] * n,
                },
                schema=vector_schema(main_dim),
            )
            desc_table = pa.table(
                {
                    "content_id": cids,
                    "model_id": [copy_slot.model.model_ref] * n,
                    "vector": pa.FixedSizeListArray.from_arrays(
                        pa.array(desc.reshape(-1), pa.float16()), copy_dim
                    ),
                    "stage_hash": [shash] * n,
                },
                schema=vector_schema(copy_dim),
            )
            idx_table = pa.table(
                {
                    "content_id": cids,
                    "status": [STATUS_OK] * n,
                    "problem": pa.array([None] * n, pa.string()),
                },
                schema=INDEX_SCHEMA,
            )
            with store.shard_writer(GPU_STAGE, job.shard_id, shash, job.input_digest) as w:
                w.write_parquet(INDEX_FILE, idx_table)
                w.write_parquet(EMBEDDING_FILE, emb_table)
                w.write_parquet(DESCRIPTOR_FILE, desc_table)
                w.write_parquet(SCORES_FILE, SCORES_SCHEMA.empty_table())


def _seed_concept_text_and_run_concepts(store: Storage, cs: ConceptsSettings, run_id: str) -> None:
    """Commit `concept_text` from deterministic unit vectors so `run_concepts` finishes on pure CPU numpy."""
    dim = int(cs.text.output_dim or 0)
    for src in cs.sources:
        prep = prepare_source(store, cs, src)
        t_shard, t_digest = text_plan(prep)
        vecs = _unit_vectors(len(prep.queries), dim, seed=42)
        table = pa.table(
            {
                "concept_ordinal": pa.array([q.concept_ordinal for q in prep.queries], pa.int32()),
                "kind": [q.kind for q in prep.queries],
                "text": [q.text for q in prep.queries],
                "text_hash": [q.text_hash for q in prep.queries],
                "vector": pa.FixedSizeListArray.from_arrays(pa.array(vecs.reshape(-1), pa.float32()), dim),
                "truncated": [False] * len(prep.queries),
                "text_model_id": [cs.text.model_ref] * len(prep.queries),
                "stage_hash": [prep.hashes.text] * len(prep.queries),
            },
            schema=text_schema(dim),
        )
        commit_shard(store, STAGE_TEXT, t_shard, prep.hashes.text, t_digest, {FILE_TEXT: table})
    run_concepts(store, cs, run_id=run_id, backend_name="numpy")


def _commit_tree_relations(
    store: Storage,
    config: Config,
    root: Path,
    source_id: str,
    pair_relations: dict[tuple[int, int], str],
) -> ShardState:
    """Commit one `concept_pairs` shard and one `concept_relations` block for `source_id`."""
    cs = ConceptsSettings.from_config(config)
    tree_cfg = TreeSettings.from_config(config)
    from curation.vlm.settings import VlmSettings

    ti = TreeInputs.build(cs, tree_cfg, VlmSettings.from_config(config, root, (tree_cfg.role,)))
    src = locate(store, ti, next(s for s in cs.sources if s.id == source_id))
    assert src.n_concepts >= 2
    vecs = _unit_vectors(src.n_concepts, 8, seed=7)
    pairs_list = sorted(pair_relations)
    # Construct canonical pairs rows matching `PAIRS_SCHEMA`.
    a_col = pa.array([p[0] for p in pairs_list], pa.int32())
    b_col = pa.array([p[1] for p in pairs_list], pa.int32())
    p_hash = pairs_stage_hash(cs, tree_cfg, src.n_concepts)
    pairs_tbl = pa.table(
        {
            "a": a_col,
            "b": b_col,
            "cosine": pa.array([0.85] * len(pairs_list), pa.float32()),
            "rank_a": pa.array([1] * len(pairs_list), pa.int32()),
            "rank_b": pa.array([1] * len(pairs_list), pa.int32()),
            "stage_hash": [p_hash] * len(pairs_list),
        },
        schema=canonical_pairs(vecs, np.array([[1]] * src.n_concepts, np.int64), p_hash, 10).schema,
    )
    p_digest = pairs_digest(src.text.attempt_id, src.digest)
    p_report = json.dumps({"source_id": source_id, "n_pairs": len(pairs_list)}, sort_keys=True).encode(
        "utf-8"
    )
    commit_shard(
        store,
        STAGE_PAIRS,
        pairs_shard_id(source_id),
        p_hash,
        p_digest,
        {FILE_PAIRS: pairs_tbl},
        {FILE_REPORT: p_report},
    )
    p_state = store.read_state(STAGE_PAIRS, pairs_shard_id(source_id))
    assert p_state is not None
    r_hash = relations_stage_hash(ti)
    bid = backend_identity(ti)
    answers = [{"relation": pair_relations[p]} for p in pairs_list]
    rel_tbl = relation_rows(pairs_list, answers, r_hash)
    calls_tbl = pa.table(
        {
            "a": [p[0] for p in pairs_list],
            "b": [p[1] for p in pairs_list],
            "status": ["ok"] * len(pairs_list),
            "relation": [pair_relations[p] for p in pairs_list],
            "request_hash": [None] * len(pairs_list),
            "scoring_mode": ["structured"] * len(pairs_list),
            "provider": [ti.backend.provider] * len(pairs_list),
            "model_id": [ti.backend.model_id] * len(pairs_list),
            "prompt_id": [ti.role.prompt_id] * len(pairs_list),
            "schema_hash": [ti.schema_hash] * len(pairs_list),
            "warnings": [[] for _ in pairs_list],
            "attempts": [1] * len(pairs_list),
            "latency_ms": [1.0] * len(pairs_list),
            "probe": [False] * len(pairs_list),
            "error": [None] * len(pairs_list),
            "backend_id": [bid] * len(pairs_list),
            "reasks": [0] * len(pairs_list),
            "stage_hash": [r_hash] * len(pairs_list),
        },
        schema=CALLS_SCHEMA,
    )
    b_shard = block_shard_id(source_id, 0, len(pairs_list))
    b_digest = block_digest(p_state.attempt_id, src.digest, 0, len(pairs_list))
    commit_shard(
        store,
        STAGE_RELATIONS,
        b_shard,
        r_hash,
        b_digest,
        {FILE_RELATIONS: rel_tbl, FILE_CALLS: calls_tbl},
    )
    return p_state


def _write_verdicts_file(store: Storage, prefix: str, batch_key: str, rows: list[dict[str, Any]]) -> str:
    """Write `verdicts-1.parquet` under `prefix` using `VERDICT_COLUMNS`."""
    batch = pq.read_table(pa.BufferReader(store.backend.read(batch_key)))
    batch_id = str(batch["batch_id"].to_pylist()[0])
    ordered: dict[str, list[Any]] = {name: [] for name in VERDICT_COLUMNS}
    for row in rows:
        for name in VERDICT_COLUMNS:
            if name == "batch_id":
                ordered[name].append(row.get("batch_id", batch_id))
            else:
                ordered[name].append(row.get(name))
    schema = pa.schema(
        [
            pa.field("a", pa.int32(), nullable=False),
            pa.field("b", pa.int32(), nullable=False),
            pa.field("verdict", pa.string(), nullable=False),
            pa.field("source", pa.string(), nullable=False),
            pa.field("agent", pa.string()),
            pa.field("model", pa.string()),
            pa.field("effort", pa.string()),
            pa.field("reason", pa.string()),
            pa.field("reviewed_at", pa.string()),
            pa.field("batch_id", pa.string(), nullable=False),
        ]
    )
    table = pa.table(ordered, schema=schema)
    key = f"{prefix}/verdicts-1.parquet"
    writer = store.open_writer(key)
    try:
        from curation.storage.tables import write_parquet

        write_parquet(writer, table)
        writer.commit()
    except BaseException:
        writer.abort()
        raise
    return key


def test_s7_inputs_of_eager_checks_s5_filter_freshness_f062(root: Path) -> None:
    """F-062: changing `filters.*` without rerunning S5 must be rejected by `s7_inputs_of` in eager mode."""
    _write_images(root, ["alpha", "beta"])
    base_over: dict[str, Any] = {
        "gpu_pass.schedule.mode": "eager",
        "concepts.run.compute": "cpu",
        "filters.blur.threshold": 0.05,
    }
    p1 = write_ready(root, base_over, name="eager1.yaml")
    c1 = load_profile(p1, project_root=root)
    p2 = write_ready(root, {**base_over, "filters.blur.threshold": 0.25}, name="eager2.yaml")
    c2 = load_profile(p2, project_root=root)

    f1, f2 = FlagsSettings.from_config(c1), FlagsSettings.from_config(c2)
    assert rep_hash(f1) == rep_hash(f2)

    store = Storage.open(StorageSettings.from_config(c1), root, "run-f062")
    try:
        run_decode_pass(store, DecodeSettings.from_config(c1))
        _seed_gpu_pass(store, ConceptsSettings.from_config(c1), ["crawl"])
        dedup = DedupSettings.from_config(c1)
        run_dedup(store, dedup)
        assert run_flags(store, f1, s4=lambda: current_clusters(store, dedup)).status == "done"
        assert run_dedup_rep(store, f1, s4=lambda: current_clusters(store, dedup)).status == "done"

        router2 = RouterSettings.from_config(c2)
        stage2 = StageSettings.from_config(c2, root)
        concepts2 = ConceptsSettings.from_config(c2)

        # Reproduction: changed filter threshold must fail when reading representatives in eager mode.
        s6_inputs, _ = compose.s7_inputs_of(store, c2, router2, stage2, concepts2, rep_hash(f2))
        with pytest.raises(RouterInputError, match="flags|S5"):
            s6_inputs.representatives()

        # Regression 1: rerunning S5 under c2 restores freshness.
        assert run_flags(store, f2, s4=lambda: current_clusters(store, dedup)).status == "done"
        assert run_dedup_rep(store, f2, s4=lambda: current_clusters(store, dedup)).status == "done"
        s6_ok, _ = compose.s7_inputs_of(store, c2, router2, stage2, concepts2, rep_hash(f2))
        assert s6_ok.representatives().num_rows == 2

        # Regression 2: lazy mode routes through lazy_hooks.election (refuses missing lazy election, not eager S5).
        p_lazy = write_ready(root, {"gpu_pass.schedule.mode": "lazy"}, name="lazy.yaml")
        c_lazy = load_profile(p_lazy, project_root=root)
        s6_lazy, _ = compose.s7_inputs_of(
            store,
            c_lazy,
            RouterSettings.from_config(c_lazy),
            StageSettings.from_config(c_lazy, root),
            ConceptsSettings.from_config(c_lazy),
            rep_hash(FlagsSettings.from_config(c_lazy)),
        )
        with pytest.raises(RouterInputError):
            s6_lazy.representatives()
    finally:
        store.close("run-f062")


def _write_router_calibrator(store: Storage, router: RouterSettings, model_id: str) -> None:
    """Commit a valid `logistic` calibrator artifact that routes everything high-confidence `keep`."""

    def head_doc(features: tuple[str, ...]) -> dict[str, Any]:
        return {
            "features": list(features),
            "fill": {f: 0.0 for f in features if f in NULLABLE},
            "coef": [0.0] * len(features),
            "intercept": 10.0,
        }

    doc: dict[str, Any] = {
        "schema": ROUTER_CAL_SCHEMA,
        "kind": router.kind,
        "identity": {
            "embedding_model_id": model_id,
            "fit_id": "fit-test",
            "evidence_report": "evidence/fit/fit-test/fit_evidence.md",
        },
        "heads": {
            "concept": head_doc(router.features),
            "keyword": head_doc(router.keyword_features),
        },
        "sha256": "",
    }
    doc["sha256"] = body_sha256(doc)
    w = store.open_writer(router.artifact)
    w.write(canonical(doc))
    w.commit()


def test_decision_inputs_wires_committed_concept_tree_f003(root: Path) -> None:
    """F-003: `decision_inputs` wires committed concept tree relations (and verdicts) into S8."""
    _write_images(root, ["animal", "dog"])
    profile = write_ready(
        root,
        {
            "gpu_pass.schedule.mode": "eager",
            "concepts.run.compute": "cpu",
            "router.calibrator.kind": "logistic",
        },
        name="tree-f003.yaml",
    )
    config = load_profile(profile, project_root=root)
    ds, cs = compose.decision_parts(config)
    store = Storage.open(StorageSettings.from_config(config), root, "run-f003")
    try:
        run_decode_pass(store, DecodeSettings.from_config(config))
        _seed_gpu_pass(store, cs, ["crawl"])
        _seed_concept_text_and_run_concepts(store, cs, "run-f003")

        # Regression 1: without committed `concept_pairs`, `relations()` returns None (decision 136).
        no_tree_inputs = compose.decision_inputs(store, config, ds, cs)
        assert no_tree_inputs.relations() is None

        # Reproduction: commit `concept_pairs` + `concept_relations` with (0, 1) -> "parent".
        _commit_tree_relations(store, config, root, "crawl", {(0, 1): "parent"})
        wired_inputs = compose.decision_inputs(store, config, ds, cs)
        rel_map_before = wired_inputs.relations()
        assert rel_map_before is not None
        rel_before = rel_map_before["crawl"]
        assert rel_before.n_concepts == 2
        assert rel_before.decisions[(0, 1)] == Decision("parent", SOURCE_MODEL)

        # Verify `run_decisions` accepts the wired `StorageDecisionInputs` with committed S4..S7 (0-chunk extent).
        dedup = DedupSettings.from_config(config)
        flags = FlagsSettings.from_config(config)
        run_dedup(store, dedup)
        run_flags(store, flags, s4=lambda: current_clusters(store, dedup))
        run_dedup_rep(store, flags, s4=lambda: current_clusters(store, dedup))
        router = RouterSettings.from_config(config)
        _write_router_calibrator(store, router, cs.main.model_ref)
        stage = StageSettings.from_config(config, root)
        s6_in, s7_in = compose.s7_inputs_of(store, config, router, stage, cs, rep_hash(flags))
        run_router(store, router, s6_in)
        _, routing_digest = s7_in.routing()
        with store.shard_writer(
            VLM_STAGE,
            chunk_extent_shard(ds.chunk_set),
            expected_stage_hash(stage),
            chunk_extent_digest(0),
            {ROUTING_PART: digest_parts(routing_digest)},
        ):
            pass
        assert run_decisions(store, ds, wired_inputs, run_id="run-f003").status in ("done", "resumed")

        # Regression 2: importing a tree verdict overrides the relation and changes `relations().digest`.
        tree_cfg = TreeSettings.from_config(config)
        from curation.vlm.settings import VlmSettings

        ti = TreeInputs.build(cs, tree_cfg, VlmSettings.from_config(config, root, (tree_cfg.role,)))
        chain = open_tree(store, ti, "crawl")
        # Commit an unlabelled contradiction-style verdict via review batch export + import.
        from curation.concepts.tree import import_verdicts
        from curation.concepts.tree.review import BATCH_SCHEMA
        from curation.storage.tables import write_parquet

        prefix = review_prefix("run-f003", "crawl")
        batch_key = f"{prefix}/batch-1.parquet"
        batch_tbl = pa.table(
            {
                "batch_id": ["1"],
                "a": pa.array([0], pa.int32()),
                "b": pa.array([1], pa.int32()),
                "a_folder": ["animal"],
                "a_keywords": [["animal"]],
                "a_description": pa.array([None], pa.string()),
                "b_folder": ["dog"],
                "b_keywords": [["dog"]],
                "b_description": pa.array([None], pa.string()),
                "model_relation": ["parent"],
                "model_status": ["ok"],
                "reasons": [["cycle"]],
                "cosine": pa.array([0.85], pa.float32()),
                "inputs_digest": [chain.src.digest],
            },
            schema=BATCH_SCHEMA,
        )
        bw = store.open_writer(batch_key)
        write_parquet(bw, batch_tbl)
        bw.commit()
        _write_verdicts_file(
            store,
            prefix,
            batch_key,
            [{"a": 0, "b": 1, "verdict": "unrelated", "source": SOURCE_AGENT}],
        )
        assert import_verdicts(store, ti, chain.src, "run-f003").committed is True
        rel_map_after = compose.decision_inputs(store, config, ds, cs).relations()
        assert rel_map_after is not None
        rel_after = rel_map_after["crawl"]
        assert rel_after.decisions[(0, 1)] == Decision("unrelated", SOURCE_AGENT)
        assert rel_after.digest != rel_before.digest

        # Regression 3: stale concepts state raises DecisionNotRun instead of reading stale tree relations.
        from curation.concepts.plan import concepts_shard_id

        with store.shard_writer(STAGE_CONCEPTS, concepts_shard_id("crawl"), "bogus-hash", "bogus-digest"):
            pass
        with pytest.raises(DecisionNotRun):
            compose.decision_inputs(store, config, ds, cs).relations()
    finally:
        store.close("run-f003")


def test_review_import_wires_concept_tree_verdicts_f055(root: Path) -> None:
    """F-055: `review-import` imports `concept-tree` verdicts, stays idempotent, and rejects bad files."""
    _write_images(root, ["c0", "c1", "c2"])
    profile = write_ready(
        root, {"gpu_pass.schedule.mode": "eager", "concepts.run.compute": "cpu"}, name="tree-f055.yaml"
    )
    config = load_profile(profile, project_root=root)
    ds, cs = compose.decision_parts(config)
    run_id = "run-f055"
    store = Storage.open(StorageSettings.from_config(config), root, run_id)
    try:
        run_decode_pass(store, DecodeSettings.from_config(config))
        _seed_gpu_pass(store, cs, ["crawl"])
        _seed_concept_text_and_run_concepts(store, cs, run_id)

        # Seed a conflicting tree ({0, 1} `same` with conflicting non-same edge -> F-054 exports (0, 1) too!).
        _commit_tree_relations(
            store,
            config,
            root,
            "crawl",
            {(0, 1): "same", (0, 2): "same", (1, 2): "sibling"},
        )
        tree_cfg = TreeSettings.from_config(config)
        from curation.vlm.settings import VlmSettings

        ti = TreeInputs.build(cs, tree_cfg, VlmSettings.from_config(config, root, (tree_cfg.role,)))
        chain = open_tree(store, ti, "crawl")
        exported = export_review(store, ti, chain, run_id)
        assert len(exported) == 1
        prefix = review_prefix(run_id, "crawl")

        # Write verdict breaking the mistaken `same` edge (0, 1) -> "unrelated".
        _write_verdicts_file(
            store,
            prefix,
            exported[0],
            [{"a": 0, "b": 1, "verdict": "unrelated", "source": SOURCE_AGENT}],
        )
    finally:
        store.close(run_id)

    runners = replace(compose.default_runners(), review_import=lambda *_a, **_kw: ImportReport())

    # Reproduction: CLI `review-import` imports the tree verdict file into `concept_verdicts`.
    res1 = compose.run_mode("review-import", config, root, run_id, runners)
    assert all(o.status not in (oc.FAILED, oc.SKIPPED) for o in res1)
    assert any(
        o.status == oc.DONE
        and (
            "concept-tree (crawl): 1 verdict file(s), 1 new or changed" in o.detail
            or "concept-tree (crawl): 1 verdict file(s), 1 new or changed" in "\n".join(o.lines)
        )
        for o in res1
    )

    check_store = Storage.open(StorageSettings.from_config(config), root, f"{run_id}-chk")
    try:
        v_state_1 = check_store.read_state(STAGE_VERDICTS, verdicts_shard_id("crawl"))
        assert v_state_1 is not None
    finally:
        check_store.close(f"{run_id}-chk")

    # Regression 1: idempotent rerun succeeds without committing a second attempt.
    res2 = compose.run_mode("review-import", config, root, run_id, runners)
    assert all(o.status not in (oc.FAILED, oc.SKIPPED) for o in res2)
    check_store2 = Storage.open(StorageSettings.from_config(config), root, f"{run_id}-chk2")
    try:
        v_state_2 = check_store2.read_state(STAGE_VERDICTS, verdicts_shard_id("crawl"))
        assert v_state_2 is not None and v_state_2.attempt_id == v_state_1.attempt_id

        # Regression 2: S8-only `review-import` run on a clean data_root skips tree import without tree shards.
        p_empty = write_ready(
            root,
            {
                "gpu_pass.schedule.mode": "eager",
                "concepts.run.compute": "cpu",
                "storage.data_root": "data-clean",
            },
            name="empty.yaml",
        )
        res_clean = compose.run_mode(
            "review-import",
            load_profile(p_empty, project_root=root),
            root,
            f"{run_id}-clean",
            runners,
        )
        assert all(o.status not in (oc.FAILED, oc.SKIPPED) for o in res_clean)

        # Regression 3: invalid verdict file fails `review-import` rather than silently succeeding.
        _write_verdicts_file(
            check_store2,
            prefix,
            exported[0],
            [{"a": 0, "b": 1, "verdict": "not_a_real_relation", "source": SOURCE_AGENT}],
        )
    finally:
        check_store2.close(f"{run_id}-chk2")

    res_bad = compose.run_mode("review-import", config, root, run_id, runners)
    assert any(o.status == oc.FAILED for o in res_bad)


def test_decision_inputs_verdict_commit_between_read_and_digest_f003(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-031: committing a tree verdict attempt between verdict read and S8 digest must not reuse stale rows."""
    _write_images(root, ["animal", "dog"])
    profile = write_ready(
        root,
        {
            "gpu_pass.schedule.mode": "eager",
            "concepts.run.compute": "cpu",
            "router.calibrator.kind": "logistic",
        },
        name="tree-verdict-race.yaml",
    )
    config = load_profile(profile, project_root=root)
    ds, cs = compose.decision_parts(config)
    run_id = "run-verdict-race"
    store = Storage.open(StorageSettings.from_config(config), root, run_id)
    try:
        run_decode_pass(store, DecodeSettings.from_config(config))
        _seed_gpu_pass(store, cs, ["crawl"])
        _seed_concept_text_and_run_concepts(store, cs, run_id)
        _commit_tree_relations(store, config, root, "crawl", {(0, 1): "sibling"})

        dedup = DedupSettings.from_config(config)
        flags = FlagsSettings.from_config(config)
        run_dedup(store, dedup)
        run_flags(store, flags, s4=lambda: current_clusters(store, dedup))
        run_dedup_rep(store, flags, s4=lambda: current_clusters(store, dedup))
        router = RouterSettings.from_config(config)
        _write_router_calibrator(store, router, cs.main.model_ref)
        stage = StageSettings.from_config(config, root)
        s6_in, s7_in = compose.s7_inputs_of(store, config, router, stage, cs, rep_hash(flags))
        run_router(store, router, s6_in)
        _, routing_digest = s7_in.routing()
        with store.shard_writer(
            VLM_STAGE,
            chunk_extent_shard(ds.chunk_set),
            expected_stage_hash(stage),
            chunk_extent_digest(0),
            {ROUTING_PART: digest_parts(routing_digest)},
        ):
            pass

        from curation.concepts.tree import import_verdicts
        from curation.concepts.tree.relations import FILE_VERDICTS
        from curation.concepts.tree.review import BATCH_SCHEMA
        from curation.storage.tables import write_parquet
        from curation.vlm.settings import VlmSettings

        tree_cfg = TreeSettings.from_config(config)
        ti = TreeInputs.build(cs, tree_cfg, VlmSettings.from_config(config, root, (tree_cfg.role,)))
        chain = open_tree(store, ti, "crawl")
        prefix = review_prefix(run_id, "crawl")
        batch_key = f"{prefix}/batch-1.parquet"
        batch_tbl = pa.table(
            {
                "batch_id": ["1"],
                "a": pa.array([0], pa.int32()),
                "b": pa.array([1], pa.int32()),
                "a_folder": ["animal"],
                "a_keywords": [["animal"]],
                "a_description": pa.array([None], pa.string()),
                "b_folder": ["dog"],
                "b_keywords": [["dog"]],
                "b_description": pa.array([None], pa.string()),
                "model_relation": ["sibling"],
                "model_status": ["ok"],
                "reasons": [["cycle"]],
                "cosine": pa.array([0.85], pa.float32()),
                "inputs_digest": [chain.src.digest],
            },
            schema=BATCH_SCHEMA,
        )
        bw = store.open_writer(batch_key)
        write_parquet(bw, batch_tbl)
        bw.commit()

        _write_verdicts_file(
            store,
            prefix,
            batch_key,
            [{"a": 0, "b": 1, "verdict": "parent", "source": SOURCE_AGENT}],
        )
        assert import_verdicts(store, ti, chain.src, run_id).committed is True
        v1_state = store.read_state(STAGE_VERDICTS, verdicts_shard_id("crawl"))
        assert v1_state is not None

        orig_read_table = store.read_table
        committed_race = False

        def commit_child_after_verdict_read(state: ShardState, key: str) -> pa.Table:
            nonlocal committed_race
            table = orig_read_table(state, key)
            if (
                not committed_race
                and state.stage == STAGE_VERDICTS
                and key.rpartition("/")[2] == FILE_VERDICTS
            ):
                committed_race = True
                _write_verdicts_file(
                    store,
                    prefix,
                    batch_key,
                    [{"a": 0, "b": 1, "verdict": "child", "source": SOURCE_AGENT}],
                )
                assert import_verdicts(store, ti, chain.src, run_id).committed is True
            return table

        monkeypatch.setattr(store, "read_table", commit_child_after_verdict_read)
        inputs1 = compose.decision_inputs(store, config, ds, cs)
        summary1 = run_decisions(store, ds, inputs1, run_id=run_id)
        assert committed_race is True
        assert summary1.status == "done"
        assert summary1.shards and all(s.status == "done" for s in summary1.shards)

        rel1 = inputs1.relations()
        assert rel1 is not None
        assert rel1["crawl"].decisions[(0, 1)] == Decision("parent", SOURCE_AGENT)
        expected_v1_digest = digest_parts(
            "tree.relations.v1",
            chain.src.digest,
            chain.pairs.attempt_id,
            *(b.attempt_id for b in chain.blocks),
            v1_state.attempt_id,
        )
        assert rel1["crawl"].digest == expected_v1_digest

        inputs2 = compose.decision_inputs(store, config, ds, cs)
        rel2 = inputs2.relations()
        assert rel2 is not None
        assert rel2["crawl"].decisions[(0, 1)] == Decision("child", SOURCE_AGENT)
        assert rel2["crawl"].digest != rel1["crawl"].digest
        summary2 = run_decisions(store, ds, inputs2, run_id=f"{run_id}-2")
        assert summary2.status == "done"
        assert summary2.shards and all(s.status == "done" for s in summary2.shards)
    finally:
        store.close(run_id)
