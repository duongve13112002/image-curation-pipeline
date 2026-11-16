"""T-REFINFO B4 finish check (decisions 273-276): `reference_stats` and `reference_scores` on a tiny tree decoded by the
real S0/S1 pass and embedded by S2 with LABELLED DOUBLES (never live evidence of a model), plus pure properties of the
ANN search and the aggregation. Concepts A, B, C have references, D has none; the image `A/x.jpg` looks like B's
references. Test names stay short: the store keys must stay under the Windows path limit."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_refsel import _no_reference_in_image_tables

from c_helpers import ThreadLauncher, build_project, factory_for, idle_probe, s3_values, tinted_jpeg
from curation.concepts.errors import ConceptsConfigError
from curation.concepts.inputs import read_listed_table
from curation.concepts.plan import ref_stats_shard_id, references_shard_id, stage_hash
from curation.concepts.refscores import (
    ReferenceSearch,
    ReferenceSet,
    candidate_concepts,
    concept_features,
    leave_one_out_scales,
    unit64,
)
from curation.concepts.run import current_chain, prepare_source, run_concepts
from curation.concepts.settings import ConceptsSettings, ReferenceAnnSettings
from curation.concepts.tables import (
    FILE_REF_SCORES,
    FILE_REF_STATS,
    FILE_SCORES,
    FOUND_ANN,
    FOUND_OWN,
    FOUND_TEXT,
    STAGE_CONCEPTS,
    STAGE_HEALTH,
    STAGE_REF_SCORES,
    STAGE_REF_STATS,
    STAGE_REFERENCES,
    STAGE_SCORES,
    STAGE_STATS,
    STAGE_TEXT,
)
from curation.decode import DecodeSettings
from curation.decode.index import read_current_rows
from gp_doubles import FaultPlan
from gp_helpers import run_pass
from stage_helpers import profile_values, run_inline, write_tree

ROOT = Path(".")
pytestmark = pytest.mark.usefixtures("temp_cwd")
TOP1 = {"concepts.top_k": 1}  # text top-1: the other candidates come from the own folder or the references
RED, GREEN, BLUE, GREY = (220, 40, 40), (40, 200, 60), (40, 60, 220), (128, 128, 128)
NO_FAISS = importlib.util.find_spec("faiss") is None
WHY = "faiss is not installed: the live FAISS path is not_run"


def _tree() -> dict[str, bytes]:
    return {
        "A/a1.jpg": tinted_jpeg(RED, 1),
        "A/a2.jpg": tinted_jpeg(RED, 2),
        "A/x.jpg": tinted_jpeg(GREEN, 3),  # in A, looks like B's references
        "B/b1.jpg": tinted_jpeg(GREEN, 4),
        "C/c1.jpg": tinted_jpeg(BLUE, 5),
        "D/d1.jpg": tinted_jpeg(GREY, 6),
        "A/reference/r1.jpg": tinted_jpeg(RED, 11),
        "A/reference/r2.jpg": tinted_jpeg(RED, 12),
        "B/reference/r1.jpg": tinted_jpeg(GREEN, 21),
        "B/reference/r2.jpg": tinted_jpeg(GREEN, 22),
        "C/reference/r1.jpg": tinted_jpeg(BLUE, 31),
        "C/reference/r2.jpg": tinted_jpeg(BLUE, 32),
    }


def _s3(project: Any, **overrides: Any) -> Any:
    return run_concepts(
        project.store,
        project.settings(**overrides),
        run_id="run-b4",
        adapter_factory=factory_for(FaultPlan(str(project.log_dir))),
        backend_name="numpy",
        launcher=ThreadLauncher(),
        probe=idle_probe(),
        sleep=lambda s: None,
    )


def _redo_s0_s2(project: Any, tmp_path: Path) -> None:
    run_inline(project.store, DecodeSettings.from_values(profile_values(tmp_path, tmp_path / "in")))
    plan = FaultPlan(str(project.log_dir))
    rules = project.settings().rules
    run_pass(project.store, project.gpu, plan, factory=factory_for(plan), reference_rules=rules)


def _rows(project: Any, states: Any, name: str) -> list[dict[str, Any]]:
    return [r for s in states for r in read_listed_table(project.store, s, name).to_pylist()]


def test_e2e(tmp_path: Path) -> None:
    project = build_project(tmp_path, _tree())
    store = project.store
    try:
        report = _s3(project, **TOP1).sources["main"]
        assert {STAGE_REF_STATS, STAGE_REF_SCORES} <= set(report.ran)
        settings = project.settings(**TOP1)
        prep = prepare_source(store, settings, settings.sources[0])
        chain = current_chain(store, settings, prep)
        assert chain.references is not None and chain.references.context.engine == "exact"
        folders = {f: i for i, f in enumerate(["A", "B", "C", "D"])}
        stats = read_listed_table(store, chain.references.stats, FILE_REF_STATS).to_pylist()
        assert [s["concept_ordinal"] for s in stats] == [folders[f] for f in "ABC"]  # D has no reference
        assert all(s["n_images"] == prep.n_images and s["centroid_mad"] is not None for s in stats)
        rows = {r["content_id"]: r for r in _rows(project, chain.references.scores, FILE_REF_SCORES)}
        path_of = {r["content_id"]: r["relative_path"] for r in read_current_rows(store, "main")}
        by_path = {path_of[c]: r for c, r in rows.items()}
        assert set(by_path) == {"A/a1.jpg", "A/a2.jpg", "A/x.jpg", "B/b1.jpg", "C/c1.jpg", "D/d1.jpg"}
        lists = ("found_by", "ref_max", "ref_topm", "ref_centroid", "text_rank")
        for path, r in by_path.items():
            assert r["concept_ids"] == sorted(set(r["concept_ids"]))  # deduplicated, ordinal order
            assert all(len(r[k]) == len(r["concept_ids"]) for k in lists)
            for j, o in enumerate(r["concept_ids"]):
                has = o != folders["D"]
                for k in ("ref_max", "ref_topm", "ref_centroid", "ref_centroid_z"):
                    assert (r[k][j] is not None) == has, (path, o, k)  # null = no references, never 0
                assert r["text_score"][j] is not None and r["text_rank"][j] >= 1
            assert r["found_by"][r["concept_ids"].index(folders[path[0]])] & FOUND_OWN
        x = by_path["A/x.jpg"]
        b = x["concept_ids"].index(folders["B"])
        assert x["found_by"][b] & FOUND_ANN  # A's image reaches B through B's references
        assert x["ref_max"][b] > x["ref_max"][x["concept_ids"].index(folders["A"])]
        # the text values of an own concept equal `concept_scores` (same backend, recomputed exactly)
        for s in chain.scores:
            for t in read_listed_table(store, s, FILE_SCORES).to_pylist():
                r = rows[t["content_id"]]
                for o, score, rank in zip(t["own_concept_ids"], t["own_scores"], t["own_rank"], strict=True):
                    j = r["concept_ids"].index(o)
                    assert (r["text_score"][j], r["text_rank"][j]) == (score, rank)
                assert r["found_by"][r["concept_ids"].index(t["topk_concept_ids"][0])] & FOUND_TEXT
        ann_only = [(r, j) for r in rows.values() for j, f in enumerate(r["found_by"]) if f == FOUND_ANN]
        assert ann_only  # top-1 is text, so an ANN-only concept ranks lower
        assert all(r["text_rank"][j] > 1 for r, j in ann_only)
        ref_rows = read_listed_table(store, chain.references.references, "references.parquet").to_pylist()
        _no_reference_in_image_tables(project, ref_rows)
        ref_only = {r["content_id"] for r in ref_rows} - set(path_of)
        assert ref_only and not ref_only & set(rows)  # no reference-only content in `reference_scores`
        # a reference change only: S3 recomputes `concept_references` and the two B4 stages, nothing else
        write_tree(tmp_path / "in", {"B/reference/r3.jpg": tinted_jpeg(GREEN, 23)})
        _redo_s0_s2(project, tmp_path)
        again = _s3(project, **TOP1).sources["main"]
        assert again.ran == [STAGE_REFERENCES, STAGE_REF_STATS, STAGE_REF_SCORES]
        assert set(again.done_before) == {STAGE_TEXT, STAGE_CONCEPTS, STAGE_STATS, STAGE_SCORES, STAGE_HEALTH}
        # every reference removed: the old shards stay committed but the current plan never reads them
        for p in (tmp_path / "in").glob("*/reference/*.jpg"):
            p.unlink()
        _redo_s0_s2(project, tmp_path)
        last = _s3(project, **TOP1).sources["main"]
        assert not {STAGE_REFERENCES, STAGE_REF_STATS, STAGE_REF_SCORES} & set(last.ran + last.done_before)
        assert store.read_state(STAGE_REFERENCES, references_shard_id("main")) is not None
        assert store.read_state(STAGE_REF_STATS, ref_stats_shard_id("main")) is not None
        prep = prepare_source(store, settings, settings.sources[0])
        assert prep.reference_refs is None and current_chain(store, settings, prep).references is None
    finally:
        store.close()


# ---- pure: search, aggregation, features -----------------------------------------------------------------------
ANN = ReferenceAnnSettings(
    neighbors=3, exact_below_references=10_000, index_factory="IVF2,Flat", nprobe=2, train_rows=1000
)
VEC = st.lists(st.integers(-3, 3), min_size=4, max_size=4).filter(any)


def _set(concepts: list[int], vectors: list[list[float]], content: list[str] | None = None) -> ReferenceSet:
    cids = content or [f"r{i}" for i in range(len(concepts))]
    return ReferenceSet.build(concepts, list(range(len(concepts))), cids, np.asarray(vectors, np.float64), 4)


def _hits(refs: ReferenceSet, rows: list[np.ndarray]) -> list[list[tuple[int, str]]]:
    return [[(int(refs.concept[r]), refs.content_ids[r]) for r in hit] for hit in rows]


def _near(
    refs: ReferenceSet, ann: ReferenceAnnSettings, x: list[list[float]], cids: list[str], block: int
) -> Any:
    return _hits(refs, ReferenceSearch(refs, ann).nearest(np.asarray(x, np.float32), cids, block))


@given(
    st.lists(st.tuples(st.integers(0, 3), VEC), min_size=1, max_size=12),
    st.lists(VEC, min_size=1, max_size=6),
    st.integers(1, 5),
    st.integers(1, 7),
    st.randoms(use_true_random=False),
)
def test_hits(
    refs_in: list[tuple[int, list[int]]], images: list[list[int]], b1: int, b2: int, rnd: Any
) -> None:
    """No hit depends on the block size, the image order or the stored reference order; ties go to the lower row."""
    concepts = [c for c, _ in refs_in]
    vectors = [v for _, v in refs_in]
    refs = _set(concepts, vectors)
    x = np.asarray(images, np.float32)
    cids = [f"i{i}" for i in range(len(images))]
    one = _hits(refs, ReferenceSearch(refs, ANN).nearest(x, cids, b1))
    two = _hits(refs, ReferenceSearch(refs, ANN).nearest(x, cids, b2))
    assert one == two
    perm = list(range(len(refs_in)))
    rnd.shuffle(perm)
    shuffled = ReferenceSet.build(
        [concepts[i] for i in perm],
        list(perm),  # the same selection ranks, read in another order
        [f"r{i}" for i in perm],
        np.asarray([vectors[i] for i in perm], np.float64),
        4,
    )
    assert _hits(shuffled, ReferenceSearch(shuffled, ANN).nearest(x, cids, b1)) == one
    order = list(range(len(images)))
    rnd.shuffle(order)
    back = _hits(refs, ReferenceSearch(refs, ANN).nearest(x[order], [cids[i] for i in order], b2))
    assert [back[order.index(i)] for i in range(len(images))] == one
    for i, hit in enumerate(one):  # best first, ties by (concept ordinal, selection rank)
        u = unit64(x[i : i + 1])[0]
        rows = [refs.content_ids.index(c) for _, c in hit]
        scores = [np.float32((refs.units[r] * u).sum()) for r in rows]
        assert all((-scores[a], rows[a]) < (-scores[a + 1], rows[a + 1]) for a in range(len(rows) - 1))
        assert len(hit) == min(ANN.neighbors, len(refs_in))


def test_ties() -> None:
    same = [[1.0, 0.0, 0.0, 0.0]] * 4  # one direction in four concepts: the lowest ordinals win
    (hit,) = _near(_set([3, 1, 2, 0], same), ANN, [[1, 0, 0, 0]], ["i"], 2)
    assert [c for c, _ in hit] == [0, 1, 2]


def test_own_content() -> None:
    """An image that is itself a reference of B never finds itself, and B's values are computed without it."""
    refs = _set([0, 1, 1], [[1, 0, 0, 0], [0, 1, 0, 0], [0, 1, 0.2, 0]], ["a", "img", "b"])
    (hit,) = _near(refs, ANN, [[0, 1, 0, 0]], ["img"], 4)
    assert ("img" not in {c for _, c in hit}) and hit[0] == (1, "b")
    v = unit64(np.asarray([[0, 1, 0, 0]]))[0]
    f = concept_features(v, "img", refs, 1, 2)
    assert f.ref_max == pytest.approx(1 / np.sqrt(1.04)) and f.ref_topm == f.ref_max
    alone = _set([1], [[0, 1, 0, 0]], ["img"])
    assert concept_features(v, "img", alone, 1, 2).ref_max is None  # nothing left: null, never 0
    assert concept_features(v, "other", alone, 0, 2).ref_centroid is None  # no reference at all


