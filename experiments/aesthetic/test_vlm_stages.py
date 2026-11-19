"""The fit, smoke and swap stages of candidate 4: resume, time budget, test-row isolation, input binding.

The client is a labelled double that reads the answer from the image (red value = the letter it favours), so the
stages run on tiny synthetic images; the real adapter paths are in test_vlm_adapters."""

from __future__ import annotations

import io
import json
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from PIL import Image

from experiments.aesthetic.vlm_fit import MODE_FIRST_TOKEN, LetterVector, ScoreKey, load_artifact, predict
from experiments.aesthetic.vlm_pipeline import (
    PipelineVlm,
    TimeBudgetExceeded,
    fit_vlm_profile,
    smoke_vlm_profile,
    swap_vlm_profile,
)

LETTERS = ("A", "B", "C", "D")
KEY = ScoreKey(LETTERS, "openai_compatible", "m", "p0", "p" * 64, "a" * 64, None)
SWAP = "reversed-order prompt"
PER_SPLIT = {"train": 12, "tune": 12, "test": 6}


class ImageClient:
    """Labelled double. The image's red value picks the favoured letter; the swap prompt reverses the letter order."""

    def __init__(self, swapped_prompt: str = SWAP) -> None:
        self.asked: list[str] = []
        self.swapped_prompt = swapped_prompt

    def run(self, requests: Sequence[Any]) -> list[Any]:
        out = []
        for request in requests:
            self.asked.append(request.request_id)
            pixel: Any = Image.open(io.BytesIO(request.image)).getpixel((0, 0))
            peak = int(pixel[0]) // 64
            if request.prompt_text == self.swapped_prompt:
                peak = 3 - peak
            p = {x: 0.05 for x in LETTERS}
            p[LETTERS[peak]] = 0.85
            first = SimpleNamespace(p=p, outside_mass=0.0)
            result = SimpleNamespace(
                status="ok", scoring_mode=MODE_FIRST_TOKEN, first_token=first, structured=None, latency_ms=2.0,
                attempts=1, tokens=SimpleNamespace(input=3, output=1), warnings=(),
            )  # fmt: skip
            out.append(SimpleNamespace(request_id=request.request_id, error=None, result=result))
        return out


def make_profile(tmp_path: Path, **vlm_changes: Any) -> dict[str, Any]:
    state, images = tmp_path / "state", tmp_path / "images"
    state.mkdir()
    images.mkdir()
    rows = []
    for split, count in PER_SPLIT.items():
        for n in range(count):
            level = n % 4  # the favoured letter; the human score rises with it
            name = f"{split}{n}.png"
            Image.new("RGB", (4, 4), (level * 64 + 5, 0, 0)).save(images / name)
            rows.append(
                {
                    "identity": name,
                    "relative_path": name,
                    "score": 1.0 + 2.5 * level + n / 100,
                    "split": split,
                    "group": "g",
                }
            )
    pq.write_table(pa.Table.from_pylist(rows), state / "dataset.parquet")
    vlm: dict[str, Any] = {
        "prompt": "pick",
        "fallback_prompt": "answer in json",
        "swap_prompt": SWAP,
        "swap_fallback_prompt": "answer in json, reversed",
        "choice_scores_artifact": state / "scores.parquet",
        "work_dir": state / "work",
        "rejection_stop_after": 5,
        "time_budget_seconds": 3600.0,
        "fit": {"lambda_grid": [0.1, 1.0], "min_items": 5},
        "sample": {"fit_items": 12, "tune_items": 12, "test_items": 6, "seed": 3, "strata": 4},
        "smoke_items": 5,
        "swap_items": 4,
        **vlm_changes,
    }
    return {
        "paths": {
            "dataset_table": state / "dataset.parquet",
            "images": images,
            "score_table": state / "score.parquet",
        },
        "runtime": {"shard_size": 5, "decode_workers": 2},
        "download": {"chunk_bytes": 1024},
        "vlm": vlm,
    }


def tick(step: float = 1.0) -> Any:
    now = [-step]

    def clock() -> float:
        now[0] += step
        return now[0]

    return clock


def test_fit_stage_writes_a_key_bound_artifact_and_never_asks_a_test_image(tmp_path: Path) -> None:
    profile, client = make_profile(tmp_path), ImageClient()
    artifact = fit_vlm_profile(profile, PipelineVlm(client, "scorer", KEY))
    record = load_artifact(artifact, KEY)
    assert record["n_train"] == 12 and record["n_tune"] == 12 and record["unscored_train"] == 0
    assert record["scores"] == sorted(record["scores"]) and record["tune_spearman"] > 0.8
    assert len(client.asked) == 24 and not any(name.startswith("test") for name in client.asked)
    with pytest.raises(ValueError, match="already exist"):
        fit_vlm_profile(profile, PipelineVlm(ImageClient(), "scorer", KEY))


def test_fit_stage_resumes_without_asking_a_finished_shard_again(tmp_path: Path) -> None:
    profile = make_profile(tmp_path)
    first = ImageClient()
    with pytest.raises(TimeBudgetExceeded):
        fit_vlm_profile(
            dict(profile, vlm={**profile["vlm"], "time_budget_seconds": 2.5}),
            PipelineVlm(first, "scorer", KEY),
            clock=tick(),
        )
    assert (
        len(first.asked) == 10
    )  # two 5-image shards finished before the budget ran out; the artifact is absent
    assert not profile["vlm"]["choice_scores_artifact"].exists()
    second = ImageClient()
    fit_vlm_profile(profile, PipelineVlm(second, "scorer", KEY))
    assert len(second.asked) == 14 and not set(first.asked) & set(
        second.asked
    )  # only unfinished shards are asked


