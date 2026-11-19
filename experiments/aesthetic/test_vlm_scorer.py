"""`score_vlm` and `ask_vectors` against labelled client doubles (the real adapter paths are in test_vlm_adapters)."""

from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from curation.vlm.errors import (
    BudgetExhausted,
    ImageError,
    MalformedResponse,
    ProviderRejected,
    ProviderUnavailable,
    QuotaExhausted,
    RequestTooLarge,
    TransportError,
    UnexpectedFailure,
)
from curation.vlm.types import VlmRequest
from experiments.aesthetic.vlm_fit import MODE_FIRST_TOKEN, MODE_STRUCTURED, VlmStop
from experiments.aesthetic.vlm_scorer import (
    MODE_GENERATE,
    RejectionRunStopped,
    StageStopped,
    ask_vectors,
    score_vlm,
)

LETTERS = ("A", "B")
COMMON: dict[str, Any] = {
    "role": "r",
    "prompt": "p",
    "fallback_prompt": "f",
    "letters": LETTERS,
    "score_key": "q",
    "rejection_stop_after": 5,
}
ARTIFACT = {"mode": MODE_FIRST_TOKEN, "form": "expected", "letters": list(LETTERS), "scores": [2.0, 8.0]}


def _result(mode: str, **fields: Any) -> Any:
    base: dict[str, Any] = {
        "status": "ok",
        "scoring_mode": mode,
        "parsed": None,
        "first_token": None,
        "structured": None,
        "latency_ms": 5.0,
        "attempts": 1,
        "tokens": SimpleNamespace(input=3, output=1),
        "warnings": (),
    }
    return SimpleNamespace(**{**base, **fields})


class ClientDouble:
    """Labelled double: answers every request with one prepared result (a test double, never live evidence)."""

    def __init__(self, result: Any = None, error: Any = None) -> None:
        self.result, self.error = result, error
        self.seen: list[VlmRequest] = []

    def run(self, requests: Sequence[VlmRequest]) -> Sequence[Any]:
        self.seen = list(requests)
        return [
            SimpleNamespace(request_id=r.request_id, error=self.error, result=self.result) for r in requests
        ]


def _first_token(p: dict[str, float] | None, outside: float = 0.0) -> Any:
    return _result(MODE_FIRST_TOKEN, first_token=SimpleNamespace(p=p, outside_mass=outside))


def test_generate_mode_reads_the_parsed_score_and_refuses_bad_values() -> None:
    images = {"a": b"x", "b": b"y"}
    ok = ClientDouble(_result("generate", parsed={"q": 7}))
    scored = score_vlm(ok, images, mode=MODE_GENERATE, artifact=None, **COMMON)
    assert scored.scores == {"a": 7.0, "b": 7.0} and scored.vectors == []
    for parsed, message in (
        ({"q": float("nan")}, "finite"),
        ({"other": 1}, "lacks"),
        ({"q": True}, "finite"),
    ):
        with pytest.raises(ValueError, match=message):
            score_vlm(
                ClientDouble(_result("generate", parsed=parsed)),
                images,
                mode=MODE_GENERATE,
                artifact=None,
                **COMMON,
            )
    with pytest.raises(ValueError, match="failed"):
        score_vlm(
            ClientDouble(_result("generate", status="parse_failed")),
            images,
            mode=MODE_GENERATE,
            artifact=None,
            **COMMON,
        )


def test_letter_mode_scores_the_expected_value_and_counts_unscored_as_none() -> None:
    images = {"a": b"x"}
    scored = score_vlm(
        ClientDouble(_first_token({"A": 0.25, "B": 0.75})),
        images,
        mode=MODE_FIRST_TOKEN,
        artifact=ARTIFACT,
        **COMMON,
    )
    assert scored.scores == {"a": pytest.approx(0.25 * 2.0 + 0.75 * 8.0)}
    assert scored.vectors[0].vector == (0.25, 0.75)
    missing = score_vlm(
        ClientDouble(_first_token(None, 0.4)), images, mode=MODE_FIRST_TOKEN, artifact=ARTIFACT, **COMMON
    )
    assert missing.scores == {"a": None}  # never scored 0
    assert missing.vectors[0].status == "incomplete_letters" and missing.vectors[0].outside_mass == 0.4


