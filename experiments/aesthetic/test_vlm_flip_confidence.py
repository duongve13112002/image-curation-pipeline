"""F-089: R-004 incomplete confidence must stay unusable after choice-order reversal."""

from experiments.aesthetic.vlm_fit import LetterVector, features
from experiments.aesthetic.vlm_pipeline import _flip


def test_flip_preserves_incomplete_confidence() -> None:
    letters = ("A", "B", "C", "D")
    item = LetterVector(
        "i", "structured_answer", "ok", (0.0, 0.0, 0.0, 0.0), "A", None, 0, 1, None, None, (), False
    )
    assert features(item, "confidence", letters) is None
    flipped = _flip(item, letters)
    assert features(flipped, "confidence", letters) is None
    assert flipped.confidence_complete is False
