"""A built world for the scenario tests: every scenario built once from the synthetic gold tree, plus an oracle.

The oracle reads the gold files directly and applies the stage document's rules by hand (tests/ground_truth/
gt_helpers.keywords_of); it shares no code with the builder, so a row that matches it is evidence, not an echo.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gt_helpers import GOLD_SPEC, crawl_files, gt_values, keywords_of, open_store, settings_of

from curation.ground_truth import LoadedScenario, ScenarioResult, build_all, load_scenario
from curation.storage import Storage


@dataclass
class GoldOracle:
    root: Path
    files: dict[str, bytes] = field(default_factory=dict)  # "folder/name" -> bytes

    def __post_init__(self) -> None:
        for folder in sorted(p for p in self.root.iterdir() if p.is_dir()):
            for f in sorted(folder.iterdir()):
                self.files[f"{folder.name}/{f.name}"] = f.read_bytes()

    def keywords(self, folder: str) -> list[str]:
        return keywords_of(folder)

    def sha(self, rel: str) -> str:
        return hashlib.sha256(self.files[rel]).hexdigest()


@dataclass
class World:
    project: Path
    store: Storage
    results: dict[str, list[ScenarioResult]]
    loaded: dict[str, list[LoadedScenario]]
    gold: GoldOracle

    def one(self, kind: str) -> LoadedScenario:
        return self.loaded[kind][0]

    def crawl(self, kind: str) -> dict[str, bytes]:
        root = self.one(kind).root
        assert root is not None
        return crawl_files(self.project, root)

    def rows(self, kind: str) -> dict[str, dict[str, Any]]:
        return {r["occurrence_id"]["relative_path"]: r for r in self.one(kind).labels}

    def steps(self, kind: str) -> list[dict[str, Any]]:
        import json

        steps: list[dict[str, Any]] = json.loads(self.one(kind).scenario["steps"])
        return steps


def build_world(project: Path, values: dict[str, Any] | None = None) -> World:
    store = open_store(project)
    results = build_all(settings_of(values or gt_values()), store, project)
    by_kind: dict[str, list[ScenarioResult]] = {}
    loaded: dict[str, list[LoadedScenario]] = {}
    for r in results:
        by_kind.setdefault(r.kind, []).append(r)
        scenario = load_scenario(store, r.scenario_id)
        assert scenario is not None
        loaded.setdefault(r.kind, []).append(scenario)
    return World(project, store, by_kind, loaded, GoldOracle(project / "gold"))


def folder_of(path: str) -> str:
    return path.split("/")[0] if "/" in path else ""


def spec_folders() -> list[str]:
    return list(GOLD_SPEC)