def test_letter_mode_requires_an_artifact_and_the_matching_mode() -> None:
    images = {"a": b"x"}
    with pytest.raises(ValueError, match="required"):
        score_vlm(
            ClientDouble(_first_token({"A": 1.0, "B": 0.0})),
            images,
            mode=MODE_FIRST_TOKEN,
            artifact=None,
            **COMMON,
        )
    structured = _result(
        MODE_STRUCTURED, structured=SimpleNamespace(choice="A", verbal_confidence={"A": 0.9, "B": 0.1})
    )
    with pytest.raises(ValueError, match="modes never mix"):
        score_vlm(ClientDouble(structured), images, mode=MODE_FIRST_TOKEN, artifact=ARTIFACT, **COMMON)


def test_structured_vectors_and_warning_codes_are_reported() -> None:
    warning = SimpleNamespace(code="SCORING_FALLBACK")
    answer = SimpleNamespace(choice="B", verbal_confidence={"A": 0.2, "B": 0.8})
    client = ClientDouble(_result(MODE_STRUCTURED, structured=answer, warnings=(warning,)))
    vectors = ask_vectors(
        client,
        {"a": b"x"},
        role="r",
        prompt="p",
        fallback_prompt="f",
        letters=LETTERS,
        rejection_stop_after=5,
    )
    assert vectors["a"].vector == (0.2, 0.8) and vectors["a"].choice == "B"
    assert vectors["a"].warnings == ("SCORING_FALLBACK",)
    assert client.seen[0].answer_letters == LETTERS and client.seen[0].fallback_prompt_text == "f"
    artifact = {"mode": MODE_STRUCTURED, "form": "choice", "letters": list(LETTERS), "scores": [1.0, 9.0]}
    scored = score_vlm(client, {"a": b"x"}, mode=MODE_STRUCTURED, artifact=artifact, **COMMON)
    assert scored.scores == {"a": 9.0} and scored.warnings == ("SCORING_FALLBACK",)


@pytest.mark.parametrize(
    "answer,status",
    [
        (None, "no_structured_answer"),
        (SimpleNamespace(choice="Z", verbal_confidence={"A": 1.0, "B": 0.0}), "invalid_choice"),
    ],
)
def test_unusable_structured_answer_is_an_unscored_vector(answer: Any, status: str) -> None:
    client = ClientDouble(_result(MODE_STRUCTURED, structured=answer))
    vector = ask_vectors(
        client,
        {"a": b"x"},
        role="r",
        prompt="p",
        fallback_prompt="f",
        letters=LETTERS,
        rejection_stop_after=5,
    )["a"]
    assert vector.vector is None and vector.status == status


def test_a_valid_choice_with_partial_confidences_is_scored_by_the_choice_form_only() -> None:
    """P3-4: the choice form needs only a valid choice; the confidence form needs the full map."""
    answer = SimpleNamespace(choice="B", verbal_confidence={"A": 0.4})
    client = ClientDouble(_result(MODE_STRUCTURED, structured=answer))
    vector = ask_vectors(
        client,
        {"a": b"x"},
        role="r",
        prompt="p",
        fallback_prompt="f",
        letters=LETTERS,
        rejection_stop_after=5,
    )["a"]
    assert vector.status == "ok" and vector.choice == "B" and vector.confidence_complete is False
    choice = {"mode": MODE_STRUCTURED, "form": "choice", "letters": list(LETTERS), "scores": [1.0, 9.0]}
    confidence = {**choice, "form": "confidence"}
    assert score_vlm(client, {"a": b"x"}, mode=MODE_STRUCTURED, artifact=choice, **COMMON).scores == {
        "a": 9.0
    }
    assert score_vlm(client, {"a": b"x"}, mode=MODE_STRUCTURED, artifact=confidence, **COMMON).scores == {
        "a": None
    }  # unscored under the confidence form, never 0


