"""T-REFFALLBACK (decision 292): with `router.reference` on, a concept without references is scored by the unchanged
no-reference head and cuts, byte for byte as a run without the block; a concept with references takes the reference
head and the reference cuts. Doubles: `S6Inputs` (in-memory S3 tables) and the calibrator files of `s6_helpers`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from s6_helpers import S6_REFERENCE, S6Inputs, s6_rep, s6_score_row, s6_settings
from test_s6_refann import ON, opened, ref_row, route

from curation.concepts.tables import FOUND_OWN, FOUND_TEXT
from curation.fit.pairs import CONCEPT_HEAD, REFERENCE_HEAD, ImageTruth, router_pairs
from curation.router import RouterConfigError, RouterInputError
from curation.router.run import route_shard


def mixed() -> S6Inputs:
    """c1 sits in concept 0 (cat, with references); c2 in concept 1 (dog, without references)."""
    inputs = S6Inputs(
        [s6_rep("k1", "c1", "cat"), s6_rep("k2", "c2", "dog")],
        [
            s6_score_row("c1", own={0: (3.0, 0.9)}, topk=[(0, 0.9, 3.0), (1, 0.5, 0.4)]),
            s6_score_row("c2", own={1: (0.2, 0.4)}, topk=[(1, 0.6, 0.2), (0, 0.5, 0.7)]),
        ],
    )
    # concept 0 has references (ref_centroid set), concept 1 none (null): for both images
    inputs.ref_rows = [
        ref_row(c, {0: (FOUND_OWN | FOUND_TEXT, 0.8, -6.0), 1: (FOUND_OWN | FOUND_TEXT, None, None)})
        for c in ("c1", "c2")
    ]
    return inputs


def _hex(v: Any) -> Any:
    return None if v is None else float(v).hex()


def test_a_concept_without_references_gets_exactly_the_no_reference_score(root: Path) -> None:
    every = {"router.candidate_p_min": 0.0}  # labelled test value: keep every no-reference candidate
    with opened(root / "off") as store:
        off = route(store, mixed(), **every)
    with opened(root / "on") as store:
        # the reference head weighs ref_max_z (-6 for concept 0), so a branch mix-up moves its p far from sigmoid(z)
        on = route(
            store,
            mixed(),
            {"z": 1.0, "ref_max_z": 1.0},  # ref_coef (positional-only): labelled double weights
            **every,
            **{"router.reference": {**S6_REFERENCE, "candidate_p_min": 0.0}},
        )
    # c2's own concept has no references: p, band and priority equal bytes of the run without the block
    for key in ("p_present", "band", "priority", "proto_cos_own"):
        assert (
            _hex(on["k2"][key]) == _hex(off["k2"][key]) if key != "band" else on["k2"][key] == off["k2"][key]
        )
    # its candidate concept 0 has references: reference head; c1's candidate concept 1 has none: unchanged
    c1_off = {c["concept_ordinal"]: c for c in off["k1"]["candidates"]}
    c1_on = {c["concept_ordinal"]: c for c in on["k1"]["candidates"]}
    assert _hex(c1_on[1]["p_present"]) == _hex(c1_off[1]["p_present"])
    c2_on = {c["concept_ordinal"]: c for c in on["k2"]["candidates"]}
    assert c2_on[0]["p_present"] < 0.01  # z 0.7 - 6.0: scored by the reference head, never sigmoid(0.7)
    # c1's own concept has references: the reference head and the reference cuts (present 0.95, not 0.9)
    assert on["k1"]["p_present"] < 0.1 and off["k1"]["p_present"] > 0.9  # sigmoid(3 - 6) vs sigmoid(3)
    assert on["k1"]["band"] != "present" and off["k1"]["band"] == "present"


def test_the_reference_cuts_apply_only_to_pairs_with_references(root: Path) -> None:
    # labelled test values: a no-reference candidate cut that drops everything, a reference one that keeps everything
    over = {"router.candidate_p_min": 1.0, "router.reference": {**S6_REFERENCE, "candidate_p_min": 0.0}}
    with opened(root) as store:
        rows = route(store, mixed(), **over)
    assert [c["concept_ordinal"] for c in rows["k2"]["candidates"]] == [0]  # concept 0 has references
    assert rows["k1"]["candidates"] == []  # concept 1 has none: the no-reference cut 1.0 drops it


def test_route_shard_refuses_a_half_configured_branch() -> None:
    s = s6_settings(**{"router.reference": dict(S6_REFERENCE)})
    with pytest.raises(RouterInputError, match="must come together"):
        route_shard(s, None, mixed(), {}, {}, [], "a", "s")  # type: ignore[arg-type]


# ---- settings: override and refusal of every new key --------------------------------------------------------------
def test_every_reference_key_reaches_the_settings() -> None:
    block = {
        "features": ["z", "ref_topm_z"],
        "artifact": "ref2.json",
        "present_p_min": 0.8,
        "absent_p_max": 0.2,
        "absent_proto_cos_max": -0.5,
        "candidate_p_min": 0.4,
    }
    ref = s6_settings(**{"router.reference": block}).reference
    assert ref is not None
    assert (ref.features, ref.artifact) == (("z", "ref_topm_z"), "ref2.json")
    assert (ref.present_p_min, ref.absent_p_max, ref.absent_proto_cos_max, ref.candidate_p_min) == (
        0.8,
        0.2,
        -0.5,
        0.4,
    )
    assert s6_settings().reference is None  # absent block: references off, no new value needed
    branch = s6_settings(**{"router.reference": block}).branch(True)
    assert (branch.present_p_min, branch.candidate_p_min) == (0.8, 0.4)
    assert s6_settings(**{"router.reference": block}).branch(False).present_p_min == 0.9


@pytest.mark.parametrize(
    ("key", "value", "match"),
    [
        ("features", ["z"], "at least one"),
        ("features", ["z", "has_references"], "router.reference.features"),
        ("artifact", "a/b.json", "plain file name"),
        ("artifact", "router_calibrator.json", "must differ"),
        ("present_p_min", 1.5, "router.reference.present_p_min"),
        ("absent_p_max", 0.99, "must be below"),
        ("absent_proto_cos_max", 2, "router.reference.absent_proto_cos_max"),
        ("candidate_p_min", "text", "router.reference.candidate_p_min must be a number"),
    ],
)
def test_a_bad_reference_value_is_refused(key: str, value: Any, match: str) -> None:
    with pytest.raises(RouterConfigError, match=match):
        s6_settings(**{"router.reference": {**S6_REFERENCE, key: value}})


@pytest.mark.parametrize("key", sorted(S6_REFERENCE))
def test_a_missing_reference_key_is_refused(key: str) -> None:
    block = {k: v for k, v in S6_REFERENCE.items() if k != key}
    with pytest.raises(RouterConfigError, match=f"router.reference.{key}"):
        s6_settings(**{"router.reference": block})


def test_the_ann_toggle_needs_the_block() -> None:
    with pytest.raises(RouterConfigError, match="without router.reference"):
        s6_settings(**{"router.candidates.reference_ann": True})
    assert s6_settings(**ON).reference_ann


# ---- the fit: the reference rows are the pairs with references only ------------------------------------------------
def test_the_reference_fit_set_holds_only_pairs_with_references() -> None:
    inputs = mixed()
    truth = {
        "c1": ImageTruth("dev", "cat", frozenset({"cat"}), frozenset(), "g"),
        "c2": ImageTruth("dev", "dog", frozenset({"dog"}), frozenset(), "g"),
    }
    common: dict[str, Any] = {
        "features": ["z"],
        "keyword_features": ["z"],
        "top_k": 3,
        "n_keyword_texts": 6,
    }
    plain, _ = router_pairs("a", truth, inputs.concepts("a").to_pylist(), inputs.scores, [], **common)
    with_refs, _ = router_pairs(
        "a",
        truth,
        inputs.concepts("a").to_pylist(),
        inputs.scores,
        [],
        **common,
        reference_rows=inputs.ref_rows,
        reference_features=["z", "ref_max_z"],
    )
    assert {r.head for r in plain} <= {CONCEPT_HEAD, "keyword"}
    ref = {(r.content_id, r.ordinal) for r in with_refs if r.head == REFERENCE_HEAD}
    assert ref == {("c1", 0), ("c2", 0)}  # concept 0 has references, concept 1 none
    assert all(len(r.features) == 2 for r in with_refs if r.head == REFERENCE_HEAD)
    # the pairs without references are the rows of the call without references
    no_ref = [r for r in with_refs if r.head == CONCEPT_HEAD]
    assert no_ref == [r for r in plain if r.head == CONCEPT_HEAD and (r.content_id, r.ordinal) not in ref]
