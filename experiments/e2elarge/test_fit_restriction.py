"""The e2elarge calibration key splits dev/test by item, so a folder holds both sides: the folder-health input refuses it,
and a calibration-only fit run must not read that input (T-E2ELARGE-fit).

The corpus is the tiny test build and the key is installed by the real installer; the S0 `files` and S3 health rows are
labelled doubles derived from the installed key (no stage ran), as in tests/fit/test_fit_inputs.py.
"""

from __future__ import annotations

from typing import Any

import pytest

from curation.fit import FitInputError
from curation.fit import inputs as fit_inputs
from curation.fit.inputs import FAMILIES, load_inputs
from curation.ground_truth import load_scenario
from curation.storage import StorageSettings
from experiments.e2elarge.build import build_corpus
from experiments.e2elarge.install import install_key_tables, open_store
from experiments.e2elarge.spec import spec_from_mapping
from experiments.e2elarge.tiny_corpus import make_project, tiny_values

SCENARIOS = ["web-folders-cal", "mixed-crawl-cal", "root-files-cal", "gold-copy-cal"]


class NoConfig:
    values: dict[str, Any] = {}


def cal_storage(spec: Any) -> StorageSettings:
    values = {
        **spec["storage"],
        "data_root": "r/c",
    }  # short names: the Windows path limit counts the whole key
    values["scratch"] = {**spec["storage"]["scratch"], "path": "r/s"}
    return StorageSettings.from_values(values, resume=True)


@pytest.fixture(scope="module")
def installed(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    root = tmp_path_factory.mktemp("f")
    make_project(root)
    spec = spec_from_mapping(tiny_values(root), root)
    build_corpus(spec, log=lambda s: None)
    settings = cal_storage(spec)
    install_key_tables(spec.output_root, "calibration", settings, root)
    return {"root": root, "settings": settings}


def s0_rows(store: Any, sid: str) -> list[dict[str, Any]]:
    """A decode-pass `files` row per labelled image: the content is the key's sha256, the folder the path's parent."""
    sc = load_scenario(store, sid)
    assert sc is not None
    sha = {f["relative_path"]: f["sha256"] for f in sc.files}
    rows = []
    for lab in sc.labels:
        rel = lab["occurrence_id"]["relative_path"]
        folder = rel.rpartition("/")[0] or "."
        rows.append(
            {
                "source_id": sid,
                "relative_path": rel,
                "folder": folder,
                "content_id": sha[rel],
                "status": "ok",
                "width": 48,
                "height": 48,
                "size_bytes": 1000,
            }
        )
    return rows


def test_the_installed_key_has_a_folder_on_both_sides(installed: dict[str, Any]) -> None:
    """The premise of the live finding, on the tiny build: some wrong_folder folder holds a dev and a test image."""
    store = open_store(installed["settings"], installed["root"], "premise")
    try:
        sides: dict[str, set[str]] = {}
        for lab in load_scenario(store, "web-folders-cal").labels:  # type: ignore[union-attr]
            rel = lab["occurrence_id"]["relative_path"]
            sides.setdefault(rel.rpartition("/")[0], set()).add(lab["split"])
    finally:
        store.close("premise")
    assert any(len(s) == 2 for s in sides.values()), sides


def test_health_loading_refuses_the_key_and_a_calibration_only_load_reads_nothing(
    installed: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    store = open_store(installed["settings"], installed["root"], "load")
    reads: list[str] = []
    try:
        files = {sid: s0_rows(store, sid) for sid in SCENARIOS}

        def read_files(_store: Any, sid: str) -> Any:
            reads.append(sid)
            return files[sid]

        def health(_store: Any, _config: Any, sid: str) -> Any:
            reads.append(f"health:{sid}")
            contents = sorted({f["content_id"] for f in files[sid]})
            folders = sorted({f["folder"] for f in files[sid]})
            concepts = [{"concept_ordinal": i, "folder": f} for i, f in enumerate(folders)]
            scores = [{"content_id": c, "own_concept_ids": [0], "own_rank": [1]} for c in contents]
            return concepts, scores

        monkeypatch.setattr(fit_inputs, "_read_files", read_files)
        monkeypatch.setattr(fit_inputs, "_read_health_tables", health)
        monkeypatch.setattr(fit_inputs, "embedding_identity", lambda config: {"model": "m"})
        with pytest.raises(FitInputError, match="images on both split sides"):  # the old guard is kept
            load_inputs(store, NoConfig(), SCENARIOS)
        reads.clear()
        got = load_inputs(store, NoConfig(), SCENARIOS, families=())
        assert reads == []
        assert (got.gold_images, got.folder_items, got.dup) == (None, None, None)
        assert got.info["scenarios"].keys() == set(SCENARIOS)
        assert FAMILIES  # the default is every family
    finally:
        store.close("load")
