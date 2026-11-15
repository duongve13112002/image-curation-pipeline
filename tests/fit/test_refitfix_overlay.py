"""T-REFITFIX (B): a fit that releases a key whose example default is concrete (`router.calibrator.artifact`) writes and
reloads; a hand-dropped sentinel key is still refused. The experiments are labelled doubles (`FitResult`), the records are
written in the shape `write_report` writes; the overlay merge, the dry run, the reload and the loader rule are real.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from test_fit_merge import _bound, _fit, _loaded

from curation.fit import FitError
from curation.fit.overlay import MARKER, Previous, generated_block, merge
from curation.fit.result import FITTED, FitResult, not_run
from curation.profile import ProfileError, load_profile
from curation.profile.rules import record_value_problems

ANCHOR = ("technical.min_side", {"filters.min_side.flag_below": 256})
SENTINEL_KEY = ("router.candidate", {"router.candidate_p_min": 0.5})  # `fit_from_gt` in the root profile
CONCRETE_KEY = (
    "router.calibrator",
    {"router.calibrator.kind": "logistic", "router.calibrator.artifact": "router_calibrator.json"},
)  # the artifact name is concrete in the root profile (configs/curation.example.yaml)
KINDS = {"sentinel": SENTINEL_KEY, "concrete_default": CONCRETE_KEY}
REL_2 = "evidence/fit/r-2/fit_evidence.md"


def fitted(name: str, values: dict[str, Any]) -> FitResult:
    return FitResult(name, FITTED, "labelled double", values=values)


def adopt(*parts: tuple[str, dict[str, Any]]) -> list[FitResult]:
    return [fitted(n, v) for n, v in parts]


def refuse(*parts: tuple[str, dict[str, Any]]) -> list[FitResult]:
    return [not_run(n, "labelled double: not fitted") for n, _ in parts]


def keys_of(overlay: Path) -> set[str]:
    return {k for keys in _bound(overlay).values() for k in keys}


# ---- the matrix: key kind x adopt / release / partial release / rebind / adopt again ----------------------------------------
@pytest.mark.parametrize("kind", sorted(KINDS))
@pytest.mark.parametrize(
    "step", ["adopt", "release", "rebind", "adopt_again_then_release", "other_scenarios"]
)
def test_every_key_kind_loads_after_every_release_operation(
    project: Path, unfitted: Path, kind: str, step: str
) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    name, values = KINDS[kind]
    # one record holds the anchor and the key
    _fit(overlay, project, "r-1", adopt(ANCHOR, KINDS[kind]), ["sc-a"])
    if step == "release":
        # partial release: the anchor keeps r-1 cited
        _fit(overlay, project, "r-2", refuse(KINDS[kind]), ["sc-a"])
        assert set(values).isdisjoint(keys_of(overlay)) and ANCHOR[1].keys() <= keys_of(overlay)
    elif step == "rebind":
        _fit(overlay, project, "r-2", adopt((name, dict(values))), ["sc-a"])
        assert _bound(overlay)["r-2"] == sorted(values) and "r-2" in _bound(overlay)
    elif step == "adopt_again_then_release":
        _fit(overlay, project, "r-2", adopt((name, dict(values))), ["sc-a"])
        _fit(overlay, project, "r-3", refuse(KINDS[kind]), ["sc-a"])
        assert set(values).isdisjoint(keys_of(overlay))
    elif step == "other_scenarios":
        _fit(overlay, project, "r-2", refuse(KINDS[kind]), ["sc-z"])  # another scenario set: the key is kept
        assert set(values) <= keys_of(overlay)
    loaded = _loaded(overlay, project)  # the real loader, with its rule on every cited record
    assert loaded["filters"]["min_side"]["flag_below"] == 256 or step == "other_scenarios"


def test_the_released_artifact_name_falls_back_to_the_example_default(project: Path, unfitted: Path) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    _fit(overlay, project, "r-1", adopt(ANCHOR, CONCRETE_KEY), ["sc-a"])
    assert _loaded(overlay, project)["router"]["calibrator"]["kind"] == "logistic"
    merged = _fit(overlay, project, "r-2", refuse(CONCRETE_KEY), ["sc-a"])
    assert set(merged.released) == set(CONCRETE_KEY[1])
    router = _loaded(overlay, project)["router"]["calibrator"]
    assert router["artifact"] == "router_calibrator.json"  # the default, equal to what r-1 adopted
    assert str(router["kind"]) == "fit_from_gt" or router["kind"].name == "fit_from_gt"


def test_the_regression_with_the_shape_of_rebuild_cal_router_v1_1(project: Path, unfitted: Path) -> None:
    """An older record adopted the health and filter keys and the router keys; a later run adopted the router keys
    again (they move to its record); a last run retires them all (every router experiment `not_run`)."""
    overlay = unfitted / "curation.dev.fitted.yaml"
    health = ("concepts.health", {"concepts.health.min_coherence": 0.5})
    router = [
        SENTINEL_KEY,
        CONCRETE_KEY,
        ("router.keyword_present", {"router.keyword_present_p_min": 0.63}),
    ]
    _fit(overlay, project, "rebuild-cal-router-v1-1", adopt(health, ANCHOR, *router), ["sc-a"])
    _fit(overlay, project, "routerv1-fit-1", adopt(*router), ["sc-a", "sc-b"])
    assert "router.calibrator.artifact" in _bound(overlay)["routerv1-fit-1"]
    merged = _fit(overlay, project, "routerv1-fit-2", refuse(*router), ["sc-a", "sc-b"])
    assert {"router.candidate_p_min", "router.calibrator.artifact", "router.keyword_present_p_min"} <= set(
        merged.released
    )
    # refused before the fix: 'router.calibrator.artifact' was fitted but is not listed
    loaded = _loaded(overlay, project)
    assert loaded["router"]["calibrator"]["artifact"] == "router_calibrator.json"
    assert loaded["concepts"]["health"]["min_coherence"] == 0.5  # the other keys stay


def test_a_release_that_cannot_load_is_refused_before_anything_is_written(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dry run of `check_overlay` (nothing adopted: the block cites existing records only) refuses what the loader
    would refuse, and leaves the overlay and no stray plan file behind."""
    overlay = unfitted / "curation.dev.fitted.yaml"
    _fit(overlay, project, "r-1", adopt(ANCHOR, SENTINEL_KEY), ["sc-a"])
    before = overlay.read_bytes()
    from curation.fit import overlay as fit_overlay

    real = fit_overlay.load_profile
    loaded: list[str] = []

    def refuse_the_plan(path: Any, **kw: Any) -> Any:
        if str(path).endswith(".plan"):
            loaded.append(Path(path).read_text(encoding="utf-8"))
            raise ProfileError([])  # the loader of the plan refuses
        return real(path, **kw)

    monkeypatch.setattr(fit_overlay, "load_profile", refuse_the_plan)
    with pytest.raises(FitError, match="does not load"):
        fit_overlay.check_overlay(overlay, project, refuse(SENTINEL_KEY), [REL_2], ["sc-a"])
    assert overlay.read_bytes() == before and not list(overlay.parent.glob("*.plan"))
    assert len(loaded) == 1 and MARKER in loaded[0]  # the planned text, not the old file
    # an adopting run cannot be dry-run (its record is not written yet): it is planned without the loader
    fit_overlay.check_overlay(overlay, project, adopt(SENTINEL_KEY), [REL_2], ["sc-a"])