def test_one_failed_request_is_an_unscored_item_and_a_stop_raises_with_the_answered_vectors() -> None:
    """P2-1: errors that end one request are recorded; a stop of the backend keeps the answered items."""
    ok = _first_token({"A": 0.25, "B": 0.75})

    class Mixed:
        def __init__(self, error: Any, sent: bool = True) -> None:
            self.error, self.sent = error, sent

        def run(self, requests: Sequence[VlmRequest]) -> Sequence[Any]:
            return [
                SimpleNamespace(
                    request_id=r.request_id,
                    error=self.error if r.request_id == "bad" else None,
                    result=None if r.request_id == "bad" else ok,
                    sent=self.sent or r.request_id != "bad",
                    attempts_sent=1 if self.sent or r.request_id != "bad" else 0,
                )
                for r in requests
            ]

    images = {"a": b"x", "bad": b"y", "c": b"z"}
    answered: list[
        Any
    ] = [  # the provider received the request and answered it with a rejection (fix round 2)
        ProviderRejected("400", status=400),
        ProviderRejected("404", status=404),
        MalformedResponse("shape"),
    ]
    for error in answered:
        got = ask_vectors(
            Mixed(error),
            images,
            role="r",
            prompt="p",
            fallback_prompt="f",
            letters=LETTERS,
            rejection_stop_after=5,
        )
        assert got["bad"].vector is None and got["bad"].status == f"request_failed:{type(error).__name__}"
        assert got["bad"].attempts == 1 and got["a"].vector == (0.25, 0.75)
    stops: list[Any] = [
        BudgetExhausted("spent"),
        QuotaExhausted("429", status=429, attempts=3),
        ProviderRejected("401", status=401),
        ProviderRejected("402", status=402),
        ProviderRejected("403", status=403),
        ProviderUnavailable("5xx", status=503, attempts=3),  # transient by nature: the item was not served
        TransportError("refused", "connection refused"),
        UnexpectedFailure("bug"),  # a bug says nothing about the item
        ImageError("undecodable"),
        RequestTooLarge("too big"),
        "not a client error",
    ]
    for stop in stops:
        with pytest.raises(StageStopped, match="VLM request failed") as caught:
            ask_vectors(
                Mixed(stop),
                images,
                role="r",
                prompt="p",
                fallback_prompt="f",
                letters=LETTERS,
                rejection_stop_after=5,
            )
        assert caught.value.cause is stop and set(caught.value.answered) == {"a", "c"}
    for error in answered:  # a rejection that never reached the provider (a failed role probe) is no answer
        with pytest.raises(StageStopped) as unsent:
            ask_vectors(
                Mixed(error, sent=False),
                images,
                role="r",
                prompt="p",
                fallback_prompt="f",
                letters=LETTERS,
                rejection_stop_after=5,
            )
        assert unsent.value.cause is error and set(unsent.value.answered) == {"a", "c"}


OK_ANSWER = _first_token({"A": 0.25, "B": 0.75})


def _outcome(key: str, error: Any = None, *, sent: bool = False, result: Any = OK_ANSWER) -> Any:
    """Labelled double of one client outcome: `sent` says whether the request reached the transport."""
    return SimpleNamespace(
        request_id=key,
        error=error,
        result=None if error is not None else result,
        sent=sent or error is None,
        attempts_sent=0 if error is not None and not sent else 1,
    )


def _rejected(key: str, error: Any = None) -> Any:
    return _outcome(key, error if error is not None else ProviderRejected("404", status=404), sent=True)


class Scripted:
    """Labelled double: `make(request_id)` builds each outcome; every call's request ids are recorded."""

    def __init__(self, make: Any) -> None:
        self.make = make
        self.calls: list[list[str]] = []

    def run(self, requests: Sequence[VlmRequest]) -> Sequence[Any]:
        self.calls.append([r.request_id for r in requests])
        return [self.make(r.request_id) for r in requests]


CALL: dict[str, Any] = {
    "role": "r",
    "prompt": "p",
    "fallback_prompt": "f",
    "letters": LETTERS,
    "rejection_stop_after": 5,
}
REFUSALS: list[Any] = [ImageError("undecodable"), RequestTooLarge("too big")]


