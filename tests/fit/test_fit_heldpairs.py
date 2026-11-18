"""T-HELDPAIRS (decision 314): a cut of an ordered pair that a fit adopts without the other one is checked against the partner
the overlay holds, as T-VLMHELD does for the VLM bands. Pairs and their profile rules (all accept equality):
`filters.nsfw.nudenet_cuts.suggestive` <= `.explicit` (`nudenet_cuts`); `dedup.near_dup` at least as tight as a held
`dedup.possible_dup_band` (`possible_dup_band_bounds`) and a held `dedup.crop_copies.band.sscd_cosine_min` not above the
near's cosine (`crop_copies_band_bounds`). The real fits run on the seeded worlds of the existing tests; the held values are
what the overlay reload checks (`overlay_view`), never the `--profile` file. Labelled doubles: crafted `FitResult`s for the
hamming direction and the cascade, the `run_fit` loaders, a stripped world for a lone explicit cut."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_fit_crop import INFO as DUP_INFO
from test_fit_crop import world as crop_world
from test_fit_dup_band import data as band_data
from test_fit_merge import _fit, _loaded
from test_fit_run import fit_settings as run_settings
from test_fit_run import in_envelope
from test_fit_run import world as run_world
from test_fit_soft_fits import INFO, nude_rejects, nude_settings, nudenet_world
from test_fit_soft_run import soft_world, ss

from curation.fit import run as run_module
from curation.fit.cal_settings import overlay_view
from curation.fit.dedup import (
    BAND,
    CROP,
    KEY_BAND,
    KEY_CROP,
    KEY_NEAR_C,
    KEY_NEAR_H,
    NEAR,
    DupData,
    fit_dedup,
    keep_near_ordered,
)
from curation.fit.held_pairs import (
    BAND_COSINE,
    BAND_HAMMING,
    CROP_COSINE,
    NUDE_EXPLICIT,
    NUDE_SUGGESTIVE,
    HeldCuts,
    held_cuts,
    held_dedup,
    held_nudenet,
)
from curation.fit.result import FITTED, NOT_RUN, FitResult, not_run
from curation.fit.run import run_experiments
from curation.fit.soft import SoftData, SoftImage, fit_nsfw_nudenet
from curation.profile.sentinels import Sentinel
from fit_helpers import fit_open_store
from fit_helpers import fit_settings as plain_settings

NUDENET = "soft.nsfw_nudenet"
FIT_FROM = Sentinel("fit_from_gt")


def nested(held: Mapping[str, Any]) -> dict[str, Any]:
    """The overlay view (a profile's values) as far as these fits read it: dotted keys to nested mappings."""
    out: dict[str, Any] = {}
    for dotted, value in held.items():
        node = out
        *path, last = dotted.split(".")
        for part in path:
            node = node.setdefault(part, {})
        node[last] = value
    return out


def digest(results: list[FitResult] | FitResult) -> str:
    rows = [results] if isinstance(results, FitResult) else results
    return hashlib.sha256(
        json.dumps([r.to_json(full=True) for r in rows], sort_keys=True).encode()
    ).hexdigest()


# ---- the scenarios ----------------------------------------------------------------------------------------------------------
def suggestive_only() -> tuple[Any, SoftData]:
    """Explicit is refused by its R-001 guard, so the suggestive cut (0.5) is adopted alone."""
    return nude_rejects(), nudenet_world(low_neutral={"dev": 20, "test": 20})


def explicit_only() -> tuple[Any, SoftData]:
    """No image carries a suggestive score, so the explicit cut (0.8) is adopted alone (labelled double: a stripped world)."""
    world = nudenet_world()
    images = tuple(
        SoftImage(
            i.split,
            i.content_id,
            {k: v for k, v in i.values.items() if k != "nudenet_suggestive"},
            i.nsfw_label,
            i.labels,
        )
        for i in world.images
    )
    return nude_settings(), SoftData(images, world.nsfw_labels, world.counts)


def both() -> tuple[Any, SoftData]:
    return nude_settings(), nudenet_world()


def nudenet(world: tuple[Any, SoftData], held: HeldCuts | None = None) -> FitResult:
    settings, data = world
    return fit_nsfw_nudenet(settings, data, INFO, held)


def dedup_crop(held: HeldCuts | None = None, semantic: bool = True) -> dict[str, FitResult]:
    return {r.name: r for r in fit_dedup(crop_world(semantic=semantic), plain_settings(), DUP_INFO, held)}


def dedup_band(held: HeldCuts | None = None) -> dict[str, FitResult]:
    return {r.name: r for r in fit_dedup(band_data(), plain_settings(), DUP_INFO, held)}


DEDUP_ALL = (BAND_HAMMING, BAND_COSINE, CROP_COSINE, NUDE_SUGGESTIVE, NUDE_EXPLICIT)


def holding(*pairs: tuple[str, float | Sentinel]) -> HeldCuts:
    return held_cuts(nested(dict(pairs)), DEDUP_ALL)


# ---- unheld results are byte-equal to the base commit ------------------------------------------------------------------------
# sha256 of every `FitResult.to_json(full=True)`, computed on the base commit e32b843 (`fit_nsfw_nudenet` and `fit_dedup` called
# without a `held` argument): nothing held leaves the result bytes as they were.
BASE_DIGEST = {
    "nude_both": "d69be59b58f999f797e615c46e2e3a058757abbd9dbf7891ae12c12c8c77c7f9",
    "nude_suggestive_only": "c98723b140b6f4c205121ebe4fad9875e5c3dd543424058e9dafe6ef3f1abedf",
    "nude_explicit_only": "9476c09b698bcbb53fdd797cd0ff36993024ff64a5ec7af13dfc73adc01944cf",
    "dup_crop": "e9ffc672e0f0b64498a70b79d72d128891a407c28cdd44fe21f7df947932530a",
    "dup_nocrop": "76b4cac72255a1eb2bfddcf6f037f36551b1c6bb58ec7afea995793a650974d3",
    "dup_band": "0c25e194161b05b84b31010d3cc271d1ab596893f9d6062c69068fbc43aa7d13",
}


def scenario(name: str, held: Any = "absent") -> str:
    """The digest of one scenario; `held` is passed on only when given, so the base commit can run the same code."""
    extra: dict[str, Any] = {} if isinstance(held, str) else {"held": held}
    if name.startswith("nude_"):
        settings, data = {
            "nude_both": both,
            "nude_suggestive_only": suggestive_only,
            "nude_explicit_only": explicit_only,
        }[name]()
        return digest(fit_nsfw_nudenet(settings, data, INFO, **extra))
    pick = {
        "dup_crop": (crop_world(), plain_settings()),
        "dup_nocrop": (crop_world(semantic=False), plain_settings()),
        "dup_band": (band_data(), plain_settings()),
    }[name]
    return digest(fit_dedup(pick[0], pick[1], DUP_INFO, **extra))


UNHELD = {
    "none": None,
    "empty": HeldCuts(),
    "sentinels": holding(
        (BAND_COSINE, FIT_FROM),
        (CROP_COSINE, FIT_FROM),
        (NUDE_SUGGESTIVE, FIT_FROM),
        (NUDE_EXPLICIT, FIT_FROM),
    ),
    "empty_view": held_cuts({}, DEDUP_ALL),
    "band_sentinel": held_dedup(
        {"dedup": {"possible_dup_band": FIT_FROM, "crop_copies": {"band": FIT_FROM}}}
    ),
}


@pytest.mark.parametrize("name", list(BASE_DIGEST))
@pytest.mark.parametrize("variant", list(UNHELD))
def test_with_nothing_held_every_result_is_byte_equal_to_the_base_commit(name: str, variant: str) -> None:
    held = UNHELD[variant]
    assert scenario(name, held) == BASE_DIGEST[name]


@pytest.mark.parametrize("name", list(BASE_DIGEST))
def test_a_call_without_the_held_argument_is_byte_equal_to_the_base_commit(name: str) -> None:
    assert scenario(name) == BASE_DIGEST[name]


def test_a_partner_held_while_both_cuts_are_adopted_changes_nothing() -> None:
    held = holding(
        (NUDE_SUGGESTIVE, 0.9), (NUDE_EXPLICIT, 0.1)
    )  # both are replaced by this run: only the new order matters
    assert digest(nudenet(both(), held)) == BASE_DIGEST["nude_both"]


def test_a_band_adopted_this_run_replaces_the_held_one_and_a_crop_adopted_replaces_its_held_one() -> None:
    wild = holding((BAND_HAMMING, 0), (BAND_COSINE, 0.9999))  # no crop band is held, none is fitted here
    assert digest(list(dedup_band(wild).values())) == BASE_DIGEST["dup_band"]
    only_crop = holding((CROP_COSINE, 0.9999))  # the crop is adopted in this run: its held value is replaced
    assert digest(list(dedup_crop(only_crop).values())) == BASE_DIGEST["dup_crop"]


def test_the_held_view_is_empty_unless_something_is_held() -> None:
    assert HeldCuts().view("held_x") == {}
    assert holding((NUDE_EXPLICIT, FIT_FROM)).view("held_x") == {}
    assert holding((NUDE_EXPLICIT, 0.5)).view("held_x") == {"held_x": {"values": {NUDE_EXPLICIT: 0.5}}}
    problem = held_cuts({"dedup": {"possible_dup_band": {"sscd_cosine_min": True}}}, (BAND_COSINE,))
    assert problem.view("held_x")["held_x"]["problems"][BAND_COSINE].startswith(BAND_COSINE)


# ---- reading the held value ---------------------------------------------------------------------------------------------------
def test_a_sentinel_or_absent_key_is_not_held_and_a_sentinel_parent_holds_nothing() -> None:
    view = {"dedup": {"possible_dup_band": FIT_FROM, "crop_copies": {"band": {"sscd_cosine_min": FIT_FROM}}}}
    assert held_dedup(view) == HeldCuts()
    assert held_dedup({}) == HeldCuts() and held_nudenet({"filters": {}}) == HeldCuts()
    assert held_dedup(None) == HeldCuts()


def test_a_held_number_is_read_with_its_full_key() -> None:
    view = {
        "dedup": {"possible_dup_band": {"phash_hamming_max": 9, "sscd_cosine_min": 0.7}},
        "filters": {"nsfw": {"nudenet_cuts": {"suggestive": 0.25, "explicit": 1}}},
    }
    assert dict(held_dedup(view).values) == {BAND_COSINE: 0.7, BAND_HAMMING: 9.0}
    assert dict(held_nudenet(view).values) == {NUDE_SUGGESTIVE: 0.25, NUDE_EXPLICIT: 1.0}


@pytest.mark.parametrize(
    "bad", [True, "0.5", math.nan, math.inf, [0.5]], ids=["bool", "str", "nan", "inf", "list"]
)
def test_a_value_that_cannot_be_a_bound_is_a_problem_naming_the_key_never_a_guess(bad: Any) -> None:
    held = held_nudenet({"filters": {"nsfw": {"nudenet_cuts": {"explicit": bad}}}})
    assert held.value(NUDE_EXPLICIT) is None
    assert (held.problem(NUDE_EXPLICIT) or "").startswith(NUDE_EXPLICIT)


@pytest.mark.parametrize("bad", [2.5, -1, True], ids=["float", "negative", "bool"])
def test_the_held_hamming_bound_is_a_non_negative_integer(bad: Any) -> None:
    held = held_dedup({"dedup": {"possible_dup_band": {"phash_hamming_max": bad}}})
    assert held.value(BAND_HAMMING) is None and (held.problem(BAND_HAMMING) or "").startswith(BAND_HAMMING)


def test_a_parent_that_is_not_a_mapping_is_a_problem_naming_the_parent() -> None:
    held = held_dedup({"dedup": {"possible_dup_band": 5}})
    assert "dedup.possible_dup_band is held as 5" in (held.problem(BAND_COSINE) or "")


def test_an_overlay_that_does_not_load_is_a_problem_for_every_key() -> None:
    held = held_dedup("the overlay x does not load")
    assert {k for k, _ in held.problems} == {BAND_HAMMING, BAND_COSINE, CROP_COSINE} and not held.values


# ---- NudeNet: a lone cut against the held partner, both directions, equality accepted ---------------------------------------
SUGGESTIVE_CUT, EXPLICIT_CUT = 0.5, 0.8


@pytest.mark.parametrize(
    ("held_explicit", "adopted"),
    [(0.4, False), (0.49, False), (SUGGESTIVE_CUT, True), (0.51, True), (1.0, True)],
)
def test_a_lone_suggestive_cut_stays_at_or_below_the_held_explicit_cut(
    held_explicit: float, adopted: bool
) -> None:
    unbounded = nudenet(suggestive_only())
    assert unbounded.values == {
        NUDE_SUGGESTIVE: SUGGESTIVE_CUT
    }  # what the fit adopted without a held partner
    result = nudenet(suggestive_only(), holding((NUDE_EXPLICIT, held_explicit)))
    if adopted:
        assert result.status == FITTED and result.values == {NUDE_SUGGESTIVE: SUGGESTIVE_CUT}
        assert any(NUDE_EXPLICIT in n and f"{held_explicit:.6g}" in n for n in result.notes)
        assert result.notes[:-1] == unbounded.notes  # the held note is the last one, nothing else moved
    else:
        assert (
            result.status == NOT_RUN and not result.values
        )  # no clamp: the cut is not adopted at another value
        assert NUDE_SUGGESTIVE in result.reason and NUDE_EXPLICIT in result.reason
        assert f"{held_explicit:.6g}" in result.reason and f"{SUGGESTIVE_CUT:.6g}" in result.reason


@pytest.mark.parametrize(
    ("held_suggestive", "adopted"),
    [(0.9, False), (0.81, False), (EXPLICIT_CUT, True), (0.79, True), (0.0, True)],
)
def test_a_lone_explicit_cut_stays_at_or_above_the_held_suggestive_cut(
    held_suggestive: float, adopted: bool
) -> None:
    assert nudenet(explicit_only()).values == {NUDE_EXPLICIT: EXPLICIT_CUT}
    result = nudenet(explicit_only(), holding((NUDE_SUGGESTIVE, held_suggestive)))
    if adopted:
        assert result.status == FITTED and result.values == {NUDE_EXPLICIT: EXPLICIT_CUT}
        assert any(NUDE_SUGGESTIVE in n for n in result.notes)
    else:
        assert result.status == NOT_RUN and not result.values
        assert NUDE_SUGGESTIVE in result.reason and NUDE_EXPLICIT in result.reason


def test_a_refused_lone_cut_keeps_the_evidence_and_the_reasons_of_the_other_flag() -> None:
    free = nudenet(suggestive_only())
    refused = nudenet(suggestive_only(), holding((NUDE_EXPLICIT, 0.4)))
    assert refused.metrics == free.metrics and refused.counts == free.counts and refused.curve == free.curve
    assert (
        "not fitted:" in refused.reason and "nsfw_explicit" in refused.reason
    )  # why the explicit cut was not adopted


@pytest.mark.parametrize("world", [suggestive_only, explicit_only], ids=["suggestive", "explicit"])
def test_an_unreadable_held_partner_refuses_the_lone_cut_with_the_full_key(world: Any) -> None:
    other = NUDE_EXPLICIT if world is suggestive_only else NUDE_SUGGESTIVE
    held = held_nudenet({"filters": {"nsfw": {"nudenet_cuts": {other.rsplit(".", 1)[1]: True}}}})
    result = nudenet(world(), held)
    assert result.status == NOT_RUN and not result.values and f"{other} is held as True" in result.reason


@pytest.mark.parametrize(
    "world", [suggestive_only, explicit_only, both], ids=["suggestive", "explicit", "both"]
)
def test_an_overlay_that_does_not_load_refuses_only_a_lone_cut(world: Any) -> None:
    result = nudenet(world(), held_nudenet("the overlay x does not load"))
    if world is both:
        assert result.status == FITTED and digest(result) == BASE_DIGEST["nude_both"]
    else:
        assert result.status == NOT_RUN and "the overlay x does not load" in result.reason


def test_no_cut_adopted_stays_as_the_base_whatever_is_held() -> None:
    settings, data = suggestive_only()
    off = (replace(settings, enabled={**settings.enabled, "nsfw": False}), data)
    held = holding((NUDE_EXPLICIT, 0.01), (NUDE_SUGGESTIVE, 0.99))
    assert digest(nudenet(off, held)) == digest(nudenet(off))


# ---- dedup: the near cut against a held band and a held crop band ------------------------------------------------------------
NEAR_H, NEAR_C = 0, 0.99  # what the real fit adopts on the crop world (asserted below)


def test_the_crop_world_adopts_the_near_and_the_crop_but_no_band() -> None:
    results = dedup_crop()
    near = results[NEAR]
    assert near.status == FITTED and (near.values[KEY_NEAR_H], near.values[KEY_NEAR_C]) == (NEAR_H, NEAR_C)
    assert results[CROP].adopted and not results[BAND].adopted


@pytest.mark.parametrize(
    ("held_cosine", "refused"),
    [(0.995, True), (0.9900001, True), (NEAR_C, False), (0.98, False), (0.6, False)],
)
def test_the_new_near_cosine_stays_at_or_above_a_held_bands_cosine(held_cosine: float, refused: bool) -> None:
    held = holding((BAND_HAMMING, 10), (BAND_COSINE, held_cosine))
    results = dedup_crop(held)
    base = dedup_crop()
    if not refused:
        assert results[NEAR].adopted and results[CROP].adopted
        assert any("checked against the held partner" in n and BAND_COSINE in n for n in results[NEAR].notes)
        assert results[NEAR].notes[:-1] == base[NEAR].notes and results[CROP] == base[CROP]
        return
    near = results[NEAR]
    assert near.status == NOT_RUN and not near.values  # no clamp: the near is not adopted at another value
    assert BAND_COSINE in near.reason and KEY_NEAR_C in near.reason and f"{held_cosine:.9g}" in near.reason
    assert (
        near.metrics == base[NEAR].metrics and base[NEAR].reason in near.reason
    )  # the fit's own evidence stays
    crop = results[CROP]  # fitted for the refused near, so not adopted next to the held old near
    assert crop.status == NOT_RUN and not crop.values and NEAR in crop.reason and BAND_COSINE in crop.reason
    assert results[BAND].status == NOT_RUN  # unchanged: it was not adopted either
    assert results["dedup.max_cluster_size"] == base["dedup.max_cluster_size"]  # independent of the near cut


@pytest.mark.parametrize(
    ("held_crop", "refused"), [(0.995, True), (0.9900001, True), (NEAR_C, False), (0.98, False), (0.5, False)]
)
def test_the_new_near_cosine_stays_at_or_above_a_held_crop_cut_when_no_crop_is_adopted(
    held_crop: float, refused: bool
) -> None:
    held = holding((CROP_COSINE, held_crop))
    results = dedup_crop(held, semantic=False)  # no semantic cosine: no crop is fitted, so the held one stays
    assert CROP not in results
    if refused:
        near = results[NEAR]
        assert (
            near.status == NOT_RUN
            and not near.values
            and CROP_COSINE in near.reason
            and KEY_NEAR_C in near.reason
        )
    else:
        assert results[NEAR].adopted and any(CROP_COSINE in n for n in results[NEAR].notes)


def test_a_crop_cut_fitted_for_a_near_the_held_band_refuses_is_not_adopted_either() -> None:
    results = dedup_crop(holding((BAND_COSINE, 0.995)))
    assert not results[NEAR].adopted and not results[CROP].adopted


def test_a_crop_cut_fitted_alone_cannot_clash_with_the_near_it_is_fitted_for() -> None:
    """Goal 3: `_best_crop` caps the SSCD cut at the near cosine, and a crop needs the near of this run (`fit_crop`)."""
    results = dedup_crop()
    assert results[CROP].values[KEY_CROP]["sscd_cosine_min"] <= results[NEAR].values[KEY_NEAR_C]


# the hamming direction and the cascade on crafted results (labelled doubles: the worlds above adopt a near hamming of 0)
def crafted(
    near: bool = True, band: bool = False, crop: bool = False, h: int = 8, c: float = 0.8
) -> list[FitResult]:
    return [
        FitResult(NEAR, FITTED, "crafted", values={KEY_NEAR_H: h, KEY_NEAR_C: c})
        if near
        else not_run(NEAR, "crafted"),
        FitResult(BAND, FITTED, "crafted", values={KEY_BAND: {"phash_hamming_max": h, "sscd_cosine_min": c}})
        if band
        else not_run(BAND, "crafted"),
        not_run("dedup.max_cluster_size", "crafted"),
        FitResult(
            CROP, FITTED, "crafted", values={KEY_CROP: {"sscd_cosine_min": c, "semantic_cosine_min": 0.5}}
        )
        if crop
        else not_run(CROP, "crafted"),
    ]


@pytest.mark.parametrize(
    ("held_hamming", "refused"), [(7, True), (0, True), (8, False), (9, False), (16, False)]
)
def test_the_new_near_hamming_stays_at_or_below_a_held_bands_hamming(
    held_hamming: int, refused: bool
) -> None:
    out = keep_near_ordered(crafted(), holding((BAND_HAMMING, held_hamming), (BAND_COSINE, 0.5)))
    near = out[0]
    assert (near.status == NOT_RUN) is refused and bool(near.values) is not refused
    if refused:
        assert BAND_HAMMING in near.reason and KEY_NEAR_H in near.reason and f"{held_hamming}" in near.reason


def test_the_ordering_pass_names_each_clash_and_a_band_adopted_this_run_lifts_the_held_bound() -> None:
    both_clash = keep_near_ordered(
        crafted(), holding((BAND_HAMMING, 3), (BAND_COSINE, 0.9), (CROP_COSINE, 0.95))
    )
    assert all(k in both_clash[0].reason for k in (BAND_HAMMING, BAND_COSINE, CROP_COSINE))
    adopted_band = crafted(band=True)  # this run replaces the held band: only the held crop can clash
    assert keep_near_ordered(adopted_band, holding((BAND_HAMMING, 3), (BAND_COSINE, 0.9))) == adopted_band
    out = keep_near_ordered(
        adopted_band, holding((CROP_COSINE, 0.95))
    )  # the crop is not adopted, its held cut clashes
    assert [r.status for r in out[:2]] == [NOT_RUN, NOT_RUN] and NEAR in out[1].reason


def test_nothing_is_changed_when_the_near_is_not_adopted() -> None:
    results = crafted(near=False, band=True)
    assert keep_near_ordered(results, holding((BAND_COSINE, 0.99))) is results
    assert keep_near_ordered(crafted(), None) == crafted()


UNREADABLE: dict[str, dict[str, Any]] = {
    BAND_HAMMING: {"dedup": {"possible_dup_band": {"phash_hamming_max": True}}},
    BAND_COSINE: {"dedup": {"possible_dup_band": {"sscd_cosine_min": True}}},
    CROP_COSINE: {"dedup": {"crop_copies": {"band": {"sscd_cosine_min": True}}}},
}


@pytest.mark.parametrize("key", list(UNREADABLE))
def test_an_unreadable_held_partner_refuses_the_near_with_the_full_key(key: str) -> None:
    near = keep_near_ordered(crafted(), held_dedup(UNREADABLE[key]))[0]
    assert near.status == NOT_RUN and f"{key} is held as True" in near.reason


def test_a_problem_of_a_key_this_run_replaces_is_not_read() -> None:
    held = held_dedup({"dedup": {"possible_dup_band": {"sscd_cosine_min": True}}})
    adopted_band = crafted(band=True)
    assert keep_near_ordered(adopted_band, held)[0].adopted


def test_an_overlay_that_does_not_load_refuses_a_near_that_needs_a_partner() -> None:
    near = keep_near_ordered(crafted(), held_dedup("the overlay x does not load"))[0]
    assert near.status == NOT_RUN and "the overlay x does not load" in near.reason


# ---- the stage hash: a held value reaches its own job, and only when held ---------------------------------------------------------
def resumed_with(
    project: Path, first: Any, second: Any, world: Any, settings: Any, soft: Any = None
) -> list[str]:
    store = fit_open_store(project)
    try:
        run_experiments(store, settings, world, soft, held=first)
        return run_experiments(store, settings, world, soft, held=second)[1]
    finally:
        store.close("run-1")


def test_an_unheld_overlay_resumes_every_shard_and_a_held_dedup_band_moves_only_the_dedup_shard(
    project: Path,
) -> None:
    sentinels = {
        "dedup": {"possible_dup_band": FIT_FROM},
        "filters": {"nsfw": {"nudenet_cuts": {"explicit": FIT_FROM}}},
    }
    assert sorted(resumed_with(project, None, sentinels, run_world(), run_settings())) == [
        "dedup",
        "health",
        "technical",
    ]
    held = {"dedup": {"possible_dup_band": {"phash_hamming_max": 9, "sscd_cosine_min": 0.99}}}
    assert sorted(resumed_with(project, None, held, run_world(), run_settings())) == ["health", "technical"]


def test_a_held_nudenet_cut_moves_only_the_nsfw_soft_shard(project: Path) -> None:
    held = {"filters": {"nsfw": {"nudenet_cuts": {"explicit": 0.9}}}}
    resumed = resumed_with(project, None, held, soft_world(), run_settings(), ss())
    assert sorted(resumed) == ["soft.blur", "soft.compression", "soft.watermark"]
    again = resumed_with(project, held, held, soft_world(), run_settings(), ss())
    assert "soft.nsfw" in again  # the same held value resumes


def run_fit_kwargs(
    configs: Path, monkeypatch: pytest.MonkeyPatch, results: list[FitResult]
) -> dict[str, Any]:
    """The keywords `run_fit` hands `run_experiments` over an overlay that holds `results` (labelled doubles: the loader
    and `run_experiments` stop the run once the call is made; the profile file holds no NudeNet or dedup cut)."""
    project = configs.parent
    overlay = configs / "curation.dev.fitted.yaml"
    if results:
        _fit(overlay, project, "r-1", results, ["sc-a"])
    seen: list[dict[str, Any]] = []

    class Stop(Exception):
        pass

    def stop(*args: Any, **kwargs: Any) -> None:
        seen.append(kwargs)
        raise Stop

    monkeypatch.setattr(run_module, "load_inputs", lambda *a, **k: SimpleNamespace(info={}, cal=None))
    monkeypatch.setattr(run_module, "run_experiments", stop)
    with pytest.raises(Stop):
        run_module.run_fit(
            None,  # type: ignore[arg-type]
            SimpleNamespace(values={}),
            SimpleNamespace(confirm_scope="test_split", label_sources=None),  # type: ignore[arg-type]
            ["sc-a"],
            project_root=project,
            run_id="r-2",
            overlay=overlay,
        )
    return seen[0]


def test_run_fit_hands_the_fits_the_overlay_view_not_the_profile_file(
    configs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kwargs = run_fit_kwargs(
        configs, monkeypatch, [FitResult(NUDENET, FITTED, "crafted", values={NUDE_EXPLICIT: 0.6})]
    )
    assert held_nudenet(kwargs["held"]).value(NUDE_EXPLICIT) == 0.6


def test_run_fit_calls_run_experiments_as_before_when_the_overlay_holds_none_of_these_cuts(
    configs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "held" not in run_fit_kwargs(configs, monkeypatch, [])
    unrelated = FitResult(
        "technical.min_side", FITTED, "crafted", values={"filters.min_side.flag_below": 256}
    )
    # (the keyword is also left out when the overlay holds other fitted keys only)
    assert "held" not in run_fit_kwargs(configs, monkeypatch, [unrelated])


# ---- through the real merge and reload ---------------------------------------------------------------------------------------------
def overlay_holding(configs: Path, results: list[FitResult]) -> tuple[Path, Path]:
    """The dev overlay of a temporary project after an earlier fit adopted these results (real merge, reload and loader)."""
    overlay = configs / "curation.dev.fitted.yaml"
    _fit(overlay, configs.parent, "r-1", results, ["sc-a"])
    return configs.parent, overlay


def test_a_lone_suggestive_cut_above_the_held_explicit_cut_is_what_the_reload_refuses(configs: Path) -> None:
    project, overlay = overlay_holding(
        configs, [FitResult(NUDENET, FITTED, "crafted", values={NUDE_EXPLICIT: 0.4})]
    )
    with pytest.raises(Exception, match="suggestive must not exceed explicit"):
        _fit(
            overlay, project, "r-2", [nudenet(suggestive_only())], ["sc-b"]
        )  # the old fit's value, adopted unbounded
    held = held_nudenet(overlay_view(overlay, project))
    assert held.value(NUDE_EXPLICIT) == 0.4
    refused = nudenet(suggestive_only(), held)
    assert refused.status == NOT_RUN
    _fit(overlay, project, "r-2", [refused], ["sc-b"])  # nothing adopted: the reload accepts
    assert _loaded(overlay, project)["filters"]["nsfw"]["nudenet_cuts"]["explicit"] == 0.4


def test_a_lone_cut_on_the_right_side_of_the_held_partner_passes_the_reload(configs: Path) -> None:
    project, overlay = overlay_holding(
        configs, [FitResult(NUDENET, FITTED, "crafted", values={NUDE_EXPLICIT: 0.9})]
    )
    held = held_nudenet(overlay_view(overlay, project))
    adopted = nudenet(suggestive_only(), held)
    assert adopted.adopted
    _fit(overlay, project, "r-2", [adopted], ["sc-b"])
    cuts = _loaded(overlay, project)["filters"]["nsfw"]["nudenet_cuts"]
    assert cuts["suggestive"] == SUGGESTIVE_CUT <= cuts["explicit"] == 0.9


def test_a_lone_explicit_cut_below_the_held_suggestive_cut_is_what_the_reload_refuses(configs: Path) -> None:
    project, overlay = overlay_holding(
        configs, [FitResult(NUDENET, FITTED, "crafted", values={NUDE_SUGGESTIVE: 0.9})]
    )
    with pytest.raises(Exception, match="suggestive must not exceed explicit"):
        _fit(overlay, project, "r-2", [nudenet(explicit_only())], ["sc-b"])
    refused = nudenet(explicit_only(), held_nudenet(overlay_view(overlay, project)))
    assert refused.status == NOT_RUN
    _fit(overlay, project, "r-2", [refused], ["sc-b"])


def mapped_world() -> DupData:
    """The crop world with its cosines inside the real profiles' envelope (the overlay is reloaded against it)."""
    d = crop_world()
    return replace(d, pairs=tuple(replace(p, cos=in_envelope(p.cos)) for p in d.pairs))


def mapped(held: HeldCuts | None = None) -> dict[str, FitResult]:
    return {r.name: r for r in fit_dedup(mapped_world(), run_settings(), DUP_INFO, held)}


def test_a_near_looser_than_the_held_band_is_what_the_reload_refuses(configs: Path) -> None:
    near_cos = float(mapped()[NEAR].values[KEY_NEAR_C])
    band = FitResult(
        BAND,
        FITTED,
        "crafted",
        values={KEY_BAND: {"phash_hamming_max": 10, "sscd_cosine_min": min(1.0, near_cos + 0.001)}},
    )
    project, overlay = overlay_holding(configs, [band])
    unbounded = list(mapped().values())
    with pytest.raises(Exception, match="tighter than dedup.near_dup"):
        _fit(
            overlay, project, "r-2", unbounded, ["sc-b"]
        )  # the old fit's results, adopted with the held band
    held = held_dedup(overlay_view(overlay, project))
    results = list(mapped(held).values())
    assert not any(r.adopted for r in results if r.name in (NEAR, CROP))
    _fit(overlay, project, "r-2", results, ["sc-b"])  # nothing of the pair adopted: the reload accepts
    loaded = _loaded(overlay, project)["dedup"]
    assert loaded["possible_dup_band"]["sscd_cosine_min"] == min(1.0, near_cos + 0.001)


def test_a_near_inside_the_held_band_is_adopted_and_the_reload_accepts_it(configs: Path) -> None:
    near_cos = float(mapped()[NEAR].values[KEY_NEAR_C])
    band = FitResult(
        BAND, FITTED, "crafted", values={KEY_BAND: {"phash_hamming_max": 10, "sscd_cosine_min": near_cos}}
    )
    project, overlay = overlay_holding(
        configs, [band]
    )  # equality: the held band cosine equals the new near cosine
    results = list(mapped(held_dedup(overlay_view(overlay, project))).values())
    assert {r.name for r in results if r.adopted} >= {NEAR, CROP}
    _fit(overlay, project, "r-2", results, ["sc-b"])
    dup = _loaded(overlay, project)["dedup"]
    assert dup["near_dup"]["sscd_cosine_min"] == dup["possible_dup_band"]["sscd_cosine_min"] == near_cos


def test_a_near_looser_than_a_held_crop_cut_is_not_adopted_and_the_reload_accepts_the_rest(
    configs: Path,
) -> None:
    near_cos = float(mapped()[NEAR].values[KEY_NEAR_C])
    crop = FitResult(
        CROP,
        FITTED,
        "crafted",
        values={KEY_CROP: {"sscd_cosine_min": min(1.0, near_cos + 0.001), "semantic_cosine_min": 0.5}},
    )
    project, overlay = overlay_holding(configs, [crop])
    world = replace(
        mapped_world(), semantic=False
    )  # no semantic cosine: this run fits no crop, so the held one stays
    unbounded = fit_dedup(world, run_settings(), DUP_INFO)
    with pytest.raises(Exception, match="tighter than dedup.near_dup"):
        _fit(overlay, project, "r-2", unbounded, ["sc-b"])
    results = fit_dedup(world, run_settings(), DUP_INFO, held_dedup(overlay_view(overlay, project)))
    assert not results[0].adopted
    _fit(overlay, project, "r-2", results, ["sc-b"])