def test_the_dry_run_never_overwrites_or_deletes_a_file_it_did_not_create(
    project: Path, unfitted: Path
) -> None:
    """Review finding 4: a file already named `<overlay>.plan` is the user's (or a killed run's): the dry run refuses and
    leaves it byte for byte; its own file is gone after a refused load and after a good one."""
    from curation.fit import overlay as fit_overlay

    overlay = unfitted / "curation.dev.fitted.yaml"
    _fit(overlay, project, "r-1", adopt(ANCHOR, SENTINEL_KEY), ["sc-a"])
    plan = overlay.with_name(overlay.name + ".plan")
    plan.write_bytes(b"mine\n")
    before = overlay.read_bytes()
    with pytest.raises(FitError, match=r"will not overwrite or delete a file it did not create"):
        fit_overlay.check_overlay(overlay, project, refuse(SENTINEL_KEY), [REL_2], ["sc-a"])
    assert plan.read_bytes() == b"mine\n" and overlay.read_bytes() == before
    plan.unlink()
    fit_overlay.check_overlay(overlay, project, refuse(SENTINEL_KEY), [REL_2], ["sc-a"])  # a good load
    assert not plan.exists()


# ---- what is still refused -------------------------------------------------------------------------------------------------
def drop_from_keys(overlay: Path, key: str) -> None:
    """Remove `key` from `fitted.keys` and from its record, keeping its value in the region (a hand edit)."""
    lines = overlay.read_text(encoding="utf-8").split("\n")
    below = lines.index(MARKER) + 1
    kept = lines[:below] + [ln for ln in lines[below:] if ln.strip() != f"- {key}"]
    overlay.write_text("\n".join(kept), encoding="utf-8")


