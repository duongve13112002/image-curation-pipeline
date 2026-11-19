"""P2-1, P3-2, P3-3 (swap): no answered request is paid twice, a failed request is a recorded unscored item, a stop keeps
its answers, the artifact is bound to the sample, and the structured swap flips the choice back.

Labelled doubles only (never live evidence); the stage code is the real code."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from PIL import Image

from curation.vlm.errors import (
    BudgetExhausted,
    ImageError,
    ProviderRejected,
    ProviderUnavailable,
    RequestTooLarge,
    TransportError,
    UnexpectedFailure,
)
from experiments.aesthetic.test_vlm_stages import (
    KEY,
    LETTERS,
    PER_SPLIT,
    SWAP,
    ImageClient,
    make_profile,
)
from experiments.aesthetic.vlm_fit import (
    FORM_CONFIDENCE,
    MODE_STRUCTURED,
    LetterVector,
    features,
    load_artifact,
    predict,
)
from experiments.aesthetic.vlm_pipeline import (
    PipelineVlm,
    ask_resumable,
    check_fit_sample,
    drop_partial,
    fit_vlm_profile,
    read_dataset,
    read_vectors,
    swap_vlm_profile,
    vectors_table,
    write_atomic,
)
from experiments.aesthetic.vlm_scorer import RejectionRunStopped, StageStopped


class FlakyClient(ImageClient):
    """`bad` identities always fail with a per-request error; after `stop_after` paid answers the budget is spent."""

    def __init__(
        self,
        bad: tuple[str, ...] = (),
        stop_after: int | None = None,
        refuse: dict[str, Exception] | None = None,
    ) -> None:
        super().__init__()
        self.bad, self.stop_after, self.refuse = bad, stop_after, refuse or {}

    def run(self, requests: Any) -> list[Any]:
        out: list[Any] = []
        for request in requests:
            if request.request_id in self.refuse:  # the client's own refusal: nothing sent, nothing drawn
                out.append(
                    SimpleNamespace(
                        request_id=request.request_id,
                        error=self.refuse[request.request_id],
                        result=None,
                        sent=False,
                        attempts_sent=0,
                    )
                )
            elif self.stop_after is not None and len(self.asked) >= self.stop_after:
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
    kwargs: dict[str, Any] = {
        "chunk": 1 << 16,
        "prompt": "p",
        "fallback_prompt": "f",
        "rejection_stop_after": 5,
    }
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
    (data,) = tmp_path.glob("shard-00000001.partial.*.parquet")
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


class DownClient(ImageClient):
    """The backend answers `up_for` requests, then every request is an outcome with `error` and no answer, as in
    `client.py` `_take`/`_finish`: a failed role probe returns its error for each request that was never sent."""

    def __init__(self, error: Exception, sent: bool, up_for: int = 0) -> None:
        super().__init__()
        self.error, self.sent, self.up_for = error, sent, up_for

    def run(self, requests: Any) -> list[Any]:
        out: list[Any] = []
        for request in requests:
            if len(self.asked) < self.up_for:
                out.extend(super().run([request]))
            else:
                out.append(
                    SimpleNamespace(
                        request_id=request.request_id,
                        error=self.error,
                        result=None,
                        sent=self.sent,
                        attempts_sent=3 if self.sent else 0,
                    )
                )
        return out


OUTAGES = [
    pytest.param(TransportError("refused", "connection refused"), False, id="transport-unsent"),
    pytest.param(ProviderUnavailable("503", status=503, attempts=3), True, id="unavailable-sent"),
    pytest.param(UnexpectedFailure("bug"), False, id="unexpected-unsent"),
]


@pytest.mark.parametrize("up_for", [0, 7])
@pytest.mark.parametrize(("error", "sent"), OUTAGES)
def test_a_down_backend_is_a_stop_and_the_rerun_asks_every_unanswered_item(
    tmp_path: Path, error: Exception, sent: bool, up_for: int
) -> None:
    """P2-A (probe 5): items never served are not answers; nothing finished is written for them."""
    profile = make_profile(tmp_path)
    down = DownClient(error, sent, up_for)
    with pytest.raises(StageStopped, match=type(error).__name__):
        fit_vlm_profile(profile, PipelineVlm(down, "scorer", KEY))
    assert len(down.asked) == up_for and not profile["vlm"]["choice_scores_artifact"].exists()
    work = profile["vlm"]["work_dir"]
    statuses = {
        row["status"] for path in work.glob("fit-*.parquet") for row in pq.read_table(path).to_pylist()
    }
    assert statuses <= {"ok"}  # no request_failed answer was committed for an item the backend never served
    rerun = ImageClient()
    artifact = fit_vlm_profile(profile, PipelineVlm(rerun, "scorer", KEY))
    assert len(rerun.asked) == 24 - up_for and not set(down.asked) & set(rerun.asked)
    assert load_artifact(artifact, KEY)["unscored_train"] == 0


class RejectingClient(ImageClient):
    """Labelled double of a retired model: answers `ok_for` requests, then rejects every one with the same 4xx."""

    def __init__(self, ok_for: int) -> None:
        super().__init__()
        self.ok_for, self.rejected = ok_for, 0

    def run(self, requests: Any) -> list[Any]:
        out: list[Any] = []
        for request in requests:
            if len(self.asked) < self.ok_for:
                out.extend(super().run([request]))
                continue
            self.rejected += 1
            error = ProviderRejected("model retired", status=404)
            out.append(SimpleNamespace(request_id=request.request_id, error=error, result=None, sent=True))
        return out


def test_a_rejection_run_stops_the_stage_and_the_rejected_items_are_asked_again(tmp_path: Path) -> None:
    """P3-f (probe 8) through the stage: earlier answers stay saved, the rejected run is not committed, and a rerun
    after the cause is fixed asks only the items that have no saved answer."""
    profile = make_profile(tmp_path, rejection_stop_after=3)
    first = RejectingClient(ok_for=7)
    with pytest.raises(RejectionRunStopped, match=r"3 consecutive.*ProviderRejected.*rejection_stop_after=3"):
        fit_vlm_profile(profile, PipelineVlm(first, "scorer", KEY))
    work = profile["vlm"]["work_dir"]
    assert len(first.asked) == 7 and first.rejected == 3  # the run was cut at its limit, not the whole sample
    assert not profile["vlm"]["choice_scores_artifact"].exists()
    committed = {
        row["status"]
        for path in work.glob("fit-*-0*.parquet")
        if ".partial" not in path.name
        for row in pq.read_table(path).to_pylist()
    }
    assert committed == {"ok"}  # no rejected answer was committed
    assert list(work.glob("*.partial.json"))  # the two answers before the run are kept
    second = ImageClient()
    artifact = fit_vlm_profile(profile, PipelineVlm(second, "scorer", KEY))
    assert len(second.asked) == 24 - 7 and not set(first.asked) & set(second.asked)
    assert load_artifact(artifact, KEY)["unscored_train"] == 0


def test_an_undecodable_image_and_an_oversized_request_are_unscored_items_that_block_nothing(
    tmp_path: Path,
) -> None:
    """PM decision (fix round 2 addendum): a client-side refusal of one item before the ledger draws is an unscored
    item with its reason code, counted, and a rerun does not ask it again."""
    profile = make_profile(tmp_path)
    refusals: dict[str, Exception] = {
        "train3.png": ImageError("the image cannot be read (UnidentifiedImageError)"),
        "tune2.png": RequestTooLarge("1 image(s) of 99999 bytes exceed the limit"),
    }
    first = FlakyClient(refuse=refusals)
    artifact = fit_vlm_profile(profile, PipelineVlm(first, "scorer", KEY))
    assert len(first.asked) == 22 and not set(refusals) & set(first.asked)  # the other items were all asked
    record = load_artifact(artifact, KEY)
    assert record["unscored_train"] == 1 and record["unscored_tune"] == 1
    rows = [
        row
        for path in sorted(profile["vlm"]["work_dir"].glob("fit-*-0*.parquet"))
        for row in pq.read_table(path).to_pylist()
        if row["identity"] in refusals
    ]
    assert {row["identity"]: row["status"] for row in rows} == {
        "train3.png": "request_failed:ImageError",
        "tune2.png": "request_failed:RequestTooLarge",
    }
    assert all(
        row["vector"] is None and row["attempts"] == 0 for row in rows
    )  # never scored 0, nothing drawn
    artifact.unlink()
    again = FlakyClient(refuse=refusals)
    fit_vlm_profile(profile, PipelineVlm(again, "scorer", KEY))
    assert again.asked == []  # the refusals are committed answers


def test_confidence_complete_survives_the_shard_round_trip(tmp_path: Path) -> None:
    """P3-a (probe 3): the flag is stored, so a vector read back keeps it; an older layout is never read."""

    def vector(name: str, complete: bool) -> tuple[LetterVector, str, float]:
        values = (0.1, 0.2, 0.3, 0.4) if complete else (0.0, 0.0, 0.0, 0.0)
        return (
            LetterVector(name, MODE_STRUCTURED, "ok", values, "B", None, 1.0, 1, 1, 1, (), complete),
            "train",
            1.0,
        )

    path = tmp_path / "v.parquet"
    write_atomic(path, vectors_table([vector("a", False), vector("b", True)]))
    got = [item for item, _, _ in read_vectors(path)]
    assert [item.confidence_complete for item in got] == [False, True]
    assert (
        features(got[0], FORM_CONFIDENCE, LETTERS) is None
        and features(got[1], FORM_CONFIDENCE, LETTERS) is not None
    )
    old = tmp_path / "old.parquet"
    pq.write_table(pq.read_table(path).drop_columns(["confidence_complete"]), old)
    with pytest.raises(ValueError, match="another column layout"):
        read_vectors(old)


def test_the_shards_of_a_structured_fit_keep_the_incomplete_confidence_flag(tmp_path: Path) -> None:
    profile = make_profile(tmp_path)
    fit_vlm_profile(profile, PipelineVlm(StructuredClient(), "scorer", KEY))
    flags = {
        row["confidence_complete"]
        for path in profile["vlm"]["work_dir"].glob("fit-*.parquet")
        for row in pq.read_table(path).to_pylist()
    }
    assert flags == {False}


def test_a_kill_after_the_answers_and_before_the_shard_commit_does_not_pay_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Audit of the two-file shard commit (table, then state): the answers are kept until the state is written."""
    profile = make_profile(tmp_path)
    real_write = write_atomic

    def killed(path: Path, table: pa.Table) -> None:
        if path.name.startswith("fit-train-00000000") and ".partial" not in path.name:
            raise OSError("killed before the shard table was written")
        real_write(path, table)

    first = ImageClient()
    with monkeypatch.context() as patch, pytest.raises(OSError, match="killed"):
        patch.setattr("experiments.aesthetic.vlm_pipeline.write_atomic", killed)
        fit_vlm_profile(profile, PipelineVlm(first, "scorer", KEY))
    assert first.asked and list(profile["vlm"]["work_dir"].glob("fit-train-00000000.partial.json"))
    second = ImageClient()
    fit_vlm_profile(profile, PipelineVlm(second, "scorer", KEY))
    assert not set(first.asked) & set(second.asked) and len(first.asked) + len(second.asked) == 24


