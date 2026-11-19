"""P2-1, P3-2, P3-3 (swap): no answered request is paid twice, a failed request is a recorded unscored item, a stop keeps
its answers, the artifact is bound to the sample, and the structured swap flips the choice back.

Labelled doubles only (never live evidence); the stage code is the real code."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from PIL import Image

from curation.vlm.errors import BudgetExhausted, ProviderRejected
from experiments.aesthetic.test_vlm_stages import (
    KEY,
    LETTERS,
    PER_SPLIT,
    SWAP,
    ImageClient,
    make_profile,
)
from experiments.aesthetic.vlm_fit import MODE_STRUCTURED, LetterVector, load_artifact, predict
from experiments.aesthetic.vlm_pipeline import (
    PipelineVlm,
    ask_resumable,
    check_fit_sample,
    fit_vlm_profile,
    read_dataset,
    swap_vlm_profile,
)
from experiments.aesthetic.vlm_scorer import StageStopped


class FlakyClient(ImageClient):
    """`bad` identities always fail with a per-request error; after `stop_after` paid answers the budget is spent."""

    def __init__(self, bad: tuple[str, ...] = (), stop_after: int | None = None) -> None:
        super().__init__()
        self.bad, self.stop_after = bad, stop_after

    def run(self, requests: Any) -> list[Any]:
        out: list[Any] = []
        for request in requests:
            if self.stop_after is not None and len(self.asked) >= self.stop_after:
                out.append(
                    SimpleNamespace(
                        request_id=request.request_id, error=BudgetExhausted("spent"), result=None, sent=False
                    )
                )
            elif request.request_id in self.bad:
                self.asked.append(request.request_id)
                error = ProviderRejected("400", status=400)
                out.append(
                    SimpleNamespace(request_id=request.request_id, error=error, result=None, sent=True)
                )
            else:
                out.extend(super().run([request]))
        return out


class StructuredClient(ImageClient):
    """Structured-answer route: a valid choice with a partial confidence map (the confidence form cannot use it)."""

    def run(self, requests: Any) -> list[Any]:
        out = []
        for outcome in super().run(requests):
            peak = max(outcome.result.first_token.p, key=outcome.result.first_token.p.get)
            outcome.result.scoring_mode = MODE_STRUCTURED
            outcome.result.first_token = None
            outcome.result.structured = SimpleNamespace(choice=peak, verbal_confidence={peak: 0.9})
            out.append(outcome)
        return out


def test_a_rejected_image_is_recorded_unscored_and_never_paid_again(tmp_path: Path) -> None:
    profile = make_profile(tmp_path)
    first = FlakyClient(bad=("train3.png",))
    artifact = fit_vlm_profile(profile, PipelineVlm(first, "scorer", KEY))
    assert sorted(first.asked) == sorted(set(first.asked)) and len(first.asked) == 24  # each item paid once
    record = load_artifact(artifact, KEY)
    assert record["unscored_train"] == 1 and record["n_train"] == 11
    shards = sorted(profile["vlm"]["work_dir"].glob("fit-train-*.parquet"))
    statuses = {row["status"] for path in shards for row in pq.read_table(path).to_pylist()}
    assert "request_failed:ProviderRejected" in statuses
    artifact.unlink()
    again = FlakyClient(bad=("train3.png",))
    fit_vlm_profile(profile, PipelineVlm(again, "scorer", KEY))
    assert again.asked == []  # the failed item is a committed unscored answer, not a reason to ask again


def test_a_budget_stop_keeps_the_answered_items_and_the_rerun_asks_only_the_rest(tmp_path: Path) -> None:
    profile = make_profile(tmp_path)
    first = FlakyClient(stop_after=7)
    with pytest.raises(StageStopped, match="BudgetExhausted"):
        fit_vlm_profile(profile, PipelineVlm(first, "scorer", KEY))
    assert len(first.asked) == 7 and list(profile["vlm"]["work_dir"].glob("*.partial.json"))
    other = {**profile, "vlm": {**profile["vlm"], "prompt": "a different prompt"}}
    with pytest.raises(
        ValueError, match="does not match the current inputs"
    ):  # a partial is bound to its inputs
        fit_vlm_profile(other, PipelineVlm(FlakyClient(), "scorer", KEY))
    second = FlakyClient()
    fit_vlm_profile(profile, PipelineVlm(second, "scorer", KEY))
    assert len(first.asked) + len(second.asked) == 24 and not set(first.asked) & set(second.asked)
    assert not list(profile["vlm"]["work_dir"].glob("*.partial.*"))  # committed shards leave no partial file


def test_a_partial_shard_is_bound_to_its_identity_and_its_bytes(tmp_path: Path) -> None:
    """Direct on `ask_resumable`: a committed shard's own check cannot be what refuses here."""
    profile = make_profile(tmp_path)
    group = [row for row in read_dataset(profile) if row["split"] == "train"][:6]
    images = [(tmp_path / "images" / row["relative_path"]).read_bytes() for row in group]
    table = tmp_path / "shard-00000001.parquet"
    identity = {"shard": 1, "prompt": "p"}
    kwargs: dict[str, Any] = {"chunk": 1 << 16, "prompt": "p", "fallback_prompt": "f"}
    first = FlakyClient(stop_after=3)
    with pytest.raises(StageStopped, match="BudgetExhausted"):
        ask_resumable(
            PipelineVlm(first, "scorer", KEY), group, images, table_path=table, identity=identity, **kwargs
        )
    assert len(first.asked) == 3 and table.with_suffix(".partial.json").exists()
    with pytest.raises(ValueError, match="does not match the current inputs"):
        ask_resumable(
            PipelineVlm(FlakyClient(), "scorer", KEY),
            group,
            images,
            table_path=table,
            identity={**identity, "prompt": "other"},
            **kwargs,
        )
    data = table.with_suffix(".partial.parquet")
    kept = data.read_bytes()
    data.write_bytes(kept[:-1] + bytes([kept[-1] ^ 1]))  # the bytes no longer match the recorded digest
    with pytest.raises(ValueError, match="does not match the current inputs"):
        ask_resumable(
            PipelineVlm(FlakyClient(), "scorer", KEY),
            group,
            images,
            table_path=table,
            identity=identity,
            **kwargs,
        )
    data.write_bytes(kept)
    rest = FlakyClient()
    done = ask_resumable(
        PipelineVlm(rest, "scorer", KEY), group, images, table_path=table, identity=identity, **kwargs
    )
    assert len(done) == 6 and len(rest.asked) == 3 and not set(first.asked) & set(rest.asked)