def test_a_hand_dropped_sentinel_key_is_still_refused(project: Path, unfitted: Path) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    _fit(overlay, project, "r-1", adopt(ANCHOR, SENTINEL_KEY), ["sc-a"])
    drop_from_keys(overlay, "router.candidate_p_min")
    assert "candidate_p_min: 0.5" in overlay.read_text(encoding="utf-8")
    refused = r"'router\.candidate_p_min' was fitted but is not listed in fitted\.keys"
    with pytest.raises(ProfileError, match=refused):
        load_profile(overlay, project_root=project)


def test_a_hand_edited_fitted_value_and_a_relabelled_origin_are_still_refused(
    project: Path, unfitted: Path
) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    _fit(overlay, project, "r-1", adopt(ANCHOR, SENTINEL_KEY), ["sc-a"])
    good = overlay.read_text(encoding="utf-8")
    overlay.write_text(good.replace("candidate_p_min: 0.5", "candidate_p_min: 0.6"), encoding="utf-8")
    with pytest.raises(ProfileError, match="the fit record adopted 0.5"):
        load_profile(overlay, project_root=project)
    overlay.write_text(re.sub(r"origin: dev\n", "origin: production\n", good), encoding="utf-8")
    with pytest.raises(ProfileError, match="origin"):
        load_profile(overlay, project_root=project)


def test_a_concrete_default_key_dropped_from_the_list_is_not_a_fitted_claim(
    project: Path, unfitted: Path
) -> None:
    """The artifact name equals the example default, so dropping it from `fitted.keys` changes nothing the profile says:
    the rule no longer calls it a fitted value (its value equals what the parent files give it)."""
    overlay = unfitted / "curation.dev.fitted.yaml"
    _fit(overlay, project, "r-1", adopt(ANCHOR, CONCRETE_KEY), ["sc-a"])
    drop_from_keys(overlay, "router.calibrator.artifact")
    # the kind is a sentinel at the root: this one is refused
    drop_from_keys(overlay, "router.calibrator.kind")
    with pytest.raises(ProfileError) as err:
        load_profile(overlay, project_root=project)
    text = str(err.value)
    assert "'router.calibrator.kind' was fitted but is not listed" in text
    assert "router.calibrator.artifact" not in text


def test_a_renamed_concrete_default_key_dropped_from_the_list_is_still_refused(
    project: Path, unfitted: Path
) -> None:
    """Review finding 2: a fitted value that differs from the inherited default is a fitted claim, so dropping it from
    `fitted.keys` by hand is refused (only a value equal to the default is no claim)."""
    overlay = unfitted / "curation.dev.fitted.yaml"
    renamed = ("router.calibrator", {**CONCRETE_KEY[1], "router.calibrator.artifact": "other.json"})
    _fit(overlay, project, "r-1", adopt(ANCHOR, renamed), ["sc-a"])
    assert _loaded(overlay, project)["router"]["calibrator"]["artifact"] == "other.json"  # listed: loads
    drop_from_keys(overlay, "router.calibrator.artifact")
    with pytest.raises(ProfileError, match=r"'router\.calibrator\.artifact' was fitted but is not listed"):
        load_profile(overlay, project_root=project)


