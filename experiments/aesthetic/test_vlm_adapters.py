"""Candidate 4 through the REAL pipeline client and its three adapter parse paths, against loopback TEST DOUBLES.

A double is never live evidence: it shows what the scorer does with an answer of the assumed shape (the shapes are the
ones `tests/vlm/doubles.py` owns). openai_compatible, anthropic and gemini each run with and without logprobs."""

from __future__ import annotations

import io
import os
import sys
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

_TESTS = Path(__file__).resolve().parents[2] / "tests"
for _sub in ("vlm", "storage", "profile"):
    if str(_TESTS / _sub) not in sys.path:
        sys.path.insert(0, str(_TESTS / _sub))

import doubles  # noqa: E402
import vlm_helpers  # noqa: E402
from curation.storage import Storage  # noqa: E402
from curation.vlm import VlmClient, VlmSettings  # noqa: E402
from curation.vlm.types import SCORING_FALLBACK  # noqa: E402
from doubles import STRUCTURED_OK, Double, Reply, anthropic_reply, gemini_reply, openai_reply  # noqa: E402
from experiments.aesthetic.vlm_fit import MODE_FIRST_TOKEN, MODE_STRUCTURED  # noqa: E402
from experiments.aesthetic.vlm_scorer import ask_vectors, score_vlm  # noqa: E402
from storage_helpers import settings_of, storage_values  # noqa: E402

LETTERS = vlm_helpers.LETTERS
KEY = "sk-DUMMY-aesthetic-4242"
IMAGES = {f"i{n}": vlm_helpers.image_bytes((16 + n, 16)) for n in range(3)}
CALL: dict[str, Any] = {
    "role": "scorer",
    "prompt": "Pick a letter.",
    "fallback_prompt": "Answer in JSON.",
    "letters": LETTERS,
    "rejection_stop_after": 5,
}
EXPECTED: dict[str, Any] = {
    "mode": MODE_FIRST_TOKEN,
    "form": "expected",
    "letters": list(LETTERS),
    "scores": [1.0, 3.0, 6.0, 9.0],
}
CHOICE: dict[str, Any] = {
    "mode": MODE_STRUCTURED,
    "form": "choice",
    "letters": list(LETTERS),
    "scores": [1.0, 3.0, 6.0, 9.0],
}


@pytest.fixture
def made() -> Iterator[Callable[..., Double]]:
    doubles_made: list[Double] = []

    def factory(default: Callable[[Any], Reply]) -> Double:
        double = Double(default).start()
        doubles_made.append(double)
        return double

    yield factory
    assert not doubles.stop_all(doubles_made, doubles.STOP_WAIT_S)


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return vlm_helpers.new_root(tmp_path_factory.mktemp("r"))


def _tweak(backend: str, **values: Any) -> Callable[[dict[str, Any]], None]:
    def apply(data: dict[str, Any]) -> None:
        data["vlm"]["backends"][backend].update(values)

    return apply


@pytest.fixture
def client_for(root: Path) -> Iterator[Callable[..., VlmClient]]:
    opened: list[tuple[VlmClient, Storage]] = []

    def factory(backend: str, url: str, **tweaks: Any) -> VlmClient:
        if backend != "main":
            vlm_helpers.write_key(root, vlm_helpers.DUMMY_KEYS[backend], KEY)
        profile = vlm_helpers.make_profile(
            root, urls={backend: url}, scorer=backend, budgets={backend: 100}, tweak=_tweak(backend, **tweaks)
        )
        store = Storage.open(
            settings_of(storage_values(root, backend="posix")),
            root,
            f"run-{uuid.uuid4().hex[:6]}",
            sleep=lambda s: None,
        )
        client = VlmClient(VlmSettings.from_config(profile, root, ("scorer",)), store, sleep=lambda s: None)
        opened.append((client, store))
        return client

    yield factory
    for client, store in opened:
        client.close()
        store.close()


def _expected(probs: dict[str, float]) -> float:
    scores: list[float] = EXPECTED["scores"]
    return sum(p * s for p, s in zip((probs[x] for x in LETTERS), scores, strict=True))


def _all_equal(scores: dict[str, float | None], value: float) -> bool:
    return len(scores) == len(IMAGES) and all(v == pytest.approx(value) for v in scores.values())


def test_openai_compatible_first_token_vector_and_expected_score(
    made: Callable[..., Double], client_for: Callable[..., VlmClient]
) -> None:
    double = made(lambda r: Reply(200, openai_reply(vlm_helpers.FOUR)))
    client = client_for("main", double.url)
    scored = score_vlm(client, IMAGES, mode=MODE_FIRST_TOKEN, artifact=EXPECTED, score_key="x", **CALL)
    assert all(v.mode == MODE_FIRST_TOKEN and v.status == "ok" for v in scored.vectors)
    assert all(v.vector == pytest.approx(tuple(vlm_helpers.FOUR.values())) for v in scored.vectors)
    assert _all_equal(scored.scores, _expected(vlm_helpers.FOUR))
    assert SCORING_FALLBACK not in scored.warnings
    sent = double.received[-1].json
    assert sent["logprobs"] is True and sent["max_tokens"] == 1


