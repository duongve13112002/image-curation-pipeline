"""T-KWLEAK: the router fit sees the population S6 asks. Own-folder rows of an image the key places elsewhere are labelled absent
(pessimistic, own roles and counts), a head without negatives in that population is refused, the keyword head does not read
`is_own`, and the keyword cut is fitted on the own-folder rows only. Plain rows and labelled doubles; no stores."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from cal_helpers import cal_settings, router_world
from hypothesis import given
from hypothesis import strategies as st

from curation.fit.pairs import (
    CONCEPT_HEAD,
    KEYWORD_HEAD,
    KIND_CANDIDATE,
    KIND_KEYWORD,
    KIND_KEYWORD_CROSS,
    KIND_KEYWORD_OWN_WRONG_FOLDER,
    KIND_OWN,
    KIND_OWN_WRONG_FOLDER,
    ImageTruth,
    PairRow,
    router_pairs,
)
from curation.fit.result import NOT_RUN
from curation.fit.router import NO_OWN_NEGATIVES, WRONG_FOLDER_NOTE, fit_router, own_negatives_reason

INFO = {"embedding_model_id": "emb-1"}
FEATURES = ("rank_fraction", "z", "margin", "proto_cos", "is_own")


def by_name(results: list[Any]) -> dict[str, Any]:
    return {r.name: r for r in results}


def concepts() -> list[dict[str, Any]]:
    return [
        {"concept_ordinal": 0, "folder": "dogs", "keywords": ["dog", "puppy"]},
        {"concept_ordinal": 1, "folder": "cats", "keywords": ["cat"]},
        {"concept_ordinal": 2, "folder": "cars", "keywords": ["car"]},
    ]


def score_row(content: str) -> dict[str, Any]:
    return {
        "content_id": content,
        "own_concept_ids": [0],
        "own_rank": [4],
        "own_z": [0.5],
        "own_margin": [0.01],
        "proto_cos_own": [0.2],
        "topk_concept_ids": [1, 0, 2],
        "topk_scores": [0.9, 0.5, 0.1],
        "topk_z": [3.0, 1.0, None],
    }


def kw_row(content: str, ordinal: int, index: int, rank: int = 2, z: float = 1.5) -> dict[str, Any]:
    return {"content_id": content, "concept_ordinal": ordinal, "keyword_index": index, "rank": rank, "z": z}


def build(truth: dict[str, ImageTruth], keyword_rows: list[dict[str, Any]], **kw: Any) -> Any:
    return router_pairs(
        "s",
        truth,
        concepts(),
        [score_row(c) for c in truth],
        keyword_rows,
        features=FEATURES,
        keyword_features=kw.pop("keyword_features", ("rank_fraction", "z")),
        top_k=3,
        n_keyword_texts=10,
        **kw,
    )


# the image sits in `dogs` but the key supports `cat` and lists the dogs' keywords only as unknown (wrong_folder)
MISPLACED = ImageTruth("dev", "dogs", frozenset({"cat"}), frozenset({"dog", "puppy"}))
HOME = ImageTruth("dev", "dogs", frozenset({"dog", "puppy"}), frozenset())


def test_pairs_wrong_folder_rows_label_own_keyword_absent() -> None:
    rows = [kw_row("m", 0, 0), kw_row("m", 0, 1), kw_row("m", 1, 0), kw_row("h", 0, 0)]
    pairs, counts = build({"m": MISPLACED, "h": HOME}, rows)
    keyword = [(p.content_id, p.ordinal, p.role, p.label) for p in pairs if p.head == KEYWORD_HEAD]
    assert sorted(keyword) == sorted(
        [
            ("m", 0, KIND_KEYWORD_OWN_WRONG_FOLDER, False),  # `dog`: unknown to the key, counted absent
            ("m", 0, KIND_KEYWORD_OWN_WRONG_FOLDER, False),  # `puppy`
            ("m", 1, KIND_KEYWORD_CROSS, True),  # `cat` is supported and the image is not in `cats`
            ("h", 0, KIND_KEYWORD, True),  # an image at home keeps gold's label
        ]
    )
    assert counts[KIND_KEYWORD_OWN_WRONG_FOLDER] == 2
    concept = {(p.content_id, p.ordinal): (p.role, p.label) for p in pairs if p.head == CONCEPT_HEAD}
    assert concept[("m", 0)] == (KIND_OWN_WRONG_FOLDER, False)  # the own concept S6 scores, counted absent
    assert concept[("h", 0)] == (KIND_OWN, True)
    assert counts[KIND_OWN_WRONG_FOLDER] == 1
    assert concept[("m", 1)][0] == KIND_CANDIDATE  # the key's own folder for the image stays a candidate


def test_pairs_a_partly_supported_own_concept_is_not_a_wrong_folder_row() -> None:
    """`dog` is supported, `puppy` unknown: the own concept is partial (excluded, counted), not absent; an unknown keyword
    of another concept is dropped, never labelled."""
    partial = ImageTruth("dev", "dogs", frozenset({"dog"}), frozenset({"puppy", "cat"}))
    rows = [kw_row("p", 0, 0), kw_row("p", 0, 1), kw_row("p", 1, 0)]
    pairs, counts = build({"p": partial}, rows)
    concept = {(p.ordinal, p.role) for p in pairs if p.head == CONCEPT_HEAD}
    assert (0, KIND_OWN_WRONG_FOLDER) not in concept and (0, KIND_OWN) not in concept
    assert counts["own_unknown_or_partial"] == 1 and KIND_OWN_WRONG_FOLDER not in counts
    keyword = sorted((p.ordinal, p.keyword_index, p.role, p.label) for p in pairs if p.head == KEYWORD_HEAD)
    assert keyword == [
        (0, 0, KIND_KEYWORD, True),
        (0, 1, KIND_KEYWORD_OWN_WRONG_FOLDER, False),  # the own folder's unknown keyword, pessimistic
    ]
    assert counts["keyword_unknown"] == 1  # `cat` of another concept: unknown stays unknown


def test_pairs_wrong_folder_rows_keep_their_roles_with_agent_labels() -> None:
    from curation.fit.pairs import KeywordVerdicts

    verdicts = KeywordVerdicts({}, "keep")
    pairs, counts = build({"m": MISPLACED}, [kw_row("m", 0, 0)], verdicts=verdicts)
    assert [(p.role, p.label) for p in pairs if p.head == KEYWORD_HEAD] == [
        (KIND_KEYWORD_OWN_WRONG_FOLDER, False)
    ]
    assert "keyword_own_not_judged" not in counts


def test_router_keyword_p_equal_for_own_and_foreign_when_features_equal() -> None:
    """Without `is_own` the keyword row of the own folder and the one of another concept carry the same features, so a head
    cannot tell them apart (no label rides on the flag); with `is_own` listed the verdict-mode rows differ."""
    truth = {"h": HOME}
    rows = [kw_row("h", 0, 0, rank=3, z=0.7), kw_row("h", 1, 0, rank=3, z=0.7)]
    pairs, _ = build(truth, rows)
    own, foreign = (p for p in pairs if p.head == KEYWORD_HEAD)
    assert own.role == KIND_KEYWORD and foreign.role == KIND_KEYWORD_CROSS
    assert own.features == foreign.features == (0.3, 0.7)
    from curation.fit.pairs import KeywordVerdicts

    cat_home = {
        "h": ImageTruth("dev", "cats", frozenset({"cat"}), frozenset())
    }  # a single-keyword own folder
    with_flag, _ = build(
        cat_home,
        [kw_row("h", 1, 0, rank=3, z=0.7), kw_row("h", 2, 0, rank=3, z=0.7)],
        keyword_features=("rank_fraction", "z", "is_own"),
        verdicts=KeywordVerdicts({}, "keep"),
    )
    a, b = (p for p in with_flag if p.head == KEYWORD_HEAD)
    assert a.features[:2] == b.features[:2] and a.features[2] != b.features[2]


# ---- the refusal ------------------------------------------------------------------------------------------------------
def drop(rows: list[PairRow], head: str, *roles: str) -> list[PairRow]:
    return [r for r in rows if not (r.head == head and r.role in roles)]


def test_fit_router_refuses_head_without_own_population_negatives() -> None:
    world = router_world()
    ok = by_name(fit_router(cal_settings(vlm=False), world, INFO))["router.calibrator"]
    assert ok.status != NOT_RUN, ok.reason
    # no own-folder negative: the concept head is refused even though candidates are 3/4 negatives
    no_own = drop(world, CONCEPT_HEAD, KIND_OWN_WRONG_FOLDER)
    res = by_name(fit_router(cal_settings(vlm=False), no_own, INFO))
    assert res["router.calibrator"].status == NOT_RUN
    assert f"concept head: {NO_OWN_NEGATIVES}" in res["router.calibrator"].reason
    assert all(r.status == NOT_RUN and not r.values for r in res.values())
    # the keyword head: its negatives of the own population only; cross rows do not count
    cross = [
        dataclasses.replace(r, role=KIND_KEYWORD_CROSS) if r.head == KEYWORD_HEAD and not r.label else r
        for r in world
    ]
    res = by_name(fit_router(cal_settings(vlm=False), cross, INFO))
    assert f"keyword head: {NO_OWN_NEGATIVES}" in res["router.calibrator"].reason


def test_fit_router_own_population_refusal_follows_min_items_per_class() -> None:
    world = router_world()  # eighteen own wrong-folder negatives per split
    for floor, refused in ((18, False), (19, True)):
        s = cal_settings(vlm=False, **{"ground_truth.min_items_per_class": floor})
        reason = own_negatives_reason(CONCEPT_HEAD, world, s)
        assert (reason is not None) is refused, (floor, reason)
        if refused:
            assert "dev" in reason and str(floor) in reason
    # one split short is enough to refuse
    only_dev = [r for r in world if not (r.role == KIND_OWN_WRONG_FOLDER and r.split == "test")]
    reason = own_negatives_reason(CONCEPT_HEAD, only_dev, cal_settings(vlm=False))
    assert reason is not None and "on test" in reason


def test_the_wrong_folder_assumption_is_stated_in_the_evidence_notes() -> None:
    res = by_name(fit_router(cal_settings(vlm=False), router_world(), INFO))["router.calibrator"]
    assert WRONG_FOLDER_NOTE in res.notes
    plain = [r for r in router_world() if r.role != KIND_OWN_WRONG_FOLDER]
    # the own-population refusal stops that fit; the note is only for fits that hold such rows
    refused = by_name(fit_router(cal_settings(vlm=False), plain, INFO))["router.calibrator"]
    assert WRONG_FOLDER_NOTE not in refused.notes


def test_the_keyword_cut_is_fitted_on_the_own_population_not_on_cross_rows() -> None:
    """Hard cross negatives look exactly like present keywords; S6 never scores them. A cut on the mix cannot reach the
    precision target, a cut on the own-folder rows (present keywords and easy wrong-folder negatives) can."""
    world = [r for r in router_world() if r.head != KEYWORD_HEAD]
    for split in ("dev", "test"):
        for i in range(30):
            world.append(
                PairRow(
                    "s", f"{split}-p{i}", split, KEYWORD_HEAD, KIND_KEYWORD, 0, 0, (0.1, 3.0, 1.0), None, True
                )
            )
            world.append(
                PairRow(
                    "s",
                    f"{split}-c{i}",
                    split,
                    KEYWORD_HEAD,
                    KIND_KEYWORD_CROSS,
                    1,
                    0,
                    (0.1, 3.0, 1.0),
                    None,
                    False,
                )
            )
            world.append(
                PairRow(
                    "s",
                    f"{split}-w{i}",
                    split,
                    KEYWORD_HEAD,
                    KIND_KEYWORD_OWN_WRONG_FOLDER,
                    0,
                    1,
                    (0.5, 0.0, 1.0),
                    None,
                    False,
                )
            )
    res = by_name(fit_router(cal_settings(vlm=False, **{"router.precision_target": 0.9}), world, INFO))
    assert res["router.calibrator"].status != NOT_RUN, res["router.calibrator"].reason
    cut = res["router.keyword_present"]
    assert "router.keyword_present_p_min" in cut.values, cut
    mixed = [dataclasses.replace(r, role=KIND_KEYWORD) if r.role == KIND_KEYWORD_CROSS else r for r in world]
    other = by_name(fit_router(cal_settings(vlm=False, **{"router.precision_target": 0.9}), mixed, INFO))
    # the same rows with the cross ones counted as own-folder rows: the hard negatives sit at the top, no cut reaches 0.9
    assert "router.keyword_present_p_min" not in other["router.keyword_present"].values


# ---- the rule as a property --------------------------------------------------------------------------------------------
def _row(split: str, role: str, label: bool, head: str = CONCEPT_HEAD) -> PairRow:
    return PairRow("s", "c", split, head, role, 0, None, (0.0,), None, label)


@given(
    dev=st.integers(0, 8),
    test=st.integers(0, 8),
    other=st.integers(0, 8),
    floor=st.integers(1, 8),
    head=st.sampled_from([CONCEPT_HEAD, KEYWORD_HEAD]),
)
def test_the_refusal_counts_own_population_negatives_only(
    dev: int, test: int, other: int, floor: int, head: str
) -> None:
    own_role = KIND_OWN_WRONG_FOLDER if head == CONCEPT_HEAD else KIND_KEYWORD_OWN_WRONG_FOLDER
    other_role = KIND_CANDIDATE if head == CONCEPT_HEAD else KIND_KEYWORD_CROSS
    rows = (
        [_row("dev", own_role, False, head) for _ in range(dev)]
        + [_row("test", own_role, False, head) for _ in range(test)]
        + [_row(s, other_role, False, head) for s in ("dev", "test") for _ in range(other)]  # never counted
        + [
            _row(s, KIND_OWN if head == CONCEPT_HEAD else KIND_KEYWORD, True, head) for s in ("dev", "test")
        ]  # positives
    )
    s = cal_settings(vlm=False, **{"ground_truth.min_items_per_class": floor})
    reason = own_negatives_reason(head, rows, s)
    assert (reason is None) is (dev >= floor and test >= floor)
    if reason is not None:
        assert NO_OWN_NEGATIVES in reason and head in reason


@pytest.mark.parametrize("head", [CONCEPT_HEAD, KEYWORD_HEAD])
def test_a_head_with_no_rows_at_all_is_refused_not_passed(head: str) -> None:
    assert own_negatives_reason(head, [], cal_settings(vlm=False)) is not None
