"""The score stage of candidate 4 in a letter mode: recorded failures, resume after a stop, the work lock, the sample check.

Labelled doubles only. The fit stage runs first (real code) so the artifact is real."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

pytest.importorskip("torch")  # score_cli imports torch; absent from the CPU CI profile

from curation.vlm.errors import ImageError, RequestTooLarge, TransportError
from experiments.aesthetic.locking import shard_lock
from experiments.aesthetic.score_cli import score_profile
from experiments.aesthetic.test_vlm_resume import DownClient, FlakyClient
from experiments.aesthetic.test_vlm_stages import KEY, LETTERS, ImageClient, make_profile
from experiments.aesthetic.vlm_pipeline import PipelineVlm, fit_vlm_profile
from experiments.aesthetic.vlm_scorer import StageStopped


def score_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], Path]:
    profile = make_profile(tmp_path)
    state = tmp_path / "state"
    profile["vlm"].update(mode="score_first_token", score_key="score", choice_letters=list(LETTERS))
    profile["paths"].update(
        embedding_table=state / "emb.parquet",
        score_shards=state / "shards",
        score_table=state / "score.parquet",
    )
    profile["runtime"].update(device="cpu", max_image_pixels=1000, vram_budget_bytes=4096, batch_size=1)
    (tmp_path / "pipeline.yaml").write_text("fixture", encoding="utf-8")
    profile["scoring"] = {
        "candidate": 4,
        "embedding_table_sha256": None,
        "head_artifact_id": None,
        "leak": "unknown",
        "leak_source": "fixture",
        "pipeline_profile": tmp_path / "pipeline.yaml",
        "pipeline_role": "scorer",
        "run_id": "r1",
    }
    profile["artifacts"] = []
    profile_path = tmp_path / "profile.json"
    profile_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr("experiments.aesthetic.score_cli.embed_profile", lambda *args: state / "emb.parquet")
    fit_vlm_profile(profile, PipelineVlm(ImageClient(), "scorer", KEY))
    return profile, profile_path


def rows_of(path: Path) -> dict[str, Any]:
    return {row["identity"]: row["predicted"] for row in pq.read_table(path).to_pylist()}


def test_score_records_a_failed_request_as_unscored_and_never_asks_a_finished_shard_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile, profile_path = score_world(tmp_path, monkeypatch)
    client = FlakyClient(bad=("test2.png",))
    result = score_profile(profile, profile_path, tmp_path, vlm=PipelineVlm(client, "scorer", KEY))
    predicted = rows_of(result)
    assert (
        len(predicted) == 6
        and predicted["test2.png"] is None
        and sum(v is None for v in predicted.values()) == 1
    )
    assert len(client.asked) == 6
    states = [
        json.loads(p.read_text(encoding="utf-8")) for p in sorted((tmp_path / "state/shards").glob("0*.json"))
    ]
    assert sum(state["unscored_images"] for state in states) == 1  # counted, never scored 0
    again = FlakyClient(bad=("test2.png",))
    assert score_profile(profile, profile_path, tmp_path, vlm=PipelineVlm(again, "scorer", KEY)) == result
    assert again.asked == []


def test_score_stop_keeps_the_answered_items_and_the_rerun_asks_only_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile, profile_path = score_world(tmp_path, monkeypatch)
    first = FlakyClient(stop_after=4)
    with pytest.raises(StageStopped, match="BudgetExhausted"):
        score_profile(profile, profile_path, tmp_path, vlm=PipelineVlm(first, "scorer", KEY))
    assert len(first.asked) == 4 and list((tmp_path / "state/work").glob("test-*.partial.json"))
    second = FlakyClient()
    result = score_profile(profile, profile_path, tmp_path, vlm=PipelineVlm(second, "scorer", KEY))
    assert len(first.asked) + len(second.asked) == 6 and not set(first.asked) & set(second.asked)
    assert all(value is not None for value in rows_of(result).values())
    assert not list((tmp_path / "state/work").glob("test-*.partial.*"))


def test_score_records_a_client_refusal_of_one_image_as_unscored_and_asks_it_no_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fix round 2 addendum: an undecodable image and an oversized request do not block the score stage."""
    profile, profile_path = score_world(tmp_path, monkeypatch)
    refusals: dict[str, Exception] = {
        "test1.png": ImageError("the image cannot be read (UnidentifiedImageError)"),
        "test4.png": RequestTooLarge("1 image(s) of 99999 bytes exceed the limit"),
    }
    client = FlakyClient(refuse=refusals)
    result = score_profile(profile, profile_path, tmp_path, vlm=PipelineVlm(client, "scorer", KEY))
    predicted = rows_of(result)
    assert {key for key, value in predicted.items() if value is None} == set(refusals) and len(predicted) == 6
    assert len(client.asked) == 4 and not set(refusals) & set(client.asked)
    states = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted((tmp_path / "state/shards").glob("0*.json"))
        if not p.name.endswith(".pending.json")
    ]
    assert sum(state["unscored_images"] for state in states) == 2  # counted, never scored 0
    again = FlakyClient(refuse=refusals)
    assert score_profile(profile, profile_path, tmp_path, vlm=PipelineVlm(again, "scorer", KEY)) == result
    assert again.asked == []


@pytest.mark.parametrize("up_for", [0, 4])
def test_score_with_a_down_backend_writes_no_finished_table_and_the_rerun_asks_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, up_for: int
) -> None:
    """P2-A: never-served items are not scored None for good; the rerun asks them."""
    profile, profile_path = score_world(tmp_path, monkeypatch)
    down = DownClient(TransportError("refused", "connection refused"), sent=False, up_for=up_for)
    with pytest.raises(StageStopped, match="TransportError"):
        score_profile(profile, profile_path, tmp_path, vlm=PipelineVlm(down, "scorer", KEY))
    assert len(down.asked) == up_for
    shards = tmp_path / "state/shards"
    committed = [p.name for p in shards.glob("0*.json") if not p.name.endswith(".pending.json")]
    assert (
        not (tmp_path / "state/score.parquet").exists()
        and not committed
        and not list(shards.glob("*.parquet"))
    )
    rerun = FlakyClient()
    result = score_profile(profile, profile_path, tmp_path, vlm=PipelineVlm(rerun, "scorer", KEY))
    assert len(down.asked) + len(rerun.asked) == 6 and not set(down.asked) & set(rerun.asked)
    assert all(value is not None for value in rows_of(result).values())


def test_score_takes_the_work_dir_lock_and_checks_the_fit_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile, profile_path = score_world(tmp_path, monkeypatch)
    with (
        shard_lock(profile["vlm"]["work_dir"]),
        pytest.raises(Exception, match="(?i)lock|held|running|owner"),
    ):
        score_profile(profile, profile_path, tmp_path, vlm=PipelineVlm(ImageClient(), "scorer", KEY))
    moved = {**profile, "vlm": {**profile["vlm"], "sample": {**profile["vlm"]["sample"], "fit_items": 11}}}
    with pytest.raises(ValueError, match="fitted on another train sample"):
        score_profile(moved, profile_path, tmp_path, vlm=PipelineVlm(ImageClient(), "scorer", KEY))