def test_topm() -> None:
    refs = _set([0, 0, 0], [[1, 0, 0, 0], [0, 1, 0, 0], [1, 1, 0, 0]])
    v = np.asarray([1.0, 0, 0, 0])
    f = concept_features(v, "x", refs, 0, 2)
    h = 1 / np.sqrt(2)
    assert f.ref_max == pytest.approx(1.0) and f.ref_topm == pytest.approx((1 + h) / 2)
    assert f.ref_centroid == pytest.approx((1 + h) / np.linalg.norm([1 + h, 1 + h]))
    assert concept_features(v, "x", refs, 0, 99).ref_topm == pytest.approx((1 + 0 + h) / 3)
    one = leave_one_out_scales(_set([0, 1, 1], [[1, 0, 0, 0], [0, 1, 0, 0], [0, 1, 1, 0]]), 2)
    assert one[0] == (None, None) and one[1][0] is not None  # one reference: no spread


@given(st.lists(st.integers(0, 9)), st.lists(st.integers(0, 9)), st.lists(st.integers(0, 9)))
def test_union(own: list[int], text: list[int], ann: list[int]) -> None:
    out = candidate_concepts(own, text, ann)
    assert [o for o, _ in out] == sorted(set(own) | set(text) | set(ann))
    for o, bits in out:
        assert bits == (FOUND_OWN * (o in own)) | (FOUND_TEXT * (o in text)) | (FOUND_ANN * (o in ann))


