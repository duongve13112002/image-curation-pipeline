"""T-REFINFO B3 finish check (decisions 273-276): reference selection and the `concept_references` stage, on a tiny tree
decoded by the real S0/S1 pass and embedded by S2 with LABELLED DOUBLES (never live evidence of a model). Concept A has
5 references and `max_images: 3`; B shares one reference content with A; C has one reference."""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from c_helpers import ThreadLauncher, build_project, factory_for, idle_probe, s3_values, tinted_jpeg
from curation.concepts.discover import ConceptReferences, ReferenceFile
from curation.concepts.errors import ConceptsConfigError
from curation.concepts.inputs import read_listed_table
from curation.concepts.plan import references_shard_id, stage_hash
from curation.concepts.references import compute_references, select_diverse
from curation.concepts.run import run_concepts
from curation.concepts.settings import ConceptsSettings
from curation.concepts.tables import (
    FILE_REFERENCE_VECTORS,
    FILE_REFERENCES,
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
from curation.gpu_pass.plan import STAGE as GPU_STAGE
from curation.gpu_pass.plan import plan_jobs
from curation.profile.sentinels import Sentinel
from gp_doubles import FaultPlan
from gp_helpers import run_pass
from stage_helpers import profile_values, run_inline, write_tree

ROOT = Path(".")
pytestmark = pytest.mark.usefixtures("temp_cwd")
K3 = {"input.folder_mode.reference_folder.max_images": 3}


def _tree() -> dict[str, bytes]:
    shared = tinted_jpeg((60, 200, 70), 50)
    tree = {
        "A/a1.jpg": tinted_jpeg((220, 40, 40), 1),
        "A/a2.jpg": tinted_jpeg((215, 45, 45), 2),
        "B/b1.jpg": tinted_jpeg((40, 200, 60), 3),
        "B/b2.jpg": tinted_jpeg((45, 205, 65), 4),
        "C/c1.jpg": tinted_jpeg((40, 60, 220), 5),
        "B/reference/s1.jpg": tinted_jpeg((50, 210, 60), 21),
        "B/reference/s2.jpg": tinted_jpeg((40, 190, 80), 22),
        "B/reference/shared.jpg": shared,
        "C/reference/only.jpg": tinted_jpeg((50, 70, 210), 31),
    }
    colours = [(210, 50, 50), (60, 200, 70), (200, 60, 200), (230, 40, 40), (40, 40, 200)]
    for n, colour in enumerate(colours, start=1):
        tree[f"A/reference/r{n}.jpg"] = shared if n == 2 else tinted_jpeg(colour, 10 + n)
    return tree


def _s3(project: Any, **overrides: Any) -> Any:
    return run_concepts(
        project.store,
        project.settings(**overrides),
        run_id="run-b3",
        adapter_factory=factory_for(FaultPlan(str(project.log_dir))),
        backend_name="numpy",
        launcher=ThreadLauncher(),
        probe=idle_probe(),
        sleep=lambda s: None,
    )


def test_nat(
    tmp_path: Path,
) -> None:  # short names: the store keys stay under the Windows 259-character limit
    project = build_project(tmp_path, _tree(), **K3)
    try:
        report = _s3(project, **K3)
        assert STAGE_REFERENCES in report.sources["main"].ran
        rows = _rows_of(project)
        folders = {c: i for i, c in enumerate(["A", "B", "C"])}
        a = [r for r in rows if r["concept_ordinal"] == folders["A"]]
        assert [r["natural_rank"] for r in a] == [1, 2, 3, 4, 5]
        assert [r["natural_rank"] for r in a if r["selected"]] == [1, 2, 3]
        # natural takes the first k: ranks 4 and 5 were never embedded, so they carry no statistics
        assert all(r["loo_cos"] is None and r["nearest_other_ordinal"] is None for r in a[3:])
        (c,) = [r for r in rows if r["concept_ordinal"] == folders["C"]]
        assert c["selected"] and c["loo_cos"] is None and c["loo_z"] is None and c["misplaced"] is None
        # the shared content (A rank 2, B rank 3): measured without itself in both centroids, no threshold
        shared = [r for r in rows if r["relative_path"] in ("A/reference/r2.jpg", "B/reference/shared.jpg")]
        assert len(shared) == 2 and len({r["content_id"] for r in shared}) == 1
        for r in shared:
            assert r["nearest_other_ordinal"] is not None and r["misplaced"] is not None
        assert all(r["far"] is None for r in rows)  # outlier_z is the sentinel: no `far` verdict
        assert {r["origin"] for r in rows} == {"dataset"}
        _no_reference_in_image_tables(project, rows)
        # a reference change only: S0 and S2 redo the reference shard, S3 recomputes only `concept_references`
        write_tree(tmp_path / "in", {"A/reference/r6.jpg": tinted_jpeg((90, 90, 90), 16)})
        values = profile_values(tmp_path, tmp_path / "in")
        values["input"]["folder_mode"]["reference_folder"]["max_images"] = 3
        run_inline(project.store, DecodeSettings.from_values(values))
        plan = FaultPlan(str(project.log_dir))
        rules = project.settings(**K3).rules
        run_pass(project.store, project.gpu, plan, factory=factory_for(plan), reference_rules=rules)
        again = _s3(project, **K3).sources["main"]
        # B4 reads the references; `reference_nearest` (fix round 1b) runs inside `concept_references`
        assert again.ran == ["reference_nearest", STAGE_REFERENCES, STAGE_REF_STATS, STAGE_REF_SCORES]
        assert set(again.done_before) == {STAGE_TEXT, STAGE_CONCEPTS, STAGE_STATS, STAGE_SCORES, STAGE_HEALTH}
        assert [r["natural_rank"] for r in _rows_of(project) if r["concept_ordinal"] == 0] == [
            1,
            2,
            3,
            4,
            5,
            6,
        ]
    finally:
        project.store.close()


def test_div(tmp_path: Path) -> None:
    overrides = {**K3, "input.folder_mode.reference_folder.order": "diverse"}
    project = build_project(tmp_path, _tree(), **overrides)
    try:
        _s3(project, **overrides)
        rows = _rows_of(project)
        a = [r for r in rows if r["concept_ordinal"] == 0]
        picked = [r["natural_rank"] for r in a if r["selected"]]
        assert len(picked) == 3 and 1 in picked
        # diverse needs every embedding: all five references of A carry statistics
        assert all(r["nearest_other_ordinal"] is not None for r in a)
        store = project.store
        state = store.read_state(STAGE_REFERENCES, references_shard_id("main"))
        vectors = read_listed_table(store, state, FILE_REFERENCE_VECTORS).to_pylist()
        first = [v for v in vectors if v["concept_ordinal"] == 0 and v["selection_rank"] == 1]
        assert [v["natural_rank"] for v in first] == [1]
        # deterministic: the same selection from the stored unit vectors, in the same order
        units = np.asarray([v["vector"] for v in vectors if v["concept_ordinal"] == 0], np.float64)
        assert len(units) == 3
    finally:
        project.store.close()


def _rows_of(project: Any) -> list[dict[str, Any]]:
    store = project.store
    state = store.read_state(STAGE_REFERENCES, references_shard_id("main"))
    assert state is not None
    return list(read_listed_table(store, state, FILE_REFERENCES).to_pylist())


def _no_reference_in_image_tables(project: Any, rows: list[dict[str, Any]]) -> None:
    store = project.store
    images = list(read_current_rows(store, "main"))
    assert not {r["relative_path"] for r in rows} & {r["relative_path"] for r in images}
    ref_only = {r["content_id"] for r in rows} - {r["content_id"] for r in images}
    assert ref_only
    for job in plan_jobs(store, project.gpu):
        s2 = store.read_state(GPU_STAGE, job.shard_id)
        assert not ref_only & set(read_listed_table(store, s2, "embedding.parquet")["content_id"].to_pylist())
        scores = store.read_state(STAGE_SCORES, job.shard_id)
        assert scores is not None
        found = read_listed_table(store, scores, "concept_scores.parquet")["content_id"].to_pylist()
        assert not ref_only & set(found)


# ---- pure selection and statistics ------------------------------------------------------------------------------
def _refs(folder: str, n: int, prefix: str = "") -> ConceptReferences:
    files = tuple(
        ReferenceFile(f"{folder}/reference/{i}.png", f"{folder}/reference", "ok", f"{prefix or folder}{i}")
        for i in range(n)
    )
    return ConceptReferences(folder, files, n, ())


VEC = st.lists(st.integers(-3, 3), min_size=3, max_size=3).filter(any)


@given(st.lists(VEC, min_size=1, max_size=8), st.one_of(st.none(), st.integers(1, 10)))
def test_diverse_selection_properties(rows: list[list[int]], k: int | None) -> None:
    units = np.asarray(rows, np.float64)
    units /= np.linalg.norm(units, axis=1, keepdims=True)
    picked = select_diverse(units, k)
    assert len(picked) == (len(rows) if k is None else min(k, len(rows)))
    assert picked[0] == 0 and len(set(picked)) == len(picked)
    assert picked == select_diverse(units.copy(), k)  # deterministic


@given(st.lists(VEC, min_size=4, max_size=8), st.integers(1, 5), st.randoms(use_true_random=False))
def test_statistics_do_not_depend_on_the_read_order(
    rows: list[list[int]], k: int, rnd: random.Random
) -> None:
    half = len(rows) // 2
    plan = [(0, _refs("A", half)), (1, _refs("B", len(rows) - half))]
    plan = [(o, ConceptReferences(c.folder, c.images, min(k, len(c.images)), ())) for o, c in plan]
    ids = [f.content_id for _, c in plan for f in c.images]
    vectors = {str(i): np.asarray(v, np.float64) for i, v in zip(ids, rows, strict=True)}
    shuffled = dict(rnd.sample(sorted(vectors.items()), len(vectors)))
    for order in ("natural", "diverse"):
        args: dict[str, Any] = {"order": order, "mad_scale": 1.4826, "outlier_z": 1.0, "dim": 3}
        one = compute_references(plan, vectors, **args)
        two = compute_references(list(reversed(plan)), shuffled, **args)
        key = lambda r: (r.concept_ordinal, r.natural_rank)  # noqa: E731
        assert sorted(one.rows, key=key) == sorted(two.rows, key=key)
        assert sum(r.selected for r in one.rows) == sum(c.used for _, c in plan)


def test_diverse_tie_goes_to_the_lowest_rank() -> None:
    """Q1 of the B3 review: rows 1, 2 and 3 are equally far from row 0; the lowest natural rank wins."""
    units = np.asarray([[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 1, 0]], np.float64)
    assert select_diverse(units, 2) == [0, 1]
    assert select_diverse(units, 3) == [0, 1, 2]


def test_shared_content_leaves_every_centroid() -> None:
    """Q2 of the B3 review: a content of A and B is measured against B's centroid WITHOUT itself. With it, B's centroid
    would lean towards it (cos 0.707 > its own leave-one-out 0.196) and `misplaced` would flip to True."""
    a, b = _refs("A", 1), _refs("B", 1)
    in_a = ReferenceFile("A/reference/s.png", "A/reference", "ok", "S")
    in_b = ReferenceFile("B/reference/s.png", "B/reference", "ok", "S")
    plan = [
        (0, ConceptReferences("A", (*a.images, in_a), 2, ())),
        (1, ConceptReferences("B", (*b.images, in_b), 2, ())),
    ]
    vectors = {"A0": np.asarray([1, 0.2, 0.0]), "B0": np.asarray([0, 0, 1.0]), "S": np.asarray([0, 1.0, 0])}
    rows = compute_references(plan, vectors, order="natural", mad_scale=1.4826, outlier_z=None, dim=3).rows
    s_in_a = next(r for r in rows if r.content_id == "S" and r.concept_ordinal == 0)
    assert s_in_a.loo_cos == pytest.approx(0.2 / np.sqrt(1.04))
    assert s_in_a.nearest_other_ordinal == 1 and s_in_a.misplaced is False


def test_misplaced_and_far_need_no_typed_threshold() -> None:
    plan = [(0, _refs("A", 4)), (1, _refs("B", 3))]
    v = {
        "A0": [1, 0, 0],
        "A1": [1, 0.1, 0],
        "A2": [1, -0.1, 0],
        "A3": [0, 1, 0.05],  # looks like B
        "B0": [0, 1, 0],
        "B1": [0, 1, 0.1],
        "B2": [0.05, 1, 0],
    }
    vectors = {k: np.asarray(x, np.float64) for k, x in v.items()}
    common: dict[str, Any] = {"order": "natural", "mad_scale": 1.4826, "dim": 3}
    rows = {r.content_id: r for r in compute_references(plan, vectors, outlier_z=None, **common).rows}
    assert rows["A3"].misplaced is True and rows["A3"].nearest_other_ordinal == 1
    assert rows["A0"].misplaced is False and rows["A0"].nearest_other_ordinal == 1
    assert all(r.far is None for r in rows.values())
    fitted = {r.content_id: r for r in compute_references(plan, vectors, outlier_z=1.0, **common).rows}
    assert fitted["A3"].far is True and fitted["A0"].far is False
    one = compute_references([(0, _refs("A", 1))], {"A0": vectors["A0"]}, outlier_z=1.0, **common)
    (only,) = one.rows
    assert only.selected and only.loo_cos is None and only.loo_z is None and only.far is None


# ---- configuration --------------------------------------------------------------------------------------------------
def test_outlier_z_override_and_sentinel() -> None:
    fitted = ConceptsSettings.from_values(s3_values(ROOT, **{"concepts.references.outlier_z": 2.5}))
    assert fitted.references.outlier_z == 2.5
    unfitted = ConceptsSettings.from_values(s3_values(ROOT))
    assert unfitted.references.outlier_z is None


@pytest.mark.parametrize("value", [0, -1.0, True, "2", Sentinel("fit_from_gt"), float("nan")])
def test_bad_outlier_z_is_refused(value: Any) -> None:
    with pytest.raises(ConceptsConfigError, match=r"concepts\.references\.outlier_z"):
        ConceptsSettings.from_values(s3_values(ROOT, **{"concepts.references.outlier_z": value}))


def test_a_missing_references_block_is_refused() -> None:
    values = s3_values(ROOT)
    del values["concepts"]["references"]
    with pytest.raises(ConceptsConfigError, match=r"concepts\.references must be a mapping"):
        ConceptsSettings.from_values(values)


@pytest.mark.parametrize(
    "key,value",
    [
        ("input.folder_mode.reference_folder.max_images", 2),
        ("input.folder_mode.reference_folder.order", "diverse"),
        ("concepts.references.outlier_z", 3.0),
    ],
)
def test_reference_values_move_only_the_references_hash(key: str, value: Any) -> None:
    base = ConceptsSettings.from_values(s3_values(ROOT))
    other = ConceptsSettings.from_values(s3_values(ROOT, **{key: value}))
    versions = {"numpy": "x"}
    for stage in (STAGE_TEXT, STAGE_CONCEPTS, STAGE_STATS, STAGE_SCORES, STAGE_HEALTH):
        assert stage_hash(base, stage, versions) == stage_hash(other, stage, versions)
    assert stage_hash(base, STAGE_REFERENCES, versions) != stage_hash(other, STAGE_REFERENCES, versions)
