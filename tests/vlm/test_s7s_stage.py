"""The S7 adjudication stage end to end against the loopback TEST DOUBLE of an OpenAI-compatible backend (`doubles.Double`):
requests, calibrated rows, the call budget, ledger contention, refusals, per-request rejections, provider stops, resume per
chunk, and the image preparation of decision 89. A double is never live evidence: it shows what the stage sends and does with
an answer of the assumed shape. The probabilities come from the double's letter probabilities through an identity
calibration, so a test sets the calibrated value without any threshold in the code under test."""

from __future__ import annotations

import base64
import hashlib
import io
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from s7s_helpers import (
    CAL_NAME,
    OK,
    RAW,
    S7Inputs,
    by_id,
    calls,
    prompts_of,
    s7s_bind,
    s7s_calibration_doc,
    s7s_config,
    s7s_row,
    s7s_write_calibration,
    settings_for,
    uncertain,
)

from curation.storage import Storage
from curation.storage.keys import shard_id_for
from curation.vlm import (
    BudgetExhausted,
    CapabilityMismatch,
    CredentialError,
    ImageError,
    ImageTransportUnsupported,
    LedgerError,
    MalformedResponse,
    Outcome,
    ProviderRejected,
    ProviderUnavailable,
    QuotaExhausted,
    TransportError,
    UnexpectedFailure,
    VlmClient,
    VlmConfigError,
    VlmError,
    VlmRequest,
)
from curation.vlm.errors import RequestTooLarge
from curation.vlm.stage import (
    BACKEND_DOWN,
    StorageStageInputs,
    classify,
    run_adjudication,
    stage_hash,
)
from curation.vlm.stage_calibration import CalibrationError, load_calibration, parse_calibration
from curation.vlm.stage_settings import StageSettings
from curation.vlm.stage_tables import STAGE
from doubles import STRUCTURED_OK, Double, Received, Reply, openai_reply
from vlm_helpers import FOUR, image_bytes


def test_s7s_every_request_is_asked_and_recorded_with_a_calibrated_probability(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d)
    rows = [
        s7s_row("c00", "uncertain", 0.9, ordinal=0, candidates=[(2, 0.5)]),
        s7s_row("c01", "uncertain", 0.8, ordinal=1),
        s7s_row("c02", "present", 0.1, ordinal=0),
    ]
    summary = run_adjudication(posix_store, s, S7Inputs(rows))
    assert summary.n_queued == 3 and summary.stopped is None and summary.chunks_not_run == 0
    assert [c.status for c in summary.chunks] == ["done"] and d.count == 3
    got = calls(posix_store)
    assert len(got) == 3
    own = by_id(got)["c00/own" + "None"]
    assert (own["status"], own["reason"], own["retryable"], own["attempts_sent"]) == ("ok", None, False, 1)
    assert (own["p_a"], own["p_b"], own["p_c"], own["p_d"]) == pytest.approx((0.05, 0.1, 0.7, 0.15))
    assert own["raw_p_present"] == pytest.approx(RAW) and own["p_present"] == pytest.approx(RAW)
    assert (own["scoring_mode"], own["provider"], own["model_id"]) == (
        "score_first_token",
        "openai_compatible",
        "Qwen3.5-4B",
    )
    assert (
        own["prompt_id"] == "concept_visibility_abcd_v0" and own["request_hash"] and own["verified"] is None
    )
    assert own["concept_folder"] == "cat" and own["concept_ordinal"] == 0 and own["warnings"] == []
    cand = by_id(got)["c00/candidate" + "None"]
    assert cand["concept_folder"] == "bird" and cand["request_kind"] == "candidate"
    texts = prompts_of(d.received)
    assert any('Concept: "cat". A domestic cat.' in t for t in texts)
    assert any('Concept: "bird". Тест: птица' in t for t in texts)  # verbatim, any language
    assert all(t.endswith("Answer with one letter.") for t in texts)


