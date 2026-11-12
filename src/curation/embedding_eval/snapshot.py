"""One arm of the bake-off frozen to disk: the S2 image vectors and the S3 text vectors of one (model, query text form)
run, so the comparison reads files and never depends on which stage run is current in the store. Reading and writing
need numpy only; `export_arm` (reads the S0, S2 and S3 tables of a project) imports the stages lazily."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

META_FILE = "arm.json"  # protocol-bound: the two files of a snapshot folder
ARRAYS_FILE = "arm.npz"
SNAPSHOT_VERSION = 1  # protocol-bound: layout version of the two files


class SnapshotError(ValueError):
    """A snapshot that is incomplete, inconsistent or of another layout."""


@dataclass(frozen=True, slots=True)
class Arm:
    name: str
    image_model: str  # S2 `model_ref`
    text_model: str  # S3 `text_model_id`
    profile_sha256: str  # the profile file this arm ran with (the run-approval gate is unbound, T-TOOL-4)
    paths: tuple[str, ...]  # `relative_path` of each embedded image
    folders: tuple[str, ...]  # its concept folder
    images: np.ndarray  # (n, dim) float32, L2-normalised by S2
    folder_order: tuple[str, ...]  # concept folders by ordinal
    concept_keywords: tuple[
        tuple[int, ...], ...
    ]  # per concept: rows of `keyword_vectors` of its keywords, in order
    keyword_texts: tuple[str, ...]  # the distinct keyword texts as S3 encoded them
    keyword_vectors: np.ndarray  # (m, dim)
    concept_vectors: dict[str, np.ndarray]  # query kind -> (concepts, dim)
    concept_texts: dict[str, tuple[str, ...]]  # query kind -> text per concept (evidence, not scored)

    def check(self) -> None:
        n, dim = self.images.shape
        if not (len(self.paths) == len(self.folders) == n) or len(set(self.paths)) != n:
            raise SnapshotError(f"arm {self.name!r}: one distinct path and folder per image vector required")
        if self.keyword_vectors.shape != (len(self.keyword_texts), dim):
            raise SnapshotError(
                f"arm {self.name!r}: keyword vectors do not match the keyword texts or the width"
            )
        if len(self.concept_keywords) != len(self.folder_order):
            raise SnapshotError(f"arm {self.name!r}: one keyword list per concept folder required")
        for kind, vec in self.concept_vectors.items():
            if vec.shape != (len(self.folder_order), dim):
                raise SnapshotError(
                    f"arm {self.name!r}: concept vectors of kind {kind!r} have shape {vec.shape}"
                )
        if any(f not in self.folder_order for f in self.folders):
            raise SnapshotError(f"arm {self.name!r}: an image names a folder that is not a concept")


def save_arm(arm: Arm, directory: Path) -> None:
    arm.check()
    directory.mkdir(parents=True, exist_ok=True)
    meta: dict[str, Any] = {
        "version": SNAPSHOT_VERSION,
        "name": arm.name,
        "image_model": arm.image_model,
        "text_model": arm.text_model,
        "profile_sha256": arm.profile_sha256,
        "paths": list(arm.paths),
        "folders": list(arm.folders),
        "folder_order": list(arm.folder_order),
        "concept_keywords": [list(k) for k in arm.concept_keywords],
        "keyword_texts": list(arm.keyword_texts),
        "concept_texts": {k: list(v) for k, v in arm.concept_texts.items()},
        "kinds": sorted(arm.concept_vectors),
    }
    (directory / META_FILE).write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    arrays: dict[str, Any] = {
        "images": arm.images.astype(np.float32),
        "keyword_vectors": arm.keyword_vectors.astype(np.float32),
        **{f"kind_{k}": v.astype(np.float32) for k, v in arm.concept_vectors.items()},
    }
    np.savez(directory / ARRAYS_FILE, **arrays)


def load_arm(directory: Path) -> Arm:
    try:
        meta = json.loads((directory / META_FILE).read_text(encoding="utf-8"))
        arrays = np.load(directory / ARRAYS_FILE)
    except (OSError, ValueError) as exc:
        raise SnapshotError(f"{directory}: cannot read the snapshot ({exc})") from exc
    if meta.get("version") != SNAPSHOT_VERSION:
        raise SnapshotError(
            f"{directory}: snapshot version {meta.get('version')!r}, expected {SNAPSHOT_VERSION}"
        )
    arm = Arm(
        name=meta["name"],
        image_model=meta["image_model"],
        text_model=meta["text_model"],
        profile_sha256=meta["profile_sha256"],
        paths=tuple(meta["paths"]),
        folders=tuple(meta["folders"]),
        images=arrays["images"],
        folder_order=tuple(meta["folder_order"]),
        concept_keywords=tuple(tuple(k) for k in meta["concept_keywords"]),
        keyword_texts=tuple(meta["keyword_texts"]),
        keyword_vectors=arrays["keyword_vectors"],
        concept_vectors={k: arrays[f"kind_{k}"] for k in meta["kinds"]},
        concept_texts={k: tuple(v) for k, v in meta["concept_texts"].items()},
    )
    arm.check()
    return arm