def test_a_client_refusal_is_classified_by_error_provenance_not_by_batch_shape() -> None:
    """Fix round 3 (P2-B, P3-e). An error object that belongs to ONE outcome is that item's own refusal (unscored with
    its reason, nothing drawn); one object on several outcomes is the failed role probe the client copied: the first
    request is the probe's own item (unscored), the others are copies, a stop that a rerun asks again."""
    images = {"a": b"x", "bad": b"y", "c": b"z"}
    for error in REFUSALS:
        name = type(error).__name__
        got = ask_vectors(
            Scripted(lambda k, e=error: _outcome(k, e) if k == "bad" else _outcome(k)), images, **CALL
        )
        assert got["bad"].status == f"request_failed:{name}" and got["bad"].vector is None
        assert got["bad"].attempts == 0 and got["a"].vector == (0.25, 0.75)  # nothing was drawn for it
        single = ask_vectors(Scripted(lambda k, e=error: _outcome(k, e)), {"only": b"x"}, **CALL)
        assert single["only"].status == f"request_failed:{name}"  # one item: its own refusal, not a stop
        distinct = ask_vectors(Scripted(lambda k, e=error: _outcome(k, type(e)(k))), images, **CALL)
        assert {v.status for v in distinct.values()} == {
            f"request_failed:{name}"
        }  # all items, each its own error
        with pytest.raises(StageStopped):  # a refusal after the ledger drew a unit is not that case: a stop
            ask_vectors(
                Scripted(lambda k, e=error: _outcome(k, e, sent=True) if k == "bad" else _outcome(k)),
                images,
                **CALL,
            )
    shared = ImageError(
        "failed probe"
    )  # one object on every outcome: the probe's error copied to unsent requests
    with pytest.raises(StageStopped) as copied:
        ask_vectors(Scripted(lambda k: _outcome(k, shared)), {**images, "d": b"w"}, **CALL)
    assert list(copied.value.answered) == [
        "a"
    ]  # the probe's own item is answered; the three copies are asked again
    assert copied.value.answered["a"].status == "request_failed:ImageError"
    mixed = {"first": b"1", "a": b"x", "b": b"y"}
    with pytest.raises(StageStopped) as probe:  # answered, copied and refused-for-itself outcomes in one call
        ask_vectors(Scripted(lambda k: _outcome(k, shared) if k != "b" else _outcome(k)), mixed, **CALL)
    assert set(probe.value.answered) == {"first", "b"}
    assert probe.value.answered["first"].status == "request_failed:ImageError"


def test_an_undecodable_probe_item_makes_progress_on_every_rerun_probe_9() -> None:
    """P2-B. The probe's own item is a bad image, so the client copies its error to the whole batch. The old rule turned
    that into a stop with nothing saved and every rerun probed the same item again."""
    shared = ImageError("undecodable")
    images = {"bad": b"x", "b": b"y", "c": b"z"}
    with pytest.raises(StageStopped) as first:
        ask_vectors(Scripted(lambda k: _outcome(k, shared)), images, **CALL)
    assert set(first.value.answered) == {"bad"}  # progress: the probe item is saved as unscored
    rest = {k: v for k, v in images.items() if k not in first.value.answered}
    got = ask_vectors(Scripted(lambda k: _outcome(k)), rest, **CALL)  # the rerun's probe is a good image
    assert {v.status for v in got.values()} == {"ok"}
    many = {f"i{n}": b"x" for n in range(8)}
    client = Scripted(lambda k: _outcome(k, shared))
    with pytest.raises(StageStopped):
        ask_vectors(client, many, **{**CALL, "rejection_stop_after": 3})
    assert client.calls == [list(many)[:3]]  # a stop in the first batch: the rest is never sent


def test_a_tail_of_distinct_client_refusals_is_unscored_not_a_stop_probe_6() -> None:
    """P3-e. Two or more items, each with its own refusal (a tail shard of corrupt images), are all unscored: the old
    'every request refused' rule stopped on every rerun."""
    images = {"x": b"1", "y": b"2"}
    got = ask_vectors(Scripted(lambda k: _outcome(k, ImageError(f"corrupt {k}"))), images, **CALL)
    assert {v.status for v in got.values()} == {"request_failed:ImageError"} and set(got) == set(images)


class ModelClient:
    """Labelled double of the real client's probe rule: the first request of the first call is the capability probe;
    a bad image on it fails the probe and its error object is copied to every request of the call (nothing sent), else
    each bad image is refused with an error of its own."""

    def __init__(self, bad: set[str]) -> None:
        self.bad, self.probed = bad, False

    def run(self, requests: Sequence[VlmRequest]) -> Sequence[Any]:
        if not self.probed and requests[0].request_id in self.bad:
            shared = ImageError("probe")
            return [_outcome(r.request_id, shared) for r in requests]
        self.probed = True
        return [
            _outcome(r.request_id, ImageError(r.request_id))
            if r.request_id in self.bad
            else _outcome(r.request_id)
            for r in requests
        ]


