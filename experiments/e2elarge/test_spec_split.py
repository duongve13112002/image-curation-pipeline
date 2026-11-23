"""The spec validator (property tests, `ci` profile), the split and the Wilson interval."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import example as hyp_example
from hypothesis import given, settings
from hypothesis import strategies as st

from experiments.e2elarge.score import wilson
from experiments.e2elarge.spec import SpecError, v_float, v_int, v_range, v_share, validate_values
from experiments.e2elarge.split import CALIBRATION, HELD_OUT, assign_split

EXAMPLE = Path(__file__).with_name("corpus.example.yaml")


def example() -> dict[str, Any]:
    return copy.deepcopy(yaml.safe_load(EXAMPLE.read_text(encoding="utf-8")))


def test_corpus_storage_clocks_override_and_refuse(tmp_path: Path) -> None:
    from curation.storage import StorageConfigError
    from experiments.e2elarge.spec import spec_from_mapping
    from experiments.e2elarge.tiny_corpus import make_project, tiny_values

    make_project(tmp_path, classes=1, per_class=1)
    raw = tiny_values(tmp_path)
    spec = spec_from_mapping(raw, tmp_path)
    raw["runtime"]["teardown_timeout_s"] = 1.25
    raw["storage"]["map_timeout_s"] = 3.75
    changed = spec_from_mapping(raw, tmp_path)

    def clocks_of(spec: Any) -> Any:
        values = dict(spec["storage"], data_root=str(tmp_path / "data"))
        values["scratch"] = dict(values["scratch"], path=str(tmp_path / "scratch"))
        return spec.storage_settings(values)

    clocks = clocks_of(changed)
    assert (clocks.teardown_timeout_s, clocks.map_timeout_s) == (1.25, 3.75)
    assert spec.digest == changed.digest
    for section, key in (("runtime", "teardown_timeout_s"), ("storage", "map_timeout_s")):
        missing = copy.deepcopy(raw)
        del missing[section][key]
        with pytest.raises((SpecError, StorageConfigError), match=key):
            clocks_of(spec_from_mapping(missing, tmp_path))
        missing[section][key] = "deploy_required"
        with pytest.raises(StorageConfigError, match=key):
            clocks_of(spec_from_mapping(missing, tmp_path))


def test_example_validates() -> None:
    values = validate_values(example())
    assert values["augment"]["share"] == 0.4 and values["split"]["calibration_share"] == 0.2


@pytest.mark.parametrize("key", sorted(example()))
def test_every_top_level_key_is_required(key: str) -> None:
    raw = example()
    del raw[key]
    with pytest.raises(SpecError, match=key):
        validate_values(raw)


def test_unknown_key_and_nested_missing_key_refused() -> None:
    raw = example()
    raw["surprise"] = 1
    with pytest.raises(SpecError, match="unknown keys"):
        validate_values(raw)
    raw = example()
    del raw["augment"]["ops"]["crop"]["keep_fraction"]
    with pytest.raises(SpecError, match="keep_fraction"):
        validate_values(raw)


@pytest.mark.parametrize(
    ("dotted", "bad"),
    [
        ("augment.share", 1.5),
        ("augment.share", -0.1),
        ("split.calibration_share", 1.0),
        ("parallel.workers", 0),
        ("defects.shares.truncated", 2),
        ("augment.ops.crop.keep_fraction", [0.9, 0.5]),
        ("augment.ops_per_image_weights", {"1": 0, "2": 0, "3": 0}),
        ("layout.folder_source.keyword_origin_shares", {"text_file": 1, "csv": 1}),
        ("key_scenarios.folder", "not_a_kind"),
        ("seed", True),
    ],
)
def test_bad_values_refused(dotted: str, bad: Any) -> None:
    raw = example()
    cur = raw
    *parts, last = dotted.split(".")
    for p in parts:
        cur = cur[p]
    cur[last] = bad
    with pytest.raises(SpecError):
        validate_values(raw)


def test_duplicate_source_names_and_tiny_range_refused() -> None:
    raw = example()
    raw["layout"]["root_source"]["name"] = raw["layout"]["folder_source"]["name"]
    with pytest.raises(SpecError, match="unique"):
        validate_values(raw)
    raw = example()
    raw["defects"]["tiny_min_side_px"] = 99
    with pytest.raises(SpecError, match="tiny_min_side_px"):
        validate_values(raw)


@settings(max_examples=60, derandomize=True, deadline=None)
@hyp_example(0.0)
@hyp_example(1.0)
@hyp_example(1.0000001)
@given(st.floats(allow_nan=True, allow_infinity=True, width=32))
def test_share_accepts_exactly_the_unit_interval(x: float) -> None:
    if 0.0 <= x <= 1.0:
        assert v_share(x, "p") == x
    else:
        with pytest.raises(SpecError):
            v_share(x, "p")


@settings(max_examples=60, derandomize=True, deadline=None)
@given(st.integers(-1000, 1000), st.integers(-1000, 1000))
def test_range_is_ordered(a: int, b: int) -> None:
    check = v_range(v_int(-1000, 1000))
    if a <= b:
        assert check([a, b], "r") == [a, b]
    else:
        with pytest.raises(SpecError):
            check([a, b], "r")
    assert v_float(0, 1)(1, "n") == 1.0


@settings(max_examples=40, derandomize=True, deadline=None)
@given(
    st.lists(
        st.tuples(st.sampled_from("abc"), st.sampled_from("xyz")), min_size=1, max_size=60, unique=False
    ),
    st.floats(0.05, 0.95),
    st.integers(0, 1000),
)
def test_split_is_proportional_per_stratum_and_deterministic(
    pairs: list[tuple[str, str]], share: float, seed: int
) -> None:
    units = [(f"u{i}", a, (b,)) for i, (a, b) in enumerate(pairs)]
    got = assign_split(units, share, seed)
    assert got == assign_split(list(reversed(units)), share, seed)  # order of the input does not matter
    assert set(got.values()) <= {CALIBRATION, HELD_OUT}
    for stratum in {u[1] for u in units}:
        ids = [u[0] for u in units if u[1] == stratum]
        cal = sum(1 for i in ids if got[i] == CALIBRATION)
        assert abs(cal - share * len(ids)) < 1.0 + 1e-9, (stratum, cal, len(ids), share)
        for key in {
            u[2] for u in units if u[1] == stratum
        }:  # every edit signature is spread in proportion too
            sub = [u[0] for u in units if u[1] == stratum and u[2] == key]
            got_cal = sum(1 for i in sub if got[i] == CALIBRATION)
            assert abs(got_cal - share * len(sub)) < 1.0 + 1e-9, (stratum, key, got_cal, len(sub), share)


def test_split_rejects_bad_share_and_duplicate_units() -> None:
    with pytest.raises(ValueError, match="share"):
        assign_split([("a", "s", ())], 0.0, 1)
    with pytest.raises(ValueError, match="unique"):
        assign_split([("a", "s", ()), ("a", "s", ())], 0.2, 1)


def test_wilson_known_values() -> None:
    lo, hi = wilson(0, 10, 0.95)
    assert (
        lo == pytest.approx(0.0, abs=1e-12) and 0.27 < hi < 0.30
    )  # Wilson upper bound of 0/10 is about 0.2775
    lo, hi = wilson(10, 10, 0.95)
    assert hi == pytest.approx(1.0, abs=1e-12) and 0.70 < lo < 0.73
    assert wilson(0, 0, 0.95) == (0.0, 1.0)
