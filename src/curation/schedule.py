"""Which S2 head slots a lazy run may defer until the representatives are elected (T-030 Part 3, decision 425).

`gpu_pass.schedule.mode: lazy` scores a deferred ("late") slot only on the contents that are a representative's content,
after `dedup_rep` is committed. A slot may be late only when nothing that runs before the election, and nothing that can
remove an image, reads one of its signals on a non-representative. `partition` decides that from the profile alone, as a
pure function of facts the callers declare (a slot's signals, a filter's signals and rule kind): it holds no list of
slot or filter names, so a profile that sets `watermark_obvious: reject` moves `watermark_p` to the early pass with no
source edit. Eager mode never calls this module.

A slot is early when any rule holds, otherwise late:

* R1 it is not a head: it writes an embedding table that S3 or S4 reads for every content.
* R2 one of its signals is an election criterion of `dedup.representative_order`.
* R3 one of its signals is read by an enabled filter that has a `reject` action (it feeds `not_rejected`) or whose rule
  is run-relative (the cut depends on every image's value, so a subset would move it).
* R4 it is the source or the target of a `run_on` gate.
* R5 one of its signals is read by an enabled filter that can write a flag of `export.remove.flags`.
* R6 one of its signals is read by an enabled filter that shares a flag name with a filter another rule keeps early:
  S5 merges the rows of one (content, flag), so the two cannot be computed in different passes.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

REJECT = "reject"  # protocol-bound: the action name of `profile/enums.py` ACTIONS


@dataclass(frozen=True, slots=True)
class SlotFacts:
    slot: str
    is_head: bool
    signals: tuple[str, ...]  # the `scores.signal` values the slot writes (empty for an embedding slot)
    gate_source: str | None = None  # the slot whose score gates this one (`run_on`), else None


@dataclass(frozen=True, slots=True)
class FilterFacts:
    name: str
    enabled: bool
    signals: tuple[str, ...]  # the S2 signals the filter reads under this profile
    run_relative: bool  # its cut depends on the other images of the run
    actions: Mapping[str, str]  # flag name -> action: every flag the filter can write


@dataclass(frozen=True, slots=True)
class Partition:
    early: tuple[str, ...]
    late: tuple[str, ...]
    reasons: Mapping[str, tuple[str, ...]]  # per early slot, the rules that keep it early


def partition(
    slots: Sequence[SlotFacts],
    filters: Sequence[FilterFacts],
    election_signals: Sequence[str],
    removal_flags: Sequence[str],
) -> Partition:
    """Split `slots` (in slot order) into the early and the late pass; see the module text for the rules."""
    active = [f for f in filters if f.enabled]
    removal = set(removal_flags)
    election = set(election_signals)
    # filters that must see every content: a reject action, a run-relative rule or a removal flag
    pinned: dict[str, str] = {}
    for f in active:
        if REJECT in f.actions.values():
            pinned[f.name] = f"R3 filter {f.name} has a reject action"
        elif f.run_relative:
            pinned[f.name] = f"R3 filter {f.name} is run-relative"
        elif removal & set(f.actions):
            pinned[f.name] = f"R5 filter {f.name} writes a flag of export.remove.flags"
    changed = True
    while changed:  # R6 to a fixed point: a filter that shares a flag with a pinned one is pinned too
        changed = False
        flags_of_pinned = {flag for f in active if f.name in pinned for flag in f.actions}
        for f in active:
            if f.name not in pinned and flags_of_pinned & set(f.actions):
                pinned[f.name] = f"R6 filter {f.name} shares a flag with an early filter"
                changed = True
    reasons: dict[str, list[str]] = {}
    for s in slots:
        why: list[str] = []
        if not s.is_head:
            why.append("R1 not a head")
        if election & set(s.signals):
            why.append("R2 election criterion")
        why.extend(pinned[f.name] for f in active if f.name in pinned and set(f.signals) & set(s.signals))
        if s.gate_source is not None:
            why.append(f"R4 gated by {s.gate_source}")
        if why:
            reasons[s.slot] = why
    for s in slots:  # R4, the other side: the source of a gate is needed by the gated (early) slot
        if s.gate_source is not None:
            reasons.setdefault(s.gate_source, []).append(f"R4 gates {s.slot}")
    names = [s.slot for s in slots]
    return Partition(
        early=tuple(n for n in names if n in reasons),
        late=tuple(n for n in names if n not in reasons),
        reasons={n: tuple(reasons[n]) for n in names if n in reasons},
    )


GATE_SOURCE = "nsfw_level"  # protocol-bound: the slot whose score the detector's `run_on` gate reads


def late_slots_of(values: Mapping[str, Any], slots: Sequence[Any]) -> tuple[str, ...]:
    """The late slot names of a profile mapping; `slots` are the enabled `SlotSpec`s of `GpuPassSettings`."""
    return partition_of(values, slots).late


def partition_of(values: Mapping[str, Any], slots: Sequence[Any]) -> Partition:
    """`partition` of a profile mapping. Reads `filters.*`, `dedup.representative_order` and `export.remove.flags` with
    the vocabularies of their own stages, so a value those stages refuse is refused here too."""
    from curation.flags.errors import FlagsConfigError
    from curation.flags.filters import RUN_RELATIVE, filter_signals
    from curation.flags.settings import CRITERION_SIGNALS, FILTER_NAMES, REPRESENTATIVE_KEYS, filter_settings
    from curation.gpu_pass.settings import DETECTOR_SIGNALS, HEAD_SLOTS, GpuPassConfigError
    from curation.profile.enums import FLAGS, NUDENET_RUN_ALL

    def block(parent: Any, where: str) -> Mapping[str, Any]:
        if not isinstance(parent, Mapping):
            raise GpuPassConfigError(f"{where} must be a mapping (read by gpu_pass.schedule.mode: lazy)")
        return parent

    slot_facts: list[SlotFacts] = []
    for s in slots:
        gated = s.detector is not None and s.detector.run_mode != NUDENET_RUN_ALL
        signals: tuple[str, ...] = () if s.slot not in HEAD_SLOTS else (s.slot,)
        if s.detector is not None:
            signals = tuple(DETECTOR_SIGNALS.values())
        # the one gate S2 has reads the classifier's level (`gpu_pass/shard.py` `_gate_passes`)
        slot_facts.append(SlotFacts(s.slot, s.slot in HEAD_SLOTS, signals, GATE_SOURCE if gated else None))
    filters_block = block(values.get("filters"), "filters")
    try:
        parsed = [filter_settings(filters_block, name) for name in FILTER_NAMES]
    except FlagsConfigError as exc:
        raise GpuPassConfigError(str(exc)) from exc
    filter_facts = [
        FilterFacts(f.name, f.enabled, filter_signals(f), f.name in RUN_RELATIVE, dict(f.actions))
        for f in parsed
    ]
    order = block(values.get("dedup"), "dedup").get("representative_order")
    if not isinstance(order, list | tuple) or any(o not in REPRESENTATIVE_KEYS for o in order):
        raise GpuPassConfigError(
            f"dedup.representative_order must list names from {', '.join(REPRESENTATIVE_KEYS)}, got {order!r}"
        )
    remove = block(block(values.get("export"), "export").get("remove"), "export.remove").get("flags")
    if not isinstance(remove, list | tuple) or any(f not in FLAGS for f in remove):
        raise GpuPassConfigError(f"export.remove.flags must be a list of flag names, got {remove!r}")
    election = [sig for o in order for sig in CRITERION_SIGNALS[o]]
    return partition(slot_facts, filter_facts, election, list(remove))
