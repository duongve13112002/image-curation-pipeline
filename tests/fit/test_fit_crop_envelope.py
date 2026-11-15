"""The dedup fit's candidate range equals the range the profile validator accepts (T-CROP fix round 1, QA finding 1).

A true pair found through the pHash channel can sit under the search envelope `dedup.near_dup.start.sscd_cosine_min`; a
band cut taken from it would be refused when the fitted profile is loaded. These tests run the fit on such pairs and load
every value it returns through `DedupSettings.from_values` and the cross-field rules of `profile/rules.py`.

The settings helper of the S4 tests (`dd_helpers`) lives in `tests/dedup`; its directory and the two it needs are put on
the path the way `tests/dedup/conftest.py` does."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

_TESTS = Path(__file__).resolve().parents[1]
for _sub in ("dedup", "stages", "gpu_pass"):
    sys.path.insert(0, str(_TESTS / _sub))

from curation.dedup import DedupSettings  # noqa: E402
from curation.fit.dedup import (  # noqa: E402
    CROP,
    KEY_CROP,
    DupData,
    DupGroup,
    DupPair,
    _all_arrays,
    _best_crop,
    fit_crop,
    fit_dedup,
    fit_near,
)
from curation.fit.result import FITTED, FitResult  # noqa: E402
from curation.profile import rules  # noqa: E402
from curation.profile.problems import Ctx  # noqa: E402
from dd_helpers import dd_values  # noqa: E402
from fit_helpers import fit_settings  # noqa: E402

ENVELOPE = 0.86  # the shipped example's dedup.near_dup.start.sscd_cosine_min
INFO = {"scenarios": {"sc-n": "near_duplicates"}}
RULE_IDS = ("dedup_envelope", "possible_dup_band_bounds", "crop_copies_band_bounds")


def pair(split: str, tag: str, i: int, dist: int, cos: float, sem: float | None, positive: bool) -> DupPair:
    return DupPair(f"{split}-{tag}{i}-a", f"{split}-{tag}{i}-b", dist, cos, positive, split, sem)


def split_pairs(split: str) -> list[DupPair]:
    out = [pair(split, "near", i, i % 4, 0.99, 0.95, True) for i in range(20)]
    # true pairs the hash channel stored with an SSCD cosine UNDER the envelope: no band may take a cut from them
    out += [pair(split, "low", i, 5, 0.78 + i * 0.002, 0.95, True) for i in range(6)]
    # true crop copies inside the envelope: the hash failed, the SSCD cosine is above it
    out += [pair(split, "crop", i, 40, 0.87 + i * 0.005, 0.90 + i * 0.005, True) for i in range(10)]
    out += [pair(split, "alike", i, 40, 0.92, 0.30, False) for i in range(15)]  # look-alike distinct images
    out += [pair(split, "hash", i, 2, 0.50, 0.40, False) for i in range(10)]  # hash passes, nothing else does
    return out


def world() -> DupData:
    pairs = split_pairs("dev") + split_pairs("test")
    return DupData(tuple(pairs), {"dev": 39, "test": 39}, {"dev": 300, "test": 300}, {}, 3, semantic=True)


def settings() -> Any:
    return fit_settings(**{"dedup.near_dup.start.sscd_cosine_min": ENVELOPE})


def set_dotted(values: dict[str, Any], dotted: str, value: Any) -> None:
    cur: Any = values
    *parents, leaf = dotted.split(".")
    for part in parents:
        cur = cur[part]
    cur[leaf] = value


def load_through_the_profile(tmp_path: Path, results: list[FitResult]) -> DedupSettings:
    """Every adopted value of `results` into the S4 values; the settings loader and the cross-field rules must accept
    them (the same checks the fitted profile meets when it is loaded)."""
    values = dd_values(tmp_path)
    set_dotted(values, "dedup.near_dup.start", {"phash_hamming_max": 16, "sscd_cosine_min": ENVELOPE})
    set_dotted(values, "dedup.crop_copies.enabled", True)
    # the helper's defaults sit under the 0.86 envelope; a value the fit did not adopt keeps a valid stand-in
    set_dotted(values, "dedup.possible_dup_band", {"phash_hamming_max": 8, "sscd_cosine_min": 0.9})
    set_dotted(values, "dedup.crop_copies.band", {"sscd_cosine_min": 0.9, "semantic_cosine_min": 0.5})
    for r in results:
        if r.adopted:
            for key, value in r.values.items():
                set_dotted(values, key, value)
    ctx = Ctx()
    for rule_id, _, fn in rules.RULES:
        if rule_id in RULE_IDS:
            fn(values, ctx, tmp_path)
    assert ctx.problems == [], [p.message for p in ctx.problems]
    return DedupSettings.from_values(values)


def test_true_pairs_under_the_envelope_never_give_the_crop_band_a_cut_under_it(tmp_path: Path) -> None:
    d = world()
    near = fit_near(d, settings(), INFO)
    assert near.adopted
    r = fit_crop(d, settings(), near, INFO)
    assert r.status == FITTED, r.reason
    band = r.values[KEY_CROP]
    # before the fix the cut was 0.78: a pair under the envelope gave it
    assert ENVELOPE <= band["sscd_cosine_min"] <= float(near.values["dedup.near_dup.sscd_cosine_min"])
    assert band["sscd_cosine_min"] == pytest.approx(0.87)  # the lowest true crop inside the envelope
    assert -1.0 <= band["semantic_cosine_min"] <= 1.0
    loaded = load_through_the_profile(tmp_path, [near, r])
    assert loaded.crop_sscd_cosine_min == band["sscd_cosine_min"]
    assert loaded.crop_semantic_cosine_min == band["semantic_cosine_min"]


def test_the_evidence_counts_true_pairs_by_where_the_search_left_them() -> None:
    d = world()
    near = fit_near(d, settings(), INFO)
    r = fit_crop(d, settings(), near, INFO)
    for split in ("dev", "test"):
        assert r.counts[f"{split}_true_pairs_in_envelope"] == 30  # near 20 and crop 10
        assert (
            r.counts[f"{split}_true_pairs_below_envelope"] == 6
        )  # stored through the hash channel, SSCD under 0.86
        assert r.counts[f"{split}_true_pairs_never_stored"] == 3
    assert (
        "dev 9 of 39, test 9 of 39" in r.reason
    )  # 6 below the envelope and 3 never stored cannot be reached


def test_a_pair_under_the_envelope_is_never_eligible_whatever_its_other_signals() -> None:
    low = [pair("dev", "low", i, 5, 0.80, 0.99, True) for i in range(6)]
    near_pair = [pair("dev", "near", i, 0, 0.99, 0.99, True) for i in range(6)]
    x = _all_arrays(tuple(low + near_pair), "dev")
    best, scanned = _best_crop(x, (0, 0.99), 0.5, ENVELOPE)
    assert best is None and scanned == 0  # nothing inside the envelope is left to give a cut
    assert _best_crop(x, (0, 0.99), 0.5, 0.5)[0] is not None  # the same pairs, an envelope that admits them


def test_a_semantic_cosine_that_rounding_pushed_past_one_is_clipped_into_the_profile_range(
    tmp_path: Path,
) -> None:
    d = world()
    pairs = tuple(
        DupPair(
            p.a,
            p.b,
            p.dist,
            p.cos,
            p.positive,
            p.split,
            1.0000001 if p.a.startswith(("dev-crop9", "test-crop9")) else p.sem,
        )
        for p in d.pairs
    )
    d = DupData(pairs, d.positives, d.contents, d.excluded, d.largest_group, semantic=True)
    near = fit_near(d, settings(), INFO)
    r = fit_crop(d, settings(), near, INFO)
    if r.adopted:  # whatever the optimum, a cut the profile would refuse is never returned
        assert -1.0 <= r.values[KEY_CROP]["semantic_cosine_min"] <= 1.0
        load_through_the_profile(tmp_path, [near, r])


def test_every_value_the_dedup_fit_returns_is_accepted_by_the_profile(tmp_path: Path) -> None:
    """The class sweep: near_dup, possible_dup_band, the two guard values and the crop band, all from one fit run."""
    results = fit_dedup(world(), settings(), INFO)
    names = {r.name: r for r in results}
    assert names[CROP].adopted and names["dedup.near_dup"].adopted
    loaded = load_through_the_profile(tmp_path, results)
    assert loaded.start_sscd_cosine_min <= (loaded.crop_sscd_cosine_min or 0) <= (loaded.sscd_cosine_min or 1)
    for r in results:
        for value in r.values.values():
            numbers = list(value.values()) if isinstance(value, dict) else [value]
            assert all(np.isfinite(float(n)) for n in numbers)  # no NaN reaches a profile


def test_the_cap_and_the_medoid_cut_the_fit_returns_load_through_the_profile_too(tmp_path: Path) -> None:
    """The remaining two fitted values: the cap is at least 2 (a group of one member is no group) and the medoid cut is a
    cosine in [-1, 1] even when a stored descriptor rounded past 1."""

    def groups(split: str) -> tuple[DupGroup, ...]:
        sizes = [2] * 8 + [5]
        return tuple(
            DupGroup(split, tuple(f"{split}-g{i}-m{j}" for j in range(n)), (1.0000001, *([0.95] * (n - 1))))
            for i, n in enumerate(sizes)
        )

    base = world()
    data = DupData(
        base.pairs,
        base.positives,
        base.contents,
        base.excluded,
        base.largest_group,
        groups("dev") + groups("test"),
        semantic=True,
    )
    results = fit_dedup(data, settings(), INFO)
    by_name = {r.name: r for r in results}
    assert by_name["dedup.max_cluster_size"].adopted and by_name["dedup.medoid_cosine_min"].adopted
    loaded = load_through_the_profile(tmp_path, results)
    assert loaded.max_cluster_size == 5 and loaded.medoid_cosine_min == pytest.approx(0.95)


def test_an_envelope_of_minus_one_never_yields_the_open_bound_as_the_sscd_cut() -> None:
    x = _all_arrays(tuple(pair("dev", "m", i, 40, -1.0, 0.9, True) for i in range(6)), "dev")
    best, _ = _best_crop(x, (0, 0.5), 0.5, -1.0)  # the schema keeps `band.sscd_cosine_min` open at -1
    assert best is None
