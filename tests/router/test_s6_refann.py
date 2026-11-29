"""T-REFINFO B5, revised by decision 292 (T-REFFALLBACK): S6 reads S3 `reference_scores` and, with
`router.candidates.reference_ann`, merges the reference-ANN concepts into the candidates. A pair whose concept has
references is scored by the reference head (`router.reference`, features `ref_*_z`); every other pair keeps the
no-reference head. One code path with the fit rows (`concept_pairs`). Doubles: `S6Inputs` (in-memory S3 tables) and
the sigmoid(z) calibrator files, both labelled."""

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
from s6_helpers import (
    S6_REFERENCE,
    S6Inputs,
    s6_calibrator_doc,
    s6_reference_doc,
    s6_rep,
    s6_score_row,
    s6_settings,
    s6_store,
    s6_write_json,
)
from s6_pin_case import pin_case

from curation.concepts.tables import FOUND_ANN, FOUND_OWN, FOUND_TEXT
from curation.fit.errors import FitInputError
from curation.fit.pairs import REFERENCE_HEAD, ImageTruth, router_pairs
from curation.router import RouterConfigError, RouterInputError, read_routing, run_router
from curation.router.calibrator import NULLABLE, parse_reference_calibrator
from curation.router.run import concept_pairs, stage_hash
from curation.storage import Storage

# decision 292: the no-reference head's features (no reference name) and the reference head's (the old five plus the z)
FIVE = ["rank_fraction", "z", "margin", "proto_cos", "is_own"]
REF = [*FIVE, "ref_centroid_z", "ref_max_z", "ref_topm_z"]

# the bytes of `s6_pin_case.pin_case` under main d0f78ca/4cbaef2 (`.tmp/b5/pin_probe.py` with PYTHONPATH = main's src)
MAIN_PIN = {
    "features": "6c0a8e15acd7716bac008414d5827548ccf726869f3f4d19425d48ac3b13923a",
    # T-ROOTFREE: `router.v3` changes the stage hash, which the routing rows carry; features and states are unchanged
    # T-032: the routing table gains the columns `probe_p` and `absent_by` (null with the probe off), so its bytes
    # move; the stage hash, features and states stay main's (the probe off routes and hashes as before)
    # T-SCANFIX: router.v4 changes the stage hash carried by routing rows.
    "routing": "09a80fd4e07bd17e556c2c5c0748998078d7aeb4271f0310186824619a534b12",
    "stage_hash": "sha256:f3387e94b3a73a6395434dbaa060e883a1e0a52e2845b1d27792b349bcb168d1",
    "states": "02483c22bac386ebfa6bbe7760d326ed35f1d58c26692ba2bbf60f609f8dd67a",
}
# labelled test overrides: the reference branch on (decision 292 needs the block for the ANN toggle)
ON = {"router.reference": dict(S6_REFERENCE), "router.candidates.reference_ann": True}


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


def route(
    store: Storage, inputs: S6Inputs, ref_coef: dict[str, float] | None = None, /, **over: Any
) -> dict[str, dict[str, Any]]:
    # `ref_coef` is positional-only: the profile overrides in `over` can never fill it
    s = s6_settings(**over)
    s6_write_json(store, s.artifact, s6_calibrator_doc(s, kind=s.kind))
    if s.reference is not None:
        s6_write_json(store, s.reference.artifact, s6_reference_doc(s, coef=ref_coef))
    run_router(store, s, inputs, relations=None)
    tables, _ = read_routing(store, [src.id for src in s.sources])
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
    # decision 292: the ANN toggle needs the reference block, whose own candidate cut is set to keep every candidate
    every = {"router.candidate_p_min": 0.0}  # labelled test value: keep every scored candidate
    with opened(root / "off") as off:
        rows = route(off, ab_inputs(), **every)
    assert [c["concept_ordinal"] for c in rows["k1"]["candidates"]] == [1]
    with opened(root / "on") as on:
        rows = route(on, ab_inputs(), **every, **ON, **{"router.reference.candidate_p_min": 0.0})
    by = {c["concept_ordinal"]: c for c in rows["k1"]["candidates"]}
    assert set(by) == {1, 2}
    assert by[2]["via"] == "reference_ann" and by[1]["via"] == "topk"
    assert by[2]["p_present"] == pytest.approx(1 / (1 + math.exp(1.0)))  # text_z -1 of reference_scores


