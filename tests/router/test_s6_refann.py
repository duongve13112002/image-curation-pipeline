"""T-REFINFO B5: S6 reads S3 `reference_scores` (features `ref_*_z`, `has_references`) and, with
`router.candidates.reference_ann`, merges the reference-ANN concepts into the candidates. One code path with the fit rows
(`concept_pairs`). Doubles: `S6Inputs` (in-memory S3 tables) and the sigmoid(z) calibrator file, both labelled."""

from __future__ import annotations

import math
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from s6_helpers import S6Inputs, s6_calibrator_doc, s6_rep, s6_score_row, s6_settings, s6_store, s6_write_json
from s6_pin_case import pin_case

from curation.concepts.tables import FOUND_ANN, FOUND_OWN, FOUND_TEXT
from curation.fit.errors import FitInputError
from curation.fit.pairs import ImageTruth, router_pairs
from curation.router import RouterConfigError, RouterInputError, read_routing, run_router
from curation.router.calibrator import NULLABLE, parse_calibrator
from curation.router.run import concept_pairs, stage_hash
from curation.storage import Storage

FULL = [
    "rank_fraction",
    "z",
    "margin",
    "proto_cos",
    "is_own",
    "ref_centroid_z",
    "ref_max_z",
    "ref_topm_z",
    "has_references",
]

# the bytes of `s6_pin_case.pin_case` under main d0f78ca/4cbaef2 (`.tmp/b5/pin_probe.py` with PYTHONPATH = main's src)
MAIN_PIN = {
    "features": "6c0a8e15acd7716bac008414d5827548ccf726869f3f4d19425d48ac3b13923a",
    # T-ROOTFREE: `router.v3` changes the stage hash, which the routing rows carry; features and states are unchanged
    "routing": "1c22bce551cc606a9b90f737115b93415e46c32cfcf583c4857bc79f5733b9ed",
    "stage_hash": "sha256:da04a43d93dc07cb6ab24a8f40bfc57e94124d213c5932e32481e57c1d0b5179",
    "states": "02483c22bac386ebfa6bbe7760d326ed35f1d58c26692ba2bbf60f609f8dd67a",
}


def ref_row(content: str, concepts: dict[int, tuple[int, float | None, float | None]]) -> dict[str, Any]:
    """A `reference_scores` row: ordinal -> (found_by, ref_centroid (None: no reference), ref_max_z)."""
    ids = sorted(concepts)
    cent = [concepts[o][1] for o in ids]
    return {
        "content_id": content,
        "model_id": "m",
        "concept_ids": ids,
        "found_by": [concepts[o][0] for o in ids],
        "ref_max": cent,
        "ref_topm": cent,
        "ref_centroid": cent,
        "ref_max_z": [concepts[o][2] for o in ids],
        "ref_topm_z": [None if c is None else 0.5 for c in cent],
        "ref_centroid_z": [None if c is None else 1.5 for c in cent],
        "text_score": [0.1 + 0.01 * o for o in ids],
        "text_z": [-1.0] * len(ids),
        "text_rank": [5 + o for o in ids],
        "stage_hash": "h",
    }


@contextmanager
def opened(root: Path) -> Iterator[Storage]:
    s = s6_store(root)
    try:
        yield s
    finally:
        s.close()


def route(store: Storage, inputs: S6Inputs, **over: Any) -> dict[str, dict[str, Any]]:
    s = s6_settings(**over)
    s6_write_json(store, s.artifact, s6_calibrator_doc(s, kind=s.kind))
    run_router(store, s, inputs, relations=None)
    tables, _ = read_routing(store)
    return {r["cluster_id"]: r for t in tables for r in t.to_pylist()}


def ab_inputs() -> S6Inputs:
    """c1 is an image of concept 0 (cat) whose references match concept 2 (bird) only through the ANN."""
    inputs = S6Inputs(
        [s6_rep("k1", "c1", "cat")],
        [s6_score_row("c1", own={0: (3.0, 0.9)}, topk=[(0, 0.9, 3.0), (1, 0.5, 0.1)])],
    )
    inputs.ref_rows = [
        ref_row(
            "c1",
            {0: (FOUND_OWN | FOUND_TEXT, 0.8, 2.0), 1: (FOUND_TEXT, None, None), 2: (FOUND_ANN, 0.9, 4.0)},
        )
    ]
    return inputs


# ---- finish check: toggle off keeps main's bytes; toggle on adds the ANN concept ------------------------------------
def test_pin(root: Path) -> None:
    assert pin_case(root / "p") == MAIN_PIN


def test_off_on(root: Path) -> None:
    every = {"router.candidate_p_min": 0.0}  # labelled test value: keep every scored candidate
    with opened(root / "off") as off:
        rows = route(off, ab_inputs(), **every)
    assert [c["concept_ordinal"] for c in rows["k1"]["candidates"]] == [1]
    with opened(root / "on") as on:
        rows = route(on, ab_inputs(), **every, **{"router.candidates.reference_ann": True})
    by = {c["concept_ordinal"]: c for c in rows["k1"]["candidates"]}
    assert set(by) == {1, 2}
    assert by[2]["via"] == "reference_ann" and by[1]["via"] == "topk"
    assert by[2]["p_present"] == pytest.approx(1 / (1 + math.exp(1.0)))  # text_z -1 of reference_scores


