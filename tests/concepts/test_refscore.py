"""T-REFINFO B4 finish check (decisions 273-276): `reference_stats` and `reference_scores` on a tiny tree decoded by the
real S0/S1 pass and embedded by S2 with LABELLED DOUBLES (never live evidence of a model), plus pure properties of the
ANN search and the aggregation. Concepts A, B, C have references, D has none; the image `A/x.jpg` looks like B's
references. Test names stay short: the store keys must stay under the Windows path limit."""

from __future__ import annotations

import importlib.util
import threading
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_refsel import _no_reference_in_image_tables

from c_helpers import ThreadLauncher, build_project, factory_for, idle_probe, s3_values, tinted_jpeg
from curation.concepts import run as run_mod
from curation.concepts import settings as settings_mod
from curation.concepts import worker as worker_mod
from curation.concepts.errors import ConceptsConfigError
from curation.concepts.inputs import read_listed_table
from curation.concepts.kernels import NumpyBackend
from curation.concepts.plan import ref_stats_shard_id, references_shard_id, stage_hash
from curation.concepts.refscores import (
    ConceptScale,
    ReferenceSearch,
    ReferenceSet,
    candidate_concepts,
    concept_features,
    leave_one_out_scales,
    reference_row,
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
    STAGE_REF_NEAREST,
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


def _s3(project: Any, launcher: ThreadLauncher | None = None, **overrides: Any) -> Any:
    return run_concepts(
        project.store,
        project.settings(**overrides),
        run_id="run-b4",
        adapter_factory=factory_for(FaultPlan(str(project.log_dir))),
        backend_name="numpy",
        launcher=launcher or ThreadLauncher(),
        probe=idle_probe(),
        sleep=lambda s: None,
    )


def _redo_s0_s2(project: Any, tmp_path: Path) -> None:
    run_inline(project.store, DecodeSettings.from_values(profile_values(tmp_path, tmp_path / "in")))
    plan = FaultPlan(str(project.log_dir))
    rules = project.settings().rules
    run_pass(project.store, project.gpu, plan, factory=factory_for(plan), reference_rules=rules)


def _chain(project: Any, settings: ConceptsSettings) -> Any:
    return current_chain(
        project.store, settings, prepare_source(project.store, settings, settings.sources[0])
    )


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
        assert chain.references is not None and chain.references.context.engine.startswith("faiss:")
        folders = {f: i for i, f in enumerate(["A", "B", "C", "D"])}
        stats = _rows(project, chain.references.stats, FILE_REF_STATS)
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
        assert again.ran == [STAGE_REF_NEAREST, STAGE_REFERENCES, STAGE_REF_STATS, STAGE_REF_SCORES]
        assert set(again.done_before) == {STAGE_TEXT, STAGE_CONCEPTS, STAGE_STATS, STAGE_SCORES, STAGE_HEALTH}
        # every reference removed: the old shards stay committed but the current plan never reads them
        for p in (tmp_path / "in").glob("*/reference/*.jpg"):
            p.unlink()
        _redo_s0_s2(project, tmp_path)
        last = _s3(project, **TOP1).sources["main"]
        assert not {STAGE_REFERENCES, STAGE_REF_STATS, STAGE_REF_SCORES} & set(last.ran + last.done_before)
        assert store.read_state(STAGE_REFERENCES, references_shard_id("main")) is not None
        one_block = ref_stats_shard_id("main", 0, 3)  # A, B, C
        assert store.read_state(STAGE_REF_STATS, one_block) is not None
        prep = prepare_source(store, settings, settings.sources[0])
        assert prep.reference_refs is None and current_chain(store, settings, prep).references is None
    finally:
        store.close()


def test_rstat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """B4 review F1: `reference_stats` runs as worker tasks (one shard per block of reference concepts) on the backend
    of the configured compute, in the pool of `concept_stats`; its values do not depend on the device (cpu against the
    labelled gpu double: `idle_probe`, thread launcher, numpy backend), the worker count or the block width."""
    project = build_project(tmp_path, _tree())
    calls: list[tuple[int, int, bool]] = []
    real = worker_mod.run_ref_stats_task

    def spy(store: Any, settings_: Any, ctx: Any, block: Any, refs: Any, backend: Any, *args: Any) -> Any:
        calls.append((block.lo, block.hi, threading.current_thread() is threading.main_thread()))
        return real(store, settings_, ctx, block, refs, backend, *args)

    cosines: list[int] = []
    real_cos = NumpyBackend.unit_cosines

    def cos(self: Any, units: Any, prepared: Any) -> Any:
        cosines.append(len(units))
        return real_cos(self, units, prepared)

    monkeypatch.setattr(worker_mod, "run_ref_stats_task", spy)
    monkeypatch.setattr(NumpyBackend, "unit_cosines", cos)
    variants = [
        ({"concepts.run.compute": "cpu", "concepts.run.cpu_processes": 1}, [(0, 3)]),
        ({"concepts.run.compute": "gpu", "concepts.stats.concept_block": 1}, [(0, 1), (1, 2), (2, 3)]),
        # block [2, 3) has the digest of the gpu run's last block: committed already, so only [0, 2) runs (R-031)
        ({"concepts.run.cpu_processes": 2, "concepts.stats.concept_block": 2}, [(0, 2)]),
    ]
    tables = []
    try:
        for over, blocks in variants:
            calls.clear()
            cosines.clear()
            launcher = ThreadLauncher()
            rep = _s3(project, launcher, **TOP1, **over).sources["main"]
            assert STAGE_REF_STATS in rep.ran and sorted(c[:2] for c in calls) == blocks
            assert not any(c[2] for c in calls) and cosines  # in a worker, through the backend
            assert {a.compute for a in launcher.started} == {over.get("concepts.run.compute", "cpu")}
            chain = _chain(project, project.settings(**TOP1, **over))
            width = over.get("concepts.stats.concept_block", 3)
            assert chain.references is not None and len(chain.references.stats) == -(-3 // width)
            rows = _rows(project, chain.references.stats, FILE_REF_STATS)
            tables.append(sorted(rows, key=lambda r: r["concept_ordinal"]))
        assert tables[0] == tables[1] == tables[2] and len(tables[0]) == 3
    finally:
        project.store.close()


def test_b3(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """B4 review F3: a data root whose `concept_references` shard has the B3 layout (long file names, no B4 stage)
    reruns `concept_references` by itself (`REFERENCES_LAYOUT` is in its stage hash) and never refuses."""
    project = build_project(tmp_path, _tree())
    try:
        monkeypatch.setattr(settings_mod, "REFERENCES_LAYOUT", "concept_references.v1")
        monkeypatch.setattr(run_mod, "FILE_REFERENCES", "concept_references.parquet")
        monkeypatch.setattr(run_mod, "FILE_REFERENCE_VECTORS", "reference_vectors.parquet")
        monkeypatch.setattr(run_mod, "FILE_REFERENCE_CENTROIDS", "reference_centroids.parquet")
        monkeypatch.setattr(run_mod, "ref_stats_plan", lambda *a, **k: ())  # B3 had no B4 stage
        monkeypatch.setattr(run_mod, "_run_reference_evidence", lambda *a, **k: None)
        monkeypatch.setattr(run_mod, "reference_context", lambda *a, **k: None)
        assert STAGE_REFERENCES in _s3(project, **TOP1).sources["main"].ran
        monkeypatch.undo()
        rep = _s3(project, **TOP1).sources["main"]
        assert rep.ran == [STAGE_REF_NEAREST, STAGE_REFERENCES, STAGE_REF_STATS, STAGE_REF_SCORES]
        chain = _chain(project, project.settings(**TOP1))
        assert chain.references is not None and chain.references.scores
    finally:
        project.store.close()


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
    # B's centroid without "img" is "b" alone (B4 review F4, X3)
    assert f.ref_centroid == pytest.approx(1 / np.sqrt(1.04))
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
    # each z uses its own scale (B4 review F4, X1): three different medians and MADs, z checked by hand
    scale = ConceptScale(3, 0.1, 0.2, 0.3, 0.05, 0.6, 0.4)
    row = reference_row("x", v, [(0, FOUND_OWN)], refs, {0: scale}, 2, 1.5)
    assert row["ref_max_z"] == [pytest.approx((1.0 - 0.3) / (1.5 * 0.05))]
    assert row["ref_topm_z"] == [pytest.approx(((1 + h) / 2 - 0.6) / (1.5 * 0.4))]
    assert row["ref_centroid_z"] == [pytest.approx((f.ref_centroid - 0.1) / (1.5 * 0.2))]


# the probe `tie.py` of the B4 review (F2); image 1 has cosine 0 to rows 2 and 3, the blocked product gives row 2
# -2.2e-17; ORTHO: one hit and six rows at cosine 0
TIE_REFS = [[0, 0, 0, -1], [0, 0, 0, -1], [0, 1, 0, 1], [0, 0, 1, 0]]
TIE_X = [[0, 0, 0, 1], [0, 1, 0, -1]]
ORTHO = [[1.0, 0, 0, 0], *([[0, 1.0, 0, 0], [0, 0, 1.0, 0], [0, 0, 0, 1.0]] * 2)]


def _tie_cases() -> list[tuple[ReferenceSet, list[list[float]], list[str]]]:
    return [
        (_set([0, 0, 0, 0], TIE_REFS, ["r0", "r0", "r0", "r2"]), TIE_X, ["r0", "r1"]),
        (_set([6, 5, 4, 3, 2, 1, 0], ORTHO), [[1, 0, 0, 0]], ["i"]),
        (_set([3, 1, 2, 0, 5, 4], [[1.0, 0, 0, 0]] * 6), [[1, 0, 0, 0]], ["i"]),  # six identical rows
    ]


def test_tie0() -> None:
    """B4 review F2: a tie at the k-th hit goes to the lowest reference row whatever the block size, also at cosine 0
    where the blocked float64 product leaves a residual of the wrong sign."""
    hits = [_near(r, ANN, x, c, b) for r, x, c in _tie_cases() for b in (1, 2, 3)]
    tie, ortho, same = hits[0:3], hits[3:6], hits[6:9]
    assert all(h == [[(0, "r2")], [(0, "r0"), (0, "r0"), (0, "r0")]] for h in tie)  # rows 0, 1, 2
    assert all(h == [[(6, "r0"), (0, "r6"), (1, "r5")]] for h in ortho)
    assert all(h == [[(0, "r3"), (1, "r1"), (2, "r2")]] for h in same)


@pytest.mark.skipif(NO_FAISS, reason=WHY)
def test_tie0f() -> None:
    """The same ties through FAISS (IVF2 probed fully): it asks for more rows while the tie band stays open."""
    faiss = ReferenceAnnSettings(3, 0, "IVF2,Flat", 2, 1000)
    for refs, x, cids in _tie_cases():
        assert _near(refs, faiss, x, cids, 2) == _near(refs, ANN, x, cids, 1)


@pytest.mark.skipif(NO_FAISS, reason=WHY)
def test_ownf() -> None:
    """B4 review F4, X2: through FAISS an image that is itself a reference still gets k hits, never itself."""
    refs = _set(
        [0, 1, 1, 2, 3],
        [[1, 0, 0, 0], [0, 1, 0, 0], [0, 1, 0.2, 0], [0, 1, 0.5, 0], [0, 1, 1, 0]],
        ["a", "img", "b", "c", "d"],
    )
    faiss = ReferenceAnnSettings(3, 0, "IVF2,Flat", 2, 1000)
    (hit,) = _near(refs, faiss, [[0, 1, 0, 0]], ["img"], 4)
    assert [c for _, c in hit] == ["b", "c", "d"]
    assert _near(refs, faiss, [[0, 1, 0, 0]], ["img"], 4) == _near(refs, ANN, [[0, 1, 0, 0]], ["img"], 1)


@pytest.mark.skipif(NO_FAISS, reason=WHY)
@given(
    st.lists(st.tuples(st.integers(0, 3), VEC, st.integers(0, 5)), min_size=4, max_size=14),
    st.lists(st.tuples(VEC, st.integers(0, 8)), min_size=1, max_size=6),
    st.integers(1, 5),
)
def test_engines(
    refs_in: list[tuple[int, list[int], int]], images: list[tuple[list[int], int]], b: int
) -> None:
    """B4 review F2 (`test_pa`): exact and fully probed FAISS give the same hits with ties (small integer vectors,
    many at cosine 0) and own content (image ids r0..r5 collide with reference contents), for any block size."""
    refs = ReferenceSet.build(
        [c for c, _, _ in refs_in],
        list(range(len(refs_in))),
        [f"r{k}" for _, _, k in refs_in],
        np.asarray([v for _, v, _ in refs_in], np.float64),
        4,
    )
    x = [[float(a) for a in v] for v, _ in images]
    cids = [f"r{k}" for _, k in images]
    faiss = ReferenceAnnSettings(3, 0, "IVF2,Flat", 2, 1000)
    assert _near(refs, faiss, x, cids, 3) == _near(refs, ANN, x, cids, b)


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
    STAGE_REF_NEAREST,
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
        # `reference_nearest` moves with what selects the references, never with `outlier_z` or `mad_scale`
        ("input.folder_mode.reference_folder.max_images", 2, {*REF_ALL, STAGE_REF_NEAREST}),
        ("input.folder_mode.reference_folder.order", "diverse", {*REF_ALL, STAGE_REF_NEAREST}),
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
    assert ANN.engine_name(5) == "faiss:IVF2,Flat:nprobe=2:train_rows=1000:route=bounded:cutoff=10000"
    assert ANN.engine_name(10_000) == "faiss:IVF2,Flat:nprobe=2:train_rows=1000:route=batched:cutoff=10000"
    below = ReferenceAnnSettings(3, 10_000, "IVF8,Flat", 9, 1)
    assert below.engine_name(5) != ANN.engine_name(5)  # the index is used on both sides of the cut
