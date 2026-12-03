"""T-VLMHELD: a band cut the profile (its overlay) already holds bounds the VLM fit's other cut of the pair, as the held router
cuts bound the router fit (T-ABSPOP). Pairs: own `decision.vlm_present_p_min` / `vlm_absent_p_max` and candidate
`decision.vlm_candidate_present_p_min` / `vlm_candidate_absent_p_max`; the keyword kind has one key and no pair. The real
fit runs on the seeded VLM world; the held values are what the overlay reload checks (`overlay_view`), never the `--profile`
file. Labelled doubles: `precision_cut` replaced to leave a present cut unadopted, crafted `FitResult`s for the ordering pass,
and the `run_fit` loaders (as in test_abspop_fit)."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cal_helpers import ROLES, cal_values, vlm_world
from test_fit_merge import _fit, _loaded

from curation.fit import run as run_module
from curation.fit import vlm as vlm_module
from curation.fit.cal_cuts import RecallCut
from curation.fit.cal_settings import CalSettings, overlay_view
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED, FitResult, not_run
from curation.fit.vlm import NAMES, fit_vlm
from curation.profile.sentinels import Sentinel

OWN = ("own", NAMES[2], NAMES[3], "decision.vlm_present_p_min", "decision.vlm_absent_p_max")
CANDIDATE = (
    "candidate",
    NAMES[4],
    NAMES[5],
    "decision.vlm_candidate_present_p_min",
    "decision.vlm_candidate_absent_p_max",
)
KINDS = pytest.mark.parametrize("kind", [OWN, CANDIDATE], ids=["own", "candidate"])


def holding(**held: Any) -> dict[str, Any]:
    """What the overlay reload checks, as far as the VLM fit reads it: the `decision` block with the held keys."""
    return {
        "router": cal_values()[
            "router"
        ],  # the held view is a whole profile: its router block is there, unread by a VLM fit
        "decision": {k.removeprefix("decision."): v for k, v in held.items()},
    }


def settings(held: Mapping[str, Any] | str | None = None, **overrides: Any) -> CalSettings:
    return CalSettings.from_values(cal_values(**overrides), router=False, vlm=True, held=held)


def fit(held: Mapping[str, Any] | str | None = None, **overrides: Any) -> dict[str, FitResult]:
    return {r.name: r for r in fit_vlm(settings(held, **overrides), vlm_world(), ROLES, {})}


def result(name: str, adopted: bool, **values: float) -> FitResult:
    return FitResult(name, FITTED, "crafted", values=values) if adopted else not_run(name, "crafted")


def overlay_holding(configs: Path, name: str, key: str, value: float) -> tuple[Path, Path]:
    """The dev overlay of a temporary project after an earlier fit adopted `key` (the real merge, reload and loader rule);
    the profile of the tests below does not extend it."""
    project = configs.parent
    overlay = configs / "curation.dev.fitted.yaml"
    _fit(overlay, project, "r-1", [result(name, True, **{key: value})], ["sc-a"])
    return project, overlay


BASE = fit()  # nothing held: this run's own present cut is the only bound


def unadopt_present(monkeypatch: pytest.MonkeyPatch, status: str) -> None:
    """Labelled double: this run's present cuts are not adopted (`not_run` or `unconfirmed`); the absent cuts stay real."""

    def double(name: str, *args: Any, **kwargs: Any) -> FitResult:
        return not_run(name, "crafted") if status == NOT_RUN else FitResult(name, UNCONFIRMED, "crafted")

    monkeypatch.setattr(vlm_module, "precision_cut", double)


def no_cut_below_the_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    """Labelled double: the recall cut finds no observed dev value below its limit (the seeded world always has one)."""

    def double(*args: Any, **kwargs: Any) -> RecallCut:
        return RecallCut(math.nan, (0, 0), (0, 0), False, (), "no dev value below the limit")

    monkeypatch.setattr(vlm_module, "recall_cut", double)


