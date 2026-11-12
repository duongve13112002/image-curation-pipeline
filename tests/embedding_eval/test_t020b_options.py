"""T-020b: the bake-off options decided before a rerun (sibling keywords, verdict scope over the pinned split) and the
per-arm group-bootstrap interval. TEST DOUBLES: synthetic vectors; no model, no GPU."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from test_a4_compare import FOLDERS, make_arm, make_key, values

from curation.embedding_eval import Arm, BakeoffConfigError, BakeoffSettings, CompareError, compare
from curation.embedding_eval.compare import KEYWORD, KEYWORD_NOSIB, primary_metric
from curation.embedding_eval.report import render
from curation.embedding_eval.retrieval import keyword_ranks
from curation.embedding_eval.stats import group_interval, paired_group_bootstrap


# ---- settings -----------------------------------------------------------------------------------------------------
def test_the_options_accept_non_default_values() -> None:
    s = BakeoffSettings.from_values(values())
    assert (s.siblings, s.verdict_on, s.pinned) == ("count", "pooled", None)
    o = BakeoffSettings.from_values(
        values(
            **{
                "embedding.bakeoff.primary": {"level": "keyword", "k": 1, "siblings": "exclude"},
                "embedding.bakeoff.verdict_on": "unpinned",
                "ground_truth.split": {"pinned": "evidence/a4/pin.parquet"},
            }
        )
    )
    assert (o.siblings, o.verdict_on, o.pinned) == ("exclude", "unpinned", "evidence/a4/pin.parquet")
    assert primary_metric(s) == f"{KEYWORD}@1" and primary_metric(o) == f"{KEYWORD_NOSIB}@1"


@pytest.mark.parametrize(
    ("over", "key"),
    [
        ({"embedding.bakeoff.primary": {"level": "keyword", "k": 1, "siblings": "drop"}}, "primary.siblings"),
        (
            {"embedding.bakeoff.primary": {"level": "concept", "k": 1, "siblings": "exclude"}},
            "keyword level only",
        ),
        ({"embedding.bakeoff.verdict_on": "new"}, "verdict_on"),
        ({"embedding.bakeoff.verdict_on": "unpinned"}, "needs ground_truth.split.pinned"),
        ({"ground_truth.split": {"pinned": ""}}, "split.pinned"),
        ({"embedding.bakeoff.primary": {"level": "keyword", "k": 1}}, "primary.siblings is missing"),
        ({"ground_truth.split": {}}, "split.pinned is missing"),
    ],
)
def test_a_bad_or_missing_option_is_refused_naming_its_key(over: dict[str, Any], key: str) -> None:
    with pytest.raises(BakeoffConfigError, match=key):
        BakeoffSettings.from_values(values(**over))


def test_a_missing_verdict_scope_is_refused_not_defaulted() -> None:
    v = values()
    del v["embedding"]["bakeoff"]["verdict_on"]
    with pytest.raises(BakeoffConfigError, match="verdict_on is missing"):
        BakeoffSettings.from_values(v)


# ---- retrieval and the interval -------------------------------------------------------------------------------------
def test_an_excluded_keyword_no_longer_outranks_the_own_one() -> None:
    images = np.asarray([[1.0, 0.9, 0.0]], dtype=np.float32)
    kws = np.eye(3, dtype=np.float32)
    own = np.asarray([1])
    assert keyword_ranks(images, kws, own).tolist() == [2]
    assert keyword_ranks(images, kws, own, excluded=[[0, 1]]).tolist() == [1]  # the own row is never excluded
    with pytest.raises(ValueError, match="one list per unit"):
        keyword_ranks(images, kws, own, excluded=[])


def test_the_group_interval_is_the_bootstrap_of_the_rate_and_holds_it() -> None:
    a = np.asarray([1, 1, 0, 1, 0, 0, 1, 1], dtype=float)
    groups = ["g1", "g1", "g2", "g2", "g3", "g3", "g4", "g4"]
    lo, hi = group_interval(a, groups, resamples=500, seed=3, confidence=0.9)
    _, plo, phi = paired_group_bootstrap(a, np.zeros(8), groups, resamples=500, seed=3, confidence=0.9)
    assert (lo, hi) == (plo, phi) and lo <= a.mean() <= hi


# ---- the comparison -------------------------------------------------------------------------------------------------
def two_keyword_arm(name: str, model: str, sibling_wins: bool) -> Arm:
    """Two concepts with two keywords each. Every image sits nearer its folder's second keyword than its first, so
    for the unit (image, first keyword) the sibling outranks the own keyword when `sibling_wins`."""
    rng = np.random.default_rng(7)
    folders = ("f0", "f1", "f2", "f3")
    paths, names, rows = [], [], []
    for c, f in enumerate(folders):
        for i in range(12):
            first, second = np.eye(16)[2 * c], np.eye(16)[2 * c + 1]
            v = (0.6 * first + 1.0 * second) if sibling_wins else (1.0 * first + 0.6 * second)
            v = v + 0.01 * rng.standard_normal(16)
            paths.append(f"{f}/{i}.jpg")
            names.append(f)
            rows.append(v / np.linalg.norm(v))
    kws = np.eye(16, dtype=np.float32)[:8]
    concepts = np.stack([kws[2 * c] + kws[2 * c + 1] for c in range(4)])
    return Arm(
        name=name,
        image_model=model,
        text_model=model + "-text",
        profile_sha256="0" * 64,
        paths=tuple(paths),
        folders=tuple(names),
        images=np.stack(rows).astype(np.float32),
        folder_order=folders,
        concept_keywords=tuple((2 * c, 2 * c + 1) for c in range(4)),
        keyword_texts=tuple(f"kw{j}" for j in range(8)),
        keyword_vectors=kws,
        concept_vectors={"name": concepts, "name_and_description": concepts},
        concept_texts={"name": folders, "name_and_description": folders},
    )


def test_the_sibling_option_decides_whether_a_sibling_counts_as_a_miss() -> None:
    arms = [two_keyword_arm("sib", "m-sib", True), two_keyword_arm("own", "m-own", False)]
    count = compare(arms, make_key(), BakeoffSettings.from_values(values()))
    rates = {a: count["summaries"][a][f"{KEYWORD}@1"]["dev"]["rate"] for a in ("sib", "own")}
    free = {a: count["summaries"][a][f"{KEYWORD_NOSIB}@1"]["dev"]["rate"] for a in ("sib", "own")}
    # half the units lose to a sibling under `count`; none does once siblings do not compete
    assert rates["sib"] == pytest.approx(0.5) and free["sib"] == pytest.approx(1.0)
    assert count["metric"] == f"{KEYWORD}@1" and count["siblings"] == "count"
    excl = values(**{"embedding.bakeoff.primary": {"level": "keyword", "k": 1, "siblings": "exclude"}})
    result = compare(arms, make_key(), BakeoffSettings.from_values(excl))
    assert result["metric"] == f"{KEYWORD_NOSIB}@1" and result["siblings"] == "exclude"
    assert result["verdict"]["winner"] is None  # both reach 1.0 once siblings do not compete


def test_the_unpinned_scope_scores_only_the_folders_added_after_the_pin() -> None:
    arms = [make_arm("good", "m-good", 0.1, 1, n_per=24), make_arm("bad", "m-bad", 1.6, 2, n_per=24)]
    key = make_key(n_per=24)
    pinned = frozenset({"f0", "f2"})  # one old folder per split; f1 (dev) and f3 (test) are new
    over = {"ground_truth.split": {"pinned": "pins/run1.parquet"}}
    pooled = compare(arms, key, BakeoffSettings.from_values(values(**over)), pinned)
    new_only = compare(
        arms,
        key,
        BakeoffSettings.from_values(values(**over, **{"embedding.bakeoff.verdict_on": "unpinned"})),
        pinned,
    )
    assert pooled["verdict_on"] == "pooled" and pooled["reading"]["scope"] == "unpinned"
    assert new_only["verdict_on"] == "unpinned" and new_only["reading"]["scope"] == "pooled"
    assert pooled["images_per_split"] == {"dev": 48, "test": 48} and new_only["images_per_split"] == {
        "dev": 24,
        "test": 24,
    }
    assert new_only["difference_a_minus_b"] == pooled["reading"]["difference_a_minus_b"]
    assert pooled["pinned_folders"] == 2 and new_only["summaries"]["good"][f"{KEYWORD}@1"]["dev"]["n"] == 24


def test_pinned_folders_must_come_exactly_with_the_pin_setting() -> None:
    arms = [make_arm("a", "m-a", 0.1, 1), make_arm("b", "m-b", 0.8, 2)]
    with pytest.raises(CompareError, match="exactly when"):
        compare(arms, make_key(), BakeoffSettings.from_values(values()), frozenset({"f0"}))
    pinned_settings = BakeoffSettings.from_values(values(**{"ground_truth.split": {"pinned": "p.parquet"}}))
    with pytest.raises(CompareError, match="exactly when"):
        compare(arms, make_key(), pinned_settings)
    every = frozenset(FOLDERS)  # nothing is new: the unpinned scope has no unit
    unpinned = BakeoffSettings.from_values(
        values(**{"ground_truth.split": {"pinned": "p.parquet"}, "embedding.bakeoff.verdict_on": "unpinned"})
    )
    with pytest.raises(CompareError, match="no keyword@1 unit"):
        compare(arms, make_key(), unpinned, every)


def test_every_arm_rate_carries_a_group_interval_and_the_report_shows_the_options() -> None:
    arms = [make_arm("good", "m-good", 0.1, 1), make_arm("bad", "m-bad", 1.6, 2)]
    settings = BakeoffSettings.from_values(values(**{"ground_truth.split": {"pinned": "p.parquet"}}))
    result = compare(arms, make_key(), settings, frozenset({"f0", "f2"}))
    cell = result["summaries"]["bad"][f"{KEYWORD}@1"]["dev"]
    assert cell["group_low"] <= cell["rate"] <= cell["group_high"] and cell["groups"] == 6
    text = render(result, confidence=settings.confidence, method=settings.interval_method)
    for needle in (
        "Siblings: `count`",
        "Verdict scope: `pooled` (2 pinned folders)",
        "Reading, not the verdict",
        "groups [",
        # the reading keeps the verdict scope's arms; the report must say so (review F2)
        "With the arms `bad` and `good` chosen on the verdict scope's dev (not re-chosen on this scope)",
        "units in all scopes:",  # n_images and n_keyword_units count every scope
        "best on dev of scope `pooled`",  # the query form is chosen on the verdict scope's summaries
    ):
        assert needle in text, needle
    assert "would give" not in text
    reading = result["reading"]
    assert set(reading) == {"scope", "difference_a_minus_b", "verdict_with_these_arms"}
    assert reading["verdict_with_these_arms"]["winner"] in {"good", "bad", None}
