"""T-QWEN8B (decision 232): the pinned Qwen3-VL-Embedding-8B entries of the server-only profile
`configs/curation.server.qwen8b.example.yaml` (a child of the production example; no dev profile has them). They load through the real profile validator and the S2 registry parser, pin the hub revision and all four
shards, bind the text entry to the image entry's folder, and refuse a missing pin.

`output_dim` is not checked against the checkpoint by the profile validator (it only requires the key for vector adapters,
`models.<id>.output_dim_for_embeddings`); the width check is the adapter's, at load. The last tests run that real check with
a labelled double for the checkpoint and processor (no weights exist in the test)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from curation.gpu_pass.errors import ModelLoadError
from curation.gpu_pass.settings import ModelSpec, parse_model_entry
from curation.profile import load_profile, thaw
from profile_helpers import REPO, deep_merge, del_path, get_path, problems_of, read_yaml, set_path

EXAMPLE = "configs/curation.example.yaml"
SERVER = "configs/curation.server.qwen8b.example.yaml"
IMAGE, TEXT = "qwen3-vl-embedding-8b", "qwen3-vl-embedding-8b-text"
REVISION = (
    "2c4565515e0f265c6511776e7193b22c0968ddc7"  # hub commit of Qwen/Qwen3-VL-Embedding-8B (read 2026-11-15)
)
SHARDS = {  # name: (size, LFS SHA-256) from the hub metadata
    "model-00001-of-00004.safetensors": (
        4998056552,
        "79ef275ec5f751d5fb59357c00d473268f9fd74abf5e38aa30137d268e7733c4",
    ),
    "model-00002-of-00004.safetensors": (
        4915962464,
        "a4da61f512e84fc0f0b80bcb7bcc5137eb3bf25b658a7d55f84f4056078545f0",
    ),
    "model-00003-of-00004.safetensors": (
        4915962496,
        "7fb17cf8f06d6fe5aaacf114e85c4e6d8318799f24b517f50d1ec154a8d47007",
    ),
    "model-00004-of-00004.safetensors": (
        1459698112,
        "000213b6d1d03ed9023fac23716da51ec4c5be221a04526c2f732d31d8fed1f5",
    ),
}


def _install(root: Path) -> None:
    """The server profile into the test root. The root copier lists Git-tracked files only, so the file is copied
    explicitly (it works before and after the file is committed)."""
    shutil.copy2(REPO / SERVER, root / SERVER)


def _models(root: Path) -> dict[str, Any]:
    """The server profile's models with the two `fit_from_bench` sentinels replaced by test-only numbers (the registry
    parser refuses a sentinel; the real values are measured on the server)."""
    _install(root)
    models = dict(thaw(load_profile(SERVER, project_root=root).values)["models"])
    for name in (IMAGE, TEXT):
        models[name] = {**models[name], "batch_size": 2, "vram_gb": 1.0}
    return models


def _bench(root: Path, ready: dict[str, Any]) -> None:
    """Merge the server profile's keys into the ready profile (what `extends` does) with test-only numbers for the
    sentinels, so the only problem left is the one the test creates."""
    _install(root)
    server = read_yaml(root, SERVER)
    for key in ("schema_version", "extends", "status"):
        server.pop(key)
    merged = deep_merge(ready, server)
    ready.clear()
    ready.update(merged)
    for name in (IMAGE, TEXT):
        set_path(ready, f"models.{name}.batch_size", 2)
        set_path(ready, f"models.{name}.vram_gb", 1.0)


def test_the_server_profile_adds_the_entries_and_switches_the_four_keys(root: Path) -> None:
    _install(root)
    values = thaw(load_profile(SERVER, project_root=root).values)
    assert values["embedding"]["main_model"]["chosen"] == IMAGE
    assert values["concepts"]["text_model"] == TEXT
    assert values["embedding"]["query_instruction"] is None
    assert values["embedding"]["concept_queries"] == ["name", "name_and_description"]
    assert values["embedding"]["query_pooling"] == "mean"
    assert values["concepts"]["query_text"]["lowercase"] is False
    assert IMAGE in values["embedding"]["main_model"]["candidates"]
    assert {IMAGE, TEXT} <= set(values["models"]) and "siglip2-so400m" in values[
        "models"
    ]  # merged into the parent's map
    assert values["purpose"] == "production"
    parent = thaw(load_profile(EXAMPLE, project_root=root).values)
    assert IMAGE not in parent["models"] and TEXT not in parent["models"]  # the example stays free of the 8B


def test_a_half_switch_of_the_server_profile_is_refused(root: Path, ready: dict[str, Any]) -> None:
    siglip_text = get_path(ready, "concepts.text_model")
    _bench(root, ready)
    assert not problems_of(root, ready)  # control: the full switch loads
    set_path(ready, "concepts.text_model", siglip_text)
    problems = problems_of(root, ready)
    assert any(
        p.path == "concepts.text_model" and "needs its text twin 'qwen3vl_embedding_text'" in p.message
        for p in problems
    ), problems


def test_no_dev_profile_has_an_8b_entry(root: Path) -> None:
    dev = sorted((REPO / "configs").glob("curation.dev*.yaml"))
    assert dev, "the dev profiles were not found"
    for file in dev:
        name = f"configs/{file.name}"
        # loaded in place: the fitted profile cites evidence reports that exist only in the repository tree
        models = thaw(load_profile(name, project_root=REPO).values)["models"]
        assert not [k for k in models if k.startswith("qwen3-vl-embedding-8b")], name


def test_the_8b_entries_load_and_pin_revision_shards_and_the_checkpoint_width(root: Path) -> None:
    models = _models(root)
    specs: dict[str, ModelSpec] = {k: parse_model_entry(k, models[k]) for k in (IMAGE, TEXT)}
    assert (
        specs[IMAGE].adapter == "qwen3vl_embedding_vision" and specs[TEXT].adapter == "qwen3vl_embedding_text"
    )
    for spec in specs.values():
        assert (spec.repository, spec.revision, spec.output_dim) == (
            "Qwen/Qwen3-VL-Embedding-8B",
            REVISION,
            4096,
        )
        by_path = {f.path: (f.size_bytes, f.sha256) for f in spec.files}
        for name, pin in SHARDS.items():
            assert by_path[name] == pin, name
        assert "model.safetensors.index.json" in by_path and len(by_path) == 15
    assert specs[IMAGE].files == specs[TEXT].files  # one checkpoint, one list


def test_the_text_entry_is_bound_to_the_image_entry_folder(root: Path) -> None:
    models = _models(root)
    assert models[IMAGE]["path"] is None
    assert (
        models[TEXT]["path"] == "models/qwen3-vl-embedding-8b"
    )  # the image entry's default folder (decision 122)
    assert models[IMAGE]["input"] == {**models[TEXT]["input"]}  # same preprocessing and prompt on both sides


@pytest.mark.parametrize("key", ["sha256", "size_bytes"])
@pytest.mark.parametrize("entry", [IMAGE, TEXT])
def test_a_shard_without_its_sha256_or_size_is_refused(
    root: Path, ready: dict[str, Any], key: str, entry: str
) -> None:
    _bench(root, ready)
    files = get_path(ready, f"models.{entry}.files")
    index = next(i for i, f in enumerate(files) if f["path"].startswith("model-00002"))
    del_path(ready, f"models.{entry}.files[{index}].{key}")
    problems = problems_of(root, ready)
    assert any(p.path.startswith(f"models.{entry}.files") and key in p.path for p in problems), problems


def test_a_malformed_shard_hash_is_refused(root: Path, ready: dict[str, Any]) -> None:
    _bench(root, ready)
    files = get_path(ready, f"models.{IMAGE}.files")
    index = next(i for i, f in enumerate(files) if f["path"].startswith("model-00004"))
    set_path(ready, f"models.{IMAGE}.files[{index}].sha256", "not-a-hash")
    assert any(p.path.startswith(f"models.{IMAGE}.files") for p in problems_of(root, ready))


def test_the_profile_validator_requires_output_dim_for_the_vector_adapter(
    root: Path, ready: dict[str, Any]
) -> None:
    _bench(root, ready)
    del_path(ready, f"models.{IMAGE}.output_dim")
    assert any(p.path == f"models.{IMAGE}.output_dim" for p in problems_of(root, ready))


# ---- the adapter's width check (the check that really compares output_dim with the checkpoint) --------------------
class _Config:  # TEST DOUBLE of a loaded checkpoint config
    def __init__(self, width: int) -> None:
        self.text_config = type("Text", (), {"hidden_size": width})()


class _Model:  # TEST DOUBLE: no weights
    def __init__(self, width: int) -> None:
        self.config = _Config(width)


def _load(monkeypatch: pytest.MonkeyPatch, spec: ModelSpec, checkpoint_width: int, tmp_path: Path) -> None:
    transformers = pytest.importorskip("transformers")
    from curation.gpu_pass.adapters import _torch
    from curation.gpu_pass.adapters.qwen3vl_embedding import Qwen3VLEmbeddingCore

    monkeypatch.setattr(
        transformers.AutoProcessor, "from_pretrained", staticmethod(lambda *_a, **_k: object())
    )
    monkeypatch.setattr(_torch, "torch_dtype", lambda _p: "bf16")
    monkeypatch.setattr(_torch, "from_pretrained_checked", lambda *_a, **_k: _Model(checkpoint_width))
    monkeypatch.setattr(_torch, "to_device", lambda model, _d, _t: model)
    files = {f.path: tmp_path / f.path for f in spec.files}
    Qwen3VLEmbeddingCore(spec).load(files, "cpu")


def test_the_adapter_accepts_the_8b_width_and_refuses_a_mismatch(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    models = _models(root)
    spec = parse_model_entry(IMAGE, models[IMAGE])
    _load(monkeypatch, spec, 4096, tmp_path)  # control: the 8B width passes
    with pytest.raises(ModelLoadError, match="output_dim is 4096, the checkpoint's width is 2048"):
        _load(monkeypatch, spec, 2048, tmp_path)  # the 2B width under the 8B entry
    wrong = parse_model_entry(IMAGE, {**models[IMAGE], "output_dim": 2048})
    with pytest.raises(ModelLoadError, match="output_dim is 2048, the checkpoint's width is 4096"):
        _load(monkeypatch, wrong, 4096, tmp_path)
