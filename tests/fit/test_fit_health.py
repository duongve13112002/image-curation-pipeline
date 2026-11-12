"""Folder-health fit: separating clean from mixed folders on dev, confirmed on test, with folder-level minimums."""

from __future__ import annotations

import numpy as np

from curation.fit.health import KEY_FRACTION, KEY_MIN, FolderItem, _shares, fit_health
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED
from fit_helpers import fit_settings

N = 20
CLEAN = (1, 1, 2, 1, 3, 1, 2, 1, 1, 2)  # own ranks of ten images among 20 concepts
MIXED = (1, 2, 9, 12, 15, 18, 20, 7, 13, 16)  # half the images do not belong
DATA = {"scenarios": {"sc-a": "gold_baseline", "sc-b": "merged_folders"}}


def folders(
    split: str,
    n_clean: int,
    n_mixed: int,
    *,
    clean: tuple[int, ...] = CLEAN,
    mixed: tuple[int, ...] = MIXED,
    tag: str = "",
) -> list[FolderItem]:
    out = [FolderItem("sc-a", f"{tag}c{i}", split, False, N, tuple(clean)) for i in range(n_clean)]
    out += [FolderItem("sc-b", f"{tag}m{i}", split, True, N, tuple(mixed)) for i in range(n_mixed)]
    return out


def s3_share(ranks: tuple[int, ...], n: int, fraction: float) -> float:
    """The share S3 computes (`concepts/health.py`: rank <= fraction * n_concepts), written again for the test."""
    return sum(1 for r in ranks if r <= fraction * n) / len(ranks)


def brute_best_flagged(items: list[FolderItem], recall: float) -> int:
    """Most mixed folders flagged by any setting that keeps `recall` of the clean ones healthy (independent search)."""
    clean = [i for i in items if not i.mixed]
    mixed = [i for i in items if i.mixed]
    best = 0
    for f in sorted({r / i.n_concepts for i in items for r in i.ranks}):
        for m in [0.0] + sorted({s3_share(i.ranks, i.n_concepts, f) for i in items}):
            ok = sum(1 for i in clean if s3_share(i.ranks, i.n_concepts, f) >= m)
            if ok / len(clean) >= recall - 1e-9:
                best = max(best, sum(1 for i in mixed if s3_share(i.ranks, i.n_concepts, f) < m))
    return best


def test_a_separable_set_is_fitted_and_confirmed_with_intervals() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 4)
    r = fit_health(items, fit_settings(), DATA)
    assert r.status == FITTED and set(r.values) == {KEY_FRACTION, KEY_MIN}
    f, m = r.values[KEY_FRACTION], r.values[KEY_MIN]
    assert 0 < f <= 1 and 0 <= m <= 1
    dev = [i for i in items if i.split == "dev"]
    clean_ok = sum(1 for i in dev if not i.mixed and s3_share(i.ranks, N, f) >= m)
    flagged = sum(1 for i in dev if i.mixed and s3_share(i.ranks, N, f) < m)
    assert clean_ok >= 9 and flagged == brute_best_flagged(dev, 0.9) == 4  # all four mixed folders are found
    m_dev_mixed = next(x for x in r.metrics if x.name == "mixed_folders_flagged" and x.split == "dev")
    assert (m_dev_mixed.k, m_dev_mixed.n) == (4, 4) and m_dev_mixed.lower < 1.0
    assert r.counts["dev_clean"] == 10 and r.counts["test_mixed"] == 4


def test_the_chosen_setting_is_the_most_detecting_one_the_clean_target_allows() -> None:
    clean_with_stray = tuple(list(CLEAN[:9]) + [19])  # one clean image the model ranks last
    items = folders("dev", 10, 5, clean=CLEAN) + folders("dev", 1, 0, clean=clean_with_stray, tag="s")
    items += folders("test", 10, 5)
    r = fit_health(items, fit_settings(), DATA)
    dev = [i for i in items if i.split == "dev"]
    got = next(x for x in r.metrics if x.name == "mixed_folders_flagged" and x.split == "dev").k
    assert got == brute_best_flagged(dev, 0.9)


def test_below_the_folder_minimum_is_not_run_with_the_counts() -> None:
    items = folders("dev", 10, 1) + folders("test", 10, 4)
    r = fit_health(items, fit_settings(), DATA)
    assert r.status == NOT_RUN and not r.values
    assert r.counts["dev_mixed"] == 1 and r.counts["minimum_folders_per_class"] == 2
    assert "dev mixed 1" in r.reason and "test clean 10" in r.reason


def test_the_folder_minimum_comes_from_the_profile() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 4)
    assert fit_health(items, fit_settings(), DATA).status == FITTED
    assert fit_health(items, fit_settings(**{"fit.min_folders_per_class": 5}), DATA).status == NOT_RUN


def test_a_test_split_with_too_few_mixed_folders_is_not_run() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 1)
    assert fit_health(items, fit_settings(), DATA).status == NOT_RUN


def test_no_setting_that_flags_a_mixed_folder_is_not_run() -> None:
    items = folders("dev", 10, 4, mixed=CLEAN) + folders(
        "test", 10, 4
    )  # mixed folders look exactly like clean ones
    r = fit_health(items, fit_settings(), DATA)
    assert r.status == NOT_RUN and "flags a mixed one" in r.reason and r.curve


def test_a_test_split_that_looks_different_leaves_the_sentinel() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 4, mixed=CLEAN)  # nothing to detect on test
    r = fit_health(items, fit_settings(), DATA)
    assert r.status == UNCONFIRMED and not r.values


def test_clean_folders_ranked_badly_on_test_are_unconfirmed() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 4, clean=MIXED)
    assert fit_health(items, fit_settings(), DATA).status == UNCONFIRMED


def test_ci_lower_rule_is_stricter_than_the_point_estimate() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 4)
    strict = fit_settings(**{"fit.confirm": "ci_lower"})  # 10 of 10 clean healthy: Wilson lower 0.72 < 0.9
    assert fit_health(items, strict, DATA).status == UNCONFIRMED


def test_shares_use_the_rank_test_of_s3_even_where_float_division_rounds() -> None:
    trap = next(
        (r, n) for n in range(2, 200) for r in range(1, n + 1) if (r / n) * n < r
    )  # rank / n times n falls just below the rank
    r, n = trap
    share = _shares([(np.asarray([r], dtype=np.float64), n)], r / n)[0]
    assert share == s3_share((r,), n, r / n) == 0.0


def test_a_rank_on_the_boundary_counts_as_inside_like_s3() -> None:
    folders_rf = [(np.asarray([5, 6, 20], dtype=np.float64), 20)]
    assert s3_share((5, 6, 20), 20, 0.25) == _shares(folders_rf, 0.25)[0] == 1 / 3  # 5 <= 0.25 * 20, 6 is out
    assert _shares(folders_rf, 0.3)[0] == 2 / 3
