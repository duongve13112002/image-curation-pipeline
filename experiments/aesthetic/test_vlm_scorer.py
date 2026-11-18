from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

import pytest

from curation.vlm.types import VlmRequest
from experiments.aesthetic.vlm_scorer import score_vlm


class LabelledClientDouble:
    def __init__(self, score: Any) -> None:
        self.score = score

    def run(self, requests: Sequence[VlmRequest]) -> Sequence[Any]:
        return [
            SimpleNamespace(
                request_id=request.request_id,
                error=None,
                result=SimpleNamespace(status="ok", parsed={"quality": self.score}, structured=None),
            )
            for request in requests
        ]


def test_vlm_client_double_and_refusal() -> None:
    images = {"a": b"image-a", "b": b"image-b"}
    settings = {
        "role": "judge",
        "prompt": "score",
        "score_key": "quality",
        "fallback_prompt": "pick",
        "choice_scores": {"A": 2.0},
    }
    assert score_vlm(LabelledClientDouble(7), images, **settings) == {  # type: ignore[arg-type]
        "a": 7,
        "b": 7,
    }
    with pytest.raises(ValueError, match="finite"):
        score_vlm(
            LabelledClientDouble(float("nan")),
            images,
            **settings,  # type: ignore[arg-type]
        )


def test_vlm_refuses_incomplete_and_wrong_field() -> None:
    class MissingClientDouble:
        def run(self, requests: Sequence[VlmRequest]) -> Sequence[Any]:
            return []

    with pytest.raises(ValueError, match="incomplete"):
        score_vlm(
            MissingClientDouble(),
            {"a": b"x"},
            role="r",
            prompt="p",
            score_key="s",
            fallback_prompt="f",
            choice_scores={"A": 1},
        )
    with pytest.raises(ValueError, match="lacks"):
        score_vlm(
            LabelledClientDouble(1),
            {"a": b"x"},
            role="r",
            prompt="p",
            score_key="s",
            fallback_prompt="f",
            choice_scores={"A": 1},
        )


def test_vlm_structured_fallback_uses_configured_choice_score() -> None:
    class FallbackClientDouble:
        def run(self, requests: Sequence[VlmRequest]) -> Sequence[Any]:
            assert requests[0].fallback_prompt_text == "fallback"
            assert requests[0].answer_letters == ("A", "B")
            result = SimpleNamespace(status="ok", parsed=None, structured=SimpleNamespace(choice="B"))
            return [SimpleNamespace(request_id=requests[0].request_id, error=None, result=result)]

    assert score_vlm(
        FallbackClientDouble(),
        {"a": b"x"},
        role="r",
        prompt="p",
        score_key="score",
        fallback_prompt="fallback",
        choice_scores={"A": 2, "B": 7},
    ) == {"a": 7}
