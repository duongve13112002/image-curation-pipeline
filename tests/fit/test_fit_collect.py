"""T-022b: the collection file. S7 can start with it but never reads a probability from it (R-004, R-006)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from curation.fit.artifacts import collect_document
from curation.fit.collect import write_collect_file
from curation.fit.errors import FitError
from curation.fit.pairs import KEYWORD_SCORER, SCORER, RoleIdentity, calibration_key_of
from curation.vlm.stage_calibration import load_calibration, parse_calibration
from fit_helpers import fit_open_store

KEY = ("score_first_token", "openai_compatible", "m", None, "p", None, "original")


def _vlm(*, mode: str = "score_first_token") -> Any:
    role = SimpleNamespace(prompt_id="p", mode=mode, backend="b")
    backend = SimpleNamespace(provider="openai_compatible", model_id="m", model_revision=None)
    return SimpleNamespace(
        roles={SCORER: role, KEYWORD_SCORER: role}, backends={"b": backend}, image_max_side=None
    )


def test_the_collection_file_reads_back_as_collect_and_never_gives_a_probability() -> None:
    cal = parse_calibration(collect_document([KEY, KEY]))
    assert cal.collect and cal.has(KEY)  # S7 may start: the entry exists
    assert all(
        cal.calibrate(KEY, raw) is None for raw in (0.0, 0.3, 0.99, 1.0)
    )  # but no row gets a probability


def test_a_fitted_file_is_not_a_collection_file() -> None:
    doc = collect_document([KEY])
    doc["identity"]["fit_id"] = "fit-1"
    from curation.router.artifact import body_sha256

    doc["sha256"] = body_sha256({k: v for k, v in doc.items() if k != "sha256"})
    cal = parse_calibration(doc)
    assert not cal.collect and cal.calibrate(KEY, 0.5) == pytest.approx(
        0.5
    )  # identity map: only the id differs


def test_a_collection_file_needs_a_key_and_the_original_image_source() -> None:
    with pytest.raises(FitError, match="at least one"):
        collect_document([])
    with pytest.raises(FitError, match="image source"):
        collect_document([(*KEY[:-1], "crop")])


def test_write_collect_file_writes_the_keys_of_both_roles_and_refuses_the_fitted_name_and_bad_names(
    project: Path,
) -> None:
    store = fit_open_store(project, "collect-1")
    try:
        keys = write_collect_file(store, _vlm(), "vlm_collect.json", "vlm_calibration.json")
        assert KEY in keys and load_calibration(store, "vlm_collect.json").collect
        expected = calibration_key_of(
            RoleIdentity("p", None, None, "score_first_token"), "score_first_token", "openai_compatible", "m"
        )
        assert keys == [expected, expected]
        for name in ("", "..", "a/b.json", "a\\b.json"):
            with pytest.raises(FitError, match="plain file name"):
                write_collect_file(store, _vlm(), name, "vlm_calibration.json")
        with pytest.raises(FitError, match="must not overwrite"):
            write_collect_file(store, _vlm(), "vlm_calibration.json", "vlm_calibration.json")
    finally:
        store.close("collect-1")
