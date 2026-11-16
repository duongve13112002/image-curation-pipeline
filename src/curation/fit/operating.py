"""Operating points of the `fit` mode (T-CANDKEYS, decision 245, R-004).

A profile key may hold a value the USER chose instead of a fitted one (for example `concepts.health.min_coherence`, picked
from the fit's curve). `fit.operating_points` names those keys with the decision that records the choice and where the
evidence is. The fit still runs and writes its curve and report, but

- never adopts a value for such a key (`apply`: the result gets the status `operating_point`, its curve stays), and
- releases a fitted value the overlay holds for it (`overlay.merge`), so the user's value stands and a refit cannot
  put a fitted one back over it.

The rule that keeps R-004 visible: an operating point is recorded as such (key, decision, source) and is never listed in
`fitted.keys`, so no report or loader presents it as fitted evidence.

Eligibility (T-CANDKEYS fix 1, R-004): only a key of a fit result that DECLARES it can yield an operating point may be
listed (`health.OPERATING_POINT_KEYS`). Any other key holds a fitted value, and listing it would let a typed number
replace the fit on every refit. `OperatingPoint`, `read_operating_points`, `overlay.merge` and the profile rule
`fit_operating_points` all ask `ineligible_reason`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from .errors import FitConfigError
from .result import OPERATING_POINT, FitResult


def eligible_keys() -> frozenset[str]:
    """The keys a fit result declares it can yield an operating point for. The import is deferred: `health` reads the
    settings module, which reads this one."""
    from .health import OPERATING_POINT_KEYS

    return frozenset(OPERATING_POINT_KEYS)


def ineligible_reason(key: str) -> str | None:
    """None when `key` may be an operating point, else why it may not (a fitted key stays fitted, R-004)."""
    if key in eligible_keys():
        return None
    return (
        f"{key!r} cannot be an operating point: no fit result declares one for it (only the folder-health fit does, "
        f"because gold alone cannot identify its values, T-HEALTHFIT); a fitted key is fitted, never typed (R-004)"
    )


@dataclass(frozen=True)
class OperatingPoint:
    key: str
    decision: int  # the DECISIONS_INDEX row
    source: str

    def __post_init__(self) -> None:
        reason = ineligible_reason(self.key)
        if reason is not None:
            raise FitConfigError(f"fit.operating_points: {reason}")

    def why(self) -> str:
        return f"operating point of decision {self.decision} ({self.source})"


def _bad(where: str, message: str) -> FitConfigError:
    return FitConfigError(f"fit.operating_points{where}: {message}")


def _value_at(values: Mapping[str, Any], dotted: str) -> tuple[bool, Any]:
    node: Any = values
    for part in dotted.split("."):
        if not isinstance(node, Mapping) or part not in node:
            return False, None
        node = node[part]
    return True, node


def read_operating_points(values: Mapping[str, Any]) -> dict[str, OperatingPoint]:
    """{dotted key: point} of the profile; empty when the block is absent. A malformed entry, a key the profile does not
    have, a key no fit result declares eligible, a sentinel (a placeholder is not a user's value) or a key listed twice is refused with its position."""
    fit = values.get("fit")
    raw = fit.get("operating_points") if isinstance(fit, Mapping) else None
    if raw is None:
        return {}
    if not isinstance(raw, Sequence) or isinstance(raw, str) or not raw:
        raise _bad("", "must be a non-empty list")
    out: dict[str, OperatingPoint] = {}
    for i, entry in enumerate(raw):
        at = f"[{i}]"
        if not isinstance(entry, Mapping):
            raise _bad(at, "must be a mapping with keys, decision and source")
        keys, decision, source = entry.get("keys"), entry.get("decision"), entry.get("source")
        if not isinstance(keys, Sequence) or isinstance(keys, str) or not keys:
            raise _bad(f"{at}.keys", f"must be a non-empty list of dotted keys, got {keys!r}")
        if isinstance(decision, bool) or not isinstance(decision, int) or decision < 1:
            raise _bad(f"{at}.decision", f"must be an integer >= 1 (the decision row), got {decision!r}")
        if not isinstance(source, str) or not source.strip():
            raise _bad(f"{at}.source", f"must be a non-empty text, got {source!r}")
        for key in keys:
            if not isinstance(key, str) or not key:
                raise _bad(f"{at}.keys", f"holds {key!r}, which is not a dotted key")
            if key in out:
                raise _bad(f"{at}.keys", f"{key!r} is listed twice")
            exists, value = _value_at(values, key)
            if not exists:
                raise _bad(f"{at}.keys", f"{key!r} names no key of this profile")
            reason = ineligible_reason(key)
            if reason is not None:
                raise _bad(f"{at}.keys", reason)
            if type(value).__name__ == "Sentinel":
                raise _bad(
                    f"{at}.keys",
                    f"{key!r} is still the sentinel {getattr(value, 'name', '?')!r}: an operating point needs a value",
                )
            out[key] = OperatingPoint(key, decision, source)
    return out


def apply_operating_points(
    results: Sequence[FitResult], held: Mapping[str, OperatingPoint]
) -> list[FitResult]:
    """The results with every value for an operating-point key taken out. A result left with no value becomes
    `operating_point`; its curve, counts and notes stay as the evidence the user chose from. Other values stay adopted."""
    if not held:
        return list(results)
    out: list[FitResult] = []
    for r in results:
        dropped = sorted(k for k in r.values if k in held)
        if not dropped:
            out.append(r)
            continue
        kept = {k: v for k, v in r.values.items() if k not in held}
        say = "; ".join(
            f"{k}: {held[k].why()}, the fit's value {r.values[k]!r} is not adopted" for k in dropped
        )
        notes = (*r.notes, say)
        if kept:
            out.append(replace(r, values=kept, notes=notes))
        else:
            out.append(
                replace(
                    r,
                    status=OPERATING_POINT,
                    reason=f"the profile holds the user's operating point for these keys, so the fit adopts nothing ({say})",
                    values={},
                    notes=notes,
                )
            )
    return out
