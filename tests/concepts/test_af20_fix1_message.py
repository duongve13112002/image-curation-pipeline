"""Reference search missing-dependency diagnostics."""

import builtins
from typing import Any

import pytest

from curation.concepts.errors import ConceptsConfigError
from curation.concepts.refscores import _import_faiss


def test_missing_faiss_message_matches_reference_preflight(monkeypatch: pytest.MonkeyPatch) -> None:
    original = builtins.__import__

    def missing(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "faiss":
            raise ImportError("test double")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", missing)
    with pytest.raises(ConceptsConfigError, match="more than one.*reference") as error:
        _import_faiss()
    assert "exact_below_references" not in str(error.value)