# ---- the cap -------------------------------------------------------------------------------------------------------------
def test_a_held_present_cut_below_the_unbounded_absent_cut_lowers_it_strictly_and_says_which_bound() -> None:
    _, present_name, absent_name, present_key, absent_key = CANDIDATE
    unbounded = BASE[absent_name].values[absent_key]
    held = 0.1
    assert (
        unbounded > held
    )  # the world discriminates: this run's own present cut (0.67) would let the old code write it
    got = fit(holding(**{present_key: held}))[absent_name]
    assert got.adopted and got.values[absent_key] < held
    assert any(f"{present_key} held by the overlay" in n and "0.1" in n for n in got.notes), got.notes


def test_a_held_present_cut_equal_to_the_absent_cut_is_an_overlap_and_a_looser_one_changes_nothing() -> None:
    _, _, absent_name, present_key, absent_key = CANDIDATE
    unbounded = BASE[absent_name].values[absent_key]
    equal = fit(holding(**{present_key: unbounded}))[absent_name]  # `absent < present` is strict
    assert not equal.adopted or equal.values[absent_key] < unbounded
    above = fit(holding(**{present_key: unbounded + 1e-9}))[absent_name]
    assert (
        above.values == BASE[absent_name].values
    )  # the unbounded cut already sits strictly below the held one
    far = fit(holding(**{present_key: 0.99}))[absent_name]
    assert far.values == BASE[absent_name].values  # this run's own, tighter present cut stays the bound
    assert any("adopted in this run" in n for n in far.notes), far.notes