@pytest.mark.skipif(NO_FAISS, reason=WHY)
def test_faiss() -> None:
    """The exact and the FAISS engine give the same hits on a small set (IVF2 probed fully: the candidates are exact,
    and both rescore them with the same pair function)."""
    rng = np.random.default_rng(7)
    refs = _set([i % 5 for i in range(40)], rng.normal(size=(40, 4)).tolist())
    x = rng.normal(size=(25, 4)).tolist()
    cids = [f"i{i}" for i in range(25)]
    approx = ReferenceAnnSettings(3, 0, "IVF2,Flat", 2, 1000)
    assert not ANN.approximate(40) and approx.approximate(40)
    assert _near(refs, approx, x, cids, 7) == _near(refs, ANN, x, cids, 4)


@pytest.mark.skipif(NO_FAISS, reason=WHY)
def test_faiss_refusals() -> None:
    refs = _set([0, 1], [[1, 0, 0, 0], [0, 1, 0, 0]])
    with pytest.raises(ConceptsConfigError, match="cannot be trained"):
        _near(refs, ReferenceAnnSettings(3, 0, "IVF64,Flat", 2, 1000), [[1, 0, 0, 0]], ["i"], 4)
    with pytest.raises(ConceptsConfigError, match="has no nprobe parameter"):
        _near(refs, ReferenceAnnSettings(3, 0, "Flat", 2, 1000), [[1, 0, 0, 0]], ["i"], 4)