def test_the_artifact_is_bound_to_the_fit_sample(tmp_path: Path) -> None:
    profile = make_profile(tmp_path)
    profile["vlm"]["sample"] = {**profile["vlm"]["sample"], "fit_items": 10, "tune_items": 10}
    artifact = fit_vlm_profile(profile, PipelineVlm(ImageClient(), "scorer", KEY))
    record, rows = load_artifact(artifact, KEY), read_dataset(profile)
    check_fit_sample(profile, record, rows)  # the sample vlm.sample selects now is the one that was fitted
    for change in ({"fit_items": 11}, {"tune_items": 11}, {"seed": 99}):
        moved = {**profile, "vlm": {**profile["vlm"], "sample": {**profile["vlm"]["sample"], **change}}}
        with pytest.raises(ValueError, match="fitted on another (train|tune) sample"):
            check_fit_sample(moved, record, rows)
    swap_profile = {
        **profile,
        "vlm": {**profile["vlm"], "sample": {**profile["vlm"]["sample"], "fit_items": 11}},
    }
    with pytest.raises(ValueError, match="fitted on another train sample"):
        swap_vlm_profile(swap_profile, PipelineVlm(ImageClient(), "scorer", KEY))


def test_structured_swap_flips_the_choice_back(tmp_path: Path) -> None:
    profile = make_profile(tmp_path)
    artifact = fit_vlm_profile(profile, PipelineVlm(StructuredClient(), "scorer", KEY))
    record = load_artifact(artifact, KEY)
    assert (
        record["mode"] == MODE_STRUCTURED and record["form"] == "choice"
    )  # partial confidences: choice form only
    rows = []
    for n in range(PER_SPLIT["test"]):
        item = LetterVector(
            f"test{n}.png",
            MODE_STRUCTURED,
            "ok",
            (0.0, 0.0, 0.0, 0.0),
            LETTERS[n % 4],
            None,
            1.0,
            1,
            1,
            1,
            (),
            False,
        )
        rows.append({"identity": item.identity, "predicted": predict(record, item)})
    pq.write_table(pa.Table.from_pylist(rows), profile["paths"]["score_table"])
    report = swap_vlm_profile(profile, PipelineVlm(StructuredClient(), "scorer", KEY))
    assert (
        report["pairs"] == 4 and abs(report["mean_shift"]) < 1e-9
    )  # reversal then flip-back = the original choice
    assert report["spearman_original_vs_swapped"] == pytest.approx(1.0)
    assert SWAP and Image  # the swap prompt and the image fixture come from the shared harness