def test_s7s_the_probability_is_calibrated_and_never_thresholded_at_one_half(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    low = {"A": 0.3, "B": 0.21, "C": 0.45, "D": 0.04}  # P_present = 0.49: a 0.5 rule would call it absent
    d = make_double(lambda r: Reply(200, openai_reply(low)))
    s = settings_for(root, posix_store, d)
    run_adjudication(posix_store, s, S7Inputs(uncertain(1)))
    (row,) = calls(posix_store)
    assert row["status"] == "ok" and row["p_present"] == pytest.approx(0.49) and row["verified"] is None


@pytest.mark.parametrize("side", [None, 16, 1024])
def test_s7s_the_original_image_is_prepared_by_vlm_image_max_side(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], side: int | None
) -> None:
    """Decision 89: null sends the original, N downsizes to longest side N keeping the ratio, never upscales."""
    d = make_double(OK)
    s = settings_for(root, posix_store, d, over={"vlm.image_max_side": side})
    original = image_bytes((64, 32), "PNG")
    run_adjudication(posix_store, s, S7Inputs(uncertain(1), {"c00.png": original}))
    (row,) = calls(posix_store)  # the calibration key holds the size: the row is calibrated for every value
    assert row["status"] == "ok" and row["p_present"] == pytest.approx(RAW)
    url = d.received[0].json["messages"][0]["content"][0]["image_url"]["url"]
    sent = base64.b64decode(url.split(",", 1)[1])
    if side is None or side >= 64:
        assert sent == original  # untouched: no re-encoding, no upscaling
    else:
        assert Image.open(io.BytesIO(sent)).size == (16, 8)