@settings(derandomize=True, deadline=None, max_examples=80)
@given(st.lists(st.booleans(), min_size=1, max_size=14), st.integers(1, 6))
def test_every_rerun_makes_progress_whatever_the_mix_of_good_and_refused_items(
    flags: list[bool], limit: int
) -> None:
    """Invariant (fix round 3): each ask either answers every item or saves at least one answer, so a rerun loop ends,
    and an item is unscored exactly when its image is refused."""
    images = {f"i{n}": b"x" for n in range(len(flags))}
    client = ModelClient({key for key, bad in zip(images, flags, strict=True) if bad})
    done: dict[str, Any] = {}
    for _ in range(len(images) + 1):
        todo = {key: image for key, image in images.items() if key not in done}
        if not todo:
            break
        try:
            done.update(ask_vectors(client, todo, **{**CALL, "rejection_stop_after": limit}))
        except StageStopped as stop:
            assert stop.answered, "a rerun that saves nothing would repeat forever"
            done.update(stop.answered)
    assert set(done) == set(images)
    assert all((done[key].vector is None) == (key in client.bad) for key in images)


def test_a_backend_that_rejects_every_request_stops_after_the_configured_run_probe_8() -> None:
    """P3-f. A retired model answers every request with the same 4xx: the stage stops after `rejection_stop_after`
    requests instead of paying for the whole sample, and the rejected run is not committed."""
    images = {f"i{n}": b"x" for n in range(12)}
    client = Scripted(_rejected)
    with pytest.raises(
        RejectionRunStopped, match=r"5 consecutive.*ProviderRejected.*rejection_stop_after=5"
    ) as caught:
        ask_vectors(client, images, **CALL)
    assert client.calls == [list(images)[:5]]  # the rest of the sample was never sent
    assert caught.value.answered == {} and isinstance(caught.value, StageStopped)


def test_a_rejection_run_that_starts_later_withholds_only_the_run() -> None:
    images = {f"i{n}": b"x" for n in range(12)}
    client = Scripted(lambda k: _outcome(k) if int(k[1:]) < 3 else _rejected(k))
    with pytest.raises(RejectionRunStopped, match="9 consecutive") as caught:
        ask_vectors(client, images, **CALL)
    assert list(caught.value.answered) == [
        "i0",
        "i1",
        "i2",
    ]  # earlier answers stay saved; the run is asked again
    assert len(client.calls) == 2  # the first 5 had no full run; the rest followed as one batch


def test_a_rejection_run_shorter_than_the_limit_or_broken_is_kept_as_unscored_answers() -> None:
    images = {f"i{n}": b"x" for n in range(12)}
    pattern = {"i2", "i3", "i4", "i5"}  # 4 rejections in a row, the limit is 5
    got = ask_vectors(Scripted(lambda k: _rejected(k) if k in pattern else _outcome(k)), images, **CALL)
    assert {k for k, v in got.items() if v.vector is None} == pattern
    broken = {"i1", "i2", "i4", "i5", "i6"}  # an answered item in the middle breaks the run
    got = ask_vectors(Scripted(lambda k: _rejected(k) if k in broken else _outcome(k)), images, **CALL)
    assert {k for k, v in got.items() if v.vector is None} == broken
    mixed = {
        "i0": 404,
        "i1": 404,
        "i2": 404,
        "i3": 400,
        "i4": 400,
        "i5": 400,
    }  # two classes of 3, never 5 of one

    def varied(key: str) -> Any:
        return (
            _rejected(key, ProviderRejected("x", status=mixed[key]))
            if key in mixed
            else _rejected(key, MalformedResponse("s"))
        )

    assert len(ask_vectors(Scripted(varied), images, **{**CALL, "rejection_stop_after": 7})) == 12


