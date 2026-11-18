"""Held partners of the ordered pairs the NSFW and dedup fits adopt one cut of (T-HELDPAIRS, decision 314; R-004, R-031).

A fit that adopts one cut of an ordered pair without the other leaves the profile's old partner in the merged overlay (the
merge keeps a key this run does not adopt), and the reload then runs every profile rule on the result. So the cut must be
checked against the partner the overlay holds, read from the overlay view the reload checks (`cal_settings.overlay_view`),
never from `--profile`. The pairs and their rules (`profile/rules.py`), all of which accept equality:

- `filters.nsfw.nudenet_cuts.suggestive` <= `filters.nsfw.nudenet_cuts.explicit` (`nudenet_cuts`);
- `dedup.near_dup` at least as tight as `dedup.possible_dup_band` on both signals (`possible_dup_band_bounds`): the band's
  hamming bound is not below the near's, its cosine bound not above it;
- `dedup.crop_copies.band.sscd_cosine_min` not above `dedup.near_dup.sscd_cosine_min` (`crop_copies_band_bounds`).

A sentinel or an absent key is not held. A value that cannot be a bound (or an overlay that does not load) is recorded with a
reason that names the full key, and the cut that needs it is refused rather than adopted against a guess; nothing is clamped.
A held value changes what the fit adopts, so it enters the stage hash of its own job, and only when held: a profile that
holds none keeps every hash and every result byte.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from curation.profile.sentinels import Sentinel

NUDE_SUGGESTIVE = "filters.nsfw.nudenet_cuts.suggestive"
NUDE_EXPLICIT = "filters.nsfw.nudenet_cuts.explicit"
BAND_HAMMING = "dedup.possible_dup_band.phash_hamming_max"
BAND_COSINE = "dedup.possible_dup_band.sscd_cosine_min"
CROP_COSINE = "dedup.crop_copies.band.sscd_cosine_min"

NUDENET_KEYS = (NUDE_SUGGESTIVE, NUDE_EXPLICIT)
DEDUP_KEYS = (BAND_HAMMING, BAND_COSINE, CROP_COSINE)
_INTEGER_KEYS = frozenset({BAND_HAMMING})  # the one key whose profile type is an integer (`profile/model.py`)


@dataclass(frozen=True)
class HeldCuts:
    """What the overlay holds for some keys. `values`: (key, number) of each key held as a number; `problems`: (key,
    reason) of each key held as something else, or of every key when the overlay does not load. Both sorted by key."""

    values: tuple[tuple[str, float], ...] = ()
    problems: tuple[tuple[str, str], ...] = ()

    def value(self, key: str) -> float | None:
        return dict(self.values).get(key)

    def problem(self, key: str) -> str | None:
        return dict(self.problems).get(key)

    def view(self, name: str) -> dict[str, Any]:
        """The stage-hash entry: empty when nothing is held, so an unheld profile keeps its hash."""
        if not self.values and not self.problems:
            return {}
        out: dict[str, Any] = {}
        if self.values:
            out["values"] = dict(self.values)
        if self.problems:
            out["problems"] = dict(self.problems)
        return {name: out}


def _read(view: Mapping[str, Any], key: str) -> tuple[float | None, str | None]:
    """(number, None) when `key` is held as a number, (None, None) when it is absent or a sentinel, (None, reason) else."""
    node: Any = view
    parts = key.split(".")
    for depth, part in enumerate(parts):
        if node is None or isinstance(node, Sentinel):
            return None, None  # an unfitted parent (a sentinel stands for the whole mapping) holds nothing
        if not isinstance(node, Mapping):
            return None, f"{'.'.join(parts[:depth])} is held as {node!r}, which is not a mapping"
        node = node.get(part)
    if node is None or isinstance(node, Sentinel):
        return None, None
    if isinstance(node, bool) or not isinstance(node, int | float) or not math.isfinite(node):
        return None, f"{key} is held as {node!r}, which is not a finite number"
    if key in _INTEGER_KEYS and (not isinstance(node, int) or node < 0):
        return None, f"{key} is held as {node!r}, which is not a non-negative integer"
    return float(node), None


def held_cuts(view: Mapping[str, Any] | str | None, keys: tuple[str, ...]) -> HeldCuts:
    """The held `keys` of the overlay view. `None`: no overlay view was given (a caller that holds nothing); a string is
    the reason the overlay does not load, which refuses every key that is needed."""
    if view is None:
        return HeldCuts()
    if isinstance(view, str):
        return HeldCuts(problems=tuple(sorted((k, view) for k in keys)))
    values: list[tuple[str, float]] = []
    problems: list[tuple[str, str]] = []
    for key in sorted(keys):
        value, problem = _read(view, key)
        if value is not None:
            values.append((key, value))
        elif problem is not None:
            problems.append((key, problem))
    return HeldCuts(tuple(values), tuple(problems))


def held_nudenet(view: Mapping[str, Any] | str | None) -> HeldCuts:
    return held_cuts(view, NUDENET_KEYS)


def held_dedup(view: Mapping[str, Any] | str | None) -> HeldCuts:
    return held_cuts(view, DEDUP_KEYS)


def holds_any(view: Mapping[str, Any] | str | None) -> bool:
    """Whether the overlay view holds (or fails to give) any key these fits read: only then does `run_fit` hand it on, so a
    run with nothing held calls `run_experiments` exactly as before."""
    return any(h.values or h.problems for h in (held_nudenet(view), held_dedup(view)))


def nudenet_refusal(adopted: Mapping[str, float], held: HeldCuts | None) -> tuple[str | None, str | None]:
    """(refusal, note) for the NudeNet cuts this run adopts. Only a lone cut has a partner the overlay keeps: with both
    adopted (or none) the in-run order check decides. A cut above its held partner (suggestive over the held explicit, or
    explicit under the held suggestive) is refused naming both keys; a lone cut with a held partner on the right side gets
    a note; an unheld partner changes nothing (both None)."""
    if held is None or len(adopted) != 1:
        return None, None
    [(key, cut)] = adopted.items()
    other = NUDE_EXPLICIT if key == NUDE_SUGGESTIVE else NUDE_SUGGESTIVE
    problem = held.problem(other)
    if problem is not None:
        return (
            f"{key} {cut:.6g} is adopted alone and its partner {other} cannot be read from the overlay ({problem}): "
            f"the profile rule nudenet_cuts (suggestive <= explicit) cannot be checked, so the cut is not adopted"
        ), None
    partner = held.value(other)
    if partner is None:
        return None, None
    low, high = (cut, partner) if key == NUDE_SUGGESTIVE else (partner, cut)
    if low > high:
        return (
            f"{key} {cut:.6g} would sit on the wrong side of the held {other} {partner:.6g} (the overlay keeps it): the "
            f"profile rule nudenet_cuts needs suggestive <= explicit, so the cut is not adopted"
        ), None
    return (
        None,
        f"{key} {cut:.6g} was checked against the held {other} {partner:.6g}: suggestive <= explicit holds",
    )