def test_kwfix_the_verified_rule_change_moves_the_s7_stage_hash(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-031: T-KWFIX changed the keyword `verified` rule in code (`cuts.at_or_above`), which no profile key shows, so
    the code version moved (v5 -> v6) and a chunk written under v5 is rebuilt on resume."""
    from curation.vlm import stage as s7

    s = StageSettings.from_config(s7s_config(root, urls={"main": "http://127.0.0.1:9"}), root)
    cal = parse_calibration(s7s_calibration_doc(s))
    assert s7.CODE_VERSION == "vlm_stage.v6"
    new = stage_hash(s, cal)
    monkeypatch.setattr(s7, "CODE_VERSION", "vlm_stage.v5")
    assert stage_hash(s, cal) != new


def test_s7_hash_preserves_head_digest_for_ready_example(root: Path) -> None:
    # T-VLMKEY: `sampling_fields` (an allow-list) left the backend identity again, so the pre-T-AF-11 digest is back.
    from curation.vlm.stage import _stage_hash

    cfg = s7s_config(root, urls={"main": "http://127.0.0.1:9"})
    settings = StageSettings.from_config(cfg, root)
    assert _stage_hash(settings, "sha256:" + "0" * 64) == (
        "sha256:763a02ca5a3aac714efdd8e2c242ea06f0dbb7fce70131858f87672045131574"
    )


def test_s7_hash_preserves_head_digest_for_tracked_a6_profile() -> None:
    # T-VLMKEY: `sampling_fields` (an allow-list) left the backend identity again, so the pre-T-AF-11 digest is back.
    from curation.profile import load_profile
    from curation.vlm.stage import _stage_hash

    root = Path(__file__).resolve().parents[2]
    cfg = load_profile(root / "configs/curation.dev.a6.yaml", project_root=root)
    settings = StageSettings.from_config(cfg, root)
    # A6 collects calibration, so the stage hash needs a synthetic calibration digest.
    assert _stage_hash(settings, "sha256:" + "0" * 64) == (
        "sha256:747ad3edc2fbf46ceb1fe7f3592792290dfd95d7e96065945a01f389085fb804"
    )


def test_mixed_text_backend_stage_hash_handles_omitted_formats(root: Path) -> None:
    from curation.vlm.stage import _stage_hash

    cfg = s7s_config(root, urls={"main": "http://127.0.0.1:9"})
    cfg.set("vlm.roles.keyword_scorer.backend", "cloud_gemini")
    cfg.set("vlm.roles.keyword_scorer.image", None)
    configured = StageSettings.from_config(cfg, root)
    digest = _stage_hash(configured, "sha256:" + "0" * 64)
    cfg.delete("vlm.backends.cloud_gemini.accepted_image_formats")
    omitted = StageSettings.from_config(cfg, root)
    assert _stage_hash(omitted, "sha256:" + "0" * 64) != digest


def test_s7s_the_calibration_and_the_image_size_enter_the_stage_hash(
    root: Path, posix_store: Storage
) -> None:
    s = StageSettings.from_config(s7s_config(root, urls={"main": "http://127.0.0.1:9"}), root)
    cal = parse_calibration(s7s_calibration_doc(s))
    base = stage_hash(s, cal)
    for dotted, value in [
        ("vlm.image_max_side", 1024),
        ("integrity.max_image_pixels", 1234567),  # decides which images are refused (T-PIL)
        ("vlm.stage.chunk_requests", 9),
        ("vlm.max_calls_per_cluster", 1),
        ("vlm.keyword_verification.p_min", 0.9),
        ("router.keyword_auto_accept", True),  # decides which keyword requests the queue holds
        ("vlm.roles.scorer.max_tokens", 1),  # same value: the hash is a function of values, not of the key
    ]:
        other = StageSettings.from_config(
            s7s_config(root, urls={"main": "http://127.0.0.1:9"}, over={dotted: value}), root
        )
        same = dotted == "vlm.roles.scorer.max_tokens"
        assert (stage_hash(other, cal) == base) is same, dotted
    other_cal = s7s_calibration_doc(s)
    other_cal["identity"]["fit_id"] = "fit-2"
    from curation.router.artifact import body_sha256

    other_cal["sha256"] = body_sha256(other_cal)
    assert stage_hash(s, parse_calibration(other_cal)) != base


# ---- the fallback and the calibration of the mode actually used -------------------------------------------------------------
def test_s7s_a_backend_without_logprobs_uses_the_structured_answer_with_its_warning(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(200, openai_reply(None, content=STRUCTURED_OK)))
    s = settings_for(root, posix_store, d)
    run_adjudication(posix_store, s, S7Inputs(uncertain(2)))
    rows = calls(posix_store)
    assert {r["scoring_mode"] for r in rows} == {"structured_answer"}
    assert all("SCORING_FALLBACK" in r["warnings"] for r in rows)
    assert all(r["status"] == "ok" and r["p_present"] == pytest.approx(RAW) for r in rows)
    # the verbal confidences are stored as given, in the same columns, under their own mode
    assert rows[0]["p_c"] == pytest.approx(0.7)
    fallback_texts = prompts_of(d.received)
    assert any('"choice"' in t for t in fallback_texts)  # the fallback prompt asks for the JSON object


def test_s7s_a_mode_with_no_calibration_entry_is_refused_under_adjudicate_before_any_request(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    # T-VLMCAL F5: was "gives a null probability and a warning" (CALIBRATION_MISSING rows); an adjudicating run now needs
    # an entry for every mode its answers may carry, so the gap is refused at the start instead of silently unadjudicated
    d = make_double(lambda r: Reply(200, openai_reply(None, content=STRUCTURED_OK)))
    s = settings_for(root, posix_store, d, calibrate=False, over={"vlm.backends.main.logprobs": "probe"})
    doc = s7s_calibration_doc(s, modes=("score_first_token",))  # no structured entry
    s7s_write_calibration(posix_store, doc)
    with pytest.raises(CalibrationError, match="structured_answer"):
        run_adjudication(posix_store, s7s_bind(s, doc), S7Inputs(uncertain(1)))
    assert d.count == 0 and calls(posix_store) == []


def test_s7s_the_collection_file_gives_collect_rows_under_collect_and_is_refused_under_adjudicate(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    # T-022b: the identity map of a collection run keeps the raw answers for the fit and no decision can read a probability;
    # T-VLMCAL: only a `collect` profile reads it, and its rows say so (`CALIBRATION_COLLECT`, not "missing")
    from curation.router.artifact import body_sha256
    from curation.vlm.stage_calibration import COLLECT_FIT_ID

    d = make_double(OK)
    s = settings_for(root, posix_store, d, calibrate=False)
    doc = s7s_calibration_doc(s)
    doc["identity"]["fit_id"] = COLLECT_FIT_ID
    doc["sha256"] = body_sha256({k: v for k, v in doc.items() if k != "sha256"})
    s7s_write_calibration(posix_store, doc)
    with pytest.raises(CalibrationError, match="collection identity map"):
        run_adjudication(posix_store, s7s_bind(s, doc), S7Inputs(uncertain(2)))
    collect = s7s_bind(
        settings_for(root, posix_store, d, calibrate=False, over={"vlm.stage.calibration_use": "collect"}),
        doc,
    )
    run_adjudication(posix_store, collect, S7Inputs(uncertain(2)))
    rows = calls(posix_store)
    assert rows and all(
        (r["status"], r["reason"], r["p_present"]) == ("unadjudicated", "CALIBRATION_COLLECT", None)
        for r in rows
    )
    assert all(r["raw_p_present"] == pytest.approx(RAW) for r in rows)


def test_s7s_a_configuration_without_a_calibration_entry_is_refused_before_any_request(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d, calibrate=False)
    with pytest.raises(CalibrationError, match=CAL_NAME):
        run_adjudication(posix_store, s, S7Inputs(uncertain(1)))  # no file at all
    doc = s7s_calibration_doc(s)
    doc["entries"] = [e for e in doc["entries"] if e["key"]["prompt_id"] != "keyword_visibility_abcd_v0"]
    from curation.router.artifact import body_sha256

    doc["sha256"] = body_sha256(doc)
    s7s_write_calibration(posix_store, doc)
    with pytest.raises(CalibrationError, match="keyword_scorer"):
        run_adjudication(posix_store, s, S7Inputs(uncertain(1)))
    assert d.count == 0
    other = StageSettings.from_config(
        s7s_config(root, urls={"main": d.url}, over={"vlm.image_max_side": 512}), root
    )
    s7s_write_calibration(posix_store, s7s_calibration_doc(s))  # fitted for another image size
    with pytest.raises(CalibrationError, match="no entry"):
        run_adjudication(posix_store, other, S7Inputs(uncertain(1)))


# ---- partial band: per-keyword requests ----------------------------------------------------------------------------------
def test_s7s_the_partial_band_asks_each_keyword_with_the_keyword_prompt_and_marks_verified(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    def reply(r: Received) -> Reply:
        text = r.json["messages"][0]["content"][1]["text"]
        return Reply(
            200,
            openai_reply(
                FOUR if '"red"' in text.split("\n")[1] else {"A": 0.5, "B": 0.1, "C": 0.3, "D": 0.1}
            ),
        )

    d = make_double(reply)
    s = settings_for(root, posix_store, d)
    row = s7s_row("c00", "partial", 0.9, ordinal=3, keyword_p=[(0, 0.1, False), (1, 0.05, False)])
    run_adjudication(posix_store, s, S7Inputs([row]))
    got = by_id(calls(posix_store))
    red, blue = got["c00/keyword0"], got["c00/keyword1"]
    assert red["prompt_id"] == blue["prompt_id"] == "keyword_visibility_abcd_v0"
    assert (
        red["p_present"] == pytest.approx(RAW) and red["verified"] is True
    )  # >= vlm.keyword_verification.p_min
    assert blue["p_present"] == pytest.approx(0.4) and blue["verified"] is False
    texts = prompts_of(d.received)
    assert any('Question about one part of this concept: "red".' in t for t in texts)
    assert all('Concept: "red | blue". Two colours.' in t for t in texts)
    over = settings_for(root, posix_store, d, over={"vlm.keyword_verification.p_min": 0.3})
    assert over.keyword_p_min == 0.3
    # the limit is inclusive: a keyword answer exactly at `p_min` is verified (the stored raw answer is re-read, no call)
    asked = d.count
    exact = settings_for(
        root, posix_store, d, calibrate=False, over={"vlm.keyword_verification.p_min": blue["p_present"]}
    )
    run_adjudication(posix_store, exact, S7Inputs([row]))
    assert d.count == asked
    assert by_id(calls(posix_store))["c00/keyword1"]["verified"] is True


# ---- order, concurrency, exclusions -----------------------------------------------------------------------------------------
def test_s7s_requests_are_sent_in_priority_order(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d, over={"vlm.backends.main.max_concurrency": 1})
    rows = [
        s7s_row("a", "uncertain", 0.2, ordinal=1),  # dog
        s7s_row("b", "uncertain", 0.9, ordinal=0),  # cat
        s7s_row("c", "uncertain", 0.5, ordinal=2),  # bird
    ]
    run_adjudication(posix_store, s, S7Inputs(rows))
    assert [t.split("\n")[0].split('"')[1] for t in prompts_of(d.received)] == ["cat", "bird", "dog"]


def test_s7s_requests_of_a_chunk_run_concurrently_through_the_client_pool(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(200, openai_reply(FOUR), delay_s=0.3))
    s = settings_for(root, posix_store, d, over={"vlm.stage.chunk_requests": 12})
    run_adjudication(posix_store, s, S7Inputs(uncertain(9)))
    assert d.count == 9 and d.max_in_flight >= 2


def test_s7s_general_only_unhealthy_and_conceptless_clusters_are_never_sent(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d)
    rows = [
        s7s_row("g", "general_only", None, ordinal=0, candidates=[(1, 0.9)]),
        s7s_row("u", "uncertain", 0.9, folder_review=True),
        s7s_row("n", "uncertain", 0.8, ordinal=None),
        s7s_row("k", "uncertain", 0.7),
    ]
    inputs = S7Inputs(rows)
    run_adjudication(posix_store, s, inputs)
    assert (
        d.count == 1 and inputs.reads == ["k.png"] and [r["cluster_id"] for r in calls(posix_store)] == ["k"]
    )


def test_s7s_an_empty_queue_commits_nothing_and_sends_nothing(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    summary = run_adjudication(posix_store, settings_for(root, posix_store, d), S7Inputs([]))
    assert (summary.n_queued, summary.chunks, summary.stopped, d.count) == (0, [], None, 0)


# ---- the call budget -----------------------------------------------------------------------------------------------------------
def test_s7s_a_spent_budget_leaves_the_rest_unadjudicated_stops_cleanly_and_a_resume_asks_it_again(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    inputs = S7Inputs(uncertain(5))
    tight = settings_for(root, posix_store, d, budget=2, over={"vlm.stage.chunk_requests": 3})
    first = run_adjudication(posix_store, tight, inputs)
    assert d.count == 2 and first.stopped == "BUDGET_EXHAUSTED" and first.chunks_not_run == 1
    rows = calls(posix_store)
    assert len(rows) == 3  # chunk 1 was not run: its requests have no row, which means unadjudicated too
    spent = [r for r in rows if r["status"] == "unadjudicated"]
    assert len(spent) == 1 and (spent[0]["reason"], spent[0]["retryable"], spent[0]["attempts_sent"]) == (
        "BUDGET_EXHAUSTED",
        True,
        0,
    )
    assert spent[0]["p_present"] is None  # never a guessed value, never `absent`
    assert sorted(r["status"] for r in rows) == ["ok", "ok", "unadjudicated"]
    state_before = posix_store.read_state(STAGE, shard_id_for("vlm", "0"))
    assert state_before is not None
    done_ids = {r["call_id"]: r for r in rows if r["status"] == "ok"}

    roomy = settings_for(root, posix_store, d, budget=50, over={"vlm.stage.chunk_requests": 3})
    second = run_adjudication(posix_store, roomy, inputs)
    assert [c.status for c in second.chunks] == ["retried", "done"] and second.stopped is None
    assert d.count == 5  # only the unadjudicated request of chunk 0 and the two of chunk 1 were sent
    final = calls(posix_store)
    assert len(final) == 5 and {r["status"] for r in final} == {"ok"}
    for r in final:
        if r["call_id"] in done_ids:
            assert r["request_hash"] == done_ids[r["call_id"]]["request_hash"]  # carried, not asked again
    state_after = posix_store.read_state(STAGE, shard_id_for("vlm", "0"))
    assert (
        state_after is not None and state_after.attempt_id != state_before.attempt_id
    )  # re-committed by a new attempt
    assert state_after.stage_hash == state_before.stage_hash


def test_s7s_nothing_is_asked_again_on_a_finished_run(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d, over={"vlm.stage.chunk_requests": 2})
    inputs = S7Inputs(uncertain(3))
    run_adjudication(posix_store, s, inputs)
    before = d.count
    again = run_adjudication(posix_store, s, inputs)
    assert d.count == before and [c.status for c in again.chunks] == ["resumed", "resumed"]
    inputs.digest = "routing-2"  # the routing changed: the chunks are recomputed
    assert [c.status for c in run_adjudication(posix_store, s, inputs).chunks] == ["done", "done"]


# ---- ledger contention -----------------------------------------------------------------------------------------------------------
class ContendedClient:
    """TEST DOUBLE: the real client for every request except the named ones, which come back as the ledger's contention
    error with no attempt sent, exactly the outcome `VlmClient._guard` gives. T-RESOPT-VLM: the stage streams through
    `dispatch`, so the double replaces the real client's `_guard` for the named requests and passes `dispatch` on."""

    def __init__(self, real: VlmClient, contended: set[str]) -> None:
        self.real, self.contended = real, contended
        guard = real._guard  # noqa: SLF001

        def contended_guard(request: VlmRequest, *, probe: bool) -> Outcome:
            if request.request_id in contended:
                return Outcome(request.request_id, None, LedgerError("contention"), 0)
            return guard(request, probe=probe)

        real._guard = contended_guard  # type: ignore[method-assign]  # noqa: SLF001

    def dispatch(self, requests: Iterable[VlmRequest], *, buffer: int) -> Any:
        return self.real.dispatch(requests, buffer=buffer)

    def undo(self) -> None:
        """The contention is gone: the real client's own `_guard` again."""
        del self.real._guard  # noqa: SLF001


def test_s7s_a_request_stopped_by_ledger_contention_is_unadjudicated_not_a_stage_stop_and_is_asked_again(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    from curation.vlm.stage import build_queue

    d = make_double(OK)
    s = settings_for(root, posix_store, d)
    inputs = S7Inputs(uncertain(4))
    queue = build_queue(s, inputs.routing()[0])
    contended = {queue[1].call_id, queue[2].call_id}
    real = VlmClient(s.vlm, posix_store)
    try:
        double = ContendedClient(real, contended)
        summary = run_adjudication(posix_store, s, inputs, client=double)  # type: ignore[arg-type]
        assert summary.stopped is None and summary.warnings == {"LEDGER_CONTENTION": 2}
        rows = {r["call_id"]: r for r in calls(posix_store)}
        for cid in contended:
            r = rows[cid]
            assert (r["status"], r["reason"], r["retryable"], r["attempts_sent"]) == (
                "unadjudicated",
                "LEDGER_CONTENTION",
                True,
                0,
            )
            assert r["warnings"] == ["LEDGER_CONTENTION"] and r["p_present"] is None
        assert d.count == 2
        double.undo()
        again = run_adjudication(posix_store, s, inputs, client=real)  # the contention is gone
        assert [c.status for c in again.chunks] == ["retried"] and d.count == 4
        assert {r["status"] for r in calls(posix_store)} == {"ok"}
    finally:
        real.close()


# ---- refusals, rejections, provider stops ------------------------------------------------------------------------------------------
def test_s7s_a_provider_refusal_is_recorded_with_its_warning_and_never_asked_again(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(200, openai_reply(None, content="", refusal="I cannot help")))
    s = settings_for(root, posix_store, d)
    inputs = S7Inputs(uncertain(2))
    summary = run_adjudication(posix_store, s, inputs)
    rows = calls(posix_store)
    assert {(r["status"], r["reason"], r["retryable"]) for r in rows} == {
        ("refused", "PROVIDER_REFUSED", False)
    }
    assert all("PROVIDER_REFUSED" in r["warnings"] and r["p_present"] is None for r in rows)
    assert summary.warnings["PROVIDER_REFUSED"] == 2
    before = d.count
    run_adjudication(posix_store, s, inputs)
    assert d.count == before  # a refusal is final


@pytest.mark.parametrize("status", [400, 404, 413, 422])
def test_s7s_a_deterministic_per_request_rejection_is_that_requests_failure_and_stops_nothing(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], status: int
) -> None:
    def reply(r: Received) -> Reply:
        if '"bird"' in r.json["messages"][0]["content"][1]["text"]:
            return Reply(status, {"error": {"message": "the image is not acceptable"}})
        return Reply(200, openai_reply(FOUR))

    d = make_double(reply)
    s = settings_for(root, posix_store, d)
    rows_in = [
        s7s_row("c00", "uncertain", 0.9, ordinal=0),
        s7s_row("c01", "uncertain", 0.8, ordinal=2),
        s7s_row("c02", "uncertain", 0.7, ordinal=1),
    ]
    summary = run_adjudication(posix_store, s, S7Inputs(rows_in))
    got = by_id(calls(posix_store))
    assert summary.stopped is None
    bad = got["c01/ownNone"]
    assert (bad["status"], bad["reason"], bad["retryable"]) == ("failed", "REQUEST_REJECTED", False)
    # T-ANTHFIX: the provider's own error text is kept on the failed row, and only there
    assert bad["reason_detail"] == "the image is not acceptable" and summary.n_rejected == 1
    assert got["c00/ownNone"]["status"] == got["c02/ownNone"]["status"] == "ok"  # the others went through
    assert got["c00/ownNone"]["reason_detail"] is None and got["c02/ownNone"]["reason_detail"] is None
    before = d.count
    run_adjudication(posix_store, s, S7Inputs(rows_in))
    assert d.count == before  # not retryable


@pytest.mark.parametrize("status", [401, 402, 403])
def test_s7s_a_refused_key_stops_the_stage_after_recording_the_chunk(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], status: int
) -> None:
    d = make_double(lambda r: Reply(status, {"error": {"message": "key refused"}}))
    s = settings_for(root, posix_store, d, over={"vlm.stage.chunk_requests": 3})
    summary = run_adjudication(posix_store, s, S7Inputs(uncertain(7)))
    assert (
        summary.stopped == "PROVIDER_STOPPED" and summary.chunks_not_run == 2 and d.count == 1
    )  # only the probe left
    rows = calls(posix_store)
    assert len(rows) == 3 and {(r["status"], r["reason"], r["retryable"]) for r in rows} == {
        ("unadjudicated", "PROVIDER_STOPPED", True)
    }