def test_the_stop_message_names_the_rejected_keys_and_the_way_past_them_c4_g() -> None:
    """C4-g. Items the provider rejects for themselves (a run of 5 in a shard of 10) stopped every rerun after five paid
    calls; the message now names the rejected keys and `vlm.rejection_stop_after` as the way past them."""
    images = {f"i{n}": b"x" for n in range(10)}
    bad = {"i2", "i3", "i4", "i5", "i6"}
    with pytest.raises(RejectionRunStopped) as caught:
        ask_vectors(Scripted(lambda k: _rejected(k) if k in bad else _outcome(k)), images, **CALL)
    assert caught.value.run == ("i2", "i3", "i4", "i5", "i6")
    message = str(caught.value)
    assert "i2, i3, i4, i5, i6" in message and "raise vlm.rejection_stop_after above 5" in message
    assert "fix the model, endpoint or request schema" in message  # the other cause keeps its remedy
    assert set(caught.value.answered) == set(images) - bad
    # The remedy works: a limit above the run length keeps the rejected items as unscored answers.
    got = ask_vectors(
        Scripted(lambda k: _rejected(k) if k in bad else _outcome(k)),
        images,
        **{**CALL, "rejection_stop_after": 6},
    )
    assert {k for k, v in got.items() if v.vector is None} == bad
    # A run longer than the limit lists only the `limit` keys already paid for, but reports the whole length.
    with pytest.raises(RejectionRunStopped) as long:
        ask_vectors(Scripted(_rejected), images, **{**CALL, "rejection_stop_after": 3})
    assert len(long.value.run) == 3 and "i0, i1, i2" in str(long.value) and "i3" not in str(long.value)
    with pytest.raises(RejectionRunStopped) as whole:
        ask_vectors(Scripted(lambda k: _outcome(k) if k == "i0" else _rejected(k)), images, **CALL)
    assert len(whole.value.run) == 9 and "above 9" in str(whole.value)
    assert "i1, i2, i3, i4, i5" in str(whole.value) and "i6" not in str(whole.value)


def test_a_stop_and_a_rejection_run_in_one_call_commit_the_stop_but_not_the_run_c4_i() -> None:
    """C4-i. A backend stop outranks a rejection run, and the withheld run is not among the answers the caller saves."""
    images = {f"i{n}": b"x" for n in range(8)}

    def make(key: str) -> Any:
        if key in {"i3", "i4", "i5"}:
            return _rejected(key)
        return _outcome(key, BudgetExhausted("spent")) if key == "i6" else _outcome(key)

    client = Scripted(make)
    with pytest.raises(StageStopped) as caught:
        ask_vectors(client, images, **{**CALL, "rejection_stop_after": 3})
    assert not isinstance(caught.value, RejectionRunStopped) and caught.value.cause is not None
    assert len(client.calls) == 2  # the first 3 had no run and no stop, the rest went out as one batch
    assert set(caught.value.answered) == {
        "i0",
        "i1",
        "i2",
        "i7",
    }  # the run i3-i5 and the unsent i6 are asked again


def test_a_client_refusal_neither_extends_nor_breaks_a_rejection_run() -> None:
    images = {f"i{n}": b"x" for n in range(8)}
    client = Scripted(lambda k: _outcome(k, ImageError("bad")) if k == "i2" else _rejected(k))
    with pytest.raises(RejectionRunStopped) as caught:
        ask_vectors(client, images, **{**CALL, "rejection_stop_after": 3})
    assert list(caught.value.answered) == ["i2"]  # the refused item is its own answer, saved
    assert (
        len(client.calls) == 2
    )  # the first 3 held one refusal and 2 rejections: no full run yet, the rest followed
    assert "7 consecutive" in caught.value.args[0]  # the refusal at i2 did not split the run of 7


def test_one_rejection_run_limit_of_one_stops_at_the_first_rejection() -> None:
    client = Scripted(_rejected)
    with pytest.raises(RejectionRunStopped):
        ask_vectors(client, {"a": b"x", "b": b"y"}, **{**CALL, "rejection_stop_after": 1})
    assert client.calls == [["a"]]
    with pytest.raises(ValueError, match="at least 1"):
        ask_vectors(client, {"a": b"x"}, **{**CALL, "rejection_stop_after": 0})
    with pytest.raises(ValueError, match="at least 1"):
        score_vlm(
            client, {"a": b"x"}, mode=MODE_GENERATE, artifact=None, **{**COMMON, "rejection_stop_after": 0}
        )


def test_generate_mode_stops_on_a_rejection_run_too() -> None:
    parsed = _result("generate", parsed={"q": 7})
    images = {f"i{n}": b"x" for n in range(9)}
    client = Scripted(_rejected)
    with pytest.raises(RejectionRunStopped):
        score_vlm(client, images, mode=MODE_GENERATE, artifact=None, **COMMON)
    assert client.calls == [list(images)[:5]]
    ok = Scripted(lambda k: _outcome(k, result=parsed))
    assert set(score_vlm(ok, images, mode=MODE_GENERATE, artifact=None, **COMMON).scores) == set(images)


