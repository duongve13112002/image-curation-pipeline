"""Typed sentinels: values not known yet (contracts/README.md#profile-contract).

A sentinel is never a string that can pass a numeric or enum check: the validator turns the reserved text into a
`Sentinel` instance only where the schema allows that sentinel, and refuses it everywhere else.
"""

from __future__ import annotations

from dataclasses import dataclass

# protocol-bound: the authoritative list is contracts/README.md#profile-contract.
SENTINEL_NAMES: tuple[str, ...] = (
    "fit_from_gt",
    "fit_from_bench",
    "fit_from_pilot",
    "fit_from_audit",
    "fit_from_reference_outliers",
    "pin_required",
    "deploy_required",
    "design_required",
    "ask_user",
)

FIT_SENTINELS: frozenset[str] = frozenset(n for n in SENTINEL_NAMES if n.startswith("fit_from_"))

# What a person does about each sentinel; used in refusal messages.
SENTINEL_HINTS: dict[str, str] = {
    "fit_from_gt": "produced by the `fit` mode from ground truth (R-004); never typed by hand",
    "fit_from_bench": "produced by a benchmark run (T-002b) and committed with its evidence report",
    "fit_from_pilot": "produced by a pilot run and committed with its evidence report",
    "fit_from_audit": "produced by an audit experiment and committed with its evidence report",
    "fit_from_reference_outliers": "produced by the reference-outlier experiment (T-REFINFO E1) and committed with its "
    "evidence report; until then references are listed with their statistics and no `far` verdict",
    "pin_required": "set the exact model revision",
    "deploy_required": "set the value for this machine or deployment",
    "design_required": "decided by the implementing task with evidence",
    "ask_user": "the PM asks the user for this number (paid call budget)",
}


@dataclass(frozen=True, slots=True)
class Sentinel:
    """A placeholder for a value that is not known yet."""

    name: str

    def __post_init__(self) -> None:
        if self.name not in SENTINEL_NAMES:
            raise ValueError(f"unknown sentinel {self.name!r}")

    def __str__(self) -> str:
        return self.name
