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


def copied_refusals(keys: Sequence[str], outcomes: Mapping[str, Any]) -> set[str]:
    """Keys whose client-side refusal (`is_item_refusal`) is a COPY of another item's error, so it says nothing about
    that item and stays a stop (asked again by a rerun). Classified by error provenance, never by batch shape: one
    error OBJECT shared by several outcomes is the failed role probe the client copies onto every request it never
    took (`client.py:1188-1190`, `:1245-1255`); the first key in request order is the probe's own item and keeps the
    error as its answer, the others are copies. An error object that belongs to one outcome is that item's own refusal
    however many other items are refused with an error of their own."""
    groups: dict[int, list[str]] = {}
    for key in keys:
        error = outcomes[key].error
        if error is not None and is_item_refusal(error, bool(getattr(outcomes[key], "sent", False))):
            groups.setdefault(id(error), []).append(key)
    return {key for members in groups.values() for key in members[1:]}


class StageStopped(VlmStop):
    """The backend stopped (budget, quota, refused key) while a batch was in flight. `answered` holds the vector of every
    request that did get an outcome (a recorded failure of one request included): the caller saves them before it
    re-raises, so a rerun asks only the items that were never answered."""

    def __init__(self, cause: object, answered: dict[str, LetterVector]) -> None:
        super().__init__(cause)
        self.answered = answered


class RejectionRunStopped(StageStopped):
    """`rejection_stop_after` consecutive requests were rejected by the provider with the same error class: the backend
    refuses everything (a retired model, a changed schema), so asking on only pays for more rejections. `answered`
    keeps every answer except the rejected run, which a rerun asks again once the cause is fixed. `run` holds the keys
    of the first rejected run in request order: the message names its first `limit` keys (the calls just paid for) and
    the remedy for the other cause, items the provider rejects for themselves (a run longer than the limit stops every
    rerun, so the limit must exceed it)."""

    def __init__(
        self, error_class: str, limit: int, run: Sequence[str], answered: dict[str, LetterVector]
    ) -> None:
        super().__init__(error_class, answered)
        self.run = tuple(run)
        self.args = (
            f"VLM stage stopped: {len(self.run)} consecutive requests were rejected by the provider with "
            f"{error_class} (vlm.rejection_stop_after={limit}); the rejected items start with "
            f"{', '.join(self.run[:limit])}. If the backend or request is at fault, fix the model, endpoint or "
            f"request schema, then rerun. If only those items are bad, raise vlm.rejection_stop_after above "
            f"{len(self.run)} to get past them (a rerun asks the whole run again and stops at the same limit)",
        )


_NEUTRAL = (
    ""  # run kind of the client's own refusal of one item: it neither extends nor breaks a rejection run
)


def _run_kind(outcome: Any, copied: bool) -> str | None:
    """What an outcome is to a rejection run: the error class name of a PROVIDER rejection (an answered request the
    provider refused or answered with a malformed body), `_NEUTRAL` for the client's refusal of one item, None for
    anything else (a scored answer, a stop), which breaks a run."""
    error = outcome.error
    if error is None:
        return None
    sent = bool(getattr(outcome, "sent", False))
    if not is_request_failure(error, sent, copied):
        return None
    return _NEUTRAL if is_item_refusal(error, sent) else type(error).__name__


def _is_stop(outcome: Any, copied: bool) -> bool:
    if outcome.error is None:
        return outcome.result is None
    return not is_request_failure(outcome.error, bool(getattr(outcome, "sent", False)), copied)


def _rejected_runs(
    kinds: Sequence[tuple[str, str | None]], limit: int
) -> tuple[set[str], str | None, list[str]]:
    """The keys of every maximal run of at least `limit` consecutive provider rejections of one error class, the class
    of the first such run and its keys. `kinds` is (key, `_run_kind`) in request order."""
    withheld: set[str] = set()
    first_class: str | None = None
    first_run: list[str] = []
    run: list[str] = []
    current: str | None = None

    def close() -> None:
        nonlocal first_class, first_run
        if current is not None and len(run) >= limit:
            withheld.update(run)
            if first_class is None:
                first_class, first_run = current, list(run)

    for key, kind in kinds:
        if kind == _NEUTRAL:
            continue
        if kind is not None and kind == current:
            run.append(key)
            continue
        close()
        current, run = kind, [key] if kind is not None else []
    close()
    return withheld, first_class, first_run


@dataclass(frozen=True, slots=True)
class _Asked:
    """Outcomes of one `_ask`, in request order, only for the requests that were sent."""

    outcomes: dict[str, Any]
    copied: frozenset[str]
    withheld: frozenset[str]  # keys of the rejection runs that reached the limit
    error_class: str | None
    run: tuple[str, ...]  # the keys of the first rejection run, in request order