def test_member_via(root: Path) -> None:
    inputs = ab_inputs()
    inputs.reps = [s6_rep("k1", "c1", "cat", members=[("a", "cat"), ("a", "bird")])]
    with opened(root) as store:
        rows = route(
            store, inputs, **{"router.candidates.reference_ann": True, "router.candidate_p_min": 0.0}
        )
    by = {c["concept_ordinal"]: c["via"] for c in rows["k1"]["candidates"]}
    assert by[2] == "reference_ann+member_folder"


# ---- null is never 0 --------------------------------------------------------------------------------------------
def test_null() -> None:
    row = s6_score_row("c1", own={0: (3.0, 0.9)}, topk=[(0, 0.9, 3.0), (1, 0.5, 0.1)])
    ref = ab_inputs().ref_rows[0]  # type: ignore[index]
    pairs = concept_pairs(tuple(FULL), row, ref, 0, n=4, top_k=3, reference_ann=True)
    assert pairs.own is not None
    own = dict(zip(FULL, pairs.own[0], strict=True))
    assert own["has_references"] == 1.0 and own["ref_max_z"] == 2.0 and own["ref_centroid_z"] == 1.5
    cand = {o: dict(zip(FULL, f, strict=True)) for o, f, _ in pairs.candidates}
    # concept 1 has no reference: every ref z is NaN (the head's fill), the indicator 0, never a silent 0 value
    assert cand[1]["has_references"] == 0.0
    assert all(math.isnan(cand[1][k]) for k in ("ref_centroid_z", "ref_max_z", "ref_topm_z"))
    # an ANN-only candidate: exact text rank and z of reference_scores, margin null
    assert cand[2]["rank_fraction"] == 7 / 4 and cand[2]["z"] == -1.0 and math.isnan(cand[2]["margin"])
    # without any reference chain (ref_row None): indicator 0, values NaN
    bare = concept_pairs(tuple(FULL), row, None, 0, n=4, top_k=3, reference_ann=True)
    assert bare.own is not None and dict(zip(FULL, bare.own[0], strict=True))["has_references"] == 0.0
    assert [o for o, _, _ in bare.candidates] == [1]


def test_fill() -> None:
    """The calibrator replaces a NaN reference z by the head's fitted fill, and a file without that fill is refused."""
    s = s6_settings(**{"router.calibrator.features": FULL})
    doc = s6_calibrator_doc(s)
    assert set(doc["heads"]["concept"]["fill"]) == {f for f in FULL if f in NULLABLE}
    doc["heads"]["concept"]["fill"]["ref_max_z"] = 7.0
    doc["heads"]["concept"]["coef"] = [1.0 if f == "ref_max_z" else 0.0 for f in FULL]
    from curation.router.artifact import body_sha256

    doc["sha256"] = body_sha256(doc)
    cal = parse_calibrator(doc, s, model_id=doc["identity"]["embedding_model_id"])
    x = np.full((1, len(FULL)), np.nan)
    x[0, FULL.index("has_references")] = 0.0
    for name in ("rank_fraction", "is_own"):
        x[0, FULL.index(name)] = 0.0
    assert cal.concept.predict(x)[0] == pytest.approx(1 / (1 + math.exp(-7.0)))
    del doc["heads"]["concept"]["fill"]["ref_max_z"]
    doc["sha256"] = body_sha256(doc)
    with pytest.raises(Exception, match="fill must hold"):
        parse_calibrator(doc, s, model_id=doc["identity"]["embedding_model_id"])


# ---- settings: override and refusal -----------------------------------------------------------------------------
@pytest.mark.parametrize("bad", [None, "true", 1, 0])
def test_ann_refused(bad: Any) -> None:
    with pytest.raises(RouterConfigError, match="reference_ann"):
        s6_settings(**{"router.candidates.reference_ann": bad})


def test_ann_missing() -> None:
    from s6_helpers import s6_minus, s6_values

    from curation.router import RouterSettings

    with pytest.raises(RouterConfigError, match="router.candidates"):
        RouterSettings.from_values(s6_minus(s6_values(), "router.candidates.reference_ann"))


def test_indicator_required() -> None:
    with pytest.raises(RouterConfigError, match="has_references"):
        s6_settings(**{"router.calibrator.features": ["z", "ref_max_z"]})
    assert s6_settings(**{"router.calibrator.features": ["z", "has_references"]}).reads_references


def test_hash() -> None:
    off = s6_settings()
    on = s6_settings(**{"router.candidates.reference_ann": True})
    assert on.reference_ann and not off.reference_ann and not off.reads_references
    assert stage_hash(on, None) != stage_hash(off, None)


