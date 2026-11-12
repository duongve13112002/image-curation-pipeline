"""Technical fits: the cut is bounded by gold and by `start`, confirmed on test, refused below the minimum."""

from __future__ import annotations

import pytest

from curation.fit.result import FITTED, NOT_RUN, START_RETAINED, UNCONFIRMED, FitResult
from curation.fit.technical import GoldImage, fit_technical, fold_aspect
from fit_helpers import fit_settings

DATA = {"scenarios": {"sc-a": "gold_baseline"}}


def images(split: str, sides: list[int], *, aspect: float = 1.0, size: int = 10_000) -> list[GoldImage]:
    return [GoldImage(split, s, aspect, size) for s in sides]


def by_name(results: list[FitResult], name: str) -> FitResult:
    return next(r for r in results if r.name == f"technical.{name}")


def brute_cap_below(xs: list[int], allowed: int) -> int:
    """The largest cut c with at most `allowed` values below it, found by trying every candidate (independent of the fit)."""
    best = min(xs)
    for c in sorted(set(xs)) + [max(xs) + 1]:
        if sum(1 for x in xs if x < c) <= allowed:
            best = max(best, c)
    return best


def test_gold_that_does_not_contradict_the_start_retains_it_with_the_weaker_wording() -> None:
    dev = images("dev", [300 + i for i in range(50)])
    test = images("test", [300 + i for i in range(50)])
    r = by_name(fit_technical(dev + test, fit_settings(), DATA), "min_side")
    assert r.status == START_RETAINED and r.values == {"filters.min_side.flag_below": 256}
    assert "not contradicted by gold" in r.reason and "fitted" not in r.status


def test_gold_with_many_small_images_pulls_the_cut_below_the_start() -> None:
    sides = [100 + 10 * i for i in range(10)] + [400 + i for i in range(40)]  # 10 of 50 below the start 256
    r = by_name(fit_technical(images("dev", sides) + images("test", sides), fit_settings(), DATA), "min_side")
    assert r.status == FITTED
    cut = r.values["filters.min_side.flag_below"]
    assert cut == brute_cap_below(sides, 5) == 150  # recall target 0.9 on 50 images: five may be flagged
    assert sum(1 for x in sides if x < cut) == 5 and sum(1 for x in sides if x < cut + 1) > 5


def test_the_allowed_share_survives_float_rounding() -> None:
    # 1 - 0.9 is 0.09999999999999998: 50 * that is 4.999999999999999, and five images must still be allowed
    sides = [100 + i for i in range(5)] + [1000 + i for i in range(45)]
    r = by_name(fit_technical(images("dev", sides) + images("test", sides), fit_settings(), DATA), "min_side")
    # five flagged is allowed, so gold does not pull the cut below the start; with a 4.99 -> 4 rounding it would (cut 104)
    assert r.values["filters.min_side.flag_below"] == 256 and r.status == START_RETAINED


def test_the_recall_target_comes_from_the_profile() -> None:
    sides = [100 + 10 * i for i in range(10)] + [400 + i for i in range(40)]
    loose = fit_settings(**{"decision.recall_target": 0.7})  # 15 of 50 may be flagged: all ten small ones
    r = by_name(fit_technical(images("dev", sides) + images("test", sides), loose, DATA), "min_side")
    assert r.status == START_RETAINED and r.target["allowed_flagged_share"] == pytest.approx(0.3)


def test_a_test_split_that_does_not_retain_enough_leaves_the_sentinel() -> None:
    dev = images("dev", [300 + i for i in range(50)])
    test = images("test", [100 + i for i in range(12)] + [300 + i for i in range(38)])
    r = by_name(fit_technical(dev + test, fit_settings(), DATA), "min_side")
    assert r.status == UNCONFIRMED and not r.values and not r.adopted
    assert "38 of 50" in r.reason or "retained" in r.reason


def test_ci_lower_rule_needs_the_interval_not_the_point() -> None:
    dev = images("dev", [300 + i for i in range(20)])
    test = images(
        "test", [300 + i for i in range(20)]
    )  # 20 of 20 retained: point 1.0, Wilson lower about 0.84 < 0.9
    point = by_name(fit_technical(dev + test, fit_settings(), DATA), "min_side")
    lower = by_name(fit_technical(dev + test, fit_settings(**{"fit.confirm": "ci_lower"}), DATA), "min_side")
    assert point.status == START_RETAINED and lower.status == UNCONFIRMED


