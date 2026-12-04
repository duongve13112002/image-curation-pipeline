"""F-021: cached UTF-8 text is refused when the configured codec cannot encode it."""

from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from curation.concepts import context
from curation.concepts.errors import ConceptsInputError
from curation.ground_truth.config import v_encoding
from curation.ground_truth.errors import GroundTruthConfigError


def test_cached_text_codec_is_revalidated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    concept = NS(folder="c", folder_name="c")
    plan = NS(targets=[concept], discovery=NS(concepts=[concept]), chosen={"c": NS(key=lambda *args: "key")})
    monkeypatch.setattr(context, "plan_source", lambda *a: plan)
    monkeypatch.setattr(context, "stage_hash", lambda *a: "hash")
    monkeypatch.setattr(
        context,
        "committed_rows",
        lambda *a: {"key": {"status": "ok", "text": "café", "keywords": ["café"], "description": ""}},
    )
    settings: Any = NS(rules=NS(folder_mode=NS(text_encoding="ascii")))
    store: Any = NS(project_root=tmp_path)
    ctx: Any = NS(failed_reasks=0)
    source: Any = NS(id="source")
    with pytest.raises(ConceptsInputError, match="not encodable as ascii"):
        context.generated_texts(store, settings, ctx, source)
    settings.rules.folder_mode.text_encoding = "utf-8"
    cached = context.generated_texts(store, settings, ctx, source)["c"]
    assert cached.raw == "café".encode()
    assert cached.keywords == ("café",)


def test_text_codec_setting_accepts_override_and_refuses_unknown_codec() -> None:
    assert v_encoding("ascii", "input.folder_mode.concept_text_file.encoding") == "ascii"
    with pytest.raises(GroundTruthConfigError, match="unknown text encoding"):
        v_encoding("not-a-codec", "input.folder_mode.concept_text_file.encoding")