def test_a_kill_between_the_two_partial_writes_leaves_a_recoverable_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P3-b: a kill after the new data file and before the new state must not leave a shard every run refuses."""
    profile = make_profile(tmp_path)
    group = [row for row in read_dataset(profile) if row["split"] == "train"][:6]
    images = [(tmp_path / "images" / row["relative_path"]).read_bytes() for row in group]
    table = tmp_path / "shard-00000002.parquet"
    identity = {"shard": 2}
    kwargs: dict[str, Any] = {
        "chunk": 1 << 16,
        "prompt": "p",
        "fallback_prompt": "f",
        "rejection_stop_after": 5,
    }

    def ask(client: ImageClient) -> dict[str, LetterVector]:
        return ask_resumable(
            PipelineVlm(client, "scorer", KEY), group, images, table_path=table, identity=identity, **kwargs
        )

    first = FlakyClient(stop_after=3)
    with pytest.raises(StageStopped):
        ask(first)
    real_replace = os.replace

    def killed(source: Any, target: Any) -> None:
        if str(target).endswith(".partial.json"):
            raise OSError("killed between the data and the state write")
        real_replace(source, target)

    second = FlakyClient(stop_after=2)
    with monkeypatch.context() as patch, pytest.raises(OSError, match="killed"):
        patch.setattr(os, "replace", killed)
        ask(second)
    third = FlakyClient()
    done = ask(third)  # the committed first pair still loads: no refusal, no re-asked answer
    assert len(done) == 6 and len(third.asked) == 3 and not set(first.asked) & set(third.asked)
    drop_partial(table)
    assert not list(tmp_path.glob("shard-00000002.partial.*"))  # no orphan data file is left behind
