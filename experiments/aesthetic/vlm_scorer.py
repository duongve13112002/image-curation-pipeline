"""Aesthetic scoring through the existing concurrent pipeline VLM client (one request per image, no second client)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from curation.vlm.types import VlmRequest

from .vlm_fit import LetterVector, VlmStop, is_item_refusal, is_request_failure, predict, read_vector

MODE_GENERATE = "generate"  # protocol-bound: the pipeline's role mode that returns a parsed object


class Client(Protocol):
    def run(self, requests: Sequence[VlmRequest]) -> Sequence[Any]: ...


@dataclass(frozen=True, slots=True)
class Scored:
    """`scores` holds None for an unscored image (counted by the caller, never 0); `vectors` is empty in generate mode."""

    scores: dict[str, float | None]
    vectors: list[LetterVector]
    warnings: tuple[str, ...]


def _requests(
    images: Mapping[str, bytes], role: str, prompt: str, fallback_prompt: str, letters: Sequence[str]
) -> list[VlmRequest]:
    if not images or not role or not prompt or not fallback_prompt or not letters:
        raise ValueError("images, role, prompts and choice letters are required")
    if len(set(letters)) != len(letters) or any(not x or x != x.strip() for x in letters):
        raise ValueError("choice letters must be unique, nonempty and unpadded")
    if any(not key or not isinstance(image, bytes) or not image for key, image in images.items()):
        raise ValueError("image identities and contents must be nonempty")
    return [
        VlmRequest(
            request_id=key,
            role=role,
            prompt_text=prompt,
            image=image,
            answer_letters=tuple(letters),
            fallback_prompt_text=fallback_prompt,
        )
        for key, image in images.items()
    ]


def _outcomes(client: Client, requests: list[VlmRequest]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    expected = {r.request_id for r in requests}
    for outcome in client.run(requests):
        if outcome.request_id not in expected or outcome.request_id in out:
            raise ValueError("unexpected or duplicate VLM result identity")
        out[outcome.request_id] = outcome
    if len(out) != len(requests):
        raise ValueError("VLM results are incomplete")
    return out


def role_wide_refusals(keys: Sequence[str], outcomes: Mapping[str, Any]) -> set[str]:
    """Keys whose client-side refusal (`is_item_refusal`) is NOT tied to that item, so it stays a stop. `keys` is the
    request order. (1) One error object on several outcomes is the failed role probe copied to the requests that were
    never taken (`client.py:1188-1190`, `:1245-1255`): only the first, the probe's own request, is that item's;
    (2) a dispatch of two or more requests that are ALL refused is a configuration or schema fault of the role
    (`client.py:649`, `images.py:96-98`, `:146`), not a bad item."""
    refused = [
        (key, outcomes[key].error)
        for key in keys
        if outcomes[key].error is not None
        and is_item_refusal(outcomes[key].error, bool(getattr(outcomes[key], "sent", False)))
    ]
    wide: set[str] = set()
    first: dict[int, str] = {}
    for key, error in refused:
        if first.setdefault(id(error), key) != key:
            wide.add(key)
    if len(keys) >= 2 and len(refused) == len(keys):
        wide.update(keys)
    return wide


class StageStopped(VlmStop):
    """The backend stopped (budget, quota, refused key) while a batch was in flight. `answered` holds the vector of every
    request that did get an outcome (a recorded failure of one request included): the caller saves them before it
    re-raises, so a rerun asks only the items that were never answered."""

    def __init__(self, cause: object, answered: dict[str, LetterVector]) -> None:
        super().__init__(cause)
        self.answered = answered


def ask_vectors(
    client: Client,
    images: Mapping[str, bytes],
    *,
    role: str,
    prompt: str,
    fallback_prompt: str,
    letters: Sequence[str],
) -> dict[str, LetterVector]:
    """One letter vector per image. An unusable answer or a failure of one request is an unscored vector with a status;
    a stop of the backend raises `StageStopped` carrying the vectors of the requests that were answered."""
    outcomes = _outcomes(client, _requests(images, role, prompt, fallback_prompt, letters))
    vectors: dict[str, LetterVector] = {}
    stop: VlmStop | None = None
    wide = role_wide_refusals(list(images), outcomes)
    for key in images:
        try:
            vectors[key] = read_vector(key, outcomes[key], letters, key in wide)
        except VlmStop as exc:
            stop = stop or exc
    if stop is not None:
        raise StageStopped(stop.cause, vectors)
    return vectors


def score_vectors(vectors: Mapping[str, LetterVector], artifact: Mapping[str, Any]) -> Scored:
    """Scores of already asked vectors under a fitted artifact (None for an unscored vector)."""
    scored = {key: predict(artifact, item) for key, item in vectors.items()}
    codes = sorted({code for item in vectors.values() for code in item.warnings})
    return Scored(scored, list(vectors.values()), tuple(codes))


def score_vlm(
    client: Client,
    images: Mapping[str, bytes],
    *,
    mode: str,
    role: str,
    prompt: str,
    fallback_prompt: str,
    letters: Sequence[str],
    score_key: str,
    artifact: Mapping[str, Any] | None,
) -> Scored:
    """Score images. `generate`: the parsed object's `score_key`. Letter modes: the fitted artifact (required)."""
    if mode == MODE_GENERATE:
        outcomes = _outcomes(client, _requests(images, role, prompt, fallback_prompt, letters))
        scores: dict[str, float | None] = {}
        wide = role_wide_refusals(list(images), outcomes)
        for key, outcome in outcomes.items():
            result = outcome.result
            if outcome.error is not None and is_request_failure(
                outcome.error, bool(getattr(outcome, "sent", False)), key in wide
            ):
                scores[key] = None  # one request failed (counted by the caller), never scored 0
                continue
            if outcome.error is not None:
                raise VlmStop(outcome.error)
            if result is None or result.status != "ok":
                raise ValueError("VLM request failed")
            if not isinstance(result.parsed, dict) or score_key not in result.parsed:
                raise ValueError("VLM response lacks configured score")
            value = result.parsed[score_key]
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError("VLM score must be finite")
            scores[key] = float(value)
        return Scored(scores, [], ())
    if artifact is None:
        raise ValueError("fitted choice scores are required for a letter mode")
    vectors = ask_vectors(
        client, images, role=role, prompt=prompt, fallback_prompt=fallback_prompt, letters=letters
    )
    return score_vectors(vectors, artifact)
