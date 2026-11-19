"""Public sets and defect pools: discovery of source images, read in place (S41), seeded and deterministic.

A public set is `<root>/<class>/<images>` (the `data/datasets/<set>/gold/` layout); a class folder holds its images
and possibly files that are not images (filtered by extension). A defect pool is any tree of images; the pool's
`defect` names the soft defect its images are known to carry from their provenance (R-007).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from curation.ground_truth.rng import Stream

from .spec import CorpusSpec, SpecError

POOL = ""  # class key of a defect-pool image: it belongs to no topic


@dataclass(frozen=True)
class SrcItem:
    item_id: str  # "<set>/<class>/<file name>", stable across machines
    dataset: str
    cls: str  # class folder name; POOL for a pool image
    path: str  # absolute path, read only
    seen: bool  # the set was used by an earlier fit
    pool_defect: str  # "none" or the soft defect the pool's provenance gives

    @property
    def key(self) -> tuple[str, str]:
        return (self.dataset, self.cls)


def fold(text: str) -> str:
    """Keyword comparison as the pipeline folds it (NFC, casefold, NFC)."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold())


def humanize(cls: str) -> str:
    """The English-ish keyword of a class folder name by structure: drop a numeric prefix and a `-101` suffix, turn
    separators into spaces (a naming convention of the public sets, not a word list)."""
    text = re.sub(r"^\d+\.", "", cls)
    text = re.sub(r"-101$", "", text)
    return re.sub(r"[-_]+", " ", text).strip() or cls


def _wanted(path: Path, exts: set[str]) -> bool:
    return path.is_file() and path.suffix.lower() in exts


def discover_set(spec: CorpusSpec, entry: Mapping[str, Any]) -> dict[str, list[SrcItem]]:
    """Class name -> its images (sorted by name), for `max_classes` classes picked by the seeded stream."""
    root = spec.source_roots[entry["name"]]
    exts = {e.lower() for e in entry["extensions"]}
    classes: dict[str, list[SrcItem]] = {}
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        files = sorted(f for f in d.iterdir() if _wanted(f, exts))
        if files:
            classes[d.name] = [
                SrcItem(
                    f"{entry['name']}/{d.name}/{f.name}",
                    entry["name"],
                    d.name,
                    str(f),
                    entry["seen_by_earlier_fits"],
                    "none",
                )
                for f in files
            ]
    if not classes:
        raise SpecError(f"public set {entry['name']!r}: no class folder with images under {str(root)!r}")
    picked = Stream(spec["seed"], "classes", entry["name"]).sample(sorted(classes), entry["max_classes"])
    return {c: classes[c] for c in sorted(picked)}


def discover_pool(spec: CorpusSpec, entry: Mapping[str, Any]) -> list[SrcItem]:
    root = spec.source_roots[entry["name"]]
    exts = {e.lower() for e in entry["extensions"]}
    files = sorted(f for f in root.rglob("*") if _wanted(f, exts))
    chosen = Stream(spec["seed"], "pool", entry["name"]).sample(files, entry["take"])
    return [
        SrcItem(
            f"{entry['name']}/{f.relative_to(root).as_posix()}",
            entry["name"],
            POOL,
            str(f),
            False,
            entry["defect"],
        )
        for f in sorted(chosen)
    ]
