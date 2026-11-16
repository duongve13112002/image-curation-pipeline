"""`runtime.adopt_stale_config`: the stages whose committed shards a resume keeps when only their config changed
(T-ADOPTSTALE, decision 265). A pure validator; the profile rule (`rules.py`) and the stage settings both call it.

The names are the state stage names (`registry/state/<stage>/...`). Only a per-shard stage can have shards kept: a global
stage, or a stage that is one shard (S5 `flags`, S4, S6 to S9), has nothing to keep per shard and always reruns.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

KEY = "runtime.adopt_stale_config"
# protocol-bound: state stage names of the per-shard stages that write `hash_parts` (S0/S1, S2, S3 scoring)
ADOPTABLE_STAGES: tuple[str, ...] = ("decode", "gpu_pass", "concept_scores")


def adopt_problems(value: Any) -> list[tuple[int | None, str]]:
    """(item index or None, message) for every defect of the list; an empty list is valid and means "keep nothing"."""
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        return [(None, f"{KEY} must be a list of stage names")]
    problems: list[tuple[int | None, str]] = []
    seen: dict[str, int] = {}
    for i, item in enumerate(value):
        if not isinstance(item, str):
            problems.append((i, "must be a stage name (text)"))
            continue
        if item not in ADOPTABLE_STAGES:
            problems.append(
                (
                    i,
                    f"{item!r} cannot have shards kept: only the per-shard stages {', '.join(ADOPTABLE_STAGES)} can; "
                    "an unknown name, a global stage and a one-shard stage (S5 flags, S4, S6 to S9) always rerun",
                )
            )
        elif item in seen:
            problems.append((i, f"repeats the item at index {seen[item]}"))
        seen.setdefault(item, i)
    return problems


def parse_adopt_list(runtime: Any) -> tuple[str, ...]:
    """The validated tuple from a profile `runtime` mapping; an absent key is the empty list (behaviour unchanged).
    Raises `ValueError` with the first problem."""
    if not isinstance(runtime, dict) or "adopt_stale_config" not in runtime:
        return ()
    value = runtime["adopt_stale_config"]
    problems = adopt_problems(value)
    if problems:
        index, message = problems[0]
        where = KEY if index is None else f"{KEY}[{index}]"
        raise ValueError(message if index is None else f"{where}: {message}")
    return tuple(value)