# ---- configuration --------------------------------------------------------------------------------------------------
OVERRIDES = [
    ("concepts.references.top_m", 5, lambda s: s.references.top_m == 5),
    ("concepts.references.ann.neighbors", 7, lambda s: s.references.ann.neighbors == 7),
    ("concepts.references.ann.exact_below_references", 0, lambda s: s.references.ann.approximate(1)),
    ("concepts.references.ann.index.factory", "IVF8", lambda s: s.references.ann.index_factory == "IVF8"),
    ("concepts.references.ann.index.nprobe", 6, lambda s: s.references.ann.nprobe == 6),
    ("concepts.references.ann.index.train_rows", 9, lambda s: s.references.ann.train_rows == 9),
]


@pytest.mark.parametrize("key,value,check", OVERRIDES, ids=[o[0] for o in OVERRIDES])
def test_override(key: str, value: Any, check: Any) -> None:
    assert check(ConceptsSettings.from_values(s3_values(ROOT, **{key: value})))


@pytest.mark.parametrize(
    "key,value",
    [
        ("concepts.references.top_m", 0),
        ("concepts.references.top_m", True),
        ("concepts.references.top_m", 1.5),
        ("concepts.references.ann.neighbors", 0),
        ("concepts.references.ann.exact_below_references", -1),
        ("concepts.references.ann.index.factory", ""),
        ("concepts.references.ann.index.nprobe", 0),
        ("concepts.references.ann.index.train_rows", "9"),
    ],
)
def test_refusal(key: str, value: Any) -> None:
    with pytest.raises(ConceptsConfigError, match=key.rpartition(".")[2]):
        ConceptsSettings.from_values(s3_values(ROOT, **{key: value}))