def test_too_few_images_is_not_run_with_the_counts() -> None:
    dev = images("dev", [300 + i for i in range(50)])
    test = images("test", [300 + i for i in range(4)])
    r = by_name(fit_technical(dev + test, fit_settings(), DATA), "min_side")
    assert r.status == NOT_RUN and r.counts == {"dev": 50, "test": 4, "minimum_items_per_class": 5}
    assert "dev 50, test 4" in r.reason


def test_the_minimum_comes_from_the_profile() -> None:
    dev = images("dev", [300 + i for i in range(50)])
    test = images("test", [300 + i for i in range(8)])
    assert by_name(fit_technical(dev + test, fit_settings(), DATA), "min_side").status == START_RETAINED
    strict = fit_settings(**{"ground_truth.min_items_per_class": 9})
    assert by_name(fit_technical(dev + test, strict, DATA), "min_side").status == NOT_RUN


def test_a_disabled_filter_is_not_run() -> None:
    both = images("dev", [300] * 20) + images("test", [300] * 20)
    r = by_name(fit_technical(both, fit_settings(**{"filters.min_side.enabled": False}), DATA), "min_side")
    assert r.status == NOT_RUN and "enabled is false" in r.reason


def test_the_aspect_is_folded_so_a_tall_image_counts() -> None:
    assert fold_aspect(100, 500) == fold_aspect(500, 100) == 5.0
    with pytest.raises(ValueError, match="positive"):
        fold_aspect(0, 10)
    dev = images("dev", [300] * 50, aspect=1.2)
    dev[:10] = [GoldImage("dev", 300, fold_aspect(100, 500), 10_000) for _ in range(10)]  # ten tall images
    test = images("test", [300] * 50, aspect=1.2)
    r = by_name(fit_technical(dev + test, fit_settings(), DATA), "aspect")
    assert r.status == FITTED
    cut = r.values["filters.aspect.flag_above"]
    assert (
        cut == 5.0 and sum(1 for i in dev if i.aspect > cut) <= 5
    )  # more aggressive than the start 3.0 is refused


def test_aspect_gold_inside_the_start_keeps_the_start() -> None:
    both = images("dev", [300] * 50, aspect=1.5) + images("test", [300] * 50, aspect=1.5)
    r = by_name(fit_technical(both, fit_settings(), DATA), "aspect")
    assert r.status == START_RETAINED and r.values == {"filters.aspect.flag_above": 3.0}


def test_file_bytes_cut_is_an_integer_below_the_start() -> None:
    sizes = [1000 + 100 * i for i in range(10)] + [20_000 + i for i in range(40)]
    imgs = [GoldImage(s, 300, 1.0, b) for s in ("dev", "test") for b in sizes]
    r = by_name(fit_technical(imgs, fit_settings(), DATA), "file_bytes")
    assert r.status == FITTED and r.values == {"filters.file_bytes.flag_below": 1500}
    assert isinstance(r.values["filters.file_bytes.flag_below"], int)


def test_start_values_come_from_the_profile() -> None:
    both = images("dev", [300 + i for i in range(50)]) + images("test", [300 + i for i in range(50)])
    r = by_name(fit_technical(both, fit_settings(**{"filters.min_side.start": 128}), DATA), "min_side")
    assert r.values == {"filters.min_side.flag_below": 128}


def test_metrics_carry_the_interval_and_both_splits() -> None:
    both = images("dev", [300 + i for i in range(50)]) + images("test", [300 + i for i in range(50)])
    r = by_name(fit_technical(both, fit_settings(), DATA), "min_side")
    assert [(m.split, m.k, m.n) for m in r.metrics] == [("dev", 50, 50), ("test", 50, 50)]
    assert all(m.lower < 1.0 <= m.upper for m in r.metrics)
    assert len(r.curve) == 50 and r.curve[0]["dev_flagged"] == 0