def test_digest(root: Path) -> None:
    """A new `reference_scores` attempt reruns S6 only when S6 reads references."""
    with opened(root / "a") as store:
        inputs = ab_inputs()
        route(store, inputs, **{"router.candidates.reference_ann": True})
        inputs.ref_attempt = "ref-attempt-2"
        s = s6_settings(**{"router.candidates.reference_ann": True})
        assert {r.status for r in run_router(store, s, inputs).shards if r.source_id == "a"} == {"done"}
    with opened(root / "b") as store:
        inputs = ab_inputs()
        route(store, inputs)
        inputs.ref_attempt = "ref-attempt-2"
        assert {r.status for r in run_router(store, s6_settings(), inputs).shards} == {"resumed"}


def test_lacks_row(root: Path) -> None:
    inputs = ab_inputs()
    inputs.ref_rows = [ref_row("other", {0: (FOUND_OWN, 0.8, 1.0)})]
    with opened(root) as store, pytest.raises(RouterInputError, match="no row for content c1"):
        route(store, inputs, **{"router.candidates.reference_ann": True})
    inputs.ref_rows = [ref_row("c1", {0: (FOUND_OWN, 0.8, 1.0)})]  # concept 1 of the top-K is missing
    with opened(root / "b") as store, pytest.raises(RouterInputError, match="lacks concept 1"):
        route(store, inputs, **{"router.candidates.reference_ann": True})


# ---- one code path: S6 and the fit rows hold the same values ----------------------------------------------------
def test_fit_same() -> None:
    from curation.router.run import _own_features, _Pending, source_ctx

    inputs = ab_inputs()
    s = s6_settings(**{"router.calibrator.features": FULL, "router.candidates.reference_ann": True})
    p = _Pending(inputs.reps[0])
    ctx = source_ctx(inputs, "a")
    _own_features(s, ctx, p, inputs.scores[0], inputs.ref_rows[0])  # type: ignore[index]
    concepts = inputs.concepts("a").to_pylist()
    truth = {"c1": ImageTruth("dev", "cat", frozenset({"cat"}), frozenset(), "g")}
    got, _ = router_pairs(
        "a",
        truth,
        concepts,
        inputs.scores,
        [],
        features=FULL,
        keyword_features=["z"],
        top_k=s.top_k,
        n_keyword_texts=6,
        reference_rows=inputs.ref_rows,
        reference_ann=True,
    )
    fit = {(r.role, r.ordinal): r.features for r in got}
    s6 = {("own", 0): tuple(p.own_feat or ())} | {("candidate", o): tuple(f) for o, f, _ in p.cand_feats}
    assert set(fit) <= set(s6)
    for key, feats in fit.items():
        assert np.array_equal(np.asarray(feats), np.asarray(s6[key]), equal_nan=True), key
    assert ("candidate", 2) in fit  # the ANN-only concept reaches the fit rows too


def test_fit_leak() -> None:
    inputs = ab_inputs()
    truth = {"c1": ImageTruth("dev", "cat", frozenset({"cat"}), frozenset(), "g")}
    with pytest.raises(FitInputError, match="is a reference image"):
        router_pairs(
            "a",
            truth,
            inputs.concepts("a").to_pylist(),
            inputs.scores,
            [],
            features=["z"],
            keyword_features=["z"],
            top_k=3,
            n_keyword_texts=6,
            reference_contents=frozenset({"c1"}),
        )


# ---- Hypothesis: the candidate merge ----------------------------------------------------------------------------
@example(
    topk=[1], found={0: FOUND_ANN}, own=0, top_k=1, on=True
)  # the own concept outside the top-K with the ANN bit
@given(
    topk=st.lists(st.integers(0, 9), max_size=5, unique=True),
    found=st.dictionaries(st.integers(0, 9), st.integers(1, 7), max_size=10),
    own=st.one_of(st.none(), st.integers(0, 9)),
    top_k=st.integers(1, 5),
    on=st.booleans(),
)
def test_merge(topk: list[int], found: dict[int, int], own: int | None, top_k: int, on: bool) -> None:
    row = s6_score_row(
        "c",
        own={} if own is None else {own: (0.0, 0.5)},
        topk=[(o, 1.0 - 0.1 * i, 0.0) for i, o in enumerate(topk)],
    )
    concepts = dict(found)
    for o in topk[:top_k] + ([] if own is None else [own]):
        concepts.setdefault(o, FOUND_TEXT)  # S3 always holds the own concepts and the top-K
    ref = ref_row("c", {o: (b, 0.5, 1.0) for o, b in concepts.items()})
    pairs = concept_pairs(("z", "has_references"), row, ref, own, n=10, top_k=top_k, reference_ann=on)
    got = [o for o, _, _ in pairs.candidates]
    text = [o for o in topk[:top_k] if o != own]
    ann = sorted(o for o, b in concepts.items() if b & FOUND_ANN and o not in topk[:top_k] and o != own)
    assert got == text + (ann if on else [])
    assert len(set(got)) == len(got) and own not in got
    assert pairs.ann_only == frozenset(ann if on else [])