def test_the_real_client_refuses_an_undecodable_and_an_oversized_image_without_any_call(
    made: Callable[..., Double], client_for: Callable[..., VlmClient]
) -> None:
    """Fix round 2 addendum, on the real client: both refusals come before the ledger draws, so nothing is sent for
    them; the other items are scored and the two are unscored items with their reason codes."""
    noise = Image.frombytes("RGB", (48, 48), os.urandom(48 * 48 * 3))
    buffer = io.BytesIO()
    noise.save(buffer, format="PNG")
    images = {**IMAGES, "broken": b"not an image", "huge": buffer.getvalue()}
    double = made(lambda r: Reply(200, openai_reply(vlm_helpers.FOUR)))
    got = ask_vectors(client_for("main", double.url, max_request_image_bytes=2000), images, **CALL)
    assert {k: v.status for k, v in got.items() if k in IMAGES} == dict.fromkeys(IMAGES, "ok")
    assert got["broken"].status == "request_failed:ImageError"
    assert got["huge"].status == "request_failed:RequestTooLarge"
    assert got["broken"].attempts == 0 and got["huge"].attempts == 0
    assert got["broken"].vector is None and got["huge"].vector is None  # never scored 0
    clean = made(lambda r: Reply(200, openai_reply(vlm_helpers.FOUR)))
    ask_vectors(client_for("main", clean.url, max_request_image_bytes=2000), IMAGES, **CALL)
    assert len(double.received) == len(clean.received)  # nothing was sent for the two refused items
    first = made(lambda r: Reply(200, openai_reply(vlm_helpers.FOUR)))
    fresh = client_for("main", first.url, max_request_image_bytes=2000)
    # the bad item first, on a client with no stored probe record: the refusal comes before any probe call, so the
    # others are not poisoned (measured with this double; the poisoned case is covered by the scripted test)
    again = ask_vectors(fresh, {"broken": b"not an image", **IMAGES}, **CALL)
    assert again["broken"].status == "request_failed:ImageError" and again["broken"].attempts == 0
    assert all(again[key].status == "ok" for key in IMAGES)


def test_openai_compatible_without_logprobs_falls_back_to_the_structured_answer_with_a_warning(
    made: Callable[..., Double], client_for: Callable[..., VlmClient]
) -> None:
    double = made(lambda r: Reply(200, openai_reply(None, content=STRUCTURED_OK)))
    client = client_for("main", double.url)
    scored = score_vlm(client, IMAGES, mode=MODE_STRUCTURED, artifact=CHOICE, score_key="x", **CALL)
    assert SCORING_FALLBACK in scored.warnings
    assert all(v.mode == MODE_STRUCTURED and v.choice == "C" for v in scored.vectors)
    assert set(scored.scores.values()) == {6.0}  # the chosen letter's fitted score


def test_anthropic_has_no_logprobs_and_always_takes_the_structured_route(
    made: Callable[..., Double], client_for: Callable[..., VlmClient]
) -> None:
    double = made(lambda r: Reply(200, anthropic_reply(STRUCTURED_OK)))
    client = client_for("cloud_claude", double.url)
    scored = score_vlm(client, IMAGES, mode=MODE_STRUCTURED, artifact=CHOICE, score_key="x", **CALL)
    assert double.count == len(IMAGES)  # one call per image, no probe
    assert SCORING_FALLBACK in scored.warnings
    assert set(scored.scores.values()) == {6.0}
    assert "logprobs" not in double.received[0].json
    with pytest.raises(ValueError, match="modes never mix"):  # a first-token fit is refused for this provider
        score_vlm(client, IMAGES, mode=MODE_FIRST_TOKEN, artifact=EXPECTED, score_key="x", **CALL)


@pytest.mark.parametrize("nested", [True, False], ids=["nested", "flat"])
def test_gemini_with_logprobs_scores_the_first_token_vector(
    made: Callable[..., Double], client_for: Callable[..., VlmClient], nested: bool
) -> None:
    double = made(lambda r: Reply(200, gemini_reply("C", probs=vlm_helpers.FOUR, nested=nested)))
    client = client_for("cloud_gemini", double.url, logprobs="probe")
    scored = score_vlm(client, IMAGES, mode=MODE_FIRST_TOKEN, artifact=EXPECTED, score_key="x", **CALL)
    assert all(v.mode == MODE_FIRST_TOKEN for v in scored.vectors)
    assert _all_equal(scored.scores, _expected(vlm_helpers.FOUR))


def test_gemini_without_logprobs_falls_back_to_the_structured_answer(
    made: Callable[..., Double], client_for: Callable[..., VlmClient]
) -> None:
    double = made(lambda r: Reply(200, gemini_reply(STRUCTURED_OK)))
    client = client_for("cloud_gemini", double.url, logprobs="probe")
    scored = score_vlm(client, IMAGES, mode=MODE_STRUCTURED, artifact=CHOICE, score_key="x", **CALL)
    assert SCORING_FALLBACK in scored.warnings
    assert set(scored.scores.values()) == {6.0}


def test_a_letter_missing_from_the_returned_logprobs_is_unscored_never_zero(
    made: Callable[..., Double], client_for: Callable[..., VlmClient]
) -> None:
    short = {"C": 0.7, "A": 0.05, "B": 0.1}  # no D: the normaliser over the four letters is unknown
    double = made(lambda r: Reply(200, openai_reply(short)))
    client = client_for("main", double.url)
    vectors = ask_vectors(client, IMAGES, **{**CALL, "prompt": "p", "fallback_prompt": "f"})
    assert all(v.vector is None for v in vectors.values())
    scored = score_vlm(client, IMAGES, mode=MODE_FIRST_TOKEN, artifact=EXPECTED, score_key="x", **CALL)
    assert set(scored.scores.values()) == {None}