def test_member_via(root: Path) -> None:
    # decision 292: as B5 with the reference block on (the ANN concept 2 has references: reference cut 0)
    inputs = ab_inputs()
    inputs.reps = [s6_rep("k1", "c1", "cat", members=[("a", "cat"), ("a", "bird")])]
    with opened(root) as store:
        rows = route(store, inputs, **ON, **{"router.reference.candidate_p_min": 0.0})
    by = {c["concept_ordinal"]: c["via"] for c in rows["k1"]["candidates"]}
    assert by[2] == "reference_ann+member_folder"


# ---- null is never 0; each pair gets its branch's features --------------------------------------------------------
def test_null() -> None:
    # decision 292: no indicator; a pair with references gets the reference features, one without keeps FIVE
    row = s6_score_row("c1", own={0: (3.0, 0.9)}, topk=[(0, 0.9, 3.0), (1, 0.5, 0.1)])
    ref = ab_inputs().ref_rows[0]  # type: ignore[index]
    pairs = concept_pairs(tuple(FIVE), row, ref, 0, n=4, top_k=3, reference_ann=True, ref_features=tuple(REF))
    assert pairs.own is not None and pairs.own_ref
    own = dict(zip(REF, pairs.own[0], strict=True))
    assert own["ref_max_z"] == 2.0 and own["ref_centroid_z"] == 1.5
    feats = {o: f for o, f, _ in pairs.candidates}
    # concept 1 has no reference: the no-reference features, never a reference z read as a 0 value
    assert 1 not in pairs.ref_candidates and len(feats[1]) == len(FIVE)
    # an ANN-only candidate (references): exact text rank and z of reference_scores, margin null
    cand2 = dict(zip(REF, feats[2], strict=True))
    assert 2 in pairs.ref_candidates
    assert cand2["rank_fraction"] == 7 / 4 and cand2["z"] == -1.0 and math.isnan(cand2["margin"])
    # without any reference chain (ref_row None): every pair takes the no-reference branch
    bare = concept_pairs(tuple(FIVE), row, None, 0, n=4, top_k=3, reference_ann=True, ref_features=tuple(REF))
    assert bare.own is not None and not bare.own_ref and len(bare.own[0]) == len(FIVE)
    assert [o for o, _, _ in bare.candidates] == [1] and not bare.ref_candidates


def test_fill() -> None:
    """The reference calibrator replaces a NaN reference z by its fitted fill, and a file without that fill is refused
    (decision 292: the reference z values live in the reference head only)."""
    s = s6_settings(**{"router.reference": {**S6_REFERENCE, "features": REF}})
    doc = s6_reference_doc(s, coef={"ref_max_z": 1.0})
    assert set(doc["heads"]["concept"]["fill"]) == {f for f in REF if f in NULLABLE}
    doc["heads"]["concept"]["fill"]["ref_max_z"] = 7.0
    from curation.router.artifact import body_sha256

    doc["sha256"] = body_sha256(doc)
    cal = parse_reference_calibrator(doc, s, model_id=doc["identity"]["embedding_model_id"])
    x = np.full((1, len(REF)), np.nan)
    for name in ("rank_fraction", "is_own"):
        x[0, REF.index(name)] = 0.0
    assert cal.concept.predict(x)[0] == pytest.approx(1 / (1 + math.exp(-7.0)))
    del doc["heads"]["concept"]["fill"]["ref_max_z"]
    doc["sha256"] = body_sha256(doc)
    with pytest.raises(Exception, match="fill must hold"):
        parse_reference_calibrator(doc, s, model_id=doc["identity"]["embedding_model_id"])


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
    # decision 292 replaces B5's indicator rule: a reference name belongs to router.reference.features only
    with pytest.raises(RouterConfigError, match="router.reference.features"):
        s6_settings(**{"router.calibrator.features": ["z", "ref_max_z"]})
    assert s6_settings(**{"router.reference": dict(S6_REFERENCE)}).reads_references
    assert not s6_settings().reads_references


