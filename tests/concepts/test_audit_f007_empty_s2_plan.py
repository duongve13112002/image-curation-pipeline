"""F-007, R-020/R-037: a folder source with no S2 shards must admit an empty current plan."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from curation.concepts import inputs
from curation.concepts.errors import ConceptsInputError
from curation.gpu_pass.errors import GpuPassInputError


def test_empty_source_has_empty_s2_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # test double: S2 planner on an empty decoded source returns zero jobs; no model is required.
    monkeypatch.setattr(inputs, "stage_hash_of", lambda gpu: "hash")
    monkeypatch.setattr(inputs, "gpu_adoption_of", lambda gpu: None)
    monkeypatch.setattr(inputs, "plan_jobs", lambda store, gpu, ids: [])
    store = cast(Any, SimpleNamespace(project_root=tmp_path))  # test double
    settings = cast(Any, SimpleNamespace(gpu=object()))  # test double
    assert inputs.plan_s2(store, settings, "empty") == []


def test_missing_decode_index_still_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(inputs, "stage_hash_of", lambda gpu: "hash")
    monkeypatch.setattr(inputs, "gpu_adoption_of", lambda gpu: None)

    def missing(*_args: object) -> None:
        raise GpuPassInputError("source 'missing': no decode index")

    monkeypatch.setattr(inputs, "plan_jobs", missing)
    store = cast(Any, SimpleNamespace(project_root=tmp_path))  # test double
    settings = cast(Any, SimpleNamespace(gpu=object()))  # test double
    with pytest.raises(ConceptsInputError, match="no decode index"):
        inputs.plan_s2(store, settings, "missing")


def test_empty_refs_digest_and_folder_counts(tmp_path: Path) -> None:
    # test double: a store exposing only the two members `folder_counts` uses
    store = cast(
        Any, SimpleNamespace(project_root=tmp_path, map_reads=lambda fn, refs: [fn(r) for r in refs])
    )
    assert inputs.s2_digest([]) == inputs.s2_digest(())
    assert inputs.folder_counts(store, []) == {}
