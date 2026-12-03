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

REQUEST_ID = "sha256:" + "1" * 64
KEY = ("score_first_token", "openai_compatible", "m", None, "p", None, "original", REQUEST_ID, "own")
GROUPS = {"own": "own", "candidate": "candidate", "keyword": "keyword"}  # vlm.stage.calibration_kinds


@pytest.fixture(autouse=True)
def _request_identity_double(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("curation.fit.collect.request_identity", lambda _: REQUEST_ID)


def _vlm(*, mode: str = "score_first_token", logprobs: str = "supported") -> Any:
    role = SimpleNamespace(prompt_id="p", mode=mode, backend="b")
    backend = SimpleNamespace(
        provider="openai_compatible", model_id="m", model_revision=None, logprobs=logprobs
    )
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
        collect_document([(*KEY[:6], "crop", *KEY[7:])])


def test_write_collect_file_writes_one_key_per_request_kind_and_refuses_the_fitted_name_and_bad_names(
    project: Path,
) -> None:
    store = fit_open_store(project, "collect-1")
    try:
        keys = write_collect_file(store, _vlm(), "vlm_collect.json", "vlm_fitted.json", GROUPS)
        assert KEY in keys and load_calibration(store, "vlm_collect.json").collect
        role = RoleIdentity("p", None, None, "score_first_token", ("score_first_token",), REQUEST_ID)
        expected = [
            calibration_key_of(role, "score_first_token", "openai_compatible", "m", g)
            for g in ("own", "candidate", "keyword")
        ]
        assert keys == expected and len(load_calibration(store, "vlm_collect.json").entries) == 3
        for name in ("", "..", "a/b.json", "a\\b.json"):
            with pytest.raises(FitError, match="plain file name"):
                write_collect_file(store, _vlm(), name, "vlm_fitted.json", GROUPS)
        with pytest.raises(FitError, match="must not overwrite"):
            write_collect_file(store, _vlm(), "vlm_fitted.json", "vlm_fitted.json", GROUPS)
    finally:
        store.close("collect-1")


def test_the_collection_file_keys_the_mode_the_answers_will_carry(project: Path) -> None:
    """F4: a first-token role on a backend with `logprobs: unsupported` is answered in `structured_answer`, and S7's start
    check looks for that entry, so the collection file must hold it (and not the configured mode)."""
    store = fit_open_store(project, "collect-3")
    try:
        keys = write_collect_file(
            store, _vlm(logprobs="unsupported"), "vlm_collect.json", "vlm_fitted.json", GROUPS
        )
        assert {k[0] for k in keys} == {"structured_answer"}
    finally:
        store.close("collect-3")


def test_two_kinds_of_one_group_write_one_entry_and_a_missing_kind_is_refused(project: Path) -> None:
    store = fit_open_store(project, "collect-2")
    try:
        pooled = {"own": "scorer", "candidate": "scorer", "keyword": "keyword"}
        keys = write_collect_file(store, _vlm(), "vlm_collect.json", "vlm_fitted.json", pooled)
        assert len(keys) == 3 and len(load_calibration(store, "vlm_collect.json").entries) == 2
        with pytest.raises(
            KeyError
        ):  # a group map that lacks a kind is a bug of the caller, never a silent default
            write_collect_file(store, _vlm(), "vlm_collect.json", "vlm_fitted.json", {"own": "own"})
    finally:
        store.close("collect-2")