def _ask(client: Client, requests: list[VlmRequest], limit: int) -> _Asked:
    """Send the requests: the first `limit` as a batch of their own, then, unless that batch already holds a stop or a
    rejection run of `limit`, the rest as one batch (the client returns only when its batch ends). Copied refusals are
    found per call, because the failed role probe is copied only within the call that made it."""
    keys = [request.request_id for request in requests]
    head = min(limit, len(keys))
    received = _outcomes(client, requests[:head])
    copied = copied_refusals(keys[:head], received)
    kinds = [(key, _run_kind(received[key], key in copied)) for key in keys[:head]]
    withheld, error_class, run = _rejected_runs(kinds, limit)
    stopped = any(_is_stop(received[key], key in copied) for key in keys[:head])
    if head < len(keys) and not withheld and not stopped:
        rest = _outcomes(client, requests[head:])
        copied |= copied_refusals(keys[head:], rest)
        received.update(rest)
        kinds = [(key, _run_kind(received[key], key in copied)) for key in keys]
        withheld, error_class, run = _rejected_runs(kinds, limit)
    ordered = {key: received[key] for key in keys if key in received}
    return _Asked(ordered, frozenset(copied), frozenset(withheld), error_class, tuple(run))


def _read_all(
    keys: Sequence[str], asked: _Asked, letters: Sequence[str]
) -> tuple[dict[str, LetterVector], VlmStop | None]:
    vectors: dict[str, LetterVector] = {}
    stop: VlmStop | None = None
    for key in keys:
        try:
            vectors[key] = read_vector(key, asked.outcomes[key], letters, key in asked.copied)
        except VlmStop as exc:
            stop = stop or exc
    return vectors, stop


def ask_vectors(
    client: Client,
    images: Mapping[str, bytes],
    *,
    role: str,
    prompt: str,
    fallback_prompt: str,
    letters: Sequence[str],
    rejection_stop_after: int,
) -> dict[str, LetterVector]:
    """One letter vector per image. An unusable answer or a failure of one request is an unscored vector with a status;
    a stop of the backend raises `StageStopped` carrying the vectors of the requests that were answered.

    `rejection_stop_after` consecutive provider rejections of one class (a backend that refuses everything) raise
    `RejectionRunStopped` and the rejected run is withheld from the answers. The first `rejection_stop_after` items go
    out as a batch of their own, so a backend that rejects everything costs that many calls; the rest follow as one
    batch, because the client returns only when its batch ends (a rejection run that starts later costs at most that
    batch). The run count is per call: it does not carry over from an earlier call."""
    if rejection_stop_after < 1:
        raise ValueError("rejection_stop_after must be at least 1")
    asked = _ask(client, _requests(images, role, prompt, fallback_prompt, letters), rejection_stop_after)
    vectors, stop = _read_all(list(asked.outcomes), asked, letters)
    kept = {key: item for key, item in vectors.items() if key not in asked.withheld}
    if stop is not None:  # a stop of the backend outranks a rejection run
        raise StageStopped(stop.cause, kept)
    if asked.error_class is not None:
        raise RejectionRunStopped(asked.error_class, rejection_stop_after, asked.run, kept)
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
    rejection_stop_after: int,
) -> Scored:
    """Score images. `generate`: the parsed object's `score_key`. Letter modes: the fitted artifact (required).
    `rejection_stop_after`: see `ask_vectors` (the same rule in both modes)."""
    if rejection_stop_after < 1:
        raise ValueError("rejection_stop_after must be at least 1")
    if mode == MODE_GENERATE:
        asked = _ask(client, _requests(images, role, prompt, fallback_prompt, letters), rejection_stop_after)
        scores: dict[str, float | None] = {}
        for key, outcome in asked.outcomes.items():
            result = outcome.result
            if outcome.error is not None and is_request_failure(
                outcome.error, bool(getattr(outcome, "sent", False)), key in asked.copied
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
        if asked.error_class is not None:
            raise RejectionRunStopped(asked.error_class, rejection_stop_after, asked.run, {})
        return Scored(scores, [], ())
    if artifact is None:
        raise ValueError("fitted choice scores are required for a letter mode")
    vectors = ask_vectors(
        client,
        images,
        role=role,
        prompt=prompt,
        fallback_prompt=fallback_prompt,
        letters=letters,
        rejection_stop_after=rejection_stop_after,
    )
    return score_vectors(vectors, artifact)