def test_a_failed_probe_makes_only_its_own_request_an_answer() -> None:
    """The probe is the first request; its rejection is that item's answer, the same error on the unsent ones is not."""
    error = ProviderRejected("400", status=400)

    class ProbeFails:
        def run(self, requests: Sequence[VlmRequest]) -> Sequence[Any]:
            return [
                SimpleNamespace(
                    request_id=r.request_id, error=error, result=None, sent=n == 0, attempts_sent=int(n == 0)
                )
                for n, r in enumerate(requests)
            ]

    images = {"first": b"x", "second": b"y", "third": b"z"}
    with pytest.raises(StageStopped) as caught:
        ask_vectors(
            ProbeFails(),
            images,
            role="r",
            prompt="p",
            fallback_prompt="f",
            letters=LETTERS,
            rejection_stop_after=5,
        )
    assert set(caught.value.answered) == {"first"}
    assert caught.value.answered["first"].status == "request_failed:ProviderRejected"


def test_generate_mode_records_a_failed_request_as_unscored_and_raises_on_a_stop() -> None:
    parsed = _result("generate", parsed={"q": 7})

    def client(error: Any) -> ClientDouble:
        double = ClientDouble(parsed)
        run = double.run

        def patched(requests: Sequence[VlmRequest]) -> Sequence[Any]:
            return [
                SimpleNamespace(request_id=o.request_id, error=error, result=None, sent=True, attempts_sent=1)
                if o.request_id == "bad"
                else o
                for o in run(requests)
            ]

        double.run = patched  # type: ignore[method-assign]
        return double

    images = {"a": b"x", "bad": b"y"}
    got = score_vlm(
        client(ProviderRejected("400", status=400)), images, mode=MODE_GENERATE, artifact=None, **COMMON
    )
    assert got.scores == {"a": 7.0, "bad": None}
    with pytest.raises(VlmStop):
        score_vlm(client(BudgetExhausted("spent")), images, mode=MODE_GENERATE, artifact=None, **COMMON)


def test_request_failure_and_bad_inputs_are_refused() -> None:
    images = {"a": b"x"}
    for client in (ClientDouble(error="quota"), ClientDouble(None)):
        with pytest.raises(ValueError, match="VLM request failed"):
            ask_vectors(
                client,
                images,
                role="r",
                prompt="p",
                fallback_prompt="f",
                letters=LETTERS,
                rejection_stop_after=5,
            )

    class Empty:
        def run(self, requests: Sequence[VlmRequest]) -> Sequence[Any]:
            return []

    class Duplicate:
        def run(self, requests: Sequence[VlmRequest]) -> Sequence[Any]:
            return [SimpleNamespace(request_id="a", error=None, result=None)] * 2

    class Foreign:
        def run(self, requests: Sequence[VlmRequest]) -> Sequence[Any]:
            return [SimpleNamespace(request_id="zzz", error=None, result=None)]

    broken: list[tuple[Any, str]] = [
        (Empty(), "incomplete"),
        (Duplicate(), "duplicate"),
        (Foreign(), "unexpected"),
    ]
    for client, message in broken:
        with pytest.raises(ValueError, match=message):
            ask_vectors(
                client,
                images,
                role="r",
                prompt="p",
                fallback_prompt="f",
                letters=LETTERS,
                rejection_stop_after=5,
            )
    bad: list[dict[str, Any]] = [
        {"images": {}},
        {"role": ""},
        {"prompt": ""},
        {"fallback_prompt": ""},
        {"letters": ()},
        {"letters": ("A", "A")},
        {"letters": ("A", " B")},
        {"images": {"": b"x"}},
        {"images": {"a": b""}},
    ]
    for change in bad:
        args: dict[str, Any] = {
            "images": images,
            "role": "r",
            "prompt": "p",
            "fallback_prompt": "f",
            "letters": LETTERS,
            "rejection_stop_after": 5,
        }
        args.update(change)
        with pytest.raises(ValueError):
            ask_vectors(ClientDouble(_first_token({"A": 1.0, "B": 0.0})), **args)


def test_unsupported_answer_mode_is_refused() -> None:
    with pytest.raises(ValueError, match="unsupported answer mode"):
        ask_vectors(
            ClientDouble(_result("other")),
            {"a": b"x"},
            role="r",
            prompt="p",
            fallback_prompt="f",
            letters=LETTERS,
            rejection_stop_after=5,
        )