def test_hash() -> None:
    # decision 292: the toggle needs the block; the stage hash moves with the block on
    off = s6_settings()
    on = s6_settings(**ON)
    assert on.reference_ann and not off.reference_ann and not off.reads_references
    assert stage_hash(on, None) != stage_hash(off, None)


def test_digest(root: Path) -> None:
    """A new `reference_scores` attempt reruns S6 only when S6 reads references (decision 292: the block is on)."""
    with opened(root / "a") as store:
        inputs = ab_inputs()
        route(store, inputs, **ON)
        inputs.ref_attempt = "ref-attempt-2"
        s = s6_settings(**ON)
        assert {r.status for r in run_router(store, s, inputs).shards if r.source_id == "a"} == {"done"}
    with opened(root / "b") as store:
        inputs = ab_inputs()
        route(store, inputs)
        inputs.ref_attempt = "ref-attempt-2"
        assert {r.status for r in run_router(store, s6_settings(), inputs).shards} == {"resumed"}


def test_lacks_row(root: Path) -> None:
    # decision 292: the same refusals with the reference block on
    inputs = ab_inputs()
    inputs.ref_rows = [ref_row("other", {0: (FOUND_OWN, 0.8, 1.0)})]
    with opened(root) as store, pytest.raises(RouterInputError, match="no row for content c1"):
        route(store, inputs, **ON)
    inputs.ref_rows = [ref_row("c1", {0: (FOUND_OWN, 0.8, 1.0)})]  # concept 1 of the top-K is missing
    with opened(root / "b") as store, pytest.raises(RouterInputError, match="lacks concept 1"):
        route(store, inputs, **ON)


# ---- one code path: S6 and the fit rows hold the same values ----------------------------------------------------
def test_fit_same() -> None:
    # decision 292: the fit's reference call (REFERENCE_HEAD rows) and S6 build the same per-branch features
    from curation.router.run import _own_features, _Pending, source_ctx

    inputs = ab_inputs()
    s = s6_settings(
        **{"router.calibrator.features": FIVE, **ON, "router.reference": {**S6_REFERENCE, "features": REF}}
    )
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
        features=FIVE,
        keyword_features=["z"],
        top_k=s.top_k,
        n_keyword_texts=6,
        reference_rows=inputs.ref_rows,
        reference_ann=True,
        reference_features=REF,
    )
    fit = {(r.role, r.ordinal): (r.head, r.features) for r in got if r.head != "keyword"}
    s6 = {("own", 0): tuple(p.own_feat or ())} | {("candidate", o): tuple(f) for o, f, _ in p.cand_feats}
    assert set(fit) <= set(s6)
    for key, (_head, feats) in fit.items():
        assert np.array_equal(np.asarray(feats), np.asarray(s6[key]), equal_nan=True), key
    assert fit[("candidate", 2)][0] == REFERENCE_HEAD  # the ANN-only concept reaches the reference rows
    assert fit[("own", 0)][0] == REFERENCE_HEAD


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
    # decision 292: `has_references` left the feature list; the reference features choose the branch
    row = s6_score_row(
        "c",
        own={} if own is None else {own: (0.0, 0.5)},
        topk=[(o, 1.0 - 0.1 * i, 0.0) for i, o in enumerate(topk)],
    )
    concepts = dict(found)
    for o in topk[:top_k] + ([] if own is None else [own]):
        concepts.setdefault(o, FOUND_TEXT)  # S3 always holds the own concepts and the top-K
    ref = ref_row("c", {o: (b, 0.5, 1.0) for o, b in concepts.items()})
    pairs = concept_pairs(
        ("z",), row, ref, own, n=10, top_k=top_k, reference_ann=on, ref_features=("z", "ref_max_z")
    )
    got = [o for o, _, _ in pairs.candidates]
    text = [o for o in topk[:top_k] if o != own]
    ann = sorted(o for o, b in concepts.items() if b & FOUND_ANN and o not in topk[:top_k] and o != own)
    assert got == text + (ann if on else [])
    assert len(set(got)) == len(got) and own not in got
    assert pairs.ann_only == frozenset(ann if on else [])
    assert pairs.ref_candidates == frozenset(got)  # every concept here has references
