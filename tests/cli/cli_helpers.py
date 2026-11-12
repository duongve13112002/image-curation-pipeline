"""Profile files of the `curate` tests (test-only): children of the shipped dev smoke profile."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "profile"))

from curation.profile import load_profile  # noqa: E402
from profile_helpers import READY_VALUES, set_path  # noqa: E402

SOURCES = {"sources": [{"id": "crawl", "root": "in", "mode": "folder", "concept_csv": "auto"}]}
# READY_VALUES are arbitrary values only the profile loader checks; these two are refused by S6 and S7's own settings
STAGE_ACCEPTED = {"router.calibrator.kind": "logistic", "vlm.keyword_verification.form": "per_keyword_calls"}


def write_child(root: Path, over: dict[str, Any], name: str = "run.yaml") -> Path:
    """A child of the shipped dev smoke profile with `over` merged in (a dotted key replaces that one leaf); its source root is
    `in/` of the test project, which exists."""
    data: dict[str, Any] = {
        "schema_version": 1,
        "extends": "configs/curation.dev.smoke.yaml",
        "input": dict(SOURCES),
    }
    for dotted, value in over.items():
        set_path(data, dotted, value)
    file = root / name
    file.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return file


def write_ready(root: Path, over: dict[str, Any] | None = None, name: str = "ready.yaml") -> Path:
    """The smoke profile with every sentinel it still holds replaced by a test value (the state after `fit`: every mode accepts
    it), plus `over`. The real pins of the smoke profile and its examples stay as they are."""
    config = load_profile(write_child(root, {}, "_probe.yaml"), project_root=root)
    filled = {s.path: READY_VALUES[s.path] for s in config.sentinels if s.path in READY_VALUES}
    return write_child(root, {**filled, **STAGE_ACCEPTED, **(over or {})}, name)
