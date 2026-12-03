"""T-VLMFITID (A): the merge identity of the VLM fit is (ask_key, request kind).

One stored answer (one ask_key) can be asked as an `own` question in one scenario and as a `candidate` question in another,
with the same label, split and raw answer. The kinds are fitted apart (`vlm.stage.calibration_kinds`), so the answer is a
valid sample of EACH kind it was asked as; counted by ask_key alone, the kind counts followed the order of the runs (live
evidence: candidate present dev|test 22|27 against 46|60). Tiny labelled fixtures; no store, no model."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from itertools import permutations
from typing import Any

import pytest

from curation.fit.errors import FitInputError
from curation.fit.pairs import POP_CONSTRUCTION, POP_OWN_WRONG_FOLDER, VlmRow, merge_runs

KEY = ("score_first_token", "prov", "m", "r", "p", 1024, "original", "sha256:" + "1" * 64, "g")


def row(kind: str, ask_key: str, *, content: str = "c1", **over: Any) -> VlmRow:
    fields: dict[str, Any] = {
        "source_id": "s",
        "content_id": content,
        "split": "dev",
        "role": "scorer",
        "kind": kind,
        "key": KEY,
        "raw": 0.1,
        "label": False,
        "relative_path": f"dogs/{content}.png",
        "words": ("dog",),
        "ask_key": ask_key,
    }
    return VlmRow(**{**fields, **over})


def kinds_of(rows: Sequence[VlmRow]) -> Counter[tuple[str, str]]:
    return Counter((r.kind, r.ask_key) for r in rows)


def test_one_answer_asked_as_own_in_one_run_and_candidate_in_another_counts_once_per_kind() -> None:
    own, cand = row("own", "ak:1"), row("candidate", "ak:1", relative_path="copy/c1.png")
    merged, stats = merge_runs([("a", [own]), ("b", [cand])])
    assert [r.kind for r in merged] == ["own", "candidate"]
    assert stats["runs"]["a"] == {
        "rows": 1,
        "kept": 1,
        "kept_as_another_kind": 0,
        "duplicate_of_an_earlier_run": 0,
        "population_differs": 0,
    }
    assert stats["runs"]["b"] == {
        "rows": 1,
        "kept": 1,
        "kept_as_another_kind": 1,
        "duplicate_of_an_earlier_run": 0,
        "population_differs": 0,
    }


def test_the_kind_counts_do_not_depend_on_the_order_of_the_runs() -> None:
    """The live defect: merged in order a, b, c the candidate rows of an ask_key that run a held as `own` were dropped."""
    runs = {
        "a": [row("own", "ak:1"), row("own", "ak:2", content="c2")],
        "b": [row("candidate", "ak:1"), row("candidate", "ak:3", content="c3")],
        "c": [row("candidate", "ak:2", content="c2"), row("own", "ak:1")],
    }
    expected = Counter(
        {("own", "ak:1"): 1, ("own", "ak:2"): 1, ("candidate", "ak:1"): 1, ("candidate", "ak:3"): 1}
    ) + Counter({("candidate", "ak:2"): 1})
    for order in permutations(runs):
        merged, _ = merge_runs([(name, runs[name]) for name in order])
        assert kinds_of(merged) == expected, order


def test_the_same_question_in_the_same_kind_twice_counts_once() -> None:
    first, again = row("candidate", "ak:1"), row("candidate", "ak:1", relative_path="copy/c1.png")
    merged, stats = merge_runs([("a", [first]), ("b", [again, again])])
    assert merged == [first]
    assert stats["runs"]["b"] == {
        "rows": 2,
        "kept": 0,
        "kept_as_another_kind": 0,
        "duplicate_of_an_earlier_run": 2,
        "population_differs": 0,
    }
    assert len(merge_runs([("a", [first, again])])[0]) == 1  # inside one run too


def test_a_second_kind_after_the_first_kind_repeated_is_still_one_extra_row() -> None:
    merged, stats = merge_runs(
        [("a", [row("own", "ak:1")]), ("b", [row("own", "ak:1"), row("candidate", "ak:1")])]
    )
    assert [r.kind for r in merged] == ["own", "candidate"]
    assert stats["runs"]["b"]["duplicate_of_an_earlier_run"] == 1
    assert stats["runs"]["b"]["kept_as_another_kind"] == 1


@pytest.mark.parametrize("what", ["split", "label", "raw"])
def test_an_ask_key_with_another_split_label_or_raw_answer_in_another_kind_is_refused(what: str) -> None:
    """The conflict check is per ask_key, whatever the kind: a split that differs would leak a copy of an image across the
    split, a label or raw answer that differs would mean the runs disagree about one stored answer."""
    cases: dict[str, dict[str, Any]] = {
        "split": {"split": "test"},
        "label": {"label": True},
        "raw": {"raw": 0.9},
    }
    over = cases[what]
    with pytest.raises(FitInputError, match="own and candidate.*different answers, labels or splits"):
        merge_runs([("a", [row("own", "ak:1")]), ("b", [row("candidate", "ak:1", **over)])])


def test_a_conflict_is_found_against_the_first_row_of_the_ask_key_even_after_a_second_kind_was_kept() -> None:
    rows = [
        ("a", [row("own", "ak:1")]),
        ("b", [row("candidate", "ak:1")]),
        ("c", [row("own", "ak:1", raw=0.7)]),
    ]
    with pytest.raises(FitInputError, match="different answers, labels or splits"):
        merge_runs(rows)


def test_the_population_follows_the_kind_and_is_not_compared_across_kinds() -> None:
    """An own request for an image of its own folder that the key places elsewhere is `own_wrong_folder`; the same answer
    asked as a candidate is a `construction` negative. The label is the same (absent), so the runs agree."""
    own = row("own", "ak:1", population=POP_OWN_WRONG_FOLDER)
    cand = row("candidate", "ak:1", population=POP_CONSTRUCTION)
    merged, _ = merge_runs([("a", [own]), ("b", [cand])])
    assert [(r.kind, r.population) for r in merged] == [
        ("own", POP_OWN_WRONG_FOLDER),
        ("candidate", POP_CONSTRUCTION),
    ]


def test_a_repeat_in_one_kind_with_another_population_keeps_the_earlier_run_and_names_both_populations() -> (
    None
):
    """T-VLMFITP3 (F1): the same content judged with different gold in two scenarios (same label, so no conflict) used to
    keep whichever run came first without a trace. The earlier entry of `fit.vlm_runs` wins, in either list order, and the
    difference is counted with both populations named."""
    wrong = row("own", "ak:1", population=POP_OWN_WRONG_FOLDER)
    built = row("own", "ak:1", population=POP_CONSTRUCTION, relative_path="copy/c1.png")
    merged, stats = merge_runs([("r1", [wrong]), ("r2", [built])])
    assert [r.population for r in merged] == [POP_OWN_WRONG_FOLDER]
    assert stats["runs"]["r1"]["population_differs"] == 0 and stats["runs"]["r2"]["population_differs"] == 1
    assert stats["population_differs_pairs"] == {f"{POP_OWN_WRONG_FOLDER}|{POP_CONSTRUCTION}": 1}
    merged, stats = merge_runs([("r2", [built]), ("r1", [wrong])])
    assert [r.population for r in merged] == [POP_CONSTRUCTION]
    assert stats["runs"]["r1"]["population_differs"] == 1 and stats["runs"]["r2"]["population_differs"] == 0
    assert stats["population_differs_pairs"] == {f"{POP_CONSTRUCTION}|{POP_OWN_WRONG_FOLDER}": 1}


def test_equal_populations_and_other_kinds_are_not_counted_as_a_population_difference() -> None:
    a = row("own", "ak:1", population=POP_CONSTRUCTION)
    same = row("own", "ak:1", population=POP_CONSTRUCTION)
    other_kind = row("candidate", "ak:1", population=POP_OWN_WRONG_FOLDER)
    _, stats = merge_runs([("a", [a]), ("b", [same, other_kind])])
    assert stats["population_differs_pairs"] == {}
    assert sum(s["population_differs"] for s in stats["runs"].values()) == 0


def test_different_ask_keys_of_one_image_stay_separate_in_every_kind() -> None:
    merged, _ = merge_runs([("a", [row("own", "ak:1")]), ("b", [row("own", "ak:2", raw=0.4)])])
    assert [r.ask_key for r in merged] == ["ak:1", "ak:2"]
