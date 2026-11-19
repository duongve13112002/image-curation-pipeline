"""`score_vlm` and `ask_vectors` against labelled client doubles (the real adapter paths are in test_vlm_adapters)."""

from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

import pytest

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
from experiments.aesthetic.vlm_scorer import MODE_GENERATE, StageStopped, ask_vectors, score_vlm

LETTERS = ("A", "B")
COMMON: dict[str, Any] = {
    "role": "r",
    "prompt": "p",
    "fallback_prompt": "f",
    "letters": LETTERS,
    "score_key": "q",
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
    vectors = ask_vectors(client, {"a": b"x"}, role="r", prompt="p", fallback_prompt="f", letters=LETTERS)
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
    vector = ask_vectors(client, {"a": b"x"}, role="r", prompt="p", fallback_prompt="f", letters=LETTERS)["a"]
    assert vector.vector is None and vector.status == status


def test_a_valid_choice_with_partial_confidences_is_scored_by_the_choice_form_only() -> None:
    """P3-4: the choice form needs only a valid choice; the confidence form needs the full map."""
    answer = SimpleNamespace(choice="B", verbal_confidence={"A": 0.4})
    client = ClientDouble(_result(MODE_STRUCTURED, structured=answer))
    vector = ask_vectors(client, {"a": b"x"}, role="r", prompt="p", fallback_prompt="f", letters=LETTERS)["a"]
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
        got = ask_vectors(Mixed(error), images, role="r", prompt="p", fallback_prompt="f", letters=LETTERS)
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
            ask_vectors(Mixed(stop), images, role="r", prompt="p", fallback_prompt="f", letters=LETTERS)
        assert caught.value.cause is stop and set(caught.value.answered) == {"a", "c"}
    for error in answered:  # a rejection that never reached the provider (a failed role probe) is no answer
        with pytest.raises(StageStopped) as unsent:
            ask_vectors(
                Mixed(error, sent=False), images, role="r", prompt="p", fallback_prompt="f", letters=LETTERS
            )
        assert unsent.value.cause is error and set(unsent.value.answered) == {"a", "c"}


def test_a_client_refusal_of_one_item_is_unscored_but_a_role_wide_one_is_a_stop() -> None:
    """Fix round 2 addendum: ImageError / RequestTooLarge before the send are answers about their item, unless the
    refusal is not tied to one item (the same error on every request, or one object copied from a failed probe)."""
    ok = _first_token({"A": 0.25, "B": 0.75})

    def outcome(key: str, error: Any = None, sent: bool = False) -> Any:
        return SimpleNamespace(
            request_id=key,
            error=error,
            result=None if error is not None else ok,
            sent=sent or error is None,
            attempts_sent=0 if error is not None and not sent else 1,
        )

    class Scripted:
        def __init__(self, make: Any) -> None:
            self.make = make

        def run(self, requests: Sequence[VlmRequest]) -> Sequence[Any]:
            return [self.make(r.request_id) for r in requests]

    images = {"a": b"x", "bad": b"y", "c": b"z"}
    call: dict[str, Any] = {"role": "r", "prompt": "p", "fallback_prompt": "f", "letters": LETTERS}
    for error in (ImageError("undecodable"), RequestTooLarge("too big")):
        got = ask_vectors(
            Scripted(lambda k, e=error: outcome(k, e) if k == "bad" else outcome(k)), images, **call
        )
        assert got["bad"].status == f"request_failed:{type(error).__name__}" and got["bad"].vector is None
        assert got["bad"].attempts == 0 and got["a"].vector == (0.25, 0.75)  # nothing was drawn for it
        with pytest.raises(StageStopped):  # a refusal after the ledger drew a unit is not that case: a stop
            ask_vectors(
                Scripted(lambda k, e=error: outcome(k, e, sent=True) if k == "bad" else outcome(k)),
                images,
                **call,
            )
        with pytest.raises(
            StageStopped
        ) as every:  # every request refused: a fault of the role, not of an item
            ask_vectors(Scripted(lambda k, e=error: outcome(k, type(e)("same"))), images, **call)
        assert not every.value.answered
    shared = ImageError(
        "failed probe"
    )  # one object on every outcome: the probe's error copied to unsent requests
    with pytest.raises(StageStopped) as copied:
        ask_vectors(Scripted(lambda k: outcome(k, shared)), {**images, "d": b"w"}, **call)
    assert not copied.value.answered
    mixed = {"first": b"1", "a": b"x", "b": b"y"}
    with pytest.raises(StageStopped) as probe:  # the probe's own request is the bad item; the copies are not
        ask_vectors(Scripted(lambda k: outcome(k, shared) if k != "b" else outcome(k)), mixed, **call)
    assert set(probe.value.answered) == {"first", "b"}
    assert probe.value.answered["first"].status == "request_failed:ImageError"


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
        ask_vectors(ProbeFails(), images, role="r", prompt="p", fallback_prompt="f", letters=LETTERS)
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
            ask_vectors(client, images, role="r", prompt="p", fallback_prompt="f", letters=LETTERS)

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
            ask_vectors(client, images, role="r", prompt="p", fallback_prompt="f", letters=LETTERS)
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
        )
