"""T-030 Part 3 (decision 425): the lazy partition (`curation.schedule`) and what it does to the S2 settings.

Rules R1-R6 one by one, the property "nothing a pre-election or removal consumer reads is late" over random profiles
(Hypothesis, the derandomized `ci` profile), the two declaration tables the partition relies on, and the eager identity
of the S2 hash view and hash parts.

Platform note (Linux and Python 3.11): pure functions over dicts; no file system beyond the project root fixture."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.flags.filters import RUN_RELATIVE, filter_signals
from curation.flags.settings import CRITERION_SIGNALS, FILTER_NAMES, REPRESENTATIVE_KEYS, filter_settings
from curation.gpu_pass import GpuPassSettings
from curation.gpu_pass.adopt import hash_parts
from curation.gpu_pass.settings import DETECTOR_SIGNALS, HEAD_SLOTS, SLOT_ORDER
from curation.gpu_pass.settings import GpuPassConfigError as GpuPassError
from curation.profile import load_profile, thaw
from curation.schedule import FilterFacts, SlotFacts, partition
from gp_helpers import gp_values, set_in

_REPO = Path(__file__).resolve().parents[2]
_SHIPPED: dict[str, Any] = {}


def _shipped(block: str) -> Any:
    """A copy of one block of the shipped dev profile (its filters, election order and removal list)."""
    if not _SHIPPED:
        config = load_profile(_REPO / "configs/curation.dev.example.yaml", project_root=_REPO)
        _SHIPPED.update(thaw(config.values))
    return copy.deepcopy(_SHIPPED[block])


def _shipped_names() -> list[str]:
    _shipped("filters")
    return list(_SHIPPED)


def s5_filters() -> dict[str, Any]:
    return dict(_shipped("filters"))


SLOTS = [
    SlotFacts("main_embedding", False, ()),
    SlotFacts("copy_descriptor", False, ()),
    SlotFacts("iqa", True, ("iqa",)),
    SlotFacts("nsfw_level", True, ("nsfw_level",)),
    SlotFacts("watermark_p", True, ("watermark_p",)),
    SlotFacts("text_area_ratio", True, ("text_area_ratio",)),
    SlotFacts("nudenet", True, ("nudenet_suggestive", "nudenet_explicit")),
]
WATERMARK = {"watermark_slight": "flag", "watermark_medium": "flag", "watermark_obvious": "flag"}
REJECTING = {**WATERMARK, "watermark_obvious": "reject"}
MODE_PART = "format.gpu_pass.schedule.mode"


def _filters(**over: Any) -> list[FilterFacts]:
    base = {
        "blur": FilterFacts("blur", True, ("iqa",), True, {"blur": "flag"}),
        "nsfw": FilterFacts("nsfw", True, ("nsfw_level",), False, {"nsfw_explicit": "flag"}),
        "watermark": FilterFacts("watermark", True, ("watermark_p",), False, WATERMARK),
        "text_heavy": FilterFacts("text_heavy", True, ("text_area_ratio",), False, {"text_heavy": "flag"}),
    }
    base.update(over)
    return list(base.values())


def test_the_shipped_shape_defers_exactly_the_three_flag_only_heads() -> None:
    nsfw = FilterFacts("nsfw", True, ("nsfw_level",), False, {"nsfw_explicit": "reject"})
    got = partition(SLOTS, _filters(nsfw=nsfw), ["iqa"], [])
    assert got.late == ("watermark_p", "text_area_ratio", "nudenet")
    assert got.early == ("main_embedding", "copy_descriptor", "iqa", "nsfw_level")
    assert got.reasons["main_embedding"] == ("R1 not a head",)
    assert got.reasons["iqa"] == ("R2 election criterion", "R3 filter blur is run-relative")
    assert got.reasons["nsfw_level"] == ("R3 filter nsfw has a reject action",)
    assert set(got.reasons) == set(got.early)


def test_each_rule_alone_moves_its_slot_to_the_early_pass() -> None:
    quiet = [FilterFacts(f.name, False, f.signals, f.run_relative, f.actions) for f in _filters()]
    assert partition(SLOTS, quiet, [], []).late == tuple(HEAD_SLOTS)  # no rule: every head is late
    assert "iqa" in partition(SLOTS, quiet, ["iqa"], []).early  # R2
    reject = FilterFacts("watermark", True, ("watermark_p",), False, REJECTING)
    assert "watermark_p" in partition(SLOTS, [reject], [], []).early  # R3, reject
    relative = FilterFacts("text_heavy", True, ("text_area_ratio",), True, {"text_heavy": "flag"})
    assert "text_area_ratio" in partition(SLOTS, [relative], [], []).early  # R3, run-relative
    flagging = FilterFacts("watermark", True, ("watermark_p",), False, WATERMARK)
    assert "watermark_p" in partition(SLOTS, [flagging], [], ["watermark_medium"]).early  # R5
    assert "watermark_p" in partition(SLOTS, [flagging], [], ["text_heavy"]).late  # another filter's flag
    gated = [*SLOTS[:-1], SlotFacts("nudenet", True, SLOTS[-1].signals, gate_source="nsfw_level")]
    got = partition(gated, quiet, [], [])  # R4: both sides of the gate
    assert {"nudenet", "nsfw_level"} <= set(got.early)
    assert got.reasons["nsfw_level"] == ("R4 gates nudenet",)


def test_a_disabled_filter_keeps_nothing_early() -> None:
    off = FilterFacts("watermark", False, ("watermark_p",), False, REJECTING)
    assert "watermark_p" in partition(SLOTS, [off], [], ["watermark_obvious"]).late


def test_a_filter_sharing_a_flag_with_an_early_filter_is_early() -> None:
    """R6: S5 merges the rows of one (content, flag), so both writers of a flag run in the same pass."""
    early = FilterFacts("a", True, ("iqa",), False, {"low_quality": "reject"})
    shares = FilterFacts("b", True, ("watermark_p",), False, {"low_quality": "flag"})
    chained = FilterFacts("c", True, ("text_area_ratio",), False, {"low_quality": "flag", "other": "flag"})
    got = partition(SLOTS, [early, chained, shares], [], [])
    assert {"iqa", "watermark_p", "text_area_ratio"} <= set(got.early)
    assert "nudenet" in got.late


_ACTIONS = st.sampled_from(["flag", "review", "reject"])
_SIGNALS = sorted({sig for s in SLOTS for sig in s.signals})
_FLAGS = ["f1", "f2", "f3", "f4"]
_FILTER = st.builds(
    FilterFacts,
    name=st.sampled_from(["a", "b", "c", "d", "e"]),
    enabled=st.booleans(),
    signals=st.lists(st.sampled_from(_SIGNALS), max_size=2, unique=True).map(tuple),
    run_relative=st.booleans(),
    actions=st.dictionaries(st.sampled_from(_FLAGS), _ACTIONS, max_size=3),
)


@given(
    filters=st.lists(_FILTER, max_size=5, unique_by=lambda f: f.name),
    election=st.lists(st.sampled_from(_SIGNALS), max_size=2, unique=True),
    removal=st.lists(st.sampled_from(_FLAGS), max_size=2, unique=True),
    gate=st.booleans(),
)
def test_property_no_pre_election_or_removal_consumer_reads_a_late_slot(
    filters: list[FilterFacts], election: list[str], removal: list[str], gate: bool
) -> None:
    slots = [*SLOTS[:-1], SlotFacts("nudenet", True, SLOTS[-1].signals, "nsfw_level" if gate else None)]
    got = partition(slots, filters, election, removal)
    assert set(got.early) | set(got.late) == {s.slot for s in slots} and not set(got.early) & set(got.late)
    assert [s for s in SLOT_ORDER if s in got.early] == list(got.early)  # slot order is kept
    late_signals = {sig for s in slots if s.slot in got.late for sig in s.signals}
    assert not late_signals & set(election)
    assert all(s.is_head and s.gate_source is None for s in slots if s.slot in got.late)
    if gate:
        assert "nsfw_level" in got.early
    readers_of_late = [f for f in filters if f.enabled and set(f.signals) & late_signals]
    for f in readers_of_late:  # a filter left to the late pass can neither reject, cut relatively, nor remove
        assert "reject" not in f.actions.values() and not f.run_relative and not set(f.actions) & set(removal)
    flags_of_late_only = {flag for f in readers_of_late for flag in f.actions}
    for f in filters:  # ... and shares no flag with a filter that reads an early slot only
        if f.enabled and f not in readers_of_late and set(f.signals):
            assert not flags_of_late_only & set(f.actions)


def test_the_filter_signal_declaration_names_only_signals_a_head_writes() -> None:
    written = {s for s in HEAD_SLOTS if s != "nudenet"} | set(DETECTOR_SIGNALS.values())
    block = s5_filters()
    assert set(block) == set(FILTER_NAMES)
    for name in FILTER_NAMES:
        f = filter_settings(block, name)
        assert set(filter_signals(f)) <= written, name
    assert RUN_RELATIVE <= set(FILTER_NAMES)
    assert filter_signals(filter_settings(block, "watermark")) == ("watermark_p",)
    assert set(CRITERION_SIGNALS) == set(REPRESENTATIVE_KEYS)
    assert {sig for sigs in CRITERION_SIGNALS.values() for sig in sigs} <= written


def _lazy_values(root: Path, **over: Any) -> dict[str, Any]:
    values = gp_values(root)
    set_in(values, "gpu_pass.schedule.mode", "lazy")
    values["filters"] = s5_filters()
    values["dedup"] = _shipped("dedup")
    values["export"] = _shipped("export")
    for path, value in over.items():
        set_in(values, path.replace("__", "."), value)
    return values


def test_eager_settings_hold_every_slot_and_the_hash_inputs_they_had(tmp_path: Path) -> None:
    eager = GpuPassSettings.from_values(gp_values(tmp_path))
    assert eager.schedule_mode == "eager" and eager.late == ()
    assert set(eager.hash_view()) == {"slots"}  # no `schedule` entry: every eager stage hash keeps its bytes
    assert not [name for name in hash_parts(eager, {}) if "schedule" in name]


def test_lazy_settings_split_the_slots_and_change_identity(tmp_path: Path) -> None:
    eager = GpuPassSettings.from_values(gp_values(tmp_path))
    lazy = GpuPassSettings.from_values(_lazy_values(tmp_path))
    late = [s.slot for s in lazy.late]
    assert late and set(late) <= set(HEAD_SLOTS)
    assert [s.slot for s in lazy.slots] == [s.slot for s in eager.slots if s.slot not in late]
    assert lazy.hash_view()["schedule"] == {"mode": "lazy"}
    assert set(lazy.hash_view()["slots"]) == {s.slot for s in lazy.slots}
    parts_eager, parts_lazy = hash_parts(eager, {}), hash_parts(lazy, {})
    assert MODE_PART in parts_lazy and MODE_PART not in parts_eager
    # a reject action on the watermark filter moves its slot to the early pass with no source edit
    rejecting = _lazy_values(tmp_path, filters__watermark__actions__watermark_obvious="reject")
    moved = GpuPassSettings.from_values(rejecting)
    assert "watermark_p" in late and "watermark_p" in [s.slot for s in moved.slots]
    removal = GpuPassSettings.from_values(_lazy_values(tmp_path, export__remove__flags=["watermark_slight"]))
    assert "watermark_p" in [s.slot for s in removal.slots]


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("gpu_pass.schedule.mode", "sometimes"),
        ("gpu_pass.schedule", None),
        ("export.remove.flags", ["no_such_flag"]),
        ("dedup.representative_order", ["luck"]),
        ("filters.watermark.actions.watermark_obvious", "delete"),
    ],
)
def test_a_bad_value_the_partition_reads_is_refused(tmp_path: Path, path: str, value: Any) -> None:
    values = _lazy_values(tmp_path)
    set_in(values, path, value)
    with pytest.raises(GpuPassError):
        GpuPassSettings.from_values(values)


def test_a_missing_schedule_block_is_refused_by_the_settings(tmp_path: Path) -> None:
    values = gp_values(tmp_path)
    del values["gpu_pass"]["schedule"]
    with pytest.raises(GpuPassError, match="schedule"):
        GpuPassSettings.from_values(values)


def test_the_shipped_profile_under_lazy_defers_the_three_design_slots() -> None:
    values = {name: _shipped(name) for name in _shipped_names()}
    set_in(values, "runtime.teardown_timeout_s", 5)  # resolved fixture clock for the stage loader
    for key in ("worker_start_timeout_s", "worker_exit_timeout_s"):  # T-GPUSTART: shipped `deploy_required`
        set_in(values, f"gpu_pass.{key}", 30)
    set_in(values, "gpu_pass.schedule.mode", "lazy")
    lazy = GpuPassSettings.from_values(values)
    assert [s.slot for s in lazy.late] == ["watermark_p", "text_area_ratio", "nudenet"]  # design section 2