@KINDS
@pytest.mark.parametrize("status", [NOT_RUN, UNCONFIRMED])
def test_a_held_present_cut_bounds_absent_when_this_run_does_not_adopt_present(
    kind: tuple[str, ...], status: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, present_name, absent_name, present_key, absent_key = kind
    unadopt_present(monkeypatch, status)
    held = 0.3
    got = fit(holding(**{present_key: held}))
    assert not got[present_name].adopted
    absent = got[absent_name]
    assert absent.adopted, absent.reason  # the old code: not_run, "is not fitted"
    assert absent.values[absent_key] < held
    assert any(f"{present_key} held by the overlay" in n for n in absent.notes)


@KINDS
@pytest.mark.parametrize("status", [NOT_RUN, UNCONFIRMED])
def test_no_present_bound_at_all_leaves_absent_not_run_and_the_reason_names_both_keys(
    kind: tuple[str, ...], status: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, absent_name, present_key, absent_key = kind
    unadopt_present(monkeypatch, status)
    for held in (
        None,
        holding(),
        holding(**{present_key: Sentinel("fit_from_gt")}),
    ):  # a sentinel is not held
        absent = fit(held)[absent_name]
        assert absent.status == NOT_RUN
        # no held key reaches this branch, so the text is the base's (CDX-01: same stage hash, same bytes)
        assert absent.reason == f"{present_key} is not fitted ({status}): {absent_key} is capped below it"


@KINDS
def test_an_absent_cut_that_cannot_sit_below_the_held_present_cut_is_not_run_naming_both_keys(
    kind: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, absent_name, present_key, absent_key = kind
    no_cut_below_the_bound(monkeypatch)
    got = fit(holding(**{present_key: 0.3}))[absent_name]
    assert got.status == NOT_RUN and not got.values and "no dev value below" in got.reason
    assert absent_key in got.reason and present_key in got.reason and "held by the overlay" in got.reason
    assert "0.3" in got.reason


@KINDS
@pytest.mark.parametrize("bad", ["oops", 1.5, 0, -0.1, True, [0.5]])
def test_a_held_present_cut_that_is_not_a_number_in_0_1_refuses_absent_with_the_full_key(
    kind: tuple[str, ...], bad: Any
) -> None:
    _, present_name, absent_name, present_key, _ = kind
    got = fit(holding(**{present_key: bad}))
    assert got[absent_name].status == NOT_RUN
    assert (
        f"{present_key} is held as" in got[absent_name].reason
        and "no present bound" in got[absent_name].reason
    )
    assert got[present_name].adopted  # the present cut itself does not depend on the held absent side here


def test_an_overlay_that_does_not_load_refuses_every_vlm_absent_cut_with_its_reason() -> None:
    got = fit("the overlay x.yaml does not load, so the held router cuts cannot be read: boom")
    for kind in (OWN, CANDIDATE):
        assert got[kind[2]].status == NOT_RUN and "does not load" in got[kind[2]].reason


def test_nothing_held_leaves_the_absent_result_notes_as_they_were() -> None:
    """The report bytes of a run with no held band are pinned (test_noise_other_pins): no bound note is added."""
    for kind in (OWN, CANDIDATE):
        assert not any("strictly below" in n for n in BASE[kind[2]].notes)
    for held in (holding(), holding(**{OWN[3]: Sentinel("fit_from_gt")})):
        assert fit(held)[OWN[2]].notes == BASE[OWN[2]].notes


def test_the_keyword_kind_has_no_band_pair_and_ignores_held_decision_keys() -> None:
    held = holding(**{OWN[3]: 0.1, CANDIDATE[3]: 0.1, OWN[4]: 0.05, CANDIDATE[4]: 0.05})
    got = fit(held)[NAMES[1]]
    assert set(got.values) == {"vlm.keyword_verification.p_min", "vlm.keyword_verification.form"}
    assert got.values == BASE[NAMES[1]].values and got.status == FITTED


# ---- the opposite direction: a new present cut against a held absent cut ----------------------------------------------------
def ordered(
    kind: tuple[str, ...], present: FitResult, absent: FitResult, held: Mapping[str, Any] | str
) -> dict[str, FitResult]:
    s = settings(held)
    others = [r for n, r in BASE.items() if n not in (kind[1], kind[2])]
    return {r.name: r for r in vlm_module.keep_vlm_bands_ordered(s, [*others, present, absent])}


@KINDS
def test_a_new_present_cut_at_or_below_a_held_absent_cut_is_not_adopted(kind: tuple[str, ...]) -> None:
    _, present_name, absent_name, present_key, absent_key = kind
    new = result(present_name, True, **{present_key: 0.5})
    none = result(absent_name, False)
    for held, ok in ((0.6, False), (0.5, False), (0.4, True), (Sentinel("fit_from_gt"), True)):
        got = ordered(kind, new, none, holding(**{absent_key: held}))[present_name]
        assert got.adopted is ok, (held, got)
    refused = ordered(kind, new, none, holding(**{absent_key: 0.5}))[present_name]
    assert refused.status == NOT_RUN and present_key in refused.reason and absent_key in refused.reason
    unreadable = ordered(kind, new, none, holding(**{absent_key: "oops"}))[present_name]
    assert unreadable.status == NOT_RUN and f"{absent_key} is held as" in unreadable.reason


@KINDS
def test_an_absent_cut_not_below_a_held_present_cut_is_not_adopted_and_a_replaced_pair_is_left_alone(
    kind: tuple[str, ...],
) -> None:
    _, present_name, absent_name, present_key, absent_key = kind
    new = result(absent_name, True, **{absent_key: 0.3})
    none = result(present_name, False)
    assert ordered(kind, none, new, holding(**{present_key: 0.3}))[absent_name].status == NOT_RUN
    assert ordered(kind, none, new, holding(**{present_key: 0.31}))[absent_name].adopted
    both = ordered(
        kind,
        result(present_name, True, **{present_key: 0.5}),
        new,
        holding(**{present_key: 0.1, absent_key: 0.9}),
    )
    assert (
        both[present_name].adopted and both[absent_name].adopted
    )  # this run replaces both: the held ones are gone
    nothing = ordered(kind, none, result(absent_name, False), holding(**{present_key: 0.1, absent_key: 0.9}))
    assert nothing[present_name].status == nothing[absent_name].status == NOT_RUN


def test_the_own_pair_does_not_check_the_candidate_pair_and_the_other_way() -> None:
    new = result(OWN[1], True, **{OWN[3]: 0.5})
    none = result(OWN[2], False)
    assert ordered(OWN, new, none, holding(**{CANDIDATE[4]: 0.9}))[OWN[1]].adopted
    new_c = result(CANDIDATE[1], True, **{CANDIDATE[3]: 0.5})
    none_c = result(CANDIDATE[2], False)
    assert ordered(CANDIDATE, new_c, none_c, holding(**{OWN[4]: 0.9}))[CANDIDATE[1]].adopted


@KINDS
def test_fit_vlm_applies_the_ordering_pass_to_its_own_results(
    kind: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Labelled double: no absent cut fits (absent is not adopted this run), and the profile holds an absent cut above this
    run's new present cut. The pass must refuse the new present cut."""
    _, present_name, absent_name, present_key, absent_key = kind
    mine = BASE[present_name].values[present_key]
    no_cut_below_the_bound(monkeypatch)
    got = fit(holding(**{present_key: 0.3, absent_key: min(1.0, mine + 0.2)}))
    assert got[absent_name].status == NOT_RUN
    assert got[present_name].status == NOT_RUN and absent_key in got[present_name].reason
    kept = fit(
        holding(**{present_key: 0.3, absent_key: mine / 2})
    )  # a held absent cut below the new present cut
    assert kept[present_name].adopted


# ---- the held value is what the overlay reload checks (T-ABSPOP re-review R1), through the real merge and reload ------------
def test_a_present_cut_held_only_in_the_overlay_bounds_absent_and_the_reload_accepts(configs: Path) -> None:
    _, _, absent_name, present_key, absent_key = CANDIDATE
    project, overlay = overlay_holding(configs, NAMES[4], present_key, 0.1)
    profile = cal_values()  # a `--profile` that does not hold the key and does not extend the overlay
    assert settings(None).held_vlm_cut(present_key) is None
    s = CalSettings.from_values(profile, router=False, vlm=True, held=overlay_view(overlay, project))
    assert s.held_vlm_cut(present_key) == 0.1
    absent = {r.name: r for r in fit_vlm(s, vlm_world(), ROLES, {})}[absent_name]
    assert absent.adopted and absent.values[absent_key] < 0.1
    _fit(
        overlay, project, "r-2", [absent], ["sc-a"]
    )  # `vlm_candidate_bands` runs on this reload: equal or above is refused
    decision = _loaded(overlay, project)["decision"]
    assert decision["vlm_candidate_absent_p_max"] < decision["vlm_candidate_present_p_min"] == 0.1


def test_the_unbounded_absent_cut_is_what_the_profile_rule_refuses_after_the_overlay_write(
    configs: Path,
) -> None:
    """The defect itself, on the old fit's value: the reload refuses it, so the fit must not adopt it."""
    _, _, absent_name, present_key, absent_key = CANDIDATE
    project, overlay = overlay_holding(configs, NAMES[4], present_key, 0.1)
    unbounded = BASE[absent_name]
    assert unbounded.values[absent_key] >= 0.1
    with pytest.raises(Exception, match="not below"):
        _fit(overlay, project, "r-2", [unbounded], ["sc-a"])


def test_run_fit_hands_the_vlm_fit_the_overlay_view_not_the_profile_file(
    configs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A VLM-only run (`vlm_calls`, no `--router`) gets the held values too; the loaders are labelled doubles that stop the
    run once the settings are built."""
    _, _, _, present_key, _ = CANDIDATE
    project, overlay = overlay_holding(configs, NAMES[4], present_key, 0.1)
    profile = SimpleNamespace(values=cal_values())  # labelled double: the profile file holds no band key
    seen: list[CalSettings] = []

    class Stop(Exception):
        pass

    def stop(*args: Any, **kwargs: Any) -> None:
        seen.append(args[4])
        raise Stop

    monkeypatch.setattr(run_module, "load_inputs", lambda *a, **k: SimpleNamespace(info={}, cal=None))
    monkeypatch.setattr(run_module, "load_cal_inputs", stop)
    with pytest.raises(Stop):
        run_module.run_fit(
            None,  # type: ignore[arg-type]
            profile,
            SimpleNamespace(confirm_scope="test_split"),  # type: ignore[arg-type]
            ["sc-a"],
            project_root=project,
            run_id="r-2",
            overlay=overlay,
            vlm_calls=True,
        )
    assert seen[0].held_vlm_cut(present_key) == 0.1


# ---- the stage hash --------------------------------------------------------------------------------------------------------
# Digests of `CalSettings.view()` on the base commit d7f93c5 for the default `cal_values()`: an unheld VLM band leaves them.
# T-KWFIX re-pin (was 4b0d51fa..., e5eb58b9..., cf07f4bb...): the new `fit.calibration.isotonic_min_block_rows` field;
# every `fit.calibration` solver field is in every view, as `isotonic_min_per_class` already was
VIEW_DIGEST = {
    "vlm_only": "f214a38f122592c633e5d6c064accdd07aa4e17e7211469819c7e480ccf2ec9a",
    "router_only": "0faecd245202aa46154c3ae6db2ae96ddccb23ffb2a914bd13e9704322079209",
    "both": "7eb3c8a194cb58491a337764ce5cf81cf13ef0eede1c80c711ab6841ccd55640",
}


def digest(s: CalSettings) -> str:
    return hashlib.sha256(json.dumps(s.view(), sort_keys=True).encode()).hexdigest()


def test_an_unheld_vlm_band_leaves_every_stage_view_byte_equal_to_the_base_commit() -> None:
    v = cal_values()
    assert digest(CalSettings.from_values(v, router=False, vlm=True)) == VIEW_DIGEST["vlm_only"]
    assert digest(CalSettings.from_values(v, router=True, vlm=False)) == VIEW_DIGEST["router_only"]
    assert digest(CalSettings.from_values(v, router=True, vlm=True)) == VIEW_DIGEST["both"]
    sentinel = holding(**{k: Sentinel("fit_from_gt") for k in (OWN[3], OWN[4], CANDIDATE[3], CANDIDATE[4])})
    assert (
        digest(CalSettings.from_values(v, router=False, vlm=True, held=sentinel)) == VIEW_DIGEST["vlm_only"]
    )
    assert not {"held_vlm", "held_vlm_problems"} & set(settings(sentinel).view())


@pytest.mark.parametrize("held", [holding(**{OWN[3]: 0.5}), holding(**{CANDIDATE[4]: 0.2}), "does not load"])
def test_a_held_vlm_band_value_or_problem_enters_the_view_and_moves_the_hash(
    held: Mapping[str, Any] | str,
) -> None:
    assert digest(settings(held)) != VIEW_DIGEST["vlm_only"]


def test_two_different_held_values_give_two_stage_hashes() -> None:
    assert digest(settings(holding(**{OWN[3]: 0.5}))) != digest(settings(holding(**{OWN[3]: 0.6})))


def test_a_router_fit_does_not_read_the_vlm_band_keys() -> None:
    got = CalSettings.from_values(cal_values(), router=True, vlm=False, held=holding(**{OWN[3]: 0.5}))
    assert digest(got) == VIEW_DIGEST["router_only"]


# ---- CDX-01: with nothing held every branch serializes exactly as the base commit (R-031: the stage hash is unchanged) --------
# Serialized results (`FitResult.to_json(full=True)`, sha256 of the canonical JSON) and the rendered report of three unheld
# scenarios, computed once on the sources of `d7f93c5` (`git show d7f93c5:src/curation/fit/{cal_settings,vlm,run}.py` copied
# over a scratch copy of `src/curation`, the scenario code of this file run against it).
# `unconfirmed`: confirm `ci_lower` and both precision targets 1.0, so every present cut is unconfirmed and every absent cut has
# no present bound; `no_cut`: a labelled `recall_cut` double that finds no value below its limit (no live model).
# The calibration result (`vlm.calibration`) is NOT in the byte pins: its Platt, isotonic and bootstrap floats differ in the last
# bits across operating systems and library builds (CI run 44204313452: ubuntu 3.11/3.12 and windows 3.12 differ from the
# pins, the five band results are equal), and it never reads the held band bounds. The report prints about 100 of its numbers,
# so the report pins below are the base report of the other five results (`render_markdown` without the calibration result).
# The calibration is instead checked on the same platform against the unheld run (`CALIBRATION_KEYS`, `unheld_calibration`).
BASE_SERIAL: dict[str, dict[str, Any]] = {
    "success": {
        "report": "18fd2d29d24c05de435df5845933d0d9d0b22eee0033c03dae41d55bd60222e3",
        "results": {
            "vlm.absent": "ce60b02545c4eada3224bacd0489b16b060cf4ef3b5ae0e557314a0f453ae879",
            "vlm.candidate_absent": "add1374676977f7ffe8ba2d5d0be3af1f2b2d9c142a343a9f3a8415c5631d7c4",
            "vlm.candidate_present": "aa625cb6e9466d9268ba42d812adf9f0fed412610cfa78fd140f699189ff5fb1",
            "vlm.keyword": "c3d23770d7fe8bbae9c16d3fcf10b2a80ab8303e8fc7b92ea6d8e60402681659",
            "vlm.present": "c10e8a719933597b87cd968fe487e33c95c7cfad71fed6fbe4f7310238413feb",
        },
    },
    "unconfirmed": {
        "report": "98dbee03ce5fc46bf6c03d0cf7d40b80ba6c8c3f6e6811c6ced147137ec31295",
        "results": {
            "vlm.absent": "3aa01111f448ef0cc4c0d2cbc672abc0f6f6b1dbf47d1e6cf784d49eb42df1ac",
            "vlm.candidate_absent": "183a4c7b3a95d1f7550b8b80d137931213db329328fbb36e85e5254557857190",
            "vlm.candidate_present": "992325efc14a743a4b09aeefdb666cef5ece355d621a45ae654de0412cacd142",
            "vlm.keyword": "3830c7c992d2f53d369e418cda1369423695560232c4f20ec49d97e5c47a4dbe",
            "vlm.present": "075dee833870a54f95027b89af22834d10bfb3c4d63edde2ba4bf5b9dd5a1b72",
        },
    },
    "no_cut": {
        "report": "246e8980c820e2286e8af2e355a813da786c42947c627ee689e4f086b842be1c",
        "results": {
            "vlm.absent": "dff72a07ce323d889ca0a0d8c155ddc56c3b7de1b9aee42fce1fe21f947cb5da",
            "vlm.candidate_absent": "521de3ac1b739d22631f93ed86f6d8b5d27ca6857e625457c0a5b9691c956ba0",
            "vlm.candidate_present": "aa625cb6e9466d9268ba42d812adf9f0fed412610cfa78fd140f699189ff5fb1",
            "vlm.keyword": "c3d23770d7fe8bbae9c16d3fcf10b2a80ab8303e8fc7b92ea6d8e60402681659",
            "vlm.present": "c10e8a719933597b87cd968fe487e33c95c7cfad71fed6fbe4f7310238413feb",
        },
    },
}
UNCONFIRMING = {
    "fit.confirm": "ci_lower",
    "fit.vlm_precision_min.present": 1.0,
    "fit.vlm_precision_min.candidate": 1.0,
}


CALIBRATION = "vlm.calibration"
# platform-stable shape of the calibration result on the base commit (read from `d7f93c5` by the same scratch run as the pins)
CALIBRATION_KEYS = [
    "artifacts",
    "counts",
    "curve",
    "curve_rows",
    "data",
    "metrics",
    "name",
    "notes",
    "reason",
    "status",
    "tables",
    "target",
    "values",
]


VLM_ARTIFACT = "vlm_fitted.json"  # the artifact the base commit writes (`vlm.stage.calibration_artifact` of the test profile)
# T-KWFIX: + `vlm_isotonic_blocks`, the dev levels of every offered isotonic map
CALIBRATION_TABLES = [
    "reliability_vlm_test",
    "vlm_calibration_keys",
    "vlm_isotonic_blocks",
    "vlm_kind_balance",
]
REQUEST_KINDS = ["candidate", "keyword", "own"]  # one calibration entry per request kind of the seeded world


def calibration_json(results: list[FitResult]) -> dict[str, Any]:
    return {r.name: r for r in results}[CALIBRATION].to_json(full=True)


def assert_base_calibration_schema(cal: Mapping[str, Any]) -> None:
    """The artifact schema the base commit writes, without a computed number (those differ per platform): the artifact name,
    its versioned schema, one non-empty entry per request kind and the three non-empty evidence tables."""
    assert cal["status"] == FITTED and sorted(cal) == CALIBRATION_KEYS
    assert cal["values"] == {"vlm.stage.calibration_artifact": VLM_ARTIFACT}
    assert list(cal["artifacts"]) == [VLM_ARTIFACT]
    artifact = cal["artifacts"][VLM_ARTIFACT]
    assert artifact["schema"] == "vlm_calibration.v2" and set(artifact["identity"]) == {
        "fit_id",
        "evidence_report",
    }
    entries = artifact["entries"]
    assert sorted(e["key"]["request_kind"] for e in entries) == REQUEST_KINDS
    for e in entries:  # a fitted curve: the method and equally long, non-empty knots
        assert e["method"] and e["x"] and len(e["x"]) == len(e["y"])
    assert sorted(cal["tables"]) == CALIBRATION_TABLES
    assert all(cal["tables"][name] for name in CALIBRATION_TABLES)
    assert {row["key"] for row in cal["tables"]["vlm_calibration_keys"]} == set(cal["counts"]["keys"])


def serial_digest(obj: object) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def report_digest(results: list[FitResult]) -> str:
    from curation.fit.evidence import render_markdown

    # labelled double: the header reads only these seven fields (the pinned bytes were made with the same namespace)
    s: Any = SimpleNamespace(
        interval_method="wilson",
        confidence=0.95,
        confirm="point_estimate",
        recall_target=0.9,
        band_false_flag_budget=0.1,
        health_false_flag_budget=0.1,
        review_budget_fraction=0.2,
    )
    text = render_markdown(
        # the report prints calibration numbers: see the pin comment
        [r for r in results if r.name != CALIBRATION],
        run_id="pin",
        config_hash="owned-dummy",
        settings=s,
        info={},
        overlay="o.yaml",
        bulk="b",
    )
    return hashlib.sha256(text.encode()).hexdigest()


def serialized(
    scenario: str, monkeypatch: pytest.MonkeyPatch, held: Mapping[str, Any] | str | None = None
) -> list[FitResult]:
    if scenario == "no_cut":
        no_cut_below_the_bound(monkeypatch)
    overrides = UNCONFIRMING if scenario == "unconfirmed" else {}
    return fit_vlm(settings(held, **overrides), vlm_world(), ROLES, {})


@pytest.mark.parametrize("scenario", ["success", "unconfirmed", "no_cut"])
def test_with_nothing_held_every_result_and_the_report_are_byte_equal_to_the_base_commit(
    scenario: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the first variant (nothing held at all) is the same-platform reference of the others
    unheld_calibration = ""
    for held in (
        None,
        holding(),
        holding(**{OWN[3]: Sentinel("fit_from_gt"), CANDIDATE[4]: Sentinel("fit_from_gt")}),
    ):
        results = serialized(scenario, monkeypatch, held)
        got = {r.name: serial_digest(r.to_json(full=True)) for r in results if r.name != CALIBRATION}
        assert got == BASE_SERIAL[scenario]["results"]
        assert report_digest(results) == BASE_SERIAL[scenario]["report"]
        cal = calibration_json(results)
        assert_base_calibration_schema(cal)
        unheld_calibration = unheld_calibration or serial_digest(cal)
        # numbers differ per platform, never between held variants
        assert serial_digest(cal) == unheld_calibration


# every held band cut the overlay can carry, as a number: own and candidate, present and absent direction
NUMERIC_HELD = [(OWN[3], 0.1), (OWN[4], 0.9), (CANDIDATE[3], 0.1), (CANDIDATE[4], 0.9)]


@pytest.mark.parametrize("scenario", ["success", "unconfirmed", "no_cut"])
@pytest.mark.parametrize(
    "key,value", NUMERIC_HELD, ids=[k.removeprefix("decision.") for k, _ in NUMERIC_HELD]
)
def test_a_numeric_held_band_cut_never_moves_the_calibration_result(
    scenario: str, key: str, value: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The calibration reads no band bound (the pin comment above): the whole result of a run with a NUMERIC held value
    equals the unheld run on this platform, in every scenario, independent of the five band pins."""
    reference = calibration_json(serialized(scenario, monkeypatch))
    assert_base_calibration_schema(reference)  # a vacuous reference would make the equality below empty
    held = calibration_json(serialized(scenario, monkeypatch, holding(**{key: value})))
    assert_base_calibration_schema(held)
    assert serial_digest(held) == serial_digest(reference)


def test_the_unconfirmed_and_no_cut_branches_keep_the_base_text_target_and_notes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same facts as the digests, readable: what the two defective branches wrote on the base commit."""
    for kind in (OWN, CANDIDATE):
        _, _, absent_name, present_key, absent_key = kind
        got = {r.name: r for r in serialized("unconfirmed", monkeypatch)}[absent_name]
        assert got.reason == f"{present_key} is not fitted (unconfirmed): {absent_key} is capped below it"
        assert not got.target and not got.notes
    no_cut = {r.name: r for r in serialized("no_cut", monkeypatch)}
    for kind in (OWN, CANDIDATE):
        absent = no_cut[kind[2]]
        assert absent.reason == f"{kind[4]}: no dev value below the limit"
        assert absent.target == {"recall_target": 0.9, "confirm": "point_estimate", "min_items_per_class": 5}
        assert absent.notes[-1].startswith(
            "S8 calls a pair absent only when the router's second signal agrees"
        )
        assert len(absent.notes) == 3


# ---- the held diagnostics appear only with a held input, and that input moves the stage hash ---------------------------------
@KINDS
def test_a_held_value_problem_adds_its_diagnostic_and_moves_the_hash(
    kind: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, absent_name, present_key, absent_key = kind
    unadopt_present(monkeypatch, NOT_RUN)
    held = holding(**{present_key: "oops"})  # branch: held present value unreadable (no present bound)
    got = fit(held)[absent_name]
    assert f"{present_key} is held as 'oops'" in got.reason and absent_key in got.reason
    assert got.reason != fit()[absent_name].reason  # the unheld text of the same branch is the base's
    assert digest(settings(held)) != digest(settings())


@KINDS
def test_a_held_present_value_with_no_cut_keeps_the_result_shape_and_adds_the_bound_diagnostic(
    kind: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, absent_name, present_key, absent_key = kind
    no_cut_below_the_bound(monkeypatch)
    unheld = fit()[absent_name]
    held = holding(**{present_key: 0.3})
    got = fit(held)[absent_name]
    assert got.status == NOT_RUN
    assert present_key in got.reason and absent_key in got.reason and "held by the overlay" in got.reason
    assert "strictly below 0.3" in got.reason and got.reason.startswith(unheld.reason)
    assert got.target == unheld.target and got.target  # still the `recall_result` serialization
    assert got.notes[: len(unheld.notes)] == unheld.notes  # the base notes first, the S8 note included
    assert any("bounded strictly below 0.3" in n for n in got.notes[len(unheld.notes) :])
    assert digest(settings(held)) != digest(settings())


@KINDS
def test_a_held_present_value_adds_the_bound_note_to_a_successful_absent_cut_and_moves_the_hash(
    kind: tuple[str, ...],
) -> None:
    _, _, absent_name, present_key, _ = kind
    unheld = fit()[absent_name]
    held = holding(**{present_key: 0.99})
    got = fit(held)[absent_name]
    assert got.values == unheld.values and got.notes[: len(unheld.notes)] == unheld.notes
    assert any("bounded strictly below" in n for n in got.notes[len(unheld.notes) :])
    assert digest(settings(held)) != digest(settings())
