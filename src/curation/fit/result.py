"""What a fit returns: one `FitResult` per experiment, every number with its interval and counts (decision 71).

Statuses (the report and the overlay use these words, never a softer one):

- `fitted`: the value comes from the dev split and the test split confirmed it;
- `start_retained`: the experiment could not move the value away from its `start` (the cap lies beyond it); the value is
  the `start`, and the evidence says "not contradicted by gold", which is weaker than "fitted";
- `unconfirmed`: a dev value exists but the test split did not confirm it; the sentinel stays;
- `not_run`: the data cannot support the fit (too few items, no separating setting, a missing prerequisite); the
  sentinel stays and `reason` says why with the counts;
- `operating_point` (T-CANDKEYS, decision 245): the profile holds a value the user chose for these keys (`fit.operating_points`),
  so the fit keeps its curve as evidence but adopts nothing; the user's value stays;
- `evidence_only` (T-CANDEXT fix round 1, decisions 253 and 256): the cut is fitted and confirmed, but another step owns the
  key (`owned.OWNED_KEYS`), so the fit adopts nothing; the value stays in `data["evidence_values"]` of the record, where that
  step reads it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from .intervals import interval

FITTED = "fitted"
START_RETAINED = "start_retained"
UNCONFIRMED = "unconfirmed"
NOT_RUN = "not_run"
OPERATING_POINT = "operating_point"
EVIDENCE_ONLY = "evidence_only"
STATUSES = (FITTED, START_RETAINED, UNCONFIRMED, NOT_RUN, OPERATING_POINT, EVIDENCE_ONLY)
ADOPTED = (FITTED, START_RETAINED)
EVIDENCE_VALUES = (
    "evidence_values"  # protocol-bound: the `data` field that keeps an evidence-only result's value
)

DEV = "dev"  # protocol-bound: `labels_gt.split` values (docs/stages/G-ground-truth.md)
TEST = "test"


@dataclass(frozen=True)
class Metric:
    """A proportion k / n on one split with its interval."""

    name: str
    split: str
    k: int
    n: int
    lower: float
    upper: float

    @property
    def rate(self) -> float | None:
        return None if self.n == 0 else self.k / self.n

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "split": self.split,
            "k": self.k,
            "n": self.n,
            "rate": self.rate,
            "lower": self.lower,
            "upper": self.upper,
        }


def metric(name: str, split: str, k: int, n: int, method: str, confidence: float) -> Metric:
    lo, hi = interval(k, n, method, confidence)
    return Metric(name, split, k, n, lo, hi)


@dataclass(frozen=True)
class FitResult:
    """One experiment. `values` maps dotted profile keys to the values to write (empty unless adopted)."""

    name: str
    status: str
    reason: str
    values: Mapping[str, Any] = field(default_factory=dict)
    target: Mapping[str, Any] = field(default_factory=dict)
    counts: Mapping[str, Any] = field(default_factory=dict)
    metrics: tuple[Metric, ...] = ()
    curve: tuple[Mapping[str, Any], ...] = ()
    data: Mapping[str, Any] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    tables: Mapping[str, tuple[Mapping[str, Any], ...]] = field(default_factory=dict)  # extra Parquet exports
    # fitted artifact files (plain name directly under the data root -> JSON document without its run identity); kept in
    # the resume record, written by `artifacts.write_artifacts` once the run id and the evidence path are known (T-022b)
    artifacts: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"unknown fit status {self.status!r}")
        if self.values and self.status not in ADOPTED:
            raise ValueError("only a fitted or start-retained result carries values")

    @property
    def adopted(self) -> bool:
        return self.status in ADOPTED and bool(self.values)

    def to_json(self, *, full: bool = False) -> dict[str, Any]:
        """The summary of the report; `full` adds the curve and the export tables (the resume record)."""
        body: dict[str, Any] = {
            "name": self.name,
            "status": self.status,
            "reason": self.reason,
            "values": dict(self.values),
            "target": dict(self.target),
            "counts": dict(self.counts),
            "metrics": [m.to_json() for m in self.metrics],
            "data": dict(self.data),
            "notes": list(self.notes),
            "curve_rows": len(self.curve),
        }
        if full:
            body["curve"] = [dict(r) for r in self.curve]
            body["tables"] = {k: [dict(r) for r in rows] for k, rows in self.tables.items()}
            body["artifacts"] = {k: dict(v) for k, v in self.artifacts.items()}
        return body

    @classmethod
    def from_json(cls, body: Mapping[str, Any]) -> FitResult:
        return cls(
            name=body["name"],
            status=body["status"],
            reason=body["reason"],
            values=body["values"],
            target=body["target"],
            counts=body["counts"],
            metrics=tuple(
                Metric(m["name"], m["split"], m["k"], m["n"], m["lower"], m["upper"]) for m in body["metrics"]
            ),
            curve=tuple(body.get("curve", ())),
            data=body["data"],
            notes=tuple(body["notes"]),
            tables={k: tuple(rows) for k, rows in body.get("tables", {}).items()},
            artifacts=dict(body.get("artifacts", {})),
        )


def not_run(name: str, reason: str, **kwargs: Any) -> FitResult:
    return FitResult(name=name, status=NOT_RUN, reason=reason, **kwargs)


def evidence_only(result: FitResult, owner: str) -> FitResult:
    """A fitted result whose keys another step owns: no value is adopted, the values move to `data["evidence_values"]`.
    Any other status (unconfirmed, not_run) has no value and stays as it is."""
    if result.status not in ADOPTED or not result.values:
        return result
    say = (
        f"the cut is fitted and confirmed, but {', '.join(sorted(result.values))} is adopted only by `{owner}` "
        "(decisions 253 and 256), so this fit keeps the value as evidence and writes nothing to the overlay"
    )
    return replace(
        result,
        status=EVIDENCE_ONLY,
        reason=f"{say}; {result.reason}",
        values={},
        data={**result.data, EVIDENCE_VALUES: dict(result.values)},
    )


EPS = 1e-9  # numeric tolerance of a share compared with a target (float representation), not a threshold


def meets(k: int, n: int, target: float, rule: str, method: str, confidence: float) -> bool:
    """The confirmation rule of `fit.confirm`: the point estimate of k / n (or the lower bound of its interval) reaches
    `target`. An empty set never confirms."""
    if n == 0:
        return False
    if rule == "point_estimate":
        return k / n >= target - EPS
    lo, _ = interval(k, n, method, confidence)
    return lo >= target - EPS