def test_a_finished_shard_refuses_a_changed_prompt_key_or_image(tmp_path: Path) -> None:
    profile = make_profile(tmp_path)
    fit_vlm_profile(profile, PipelineVlm(ImageClient(), "scorer", KEY))
    profile["vlm"]["choice_scores_artifact"] = tmp_path / "state" / "other.parquet"
    for changed_profile, key in (
        (dict(profile, vlm={**profile["vlm"], "prompt": "another prompt"}), KEY),
        (profile, ScoreKey(LETTERS, "gemini", "m", "p0", "p" * 64, "a" * 64, None)),
        (profile, ScoreKey(LETTERS, "openai_compatible", "m", "p0", "p" * 64, "b" * 64, None)),
    ):
        with pytest.raises(ValueError, match="does not match the current inputs"):
            fit_vlm_profile(changed_profile, PipelineVlm(ImageClient(), "scorer", key))
    Image.new("RGB", (4, 4), (250, 0, 0)).save(profile["paths"]["images"] / "train0.png")
    with pytest.raises(ValueError, match="does not match the current inputs"):
        fit_vlm_profile(profile, PipelineVlm(ImageClient(), "scorer", KEY))


def test_fit_stage_refuses_a_sample_larger_than_its_split(tmp_path: Path) -> None:
    profile = make_profile(tmp_path)
    profile["vlm"]["sample"] = {**profile["vlm"]["sample"], "fit_items": 13}
    with pytest.raises(ValueError, match="fewer rows"):
        fit_vlm_profile(profile, PipelineVlm(ImageClient(), "scorer", KEY))


def test_smoke_reports_one_job_and_does_not_run_twice(tmp_path: Path) -> None:
    profile, client = make_profile(tmp_path), ImageClient()
    report = smoke_vlm_profile(profile, PipelineVlm(client, "scorer", KEY))
    assert report["items"] == 5 and report["attempts"] == 5 and report["unscored"] == 0
    assert (
        report["modes"] == {MODE_FIRST_TOKEN: 5}
        and report["statuses"] == {"ok": 5}
        and report["warnings"] == []
    )
    assert json.loads((profile["vlm"]["work_dir"] / "smoke.json").read_text(encoding="utf-8")) == report
    with pytest.raises(FileExistsError):
        smoke_vlm_profile(profile, PipelineVlm(ImageClient(), "scorer", KEY))


def _scored_test_table(profile: dict[str, Any], artifact: dict[str, Any]) -> None:
    """The score table the swap stage compares against: the original-order prediction of each test image."""
    rows = []
    for n in range(PER_SPLIT["test"]):
        p = {x: 0.05 for x in LETTERS}
        p[LETTERS[n % 4]] = 0.85
        item = LetterVector(
            f"test{n}.png", MODE_FIRST_TOKEN, "ok", tuple(p.values()), None, 0.0, 1.0, 1, 1, 1, ()
        )
        rows.append({"identity": item.identity, "predicted": predict(artifact, item)})
    pq.write_table(pa.Table.from_pylist(rows), profile["paths"]["score_table"])


def test_swap_flips_the_reversed_answer_back_and_reports_no_shift_for_a_stable_model(tmp_path: Path) -> None:
    profile = make_profile(tmp_path)
    fit_vlm_profile(profile, PipelineVlm(ImageClient(), "scorer", KEY))
    _scored_test_table(profile, load_artifact(profile["vlm"]["choice_scores_artifact"], KEY))
    client = ImageClient()
    report = swap_vlm_profile(profile, PipelineVlm(client, "scorer", KEY))
    assert (
        report["items"] == 4 and report["pairs"] == 4 and report["unscored"] == 0 and report["attempts"] == 4
    )
    assert abs(report["mean_shift"]) < 1e-9 and report["spearman_original_vs_swapped"] == pytest.approx(1.0)
    stable = ImageClient(
        swapped_prompt="never"
    )  # a model that ignores the reversal reads every level backwards
    profile["vlm"]["work_dir"] = tmp_path / "state" / "work2"
    report = swap_vlm_profile(profile, PipelineVlm(stable, "scorer", KEY))
    assert report["spearman_original_vs_swapped"] is not None and report["spearman_original_vs_swapped"] < 0


def test_swap_needs_the_fitted_artifact_and_a_key_that_matches_it(tmp_path: Path) -> None:
    profile = make_profile(tmp_path)
    with pytest.raises(ValueError, match="fit_from_train"):
        swap_vlm_profile(profile, PipelineVlm(ImageClient(), "scorer", KEY))
    fit_vlm_profile(profile, PipelineVlm(ImageClient(), "scorer", KEY))
    with pytest.raises(ValueError, match="belong to another"):
        swap_vlm_profile(
            profile,
            PipelineVlm(
                ImageClient(), "scorer", ScoreKey(LETTERS, "gemini", "m", "p0", "p" * 64, "a" * 64, None)
            ),
        )
