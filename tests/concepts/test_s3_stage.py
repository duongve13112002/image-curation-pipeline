"""Stage S3 end to end over a tiny multi-language tree: decoded by the real S0/S1 pass, embedded by the S2 pass with
LABELLED DOUBLES of the image tower, text-encoded by a labelled double of the text tower, run with thread workers
(`c_helpers.ThreadLauncher`) on the CPU backend. Expected values are recomputed here from the stored S2 vectors with
plain numpy, so the tests check the stage against arithmetic, not against itself."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pytest

from c_helpers import (
    DIM,
    Project,
    ThreadLauncher,
    build_project,
    factory_for,
    idle_probe,
    multi_files,
    s3_values,
    tree_files,
)
from curation.concepts import (
    ConceptsMemoryError,
    ConceptsStale,
    open_chain,
    read_concept_scores,
    read_concept_stats,
    read_concept_text,
    read_concepts,
    read_folder_health,
    read_keyword_scores,
    read_keyword_stats,
    read_prototypes,
    read_report,
    run_concepts,
)
from curation.concepts.compute import score_shard
from curation.concepts.errors import ConceptsError, ConceptsInputError
from curation.concepts.inputs import file_key, plan_s2, read_embeddings, read_files_rows
from curation.concepts.loader import load_text
from curation.concepts.plan import scores_digest, stage_hash, text_shard_id
from curation.concepts.queries import keyword_text, text_hash
from curation.concepts.settings import ConceptsSettings
from curation.concepts.tables import (
    CONCEPTS_SCHEMA,
    FILE_TEXT_META,
    HEALTH_SCHEMA,
    KEYWORD_SCORES_SCHEMA,
    SCORES_SCHEMA,
    STAGE_CONCEPTS,
    STAGE_SCORES,
    STAGE_STATS,
    STAGE_TEXT,
)
from curation.decode import DecodeSettings
from curation.gpu_pass import GpuPassSettings
from gp_doubles import FaultPlan
from gp_helpers import FixedProbe, gp_values, rewrite_decode_column
from stage_helpers import open_store, profile_values, run_inline, write_tree


@pytest.fixture
def proj(root: Path) -> Iterator[Project]:
    project = build_project(root)
    try:
        yield project
    finally:
        project.store.close()


def concept_embeddings(store: Any, ref: Any) -> tuple[list[str], np.ndarray]:
    """The S2 rows of `ref` whose content has an `ok` file in a subfolder, recomputed here from the stored tables: the
    files directly in the root are free-style (decision 307) and never enter S3."""
    cids, x = read_embeddings(store, ref, DIM)
    files = read_files_rows(store, ref).to_pylist()
    wanted = {f["content_id"] for f in files if f["status"] == "ok" and f["folder"] != ""}
    keep = [i for i, c in enumerate(cids) if c in wanted]
    return [cids[i] for i in keep], x[keep]


def run(p: Project, **overrides: Any) -> Any:
    """Run S3 with thread workers; the key `launcher` (not dotted) passes a launcher, every other key is a profile value."""
    launcher = overrides.pop("launcher", None)
    text_peak_mb = overrides.pop("text_peak_mb", None)  # what the text double reports as its peak VRAM
    settings = p.settings(**overrides)
    return run_concepts(
        p.store,
        settings,
        run_id="run-s3",
        adapter_factory=factory_for(FaultPlan(str(p.log_dir)), None, text_peak_mb),
        backend_name="numpy",
        launcher=launcher if launcher is not None else ThreadLauncher(),
        probe=idle_probe(),
        sleep=lambda s: None,
    )


def test_changed_decode_folder_invalidates_scores_without_s2_recompute(proj: Project) -> None:
    from curation.gpu_pass import check_current

    run(proj)
    rewrite_decode_column(proj.store, "files.parquet", "folder", lambda _: "dogs")
    check_current(proj.store, proj.gpu, "main")
    report = run(proj)
    assert STAGE_SCORES in report.sources["main"].ran


def test_score_digest_binds_decode_rows_even_when_other_inputs_match(proj: Project) -> None:
    ref = plan_s2(proj.store, proj.settings(), "main")[0]
    other = dataclasses.replace(ref, files_digest="sha256:other")
    assert scores_digest(ref, "concept-attempt", ["stats-attempt"]) != scores_digest(
        other, "concept-attempt", ["stats-attempt"]
    )


def test_score_digest_default_pin() -> None:
    from curation.concepts.inputs import ShardRef
    from curation.gpu_pass.plan import ShardJob

    job = ShardJob("source", 0, "shard", "decode-attempt", "decode-input", "gpu-input")
    ref = ShardRef(job, "gpu-attempt", "files")
    assert scores_digest(ref, "concepts", ["stats"]) == (
        "sha256:c6867fc7ec039625aa312db84b93aad8f6f67f4d1cb174a906a1c9c21acdb552"
    )


def _scores(p: Project, **overrides: Any) -> dict[str, dict[str, Any]]:
    chain = open_chain(p.store, p.settings(**overrides), "main")
    out: dict[str, dict[str, Any]] = {}
    for _ref, table in read_concept_scores(p.store, chain):
        for row in table.to_pylist():
            out.setdefault(row["content_id"], row)
    return out


def test_the_stage_runs_every_step_and_writes_the_documented_tables(proj: Project) -> None:
    report = run(proj)
    rep = report.sources["main"]
    assert rep.ran == [STAGE_TEXT, STAGE_CONCEPTS, STAGE_STATS, STAGE_SCORES, "concept_health"]
    # 26 distinct images + 1 identical copy in the concept folders; the 2 root files are free-style (decision 307)
    assert rep.n_concepts == 7 and rep.n_images == 27
    chain = open_chain(proj.store, proj.settings(), "main")
    concepts = read_concepts(proj.store, chain)
    assert concepts.schema.equals(CONCEPTS_SCHEMA)
    folders = concepts["folder"].to_pylist()
    assert folders == sorted(
        folders, key=lambda f: f.encode("utf-8")
    )  # ordinal = position in the byte-sorted folders
    by_folder = {r["folder"]: r for r in concepts.to_pylist()}
    assert (
        by_folder["cats"]["keywords"] == ["Cats", "Kittens"]
        and by_folder["cats"]["keywords_source"] == "text_file"
    )
    assert by_folder["cats"]["description"] == "Small domestic cats."
    assert by_folder["cats"]["n_files"] == 7 and by_folder["cats"]["keyword_problems"] == [
        "text_file:duplicate_piece:cats"
    ]
    assert by_folder["Áo bà ba"]["keywords"] == ["Áo bà ba", "Nón lá", "Khăn rằn"]
    assert by_folder["Áo bà ba"]["keyword_problems"] == ["text_file:empty_piece"]
    assert by_folder["猫"]["keywords"] == ["猫", "子猫"] and by_folder["猫"]["keywords_source"] == "csv"
    assert by_folder["猫"]["description"] == "かわいい猫の写真"
    assert (
        by_folder["dogs"]["keywords"] == ["Dogs", "Puppies"] and by_folder["dogs"]["keywords_source"] == "csv"
    )
    assert by_folder["single"]["keywords"] == ["single"] and by_folder["single"]["description"] is None
    assert "" not in by_folder  # decision 307: the root is never a concept, its name never a keyword
    assert {r["model_id"] for r in concepts.to_pylist()} == {proj.settings().main.model_ref}
    assert {r["text_model_id"] for r in concepts.to_pylist()} == {proj.settings().text.model_ref}
    rep_json = read_report(proj.store, chain)
    assert rep_json["same_named_folders"] == [["a/owl", "b/owl"]]
    assert rep_json["n_concepts"] == 7
    assert any("directly in the source root are free-style (decision 307)" in n for n in rep_json["notes"])


def test_prototypes_count_distinct_contents_and_sum_their_vectors(proj: Project) -> None:
    run(proj)
    chain = open_chain(proj.store, proj.settings(), "main")
    folders = read_concepts(proj.store, chain)["folder"].to_pylist()
    protos = read_prototypes(proj.store, chain).to_pylist()
    refs = plan_s2(proj.store, proj.settings(), "main")
    vectors: dict[str, np.ndarray] = {}
    for ref in refs:
        cids, x = read_embeddings(proj.store, ref, DIM)
        vectors.update(zip(cids, x, strict=True))
    cats = folders.index("cats")
    assert protos[cats]["n_images"] == 6  # 7 files, the identical copy is one content
    members = {
        cid for cid in vectors if cid
    }  # every content; narrow to the folder through the decode rows below
    from curation.concepts.inputs import read_files_rows

    in_cats: set[str] = set()
    for ref in refs:
        t = read_files_rows(proj.store, ref)
        in_cats |= {
            c
            for c, f in zip(t["content_id"].to_pylist(), t["folder"].to_pylist(), strict=True)
            if f == "cats"
        }
    assert len(in_cats) == 6 and in_cats <= members
    expect = np.sum([vectors[c].astype(np.float64) for c in sorted(in_cats)], axis=0)
    assert np.allclose(protos[cats]["vector_sum"], expect, atol=1e-9)
    assert protos[folders.index("single")]["n_images"] == 1


def test_statistics_are_the_exact_median_and_mad_over_all_concept_folder_images(proj: Project) -> None:
    run(proj)
    settings = proj.settings()
    chain = open_chain(proj.store, settings, "main")
    text = load_text(proj.store, settings, chain.ctx)
    refs = plan_s2(proj.store, settings, "main")
    assert (
        sum(len(read_embeddings(proj.store, r, DIM)[0]) for r in refs) == 29
    )  # S2 embeds the root files too
    x = np.concatenate([concept_embeddings(proj.store, r)[1] for r in refs])
    assert len(x) == 27  # decision 307: the 2 root files never enter the statistics
    scores = x @ text.concept_mats[0].T  # mean pooling: one matrix
    stats = read_concept_stats(proj.store, chain).to_pylist()
    med = np.median(scores, axis=0)
    mad = np.median(np.abs(scores - med), axis=0)
    assert [r["concept_ordinal"] for r in stats] == list(range(7))
    assert np.allclose([r["median"] for r in stats], med, rtol=1e-5, atol=1e-6)
    assert np.allclose([r["mad"] for r in stats], mad, rtol=1e-4, atol=1e-6)
    assert {r["n_images"] for r in stats} == {27}
    kw = read_keyword_stats(proj.store, chain).to_pylist()
    kscores = x @ text.keyword_mat.T
    assert len(kw) == len(text.keyword_hashes) and [r["text_hash"] for r in kw] == list(text.keyword_hashes)
    kmed = np.median(kscores, axis=0)
    assert np.allclose([r["median"] for r in kw], kmed, rtol=1e-5, atol=1e-6)
    assert np.allclose(
        [r["mad"] for r in kw], np.median(np.abs(kscores - kmed), axis=0), rtol=1e-4, atol=1e-6
    )
    assert {r["n_images"] for r in kw} == {27}


def test_concept_scores_match_a_numpy_recomputation(proj: Project) -> None:
    run(proj, **{"concepts.top_k": 3})
    settings = proj.settings(**{"concepts.top_k": 3})
    chain = open_chain(proj.store, settings, "main")
    text = load_text(proj.store, settings, chain.ctx)
    stats = {r["concept_ordinal"]: r for r in read_concept_stats(proj.store, chain).to_pylist()}
    folders = read_concepts(proj.store, chain)["folder"].to_pylist()
    refs = plan_s2(proj.store, settings, "main")
    from curation.concepts.inputs import read_files_rows

    rows = 0
    shards = list(read_concept_scores(proj.store, chain))
    assert len(shards) == len(chain.scores)
    for ref, table in shards:
        assert table.schema.equals(SCORES_SCHEMA)
        cids, x = concept_embeddings(proj.store, ref)
        assert table["content_id"].to_pylist() == cids
        folder_of = dict(
            zip(
                *(read_files_rows(proj.store, ref)[c].to_pylist() for c in ("content_id", "folder")),
                strict=True,
            )
        )
        s = x @ text.concept_mats[0].T
        for i, row in enumerate(table.to_pylist()):
            order = sorted(range(7), key=lambda j: (-s[i, j], j))
            assert row["topk_concept_ids"] == order[:3]
            assert np.allclose(row["topk_scores"], s[i, order[:3]], atol=1e-5)
            z = (s[i, order[:3]] - [stats[j]["median"] for j in order[:3]]) / (
                1.4826 * np.asarray([stats[j]["mad"] for j in order[:3]])
            )
            assert np.allclose(row["topk_z"], z, atol=1e-3)
            own = folders.index(folder_of[cids[i]])
            assert row["own_concept_ids"] == [own]
            assert row["own_rank"] == [order.index(own) + 1]
            assert np.isclose(row["own_scores"][0], s[i, own], atol=1e-5)
            pos = order.index(own)
            expect_margin = s[i, own] - s[i, order[pos + 1]] if pos + 1 < 7 else None
            if expect_margin is None:
                assert row["own_margin"] == [None]
            else:
                assert np.isclose(row["own_margin"][0], expect_margin, atol=1e-5)
            rows += 1
    assert rows == 27 and len(refs) == len(chain.scores)


def test_a_one_image_folder_has_a_null_prototype_cosine_and_others_have_a_value(proj: Project) -> None:
    run(proj)
    settings = proj.settings()
    chain = open_chain(proj.store, settings, "main")
    folders = read_concepts(proj.store, chain)["folder"].to_pylist()
    single = folders.index("single")
    seen_single = seen_other = 0
    for _ref, table in read_concept_scores(proj.store, chain):
        for row in table.to_pylist():
            if row["own_concept_ids"] == [single]:
                assert row["proto_cos_own"] == [None]
                seen_single += 1
            else:
                assert row["proto_cos_own"][0] is not None and -1.0 <= row["proto_cos_own"][0] <= 1.0
                seen_other += 1
    assert (seen_single, seen_other) == (1, 26)


def test_keyword_scores_cover_own_and_multi_keyword_top_k_concepts_with_their_own_statistics(
    proj: Project,
) -> None:
    run(proj)
    settings = proj.settings()
    chain = open_chain(proj.store, settings, "main")
    folders = read_concepts(proj.store, chain)["folder"].to_pylist()
    concepts = {r["concept_ordinal"]: r for r in read_concepts(proj.store, chain).to_pylist()}
    kw_stats = {r["text_hash"]: r for r in read_keyword_stats(proj.store, chain).to_pylist()}
    text = load_text(proj.store, settings, chain.ctx)
    scores = {
        c: r
        for ref, t in read_concept_scores(proj.store, chain)
        for c, r in ((x["content_id"], x) for x in t.to_pylist())
    }
    seen = 0
    for _ref, table in read_keyword_scores(proj.store, chain):
        assert table.schema.equals(KEYWORD_SCORES_SCHEMA)
        by_content: dict[str, list[dict[str, Any]]] = {}
        for r in table.to_pylist():
            by_content.setdefault(r["content_id"], []).append(r)
        for cid, kws in by_content.items():
            row = scores[cid]
            wanted = set(row["own_concept_ids"]) | {
                c for c in row["topk_concept_ids"] if len(concepts[c]["keywords"]) > 1
            }
            assert {k["concept_ordinal"] for k in kws} == wanted
            for k in kws:
                n_kw = len(concepts[k["concept_ordinal"]]["keywords"])
                assert 0 <= k["keyword_index"] < n_kw and 1 <= k["rank"] <= len(text.keyword_hashes)
                seen += 1
    assert seen > 29
    assert len(kw_stats) == len(text.keyword_hashes)
    assert "cats" in folders


def test_folder_health_counts_the_coherent_share_and_is_null_under_a_sentinel(proj: Project) -> None:
    run(proj)
    chain = open_chain(proj.store, proj.settings(), "main")
    health = read_folder_health(proj.store, chain)
    assert health.schema.equals(HEALTH_SCHEMA)
    rows = health.to_pylist()
    assert sum(r["n_scored"] for r in rows) == 27
    own_ranks: dict[int, list[int]] = {}
    for _ref, table in read_concept_scores(proj.store, chain):
        for r in table.to_pylist():
            own_ranks.setdefault(r["own_concept_ids"][0], []).append(r["own_rank"][0])
    for r in rows:
        ranks = own_ranks[r["concept_ordinal"]]
        near = sum(1 for k in ranks if k <= 0.5 * 7)  # 7 concepts: the root is none (decision 307)
        assert (r["n_scored"], r["n_coherent"]) == (len(ranks), near)
        assert r["coherence"] == pytest.approx(near / len(ranks)) and r["healthy"] == (
            near / len(ranks) >= 0.5
        )
    from curation.profile.sentinels import Sentinel

    p2 = proj
    run(
        p2,
        **{
            "concepts.health.coherence_rank_fraction": Sentinel("fit_from_gt"),
            "concepts.health.min_coherence": Sentinel("fit_from_gt"),
        },
    )
    chain2 = open_chain(
        p2.store,
        p2.settings(
            **{
                "concepts.health.coherence_rank_fraction": Sentinel("fit_from_gt"),
                "concepts.health.min_coherence": Sentinel("fit_from_gt"),
            }
        ),
        "main",
    )
    for r in read_folder_health(p2.store, chain2).to_pylist():
        assert (r["n_coherent"], r["coherence"], r["healthy"]) == (None, None, None) and r["n_scored"] > 0


def test_a_rerun_with_nothing_changed_starts_no_worker_and_encodes_nothing(proj: Project) -> None:
    run(proj)
    launcher = ThreadLauncher()
    report = run(proj, launcher=launcher)
    assert launcher.started == []
    rep = report.sources["main"]
    assert rep.ran == [] and rep.done_before == [
        STAGE_TEXT,
        STAGE_CONCEPTS,
        STAGE_STATS,
        STAGE_SCORES,
        "concept_health",
    ]
    assert report.executions == []


def test_top_k_is_a_stage_hash_input_that_redoes_scores_but_not_the_statistics_or_the_text(
    proj: Project,
) -> None:
    run(proj, **{"concepts.top_k": 3})
    report = run(proj, **{"concepts.top_k": 2})
    rep = report.sources["main"]
    assert rep.ran == [STAGE_SCORES, "concept_health"]
    assert rep.done_before == [STAGE_TEXT, STAGE_CONCEPTS, STAGE_STATS]
    assert {len(r["topk_concept_ids"]) for r in _scores(proj, **{"concepts.top_k": 2}).values()} == {2}


def test_top_k_larger_than_the_concept_count_shrinks_to_it(proj: Project) -> None:
    run(proj, **{"concepts.top_k": 50})
    assert {len(r["topk_concept_ids"]) for r in _scores(proj, **{"concepts.top_k": 50}).values()} == {7}


def test_resource_bounds_do_not_change_a_result(proj: Project) -> None:
    run(proj, **{"concepts.run.score_block": 1})
    small = _scores(proj, **{"concepts.run.score_block": 1})
    stats_small = read_concept_stats(
        proj.store, open_chain(proj.store, proj.settings(**{"concepts.run.score_block": 1}), "main")
    ).to_pylist()
    report = run(proj, **{"concepts.run.score_block": 1024, "concepts.run.cpu_processes": 1})
    assert report.sources["main"].ran == []  # block size and workers are not in any hash: nothing is redone
    big = _scores(proj, **{"concepts.run.score_block": 1024})
    assert small.keys() == big.keys() and all(small[k] == big[k] for k in small)
    assert stats_small  # and the shards read back under the other resource settings


def test_a_concept_block_of_one_gives_the_same_statistics_as_one_block(proj: Project) -> None:
    run(proj)
    whole = read_concept_stats(proj.store, open_chain(proj.store, proj.settings(), "main")).to_pylist()
    run(proj, **{"concepts.stats.concept_block": 1})
    chain = open_chain(proj.store, proj.settings(**{"concepts.stats.concept_block": 1}), "main")
    assert len(chain.stats) > 2  # one block per concept and per keyword text
    parts = read_concept_stats(proj.store, chain).to_pylist()
    # float32 products of one column and of nine columns may differ in the last bit (BLAS picks another kernel by
    # shape); the statistic over them is exact, so the results agree to float32 precision, not bit for bit
    assert np.allclose([r["median"] for r in parts], [r["median"] for r in whole], rtol=1e-5, atol=1e-6)
    assert np.allclose([r["mad"] for r in parts], [r["mad"] for r in whole], rtol=1e-4, atol=1e-6)


def test_max_pooling_scores_the_best_query_and_differs_from_mean(proj: Project) -> None:
    run(proj, **{"embedding.query_pooling": "mean"})
    mean_scores = _scores(proj, **{"embedding.query_pooling": "mean"})
    run(proj, **{"embedding.query_pooling": "max"})
    settings = proj.settings(**{"embedding.query_pooling": "max"})
    chain = open_chain(proj.store, settings, "main")
    text = load_text(proj.store, settings, chain.ctx)
    assert len(text.concept_mats) == 2  # one matrix per query kind
    refs = plan_s2(proj.store, settings, "main")
    cids, x = read_embeddings(proj.store, refs[0], DIM)
    expect = np.maximum(x @ text.concept_mats[0].T, x @ text.concept_mats[1].T)
    got = _scores(proj, **{"embedding.query_pooling": "max"})
    assert np.isclose(got[cids[0]]["topk_scores"][0], np.sort(expect[0])[::-1][0], atol=1e-5)
    assert mean_scores[cids[0]]["topk_scores"] != got[cids[0]]["topk_scores"]


def test_the_query_text_format_and_the_text_double_are_driven_by_the_profile(proj: Project) -> None:
    run(proj, **{"concepts.query_text.keyword_join": " / ", "concepts.query_text.lowercase": False})
    chain = open_chain(
        proj.store,
        proj.settings(**{"concepts.query_text.keyword_join": " / ", "concepts.query_text.lowercase": False}),
        "main",
    )
    rows = read_concept_text(proj.store, chain).to_pylist()
    texts = {(r["kind"], r["text"]) for r in rows}
    assert ("name", "Cats / Kittens") in texts  # joined as configured, verbatim case
    assert ("name_and_description", "Cats / Kittens. Small domestic cats.") in texts
    assert ("keyword", "Nón lá") in texts and ("keyword", "子猫") in texts
    assert ("name_and_description", "single") in texts  # no description: the name alone
    assert all(r["vector"] and len(r["vector"]) == DIM for r in rows)
    norms = [float(np.linalg.norm(r["vector"])) for r in rows]
    assert np.allclose(norms, 1.0, atol=1e-5)


def test_a_long_query_is_marked_truncated(proj: Project) -> None:
    run(proj)
    chain = open_chain(proj.store, proj.settings(), "main")
    rows = {r["folder"]: r for r in read_concepts(proj.store, chain).to_pylist()}
    # the double truncates texts longer than 40 characters: the Vietnamese name plus description exceeds it
    assert rows["Áo bà ba"]["query_truncated"] is True and rows["single"]["query_truncated"] is False
    assert read_report(proj.store, chain)["truncated_queries"] == ["Áo bà ba"]


def test_a_changed_concept_file_redoes_concepts_and_everything_after_but_not_the_text_when_queries_are_equal(
    proj: Project,
) -> None:
    run(proj)
    (proj.root / "in" / "dogs" / "info.txt").write_bytes(
        b"Dogs | Puppies\nFriendly dogs"
    )  # same keywords as the CSV row
    report = run(proj)
    rep = report.sources["main"]
    assert (
        STAGE_TEXT in rep.done_before and STAGE_CONCEPTS in rep.ran
    )  # the file bytes are an input of `concepts`
    (proj.root / "in" / "dogs" / "info.txt").write_bytes(b"Hounds")
    report = run(proj)
    assert report.sources["main"].ran[:2] == [STAGE_TEXT, STAGE_CONCEPTS]


def test_a_failed_scoring_shard_is_retried_and_a_rerun_resumes_at_the_unfinished_shard(
    proj: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = score_shard
    victim = plan_s2(proj.store, proj.settings(), "main")[0].job.shard_id
    assert (
        len(plan_s2(proj.store, proj.settings(), "main")) >= 2
    )  # the scenario needs a shard that is not the victim

    def flaky(store: Any, settings: Any, ctx: Any, ref: Any, digest: str, inputs: Any, backend: Any) -> Any:
        if (
            ref.job.shard_id == victim
        ):  # fails on every attempt (retry_limit is 1: two attempts), others succeed
            raise RuntimeError("injected scoring failure")
        return real(store, settings, ctx, ref, digest, inputs, backend)

    # the worker module looks the function up in its own namespace at every call (thread workers share this process)
    monkeypatch.setattr("curation.concepts.worker.score_shard", flaky)
    with pytest.raises(ConceptsError, match="failed"):
        run(proj, **{"concepts.run.cpu_processes": 1})
    monkeypatch.setattr("curation.concepts.worker.score_shard", real)
    done = [
        p
        for p in (
            proj.store.read_state(STAGE_SCORES, r.job.shard_id)
            for r in plan_s2(proj.store, proj.settings(), "main")
        )
        if p
    ]
    assert 0 < len(done) < len(plan_s2(proj.store, proj.settings(), "main"))  # some shards committed
    launcher = ThreadLauncher()
    report = run(proj, launcher=launcher)
    rep = report.sources["main"]
    assert rep.ran == [STAGE_SCORES, "concept_health"] and rep.done_before[:3] == [
        STAGE_TEXT,
        STAGE_CONCEPTS,
        STAGE_STATS,
    ]
    ran_shards = {s.shard_id for e in report.executions for s in e.shards if not s.skipped}
    assert ran_shards and len(ran_shards) < len(plan_s2(proj.store, proj.settings(), "main"))
    assert open_chain(proj.store, proj.settings(), "main")  # everything current


def test_keywords_with_former_tag_separators_run_to_completion_verbatim(proj: Project) -> None:
    """Decision 152: the manifest `tags` is a list, so `,` and `;` inside a keyword are no longer refused."""
    (proj.root / "in" / "dogs" / "info.txt").write_bytes(b"Dogs, big | Pup;pies")
    report = run(proj)
    assert report.sources["main"].ran == [
        STAGE_TEXT,
        STAGE_CONCEPTS,
        STAGE_STATS,
        STAGE_SCORES,
        "concept_health",
    ]
    chain = open_chain(proj.store, proj.settings(), "main")
    rows = {r["folder"]: r for r in read_concepts(proj.store, chain).to_pylist()}
    assert rows["dogs"]["keywords"] == ["Dogs, big", "Pup;pies"]


def test_the_memory_refusals_name_what_is_needed(proj: Project) -> None:
    with pytest.raises(ConceptsMemoryError, match="host_memory_gb"):
        run(proj, **{"concepts.stats.host_memory_gb": 1e-9})
    with pytest.raises(ConceptsMemoryError, match="concept_block"):
        run(proj, **{"concepts.stats.host_memory_gb": 120 / 1024**3, "concepts.stats.concept_block": 2})


def test_a_missing_s2_pass_is_refused_with_the_instruction(root: Path) -> None:
    write_tree(root / "in", tree_files())
    store = open_store(root)
    run_inline(store, DecodeSettings.from_values(profile_values(root, root / "in")))
    (root / "logs").mkdir()
    p = Project(
        root, store, GpuPassSettings.from_values(gp_values(root)), root / "logs"
    )  # decoded, never embedded
    launcher = ThreadLauncher()
    with pytest.raises(ConceptsInputError, match="GPU pass"):
        run(p, launcher=launcher)
    assert launcher.started == []


def test_the_reader_refuses_results_of_another_configuration(proj: Project) -> None:
    run(proj)
    with pytest.raises(ConceptsStale):
        open_chain(proj.store, proj.settings(**{"embedding.query_pooling": "max"}), "main")
    with pytest.raises(ConceptsStale):
        open_chain(proj.store, proj.settings(**{"concepts.top_k": 2}), "main")
    assert open_chain(proj.store, proj.settings(), "main")  # the configuration of the run reads fine


def test_free_style_sources_skip_the_stage(proj: Project) -> None:
    v = s3_values(proj.root)
    v["input"]["sources"][0]["mode"] = "free_style"
    free = ConceptsSettings.from_values(v)
    assert free.sources == ()
    launcher = ThreadLauncher()
    report = run_concepts(
        proj.store,
        free,
        run_id="r",
        adapter_factory=factory_for(FaultPlan(str(proj.log_dir))),
        backend_name="numpy",
        launcher=launcher,
    )
    assert report.sources == {} and launcher.started == []


def test_the_gpu_path_checks_vram_and_uses_the_configured_devices(proj: Project) -> None:
    probe = FixedProbe({0: (0.0, 8192.0)})
    settings = proj.settings(**{"concepts.run.compute": "gpu"})
    launcher = ThreadLauncher()
    report = run_concepts(
        proj.store,
        settings,
        run_id="run-g3",
        adapter_factory=factory_for(FaultPlan(str(proj.log_dir))),
        backend_name="numpy",
        launcher=launcher,
        probe=probe,
        sleep=lambda s: None,
    )
    assert report.executions and all(e.devices == [0] for e in report.executions)
    assert all(e.baseline and e.after and not e.vram_error for e in report.executions)
    assert {a.compute for a in launcher.started} == {"gpu"} and {
        a.device_index for a in launcher.started
    } == {0}


def test_an_over_budget_text_encoding_is_refused_before_its_commit_and_never_accepted_on_a_rerun(
    proj: Project,
) -> None:
    gpu: dict[str, Any] = {
        "concepts.run.compute": "gpu"
    }  # runtime.vram_budget_gb is 8 (8192 MiB) in the test profile
    for _attempt in range(2):  # the rerun must refuse again: nothing was committed for it to find
        with pytest.raises(ConceptsError, match="failed") as caught:
            run(proj, text_peak_mb=1.0e6, **gpu)
        failed = caught.value.report.failed  # type: ignore[attr-defined]
        assert any("runtime.vram_budget_gb" in text for text in failed.values()), failed
        assert proj.store.read_state(STAGE_TEXT, text_shard_id("main")) is None
    report = run(proj, text_peak_mb=100.0, **gpu)  # within the budget: committed, and the peak is recorded
    assert report.sources["main"].ran[0] == STAGE_TEXT
    assert proj.store.read_state(STAGE_TEXT, text_shard_id("main")) is not None
    assert open_chain(proj.store, proj.settings(**gpu), "main")


def _text_meta(proj: Project, **overrides: Any) -> dict[str, Any]:
    chain = open_chain(proj.store, proj.settings(**overrides), "main")
    with proj.store.open_listed(chain.text, file_key(chain.text, FILE_TEXT_META)) as handle:
        meta = json.loads(handle.read().decode("utf-8"))
    assert isinstance(meta, dict)
    return meta


def test_the_text_stage_records_its_peak_vram_beside_the_vectors_like_s2_does(proj: Project) -> None:
    """T-012c item 6: the measured peak was kept only in memory. It is now committed with the shard, in a file that
    no stage reads (evidence of what ran), under the field name S2 uses in `gpu_meta.json`."""
    gpu: dict[str, Any] = {"concepts.run.compute": "gpu"}
    run(proj, text_peak_mb=123.5, **gpu)
    meta = _text_meta(proj, **gpu)
    chain = open_chain(proj.store, proj.settings(**gpu), "main")
    texts = read_concept_text(proj.store, chain).num_rows
    assert meta == {"compute": "gpu", "peak_vram_mb": 123.5, "texts": texts} and texts > 0
    state = proj.store.read_state(STAGE_TEXT, text_shard_id("main"))
    assert state is not None and FILE_TEXT_META in {f.key.rpartition("/")[2] for f in state.files}


def test_the_text_stage_records_a_null_peak_on_a_cpu_run_and_says_why(proj: Project) -> None:
    run(proj)  # the default test profile computes on the CPU; its text double reports no peak
    meta = _text_meta(proj)
    assert meta["compute"] == "cpu" and meta["peak_vram_mb"] is None and meta["texts"] > 0


def test_every_table_is_parquet_and_the_state_files_list_them(proj: Project) -> None:
    run(proj)
    chain = open_chain(proj.store, proj.settings(), "main")
    for state in (chain.text, chain.concepts, *chain.stats, *chain.scores, chain.health):
        assert state.files and all(f.key.endswith((".parquet", ".json")) for f in state.files)
    names = {f.key.rpartition("/")[2] for f in chain.concepts.files}
    assert names == {"concepts.parquet", "concept_prototypes.parquet", "concept_report.json"}
    assert json.loads(json.dumps(read_report(proj.store, chain)))["n_images"] == 27
    assert isinstance(read_concepts(proj.store, chain), pa.Table)


# ---- a complete numpy recomputation of the per-image tables (QA round 1, finding F1) -------------------------------
def _close(got: list[Any], want: list[Any], atol: float, what: str) -> None:
    """Element-wise comparison where None must meet None (a null is a result, not a number)."""
    assert len(got) == len(want), (what, got, want)
    for g, w in zip(got, want, strict=True):
        if w is None or g is None:
            assert g is None and w is None, (what, got, want)
        else:
            assert abs(g - w) <= atol, (what, got, want)


class Recomputed:
    """What `check_against_numpy` saw: the shared contents and the keyword rows by key."""

    def __init__(self) -> None:
        self.multi_own: list[str] = []
        self.keyword_rows: dict[tuple[str, int, int], dict[str, Any]] = {}
        self.shards = 0
        self.images = 0


def check_against_numpy(p: Project) -> Recomputed:
    """Recompute EVERY row of `concept_scores` and `keyword_scores` (own lists, ranks, margins, z, leave-one-out
    cosines, keyword scores, z and ranks, and the exact set of keyword rows) from the stored S2 vectors, the stored text
    vectors and the stored statistics, with plain numpy and python loops that share no code with the stage. The
    statistics themselves are pinned against numpy by `test_statistics_are_the_exact_median_and_mad_over_all_images`."""
    settings = p.settings()
    assert settings.pooling == "mean"  # the matrix below is the mean of the query vectors
    chain = open_chain(p.store, settings, "main")
    concepts = read_concepts(p.store, chain).to_pylist()
    n = len(concepts)
    folder_ord = {c["folder"]: c["concept_ordinal"] for c in concepts}
    keywords = [c["keywords"] for c in concepts]
    texts = read_concept_text(p.store, chain).to_pylist()
    cmat = np.zeros((n, DIM))
    for r in texts:
        if r["kind"] in settings.queries:
            cmat[r["concept_ordinal"]] += np.asarray(r["vector"], np.float64)
    cmat = (cmat / np.linalg.norm(cmat, axis=1, keepdims=True)).astype(np.float32)
    slot: dict[str, int] = {}
    kvec: list[Any] = []
    for r in texts:
        if r["kind"] == "keyword":
            slot[r["text_hash"]] = len(kvec)
            kvec.append(r["vector"])
    kmat = np.asarray(kvec, np.float32)
    cstat = {r["concept_ordinal"]: r for r in read_concept_stats(p.store, chain).to_pylist()}
    kstat = {r["text_hash"]: r for r in read_keyword_stats(p.store, chain).to_pylist()}
    scale = settings.mad_scale

    def z_of(value: float, stat: dict[str, Any]) -> float | None:
        return None if stat["mad"] == 0 else (value - stat["median"]) / (scale * stat["mad"])

    vec: dict[str, np.ndarray] = {}
    members: dict[int, set[str]] = {}
    per_shard = []
    for ref in plan_s2(p.store, settings, "main"):
        cids, x = concept_embeddings(p.store, ref)
        vec.update(zip(cids, x, strict=True))
        files = read_files_rows(p.store, ref)
        homes: dict[str, set[int]] = {}
        for cid, folder, status in zip(
            files["content_id"].to_pylist(),
            files["folder"].to_pylist(),
            files["status"].to_pylist(),
            strict=True,
        ):
            if cid is not None and status == "ok" and folder != "":  # decision 307: the root owns nothing
                homes.setdefault(cid, set()).add(folder_ord[folder])
                members.setdefault(folder_ord[folder], set()).add(cid)
        per_shard.append((cids, x, homes))
    sums = {o: np.sum([vec[c].astype(np.float64) for c in sorted(m)], axis=0) for o, m in members.items()}
    k = min(settings.top_k, n)
    seen = Recomputed()
    score_shards = list(read_concept_scores(p.store, chain))
    keyword_shards = list(read_keyword_scores(p.store, chain))
    assert len(score_shards) == len(keyword_shards) == len(per_shard)
    for (cids, x, homes), (_r1, st), (_r2, kt) in zip(per_shard, score_shards, keyword_shards, strict=True):
        seen.shards += 1
        s, ks = x @ cmat.T, x @ kmat.T
        got_kw = {(r["content_id"], r["concept_ordinal"], r["keyword_index"]): r for r in kt.to_pylist()}
        want_keys: set[tuple[str, int, int]] = set()
        rows = st.to_pylist()
        assert [r["content_id"] for r in rows] == cids
        for i, row in enumerate(rows):
            seen.images += 1
            order = sorted(range(n), key=lambda j: (-s[i, j], j))
            own = sorted(homes[cids[i]])
            if len(own) > 1:
                seen.multi_own.append(cids[i])
            assert row["topk_concept_ids"] == order[:k]
            _close(row["topk_scores"], [s[i, j] for j in order[:k]], 1e-5, "topk_scores")
            _close(row["topk_z"], [z_of(s[i, j], cstat[j]) for j in order[:k]], 1e-3, "topk_z")
            assert row["own_concept_ids"] == own
            _close(row["own_scores"], [s[i, o] for o in own], 1e-5, "own_scores")
            _close(row["own_z"], [z_of(s[i, o], cstat[o]) for o in own], 1e-3, "own_z")
            assert row["own_rank"] == [order.index(o) + 1 for o in own]
            _close(
                row["own_margin"],
                [None if order.index(o) + 1 == n else s[i, o] - s[i, order[order.index(o) + 1]] for o in own],
                1e-5,
                "own_margin",
            )
            proto: list[float | None] = []
            for o in own:
                rest = sums[o] - x[i].astype(np.float64)
                if len(members[o]) < 2:
                    proto.append(None)
                else:
                    proto.append(float(x[i] @ rest / (np.linalg.norm(x[i]) * np.linalg.norm(rest))))
            _close(row["proto_cos_own"], proto, 1e-5, "proto_cos_own")
            wanted = list(own) + [c for c in order[:k] if c not in own and len(keywords[c]) > 1]
            korder = sorted(range(len(kmat)), key=lambda j: (-ks[i, j], j))
            for c in wanted:
                for index, word in enumerate(keywords[c]):
                    h = text_hash(keyword_text(word, settings.query_text))
                    key = (cids[i], c, index)
                    want_keys.add(key)
                    assert key in got_kw, key
                    r = got_kw[key]
                    assert abs(r["score"] - ks[i, slot[h]]) <= 1e-5, key
                    want_z = z_of(ks[i, slot[h]], kstat[h])
                    assert (r["z"] is None) == (want_z is None) and (
                        want_z is None or abs(r["z"] - want_z) <= 1e-3
                    ), (key, r["z"], want_z)
                    assert r["rank"] == korder.index(slot[h]) + 1, key
        assert set(got_kw) == want_keys  # no keyword row beyond the documented ones, none missing
        assert kt.num_rows == len(want_keys)  # and none twice (a dict of rows would hide a duplicate)
        seen.keyword_rows.update(got_kw)
    return seen


def test_every_per_image_row_of_the_main_tree_matches_a_numpy_recomputation(proj: Project) -> None:
    run(proj)
    seen = check_against_numpy(proj)
    assert seen.images == 27 and seen.keyword_rows


@pytest.fixture
def multi(root: Path) -> Project:
    return build_project(root, multi_files())


def test_a_content_in_two_folders_keeps_both_own_concepts_and_each_keyword_its_own_statistics(
    multi: Project,
) -> None:
    run(multi)
    seen = check_against_numpy(multi)
    assert seen.shards >= 2 and seen.images == 7  # 8 files, 7 distinct contents: the shared one is ONE row
    assert len(seen.multi_own) == 1  # the file sitting in folders a and b is ONE row with two own concepts
    shared = seen.multi_own[0]
    chain = open_chain(multi.store, multi.settings(), "main")
    ordinal = {c["folder"]: c["concept_ordinal"] for c in read_concepts(multi.store, chain).to_pylist()}
    row = next(
        r
        for _ref, t in read_concept_scores(multi.store, chain)
        for r in t.to_pylist()
        if r["content_id"] == shared
    )
    assert row["own_concept_ids"] == [ordinal["a"], ordinal["b"]]
    assert len(row["own_rank"]) == len(row["own_z"]) == len(row["proto_cos_own"]) == 2
    # the keyword text `Alpha` belongs to both folders: one statistic, one score, two rows
    alpha_a = seen.keyword_rows[(shared, ordinal["a"], 0)]
    alpha_b = seen.keyword_rows[(shared, ordinal["b"], 2)]
    assert (
        alpha_a["score"] == alpha_b["score"]
        and alpha_a["z"] == alpha_b["z"]
        and alpha_a["rank"] == alpha_b["rank"]
    )
    # keywords with different distributions have different statistics, so a lookup by the wrong keyword changes z
    chain_stats = read_keyword_stats(multi.store, chain).to_pylist()
    assert len({(r["median"], r["mad"]) for r in chain_stats}) == len(chain_stats) >= 6
    # the health of a folder counts every (image, own concept) pair: the shared content counts for a and for b
    health = {r["concept_ordinal"]: r for r in read_folder_health(multi.store, chain).to_pylist()}
    assert [health[ordinal[f]]["n_scored"] for f in ("a", "b", "c", "d")] == [2, 2, 2, 2]


def test_every_table_row_names_the_model_and_the_stage_hash_of_its_stage(multi: Project) -> None:
    run(multi)
    settings = multi.settings()
    chain = open_chain(multi.store, settings, "main")
    tables = {
        STAGE_CONCEPTS: [read_concepts(multi.store, chain), read_prototypes(multi.store, chain)],
        STAGE_STATS: [read_concept_stats(multi.store, chain), read_keyword_stats(multi.store, chain)],
        STAGE_SCORES: [t for _r, t in read_concept_scores(multi.store, chain)]
        + [t for _r, t in read_keyword_scores(multi.store, chain)],
        "concept_health": [read_folder_health(multi.store, chain)],
    }
    for stage, group in tables.items():
        want = stage_hash(settings, stage)
        for table in group:
            assert table.num_rows > 0
            assert set(table["model_id"].to_pylist()) == {settings.main.model_ref}, stage
            assert set(table["stage_hash"].to_pylist()) == {want}, stage
    assert {r["text_model_id"] for r in read_concept_text(multi.store, chain).to_pylist()} == {
        settings.text.model_ref
    }
