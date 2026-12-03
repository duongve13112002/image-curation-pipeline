"""Plan-only commands must open their existing data root read-only."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from curation.ground_truth import concept_judge_cli, keyword_judge_cli, silver_cli, silver_judge_cli
from curation.ground_truth.keyword_review import KeywordJudgingSettings
from curation.ground_truth.silver import SilverSettings
from curation.review.agent_settings import AgentSettings
from curation.storage import Storage, StorageSettings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "storage"))
from storage_helpers import settings_of, storage_values


def snapshot(root: Path) -> dict[Path, bytes | None]:
    return {p.relative_to(root): p.read_bytes() if p.is_file() else None for p in root.rglob("*")}


@pytest.mark.parametrize(
    "command", ["keyword-export", "keyword-judge", "silver", "silver-judge", "pair-export", "pair-judge"]
)
def test_plan_opens_read_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str) -> None:
    class Opened(Exception):
        pass

    def read_only(*args: object, **kwargs: object) -> None:
        raise Opened

    def writable(*args: object, **kwargs: object) -> None:
        pytest.fail("plan opened writable storage")

    monkeypatch.setattr(Storage, "open_read_only", read_only)
    monkeypatch.setattr(Storage, "open", writable)
    monkeypatch.setattr(StorageSettings, "from_config", lambda *_: object())
    monkeypatch.setattr(KeywordJudgingSettings, "from_config", lambda *_: object())
    monkeypatch.setattr(SilverSettings, "from_config", lambda *_: object())
    monkeypatch.setattr(AgentSettings, "from_config", lambda *_a, **_k: object())
    for module in (concept_judge_cli, keyword_judge_cli, silver_cli, silver_judge_cli):
        monkeypatch.setattr(module, "load_profile", lambda *_a, **_k: SimpleNamespace(values={}))
    monkeypatch.setattr(keyword_judge_cli, "thaw", lambda *_: {})
    monkeypatch.setattr(silver_judge_cli, "thaw", lambda *_: {})
    from curation.ground_truth import keyword_judge

    monkeypatch.setattr(keyword_judge, "keyword_families", lambda *_: {})
    monkeypatch.setattr(keyword_judge, "min_judges_of", lambda *_: 2)
    monkeypatch.setattr(concept_judge_cli, "keyword_families", lambda *_: {})
    monkeypatch.setattr(concept_judge_cli, "min_judges_of", lambda *_: 2)
    with pytest.raises(Opened):
        if command == "keyword-export":
            keyword_judge_cli.run_export_command(tmp_path / "p", tmp_path, "run", ["s"], True)
        elif command == "keyword-judge":
            keyword_judge_cli.run_judge_command(tmp_path / "p", tmp_path, "run", True)
        elif command == "silver":
            silver_cli.run_silver_command(tmp_path / "p", tmp_path, "run", ["s"], True)
        elif command == "silver-judge":
            silver_judge_cli.run_judge_command(tmp_path / "p", tmp_path, "run", True)
        else:
            concept_judge_cli.run_command(command, tmp_path / "p", tmp_path, "run", plan_only=True)


@pytest.mark.parametrize("command", ["keyword-judge", "silver-judge", "pair-judge"])
def test_judge_plans_complete_on_real_read_only_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    from curation.ground_truth import keyword_judge

    data = tmp_path / "data"
    data.mkdir()
    (data / "sentinel").write_bytes(b"unchanged")
    settings = settings_of(storage_values(tmp_path))
    monkeypatch.setattr(StorageSettings, "from_config", lambda *_: settings)
    monkeypatch.setattr(AgentSettings, "from_config", lambda *_a, **_k: SimpleNamespace(providers=[]))
    monkeypatch.setattr(keyword_judge, "keyword_families", lambda *_: {})
    monkeypatch.setattr(keyword_judge, "min_judges_of", lambda *_: 2)
    monkeypatch.setattr(concept_judge_cli, "keyword_families", lambda *_: {})
    monkeypatch.setattr(concept_judge_cli, "min_judges_of", lambda *_: 2)
    for module in (concept_judge_cli, keyword_judge_cli, silver_judge_cli):
        monkeypatch.setattr(module, "load_profile", lambda *_a, **_k: SimpleNamespace(values={}))
    monkeypatch.setattr(keyword_judge_cli, "thaw", lambda *_: {})
    monkeypatch.setattr(silver_judge_cli, "thaw", lambda *_: {})
    monkeypatch.setattr(concept_judge_cli, "thaw", lambda *_: {})
    before = snapshot(data)
    if command == "keyword-judge":
        result = keyword_judge_cli.run_judge_command(tmp_path / "p", tmp_path, "run", True)
    elif command == "silver-judge":
        result = silver_judge_cli.run_judge_command(tmp_path / "p", tmp_path, "run", True)
    else:
        result = concept_judge_cli.run_command(command, tmp_path / "p", tmp_path, "run", plan_only=True)
    assert result == 0
    assert snapshot(data) == before


@pytest.mark.parametrize("command", ["keyword-export", "silver"])
def test_selection_plans_complete_on_real_read_only_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / "sentinel").write_bytes(b"unchanged")
    settings = settings_of(storage_values(tmp_path))
    monkeypatch.setattr(StorageSettings, "from_config", lambda *_: settings)
    monkeypatch.setattr(KeywordJudgingSettings, "from_config", lambda *_: SimpleNamespace(seed=1))
    monkeypatch.setattr(
        SilverSettings, "from_config", lambda *_: SimpleNamespace(max_images=None, chunk_images=1)
    )
    monkeypatch.setattr(keyword_judge_cli, "load_profile", lambda *_a, **_k: object())
    monkeypatch.setattr(silver_cli, "load_profile", lambda *_a, **_k: object())
    before = snapshot(data)
    if command == "keyword-export":
        result = keyword_judge_cli.run_export_command(tmp_path / "p", tmp_path, "run", [], True)
    else:
        result = silver_cli.run_silver_command(tmp_path / "p", tmp_path, "run", [], True)
    assert result == 0
    assert snapshot(data) == before


def test_pair_export_plan_completes_on_real_read_only_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pyarrow.parquet as pq

    from curation.fit import cal_inputs
    from curation.ground_truth import concept_pairs
    from curation.ground_truth.concept_pairs import pair_table

    data = tmp_path / "data"
    data.mkdir()
    (data / "sentinel").write_bytes(b"unchanged")
    pairs = tmp_path / "pairs.parquet"
    pq.write_table(pair_table([]), pairs)
    settings = settings_of(storage_values(tmp_path))
    monkeypatch.setattr(StorageSettings, "from_config", lambda *_: settings)
    monkeypatch.setattr(concept_judge_cli, "load_profile", lambda *_a, **_k: SimpleNamespace(get=lambda _: 1))
    monkeypatch.setattr(
        cal_inputs, "load_scenario", lambda *_: SimpleNamespace(scenario={"gold_fingerprint": "x"})
    )
    # Empty fixture: row validation needs an active S3 build and is covered separately.
    monkeypatch.setattr(concept_pairs, "validate_pairs", lambda *_: [])
    before = snapshot(data)
    result = concept_judge_cli.run_command(
        "pair-export", tmp_path / "p", tmp_path, "run", plan_only=True, scenarios=["s"], pairs=str(pairs)
    )
    assert result == 0
    assert snapshot(data) == before
