"""Aesthetic scoring through the existing concurrent pipeline VLM client."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from curation.vlm.types import VlmRequest


class Client(Protocol):
    def run(self, requests: Sequence[VlmRequest]) -> Sequence[Any]: ...


def score_vlm(
    client: Client,
    images: Mapping[str, bytes],
    *,
    role: str,
    prompt: str,
    score_key: str,
    fallback_prompt: str,
    choice_scores: Mapping[str, float],
) -> dict[str, float]:
    """Send one request per image and refuse missing, malformed or failed answers."""
    if not images or not role or not prompt or not score_key or not fallback_prompt or not choice_scores:
        raise ValueError("images, role, prompts, score key and choice scores are required")
    if any(
        not key or type(value) not in (int, float) or not math.isfinite(value)
        for key, value in choice_scores.items()
    ):
        raise ValueError("fallback choice scores must be finite")
    if any(not key or not isinstance(image, bytes) or not image for key, image in images.items()):
        raise ValueError("image identities and contents must be nonempty")
    requests = [
        VlmRequest(
            request_id=key,
            role=role,
            prompt_text=prompt,
            image=image,
            answer_letters=tuple(choice_scores),
            fallback_prompt_text=fallback_prompt,
        )
        for key, image in images.items()
    ]
    outcomes = client.run(requests)
    scores: dict[str, float] = {}
    for outcome in outcomes:
        if outcome.request_id not in images or outcome.request_id in scores:
            raise ValueError("unexpected or duplicate VLM result identity")
        result = outcome.result
        if outcome.error is not None or result is None or result.status != "ok":
            raise ValueError("VLM request failed")
        if isinstance(result.parsed, dict) and score_key in result.parsed:
            value = result.parsed[score_key]
        elif result.structured is not None and result.structured.choice in choice_scores:
            value = choice_scores[result.structured.choice]
        else:
            raise ValueError("VLM response lacks configured score")
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError("VLM score must be finite")
        scores[outcome.request_id] = float(value)
    if len(scores) != len(images):
        raise ValueError("VLM results are incomplete")
    return scores
