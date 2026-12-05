"""F-061, R-031: a probe with no folder sources must finish without requiring S4 clusters."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from c_helpers import FOLDER_MODE
from curation.concepts.discover import FolderRules
from curation.concepts.errors import ConceptsConfigError
from curation.dedup.errors import DedupStale
from curation.probe import run
from curation.probe.errors import ProbeConfigError


def test_empty_source_probe_needs_no_clusters(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # test double: simulate an unfitted S4 dependency while exercising run_probe itself.
    def stale(*_args: object) -> Any:
        raise DedupStale("unfitted")

    monkeypatch.setattr(run, "cluster_map", stale)
    concepts = cast(
        Any, SimpleNamespace(main=SimpleNamespace(identity=lambda: {}), sources=[])
    )  # test double
    probe = cast(Any, SimpleNamespace(enabled=True, stage_view=lambda: {}))  # test double
    report = run.run_probe(cast(Any, None), concepts, probe, cast(Any, None), run_id="test")
    assert report.sources == {}


def test_empty_source_probe_skips_scheduler_and_keeps_stage_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_nodes(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("run_nodes must not run when concepts.sources is empty")

    monkeypatch.setattr(run, "run_nodes", fail_nodes)
    concepts = cast(
        Any, SimpleNamespace(main=SimpleNamespace(identity=lambda: {"m": 1}), sources=[])
    )  # test double
    probe = cast(Any, SimpleNamespace(enabled=True, stage_view=lambda: {"p": 1}))  # test double
    report = run.run_probe(cast(Any, None), concepts, probe, cast(Any, None), run_id="test")
    assert report.stage_hash.startswith("sha256:")
    assert report.executions == []
    assert report.sources == {}


def test_disabled_probe_with_empty_sources_is_still_refused() -> None:
    concepts = cast(
        Any, SimpleNamespace(main=SimpleNamespace(identity=lambda: {}), sources=[])
    )  # test double
    probe = cast(Any, SimpleNamespace(enabled=False, view=lambda: {}))  # test double
    with pytest.raises(ProbeConfigError, match="enabled is false"):
        run.run_probe(cast(Any, None), concepts, probe, cast(Any, None), run_id="test")


def test_source_mode_override_and_refusal() -> None:
    def values(mode: str) -> dict[str, Any]:
        return {
            "input": {
                "sources": [
                    {"id": "s1", "root": "images", "mode": mode, "concept_csv": None, "info_root": None}
                ],
                "folder_mode": FOLDER_MODE,
            }
        }

    folder_rules = FolderRules.from_values(values("folder"))
    assert tuple(s.mode for s in folder_rules.sources) == ("folder",)
    free_rules = FolderRules.from_values(values("free_style"))
    assert tuple(s.mode for s in free_rules.sources) == ("free_style",)
    with pytest.raises(ConceptsConfigError, match=r"input\.sources\[0\]\.mode"):
        FolderRules.from_values(values("invalid"))