@pytest.mark.parametrize("missing", ["top_m", "ann", "ann.neighbors", "ann.index", "ann.index.factory"])
def test_missing(missing: str) -> None:
    values = s3_values(ROOT)
    cur = values["concepts"]["references"]
    *head, last = missing.split(".")
    for part in head:
        cur = cur[part]
    del cur[last]
    with pytest.raises(ConceptsConfigError, match=rf"concepts\.references.*{last}"):
        ConceptsSettings.from_values(values)


HASHED = (
    STAGE_TEXT,
    STAGE_CONCEPTS,
    STAGE_STATS,
    STAGE_SCORES,
    STAGE_HEALTH,
    STAGE_REFERENCES,
    STAGE_REF_STATS,
    STAGE_REF_SCORES,
)
REF_ALL = {STAGE_REFERENCES, STAGE_REF_STATS, STAGE_REF_SCORES}


@pytest.mark.parametrize(
    "key,value,moved",
    [
        ("concepts.references.top_m", 4, {STAGE_REF_STATS, STAGE_REF_SCORES}),
        ("concepts.references.ann.neighbors", 9, {STAGE_REF_SCORES}),
        ("concepts.references.ann.index.nprobe", 9, set()),  # engine name in the input digest instead
        ("concepts.references.outlier_z", 3.0, {STAGE_REFERENCES}),
        ("concepts.top_k", 2, {STAGE_SCORES, STAGE_HEALTH, STAGE_REF_SCORES}),
        ("input.folder_mode.reference_folder.max_images", 2, REF_ALL),
        # Q3 of the B3 review: `mad_scale` reruns `loo_z` (it is not in `concepts_view`)
        ("concepts.stats.mad_scale", 1.0, {STAGE_SCORES, STAGE_HEALTH, *REF_ALL}),
    ],
)
def test_hashes(key: str, value: Any, moved: set[str]) -> None:
    base = ConceptsSettings.from_values(s3_values(ROOT))
    other = ConceptsSettings.from_values(s3_values(ROOT, **{key: value}))
    versions = {"numpy": "x"}
    assert {s for s in HASHED if stage_hash(base, s, versions) != stage_hash(other, s, versions)} == moved


def test_engine_name() -> None:
    assert ANN.engine_name(5) == "exact"
    assert ANN.engine_name(10_000) == "faiss:IVF2,Flat:nprobe=2:train_rows=1000"
    below = ReferenceAnnSettings(3, 10_000, "IVF8,Flat", 9, 1)
    assert below.engine_name(5) == "exact"  # the index values are unused below the cut
