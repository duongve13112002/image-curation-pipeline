"""F-043 / R-031: identical sealed pair imports must reuse the committed shard attempt."""

import importlib
import sys
from pathlib import Path
from typing import Any

import pytest

from curation.ground_truth.concept_review import CONCEPT_STAGE, import_pairs
from curation.storage import shard_id_for

root = Path(__file__).resolve().parents[2]
for directory in ("tests/review", "tests/decision", "tests"):
    sys.path.insert(0, str(root / directory))

fixture: Any = importlib.import_module("test_noise_pair_review")


def test_reimport_reuses_attempt(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    # test double: wrap the existing real sealed-import fixture to inspect both real commits.
    def twice(store: Any, run_id: str, families: dict[str, str], minimum: int) -> Any:
        report = import_pairs(store, run_id, families, minimum)
        shard = shard_id_for("final", run_id)
        before = store.read_state(CONCEPT_STAGE, shard).attempt_id
        import_pairs(store, run_id, families, minimum)
        after = store.read_state(CONCEPT_STAGE, shard).attempt_id
        assert after == before
        return report

    monkeypatch.setattr(fixture, "import_pairs", twice)
    fixture.test_blind_export_sealed_import_and_resume(tmp_path_factory.mktemp("r"))


def test_reimport_commits_new_attempt_when_inputs_change(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    def changed(store: Any, run_id: str, families: dict[str, str], minimum: int) -> Any:
        report = import_pairs(store, run_id, families, minimum)
        shard = shard_id_for("final", run_id)
        before = store.read_state(CONCEPT_STAGE, shard).attempt_id
        changed_families = {**families, "extra-model": "extra-family"}
        import_pairs(store, run_id, changed_families, minimum)
        after = store.read_state(CONCEPT_STAGE, shard).attempt_id
        assert after != before
        return report

    monkeypatch.setattr(fixture, "import_pairs", changed)
    fixture.test_blind_export_sealed_import_and_resume(tmp_path_factory.mktemp("c"))