def test_s7s_a_backend_that_is_down_after_its_retries_stops_the_stage(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(close_early=True))
    s = settings_for(root, posix_store, d, over={"vlm.stage.chunk_requests": 3})
    summary = run_adjudication(posix_store, s, S7Inputs(uncertain(6)))
    assert summary.stopped == BACKEND_DOWN and summary.chunks_not_run == 1
    rows = calls(posix_store)
    assert {(r["status"], r["reason"], r["retryable"]) for r in rows} == {
        ("unadjudicated", "PROVIDER_UNAVAILABLE", True)
    }


def test_s7s_a_failed_read_is_retryable_and_an_undecodable_image_is_final(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """F8: a read that failed (no call was spent) is asked again on a resume; bytes no decoder opens are final."""
    d = make_double(OK)
    s = settings_for(root, posix_store, d)
    rows_in = uncertain(3)
    # c01 has no file at all (a failed read), c02 has bytes no decoder opens (final)
    inputs = S7Inputs(rows_in, {"c00.png": image_bytes(), "c02.png": b"not an image"})
    summary = run_adjudication(posix_store, s, inputs)
    got = by_id(calls(posix_store))
    assert summary.stopped is None and got["c00/ownNone"]["status"] == "ok"
    read = got["c01/ownNone"]
    assert (read["status"], read["reason"], read["retryable"]) == ("unadjudicated", "IMAGE_READ_FAILED", True)
    bad = got["c02/ownNone"]
    assert (bad["status"], bad["reason"], bad["retryable"]) == ("failed", "IMAGE_UNDECODABLE", False)
    assert read["attempts_sent"] == bad["attempts_sent"] == 0 and read["p_present"] is None
    assert (
        d.count == 1
        and summary.warnings["IMAGE_READ_FAILED"] == 1
        and summary.warnings["IMAGE_UNDECODABLE"] == 1
    )
    inputs.images["c01.png"] = image_bytes()  # the storage error is gone
    again = run_adjudication(posix_store, s, inputs)
    final = by_id(calls(posix_store))
    assert d.count == 2 and again.n_asked == 1  # only the failed read is asked; the other two are not
    assert final["c01/ownNone"]["status"] == "ok" and final["c02/ownNone"]["reason"] == "IMAGE_UNDECODABLE"


@pytest.mark.parametrize(
    ("error", "verdict"),
    [
        (LedgerError("x"), ("unadjudicated", "LEDGER_CONTENTION", True, None)),
        (BudgetExhausted("x"), ("unadjudicated", "BUDGET_EXHAUSTED", True, "BUDGET_EXHAUSTED")),
        (
            QuotaExhausted("x", status=429, attempts=3),
            ("unadjudicated", "QUOTA_EXHAUSTED", True, "QUOTA_EXHAUSTED"),
        ),
        (ProviderRejected("x", status=401), ("unadjudicated", "PROVIDER_STOPPED", True, "PROVIDER_STOPPED")),
        (ProviderRejected("x", status=402), ("unadjudicated", "PROVIDER_STOPPED", True, "PROVIDER_STOPPED")),
        (ProviderRejected("x", status=403), ("unadjudicated", "PROVIDER_STOPPED", True, "PROVIDER_STOPPED")),
        (ProviderRejected("x", status=400), ("failed", "REQUEST_REJECTED", False, None)),
        (ProviderRejected("x", status=404), ("failed", "REQUEST_REJECTED", False, None)),
        (ProviderRejected("x", status=413), ("failed", "REQUEST_REJECTED", False, None)),
        (ProviderRejected("x", status=422), ("failed", "REQUEST_REJECTED", False, None)),
        (
            ProviderUnavailable("x", status=503, attempts=3),
            ("unadjudicated", "PROVIDER_UNAVAILABLE", True, None),
        ),
        (TransportError("connect", "refused"), ("unadjudicated", "PROVIDER_UNAVAILABLE", True, None)),
        (ImageError("x"), ("failed", "IMAGE_UNDECODABLE", False, None)),
        (RuntimeError("bug"), ("failed", "UNEXPECTED_FAILURE", False, None)),
        (CapabilityMismatch("x"), ("unadjudicated", "CAPABILITY_MISMATCH", True, "CAPABILITY_MISMATCH")),
        (CredentialError("x"), ("unadjudicated", "CLIENT_CONFIG", True, "CLIENT_CONFIG")),
        (ImageTransportUnsupported("x"), ("unadjudicated", "CLIENT_CONFIG", True, "CLIENT_CONFIG")),
        (VlmConfigError("x"), ("unadjudicated", "CLIENT_CONFIG", True, "CLIENT_CONFIG")),
        # T-CTXGEN fix round 1: the byte cap is in no S7 hash, so a too-large image is never stored as a failure
        (RequestTooLarge("x"), ("unadjudicated", "CLIENT_CONFIG", True, None)),
        (MalformedResponse("x"), ("failed", "MALFORMED_RESPONSE", False, None)),
        (UnexpectedFailure("x"), ("failed", "UNEXPECTED_FAILURE", False, None)),
        (VlmError("x"), ("failed", "CLIENT_ERROR", False, None)),
    ],
)
def test_s7s_every_error_class_has_one_recorded_verdict(error: Exception, verdict: tuple[Any, ...]) -> None:
    v = classify(error)
    assert (v.status, v.reason, v.retryable, v.stop) == verdict


# ---- the real inputs ----------------------------------------------------------------------------------------------------------------
def test_s7s_the_storage_inputs_read_the_original_from_the_input_root_read_only(
    root: Path, posix_store: Storage
) -> None:
    import pyarrow as pa

    (root / "in" / "cat").mkdir(parents=True)
    data = image_bytes((20, 10), "PNG")
    (root / "in" / "cat" / "1.png").write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    s = StageSettings.from_config(s7s_config(root), root)
    concepts = pa.table(
        {
            "concept_ordinal": pa.array([0], pa.int32()),
            "folder": ["cat"],
            "keywords": [["cat", "kitten"]],
            "description": [None],
        }
    )
    inputs = StorageStageInputs(
        posix_store, s, lambda: ([], "d"), lambda sid: concepts, lambda sid, o: ("dog",)
    )
    assert inputs.read_image("dataset", "cat/1.png") == data
    with pytest.raises(Exception, match="no object"):
        inputs.read_image("dataset", "cat/missing.png")
    info = inputs.concept("dataset", 0)
    assert info.folder == "cat" and info.text.keywords == ("cat", "kitten") and info.text.description is None
    assert info.text.siblings == ("dog",)
    assert (
        hashlib.sha256((root / "in" / "cat" / "1.png").read_bytes()).hexdigest() == digest
    )  # never modified
    assert not hasattr(posix_store.input_view(str(root / "in")), "write")
    with pytest.raises(VlmConfigError, match="input.sources"):  # an unknown source is refused, not guessed
        inputs.read_image("elsewhere", "cat/1.png")


def test_s7s_the_calibration_loader_names_the_profile_file(root: Path, posix_store: Storage) -> None:
    s = StageSettings.from_config(s7s_config(root), root)
    s7s_write_calibration(posix_store, s7s_calibration_doc(s))
    assert len(load_calibration(posix_store, s.calibration_artifact).entries) == 6  # three kinds x two modes
    del root


def _unused(_: Received) -> None:  # keeps the import list honest for the shared helpers
    return None