def test_a_profile_without_provenance_keeps_the_strict_rule() -> None:
    """`record_value_problems` with `inherited=None` (a one-file profile, a caller with no parents) checks every key."""
    values = {"x.artifact": "f.json"}
    strict = ["'x.artifact' was fitted but is not listed in fitted.keys"]
    assert record_value_problems(values, {"x.artifact": "f.json"}, [], ["other"], None) == strict
    found = {"x.artifact": "f.json"}
    assert record_value_problems(values, found, [], ["other"], {}) == strict  # no inherited value
    assert record_value_problems(values, found, [], ["other"], {"x.artifact": "f.json"}) == []
    assert record_value_problems(values, found, [], ["other"], {"x.artifact": "g.json"}) == strict


def test_the_pure_rule_cases() -> None:
    values = {"k": 1, "j": 2}
    assert record_value_problems(values, {"k": 1, "j": 2}, ["k", "j"], ["k", "j"], {}) == []
    got = record_value_problems(values, {"k": 9}, ["k"], ["k"], {})
    assert any("'k' is 9" in p for p in got)  # a bound key that differs
    assert any("fitted.keys[0] 'zz'" in p for p in record_value_problems(values, {}, ["zz"], ["zz"], {}))
    # a legacy block (no `records`): an adopted value that is in the profile and not in `keys` is a problem unless it is
    # the inherited default
    assert record_value_problems(values, {"k": 1, "j": 2}, ["k"], None, {}) == [
        "'j' was fitted but is not listed in fitted.keys"
    ]
    assert record_value_problems(values, {"k": 1, "j": 2}, ["k"], None, {"j": 2}) == []


@given(
    adopted=st.integers(0, 3),
    inherited=st.one_of(st.none(), st.dictionaries(st.just("k"), st.integers(0, 3) | st.just("SENT"))),
    changed=st.booleans(),
)
def test_the_unlisted_rule_is_exactly_the_inherited_default_rule(
    adopted: int, inherited: dict[str, Any] | None, changed: bool
) -> None:
    """A key that stands at its adopted value and is listed nowhere is a problem iff no parent file gives it that same
    value; a key whose profile value changed is never an `unlisted` problem (the bound-key rule speaks for it)."""
    found = {"k": adopted + 1 if changed else adopted}
    got = record_value_problems({"k": adopted}, found, [], ["other"], inherited)
    expected = (not changed) and (inherited is None or "k" not in inherited or inherited["k"] != adopted)
    assert (got == ["'k' was fitted but is not listed in fitted.keys"]) is expected
    assert got == [] or got == ["'k' was fitted but is not listed in fitted.keys"]


# ---- the property: merge + generated_block always satisfy the loader rule ------------------------------------------------------
@dataclass(frozen=True)
class Experiment:
    name: str
    keys: tuple[str, ...]


EXPERIMENTS = (
    Experiment("A", ("a.cut", "a.other")),  # sentinels in the model root
    Experiment("B", ("b.cut",)),
    Experiment("C", ("c.artifact",)),  # a concrete default in the model root
)
ROOT_DEFAULT: dict[str, Any] = {
    "a.cut": "SENT",
    "a.other": "SENT",
    "b.cut": "SENT",
    "c.artifact": "default.json",
}
ACTIONS = ("adopt", "not_run", "absent")


@st.composite
def histories(draw: st.DrawFn) -> list[tuple[frozenset[str], dict[str, str], dict[str, int]]]:
    runs = []
    for _ in range(draw(st.integers(1, 6))):
        scenarios = frozenset(draw(st.lists(st.sampled_from(["s1", "s2", "s3"]), min_size=1, max_size=2)))
        actions = {e.name: draw(st.sampled_from(ACTIONS)) for e in EXPERIMENTS}
        values = {e.name: draw(st.integers(0, 2)) for e in EXPERIMENTS}
        runs.append((scenarios, actions, values))
    return runs


