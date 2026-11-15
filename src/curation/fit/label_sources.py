"""`fit.label_sources`: which labelled data the blur, compression and watermark fits read, and which of them decides
(T-SYNTH, decision 221; R-004, R-007).

Three label classes exist and are never mixed: `silver` (a teacher model's labels), `synthetic` (a builder transform
of a gold image; the label is its provenance) and `benchmark` (a downloaded benchmark's own classes). Absent block:
`silver` only, exactly as before this task (a profile written earlier keeps its stage hashes and report bytes).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from curation.profile.sentinels import SENTINEL_NAMES, Sentinel

from .errors import FitConfigError

SOURCES = (
    "silver",
    "synthetic",
    "benchmark",
)  # protocol-bound: the label classes (docs/stages/G-ground-truth.md)
DEFECTS = ("blur", "compression", "watermark")  # protocol-bound: the fits that read these sources
NSFW = "nsfw"  # protocol-bound: the optional NSFW entry of `decisive` and `assumed_prevalence` (silver or benchmark only)
RULE = "label-sources-1"  # artifact-bound: revision of the per-source fit rule, in the stage hash of a block's fits


def _bad(path: str, message: str) -> FitConfigError:
    return FitConfigError(f"{path}: {message}")


@dataclass(frozen=True)
class LabelSources:
    sources: tuple[str, ...]
    decisive: Mapping[str, str]  # defect -> the source whose labels choose the written value
    prevalence: Mapping[
        str, float | None
    ]  # defect -> assumed crawl prevalence in (0, 1); None while a sentinel

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> LabelSources | None:
        """The block of a thawed profile, or None when the profile has none (silver only, as before)."""
        fit = values.get("fit")
        block = fit.get("label_sources") if isinstance(fit, Mapping) else None
        if block is None:
            return None
        path = "fit.label_sources"
        if not isinstance(block, Mapping):
            raise _bad(path, "must be a mapping")
        extra = sorted(set(block) - {"sources", "decisive", "assumed_prevalence"})
        if extra:
            raise _bad(path, f"unknown key(s) {extra}")
        for key in ("sources", "decisive", "assumed_prevalence"):
            if key not in block:
                raise _bad(f"{path}.{key}", "missing")
        sources = block["sources"]
        if (
            not isinstance(sources, list | tuple)
            or not sources
            or len(set(sources)) != len(sources)
            or any(s not in SOURCES for s in sources)
        ):
            raise _bad(f"{path}.sources", f"must be a non-empty list of distinct values of {list(SOURCES)}")
        decisive: dict[str, str] = {}
        prevalence: dict[str, float | None] = {}
        # T-NSFWFIT: `nsfw` is optional and travels in both maps or in neither; absent keys leave every hash as it was
        nsfw_keys = [
            k
            for k in ("decisive", "assumed_prevalence")
            if isinstance(block[k], Mapping) and NSFW in block[k]
        ]
        if nsfw_keys and len(nsfw_keys) != 2:
            raise _bad(
                f"{path}.{nsfw_keys[0]}.{NSFW}",
                "needs its pair: set it in both decisive and assumed_prevalence",
            )
        for name in (*DEFECTS, *((NSFW,) if nsfw_keys else ())):
            d = block["decisive"].get(name) if isinstance(block["decisive"], Mapping) else None
            if not isinstance(d, str) or d not in sources:
                raise _bad(
                    f"{path}.decisive.{name}", f"must be one of the listed sources {list(sources)}, got {d!r}"
                )
            if name == NSFW and d == "synthetic":
                raise _bad(
                    f"{path}.decisive.{name}",
                    "must be `silver` or `benchmark`: no synthetic NSFW label exists",
                )
            decisive[name] = d
            p = (
                block["assumed_prevalence"].get(name)
                if isinstance(block["assumed_prevalence"], Mapping)
                else None
            )
            if isinstance(p, Sentinel) or (isinstance(p, str) and p in SENTINEL_NAMES):
                prevalence[name] = None
            elif isinstance(p, int | float) and not isinstance(p, bool) and math.isfinite(p) and 0 < p < 1:
                prevalence[name] = float(p)
            else:
                raise _bad(
                    f"{path}.assumed_prevalence.{name}",
                    f"must be a number in (0, 1) or a sentinel, got {p!r}",
                )
        return cls(tuple(sources), decisive, prevalence)

    def view(self) -> dict[str, Any]:
        """Every value that changes a per-source fit (hashed into the stage hash of the three fits)."""
        return {
            "rule": RULE,
            "sources": list(self.sources),
            "decisive": dict(self.decisive),
            "assumed_prevalence": {k: v for k, v in self.prevalence.items()},
        }