@given(histories())
def test_merge_and_generated_block_always_satisfy_the_loader_rule(
    history: list[tuple[frozenset[str], dict[str, str], dict[str, int]]],
) -> None:
    previous = Previous()
    records: dict[str, dict[str, Any]] = {}
    scopes: dict[str, frozenset[str]] = {}
    owners: dict[str, str] = {}
    for n, (scenarios, actions, values) in enumerate(history):
        rel = f"ev/r{n}"
        results: list[FitResult] = []
        adopted_now: dict[str, Any] = {}
        for e in EXPERIMENTS:
            if actions[e.name] == "adopt":
                # the artifact name is sometimes the root default
                shown = "default.json" if values[e.name] == 0 else f"v{values[e.name]}.json"
                vals = {k: (shown if k == "c.artifact" else values[e.name]) for k in e.keys}
                results.append(fitted(e.name, vals))
                adopted_now.update(vals)
                owners.update({k: e.name for k in e.keys})
            elif actions[e.name] == "not_run":
                results.append(not_run(e.name, "labelled double"))
        merged = merge(previous, results, [rel], sorted(scenarios))
        records[rel], scopes[rel] = adopted_now, scenarios
        # structural invariants of the merge
        assert set(merged.released).isdisjoint(merged.values)
        assert set(merged.source) == set(merged.values)
        for key, value in previous.values.items():
            if key in adopted_now:
                assert merged.values[key] == adopted_now[key] and merged.source[key] == rel
            elif key not in merged.released:
                assert merged.values[key] == value and merged.source[key] == previous.source[key]
        for key in merged.values:
            assert key in adopted_now or key in previous.values
        # the block lists every key once, bound to one record
        text = generated_block(merged)
        if not merged.values:
            assert text == ""
        else:
            block = yaml.safe_load(text)["fitted"]
            bound = [k for r in block["records"] for k in r["keys"]]
            assert sorted(bound) == sorted(set(bound)) == block["keys"] == sorted(merged.values)
            # the loader rule on each cited record, against the profile this block gives (a key the block does not hold falls
            # back to its root default)
            profile = {k: merged.values.get(k, ROOT_DEFAULT[k]) for k in ROOT_DEFAULT}
            for r in block["records"]:
                recorded = records[r["evidence"]]
                found = {k: profile[k] for k in recorded}
                assert record_value_problems(recorded, found, r["keys"], block["keys"], ROOT_DEFAULT) == []
                # a key dropped from the list by hand is refused unless it equals its inherited default (review finding 2)
                for key in r["keys"]:
                    left = [k for k in r["keys"] if k != key]
                    rest = [k for k in block["keys"] if k != key]
                    problems = record_value_problems(recorded, found, left, rest, ROOT_DEFAULT)
                    refused = f"'{key}' was fitted but is not listed in fitted.keys" in problems
                    assert refused is (recorded[key] != ROOT_DEFAULT[key]), (key, problems)
        previous = Previous(
            merged.values,
            merged.source,
            {k: owners.get(k) for k in merged.values},
            {r: scopes[r] for r in set(merged.source.values())},
        )


def test_the_unrestricted_rule_would_have_refused_a_released_concrete_default() -> None:
    """The property above is not vacuous: with every key checked (the old rule) the released artifact name is a problem."""
    recorded = {"a.cut": 1, "c.artifact": "default.json"}
    # `a.cut` is released and the artifact falls back to its default
    found = {"a.cut": "SENT", "c.artifact": "default.json"}
    keys, all_keys = [], ["b.cut"]  # the record is cited by another key only
    assert record_value_problems(recorded, found, keys, all_keys, None) != []
    assert record_value_problems(recorded, found, keys, all_keys, ROOT_DEFAULT) == []
