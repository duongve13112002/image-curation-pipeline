"""CPU contract tests with labelled doubles; live smoke is separately marked."""

import os
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import yaml
from PIL import Image

from curation.gpu_pass.adapters.mistral_embedding import (
    MistralEmbeddingTextAdapter,
    MistralEmbeddingVisionAdapter,
    _clear_module_cache,
    _verify_imported_modules,
    _verify_remote_modules,
    checked_images,
)
from curation.gpu_pass.artifacts import verify_files
from curation.gpu_pass.errors import ArtifactError, ModelContractError, ModelLoadError
from curation.gpu_pass.settings import GpuPassConfigError, GpuPassSettings, parse_model_entry
from curation.gpu_pass.stagehash import stage_hash_of
from gp_helpers import gp_values


def entry() -> dict[str, Any]:
    root = Path(__file__).resolve().parents[2]
    raw = yaml.safe_load((root / "configs/curation.example.yaml").read_text(encoding="utf-8"))
    value = raw["models"]["mistral-multimodal-embed-1b"]
    value.update(batch_size=1, vram_gb=1.0)
    return dict(value)


def test_import_origin_is_worktree() -> None:
    import curation

    assert Path(str(curation.__file__)).resolve().is_relative_to(Path(__file__).resolve().parents[2] / "src")


def test_review_note_and_concept_query_contract() -> None:
    root = Path(__file__).resolve().parents[2]
    note = (root / "docs/note/N231-mistral-multimodal-embed.md").read_text(encoding="utf-8")
    doc = (root / "docs/stages/S2-gpu-pass.md").read_text(encoding="utf-8")
    assert "Review finding (see task record): the PM's static remote-code verdict" in note
    assert "Each concept gets three queries: native name, English pivot name, and a short description" in doc
    assert "at most 60 tokens (SigLIP 2 has a 64-token limit)" in doc


def test_image_types_are_restricted() -> None:
    torch = pytest.importorskip("torch")

    assert len(checked_images([Image.new("RGB", (2, 2)), torch.zeros((3, 2, 2), dtype=torch.uint8)])) == 2
    for image in ("https://example.invalid", np.zeros((3, 2, 2)), torch.zeros((3, 2, 2))):
        with pytest.raises(ModelContractError):
            checked_images([image])


def test_text_double_preserves_eos() -> None:
    torch = pytest.importorskip("torch")

    class TokenizerDouble:
        eos_token_id = 2

        def __call__(self, texts: Any, **kwargs: Any) -> dict[str, Any]:
            assert kwargs["truncation"] is False
            assert kwargs["add_special_tokens"] is True
            return {"input_ids": [[7, 8] for _ in texts]}

        def pad(self, rows: Any, **kwargs: Any) -> dict[str, Any]:
            assert all(row[-1] == self.eos_token_id for row in rows["input_ids"])
            ids = torch.tensor(rows["input_ids"])
            return {"input_ids": ids, "attention_mask": torch.ones_like(ids)}

    class ModelDouble:
        def get_text_features(self, input_ids: Any, attention_mask: Any) -> Any:
            assert torch.all(input_ids[:, -1] == 2)
            return torch.nn.functional.normalize(torch.ones((len(input_ids), 1024)), dim=1)

    adapter = MistralEmbeddingTextAdapter(parse_model_entry("candidate", entry()))
    adapter._model, adapter._tokenizer = ModelDouble(), TokenizerDouble()
    vectors, truncated = adapter.encode(["one", "two"])
    assert vectors.shape == (2, 1024)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1)
    assert not truncated.any()


@pytest.mark.parametrize("stacked", [False, True])
def test_vision_double_receives_uint8_and_returns_unit_vectors(stacked: bool) -> None:
    torch = pytest.importorskip("torch")

    class ProcessorDouble:
        def __call__(self, images: Any) -> dict[str, Any]:
            assert all(image.dtype == torch.uint8 for image in images)
            return {"pixel_values": torch.stack(images) if stacked else images}

    class ModelDouble:
        def get_image_features(self, pixels: Any) -> Any:
            assert all(pixel.device.type == "cpu" and pixel.dtype == torch.bfloat16 for pixel in pixels)
            return torch.nn.functional.normalize(torch.ones((len(pixels), 1024)), dim=1)

    adapter = MistralEmbeddingVisionAdapter(parse_model_entry("candidate", entry()))
    adapter._model, adapter._processor = ModelDouble(), ProcessorDouble()
    vectors = adapter.run([np.zeros((3, 4, 4), np.float32)] * 2)
    assert vectors.shape == (2, 1024)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1)


@pytest.mark.parametrize(
    "key,value", [("mistral_size", 0), ("mistral_transform", "invalid"), ("resample", "BOX")]
)
def test_invalid_preprocessing_refused(key: str, value: Any) -> None:
    raw = entry()
    raw["input"][key] = value
    with pytest.raises(GpuPassConfigError, match=key):
        parse_model_entry("candidate", raw)


@pytest.mark.parametrize("key", ["mistral_size", "mistral_transform", "resample"])
def test_missing_preprocessing_refused(key: str) -> None:
    raw = entry()
    del raw["input"][key]
    with pytest.raises(GpuPassConfigError, match=key):
        parse_model_entry("candidate", raw)


def test_text_resampler_is_refused() -> None:
    raw = entry()
    raw["adapter"] = "mistral_embedding_text"
    del raw["input"]["mistral_size"]
    del raw["input"]["mistral_transform"]
    with pytest.raises(GpuPassConfigError, match="resample"):
        parse_model_entry("candidate", raw)
    raw["input"]["resample"] = None
    assert parse_model_entry("candidate", raw).input.resample is None


@pytest.mark.parametrize("key,value", [("platform", []), ("licence", "")])
def test_artifact_metadata_is_required(key: str, value: Any) -> None:
    raw = entry()
    raw[key] = value
    with pytest.raises(GpuPassConfigError, match=key):
        parse_model_entry("candidate", raw)
    del raw[key]
    with pytest.raises(GpuPassConfigError, match=key):
        parse_model_entry("candidate", raw)


@pytest.mark.parametrize("backend,expected", [("CV2_AREA", True), ("BICUBIC", False)])
def test_backend_override_reaches_processor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str, expected: bool
) -> None:
    pytest.importorskip("torch")
    pytest.importorskip("huggingface_hub")
    transformers = pytest.importorskip("transformers")
    from huggingface_hub import constants
    from transformers.utils import hub

    from curation.gpu_pass.adapters import _torch

    home = tmp_path / "hf"
    modules = home / "modules"
    monkeypatch.setenv("HF_HOME", str(home))
    monkeypatch.setenv("HF_MODULES_CACHE", str(modules))
    monkeypatch.setenv("CURATION_MODULE_CACHE", str(modules))
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    monkeypatch.setattr(constants, "HF_HUB_OFFLINE", True)
    monkeypatch.setattr(hub, "HF_MODULES_CACHE", str(modules))
    observed: dict[str, Any] = {}

    def image_processor(*args: Any, **kwargs: Any) -> Any:
        observed.update(kwargs)
        return object()

    fake_model = SimpleNamespace(config=SimpleNamespace(projection_dim=1024, eos_token_id=2))
    monkeypatch.setattr(transformers.AutoImageProcessor, "from_pretrained", image_processor)
    monkeypatch.setattr(
        transformers.AutoTokenizer, "from_pretrained", lambda *args, **kwargs: SimpleNamespace(eos_token_id=2)
    )
    monkeypatch.setattr(transformers.AutoModel, "from_pretrained", lambda *args, **kwargs: (fake_model, {}))
    monkeypatch.setattr(_torch, "to_device", lambda model, device, dtype: model)
    config = tmp_path / "config.json"
    config.write_text('{"patch_size": 14, "spatial_merge_size": 2}', encoding="utf-8")
    card = tmp_path / "README.md"
    card.write_text("---\nlicense: apache-2.0\n---\n", encoding="utf-8")
    processor_config = tmp_path / "preprocessor_config.json"
    processor_config.write_text("{}", encoding="utf-8")
    tokenizer_config = tmp_path / "tokenizer_config.json"
    tokenizer_config.write_text("{}", encoding="utf-8")
    combined_config = tmp_path / "processor_config.json"
    combined_config.write_text("{}", encoding="utf-8")
    files = {p.name: p for p in (config, card, processor_config, tokenizer_config, combined_config)}
    raw = entry()
    raw["input"]["resample"] = backend
    adapter = MistralEmbeddingVisionAdapter(parse_model_entry("candidate", raw))
    adapter.load(files, "cpu")
    assert observed["use_cv2_resize"] is expected
    assert observed["local_files_only"] is True and observed["trust_remote_code"] is True
    adapter._spec = replace(
        adapter._spec, input=replace(adapter._spec.input, mistral_transform="squash", mistral_size=225)
    )
    with pytest.raises(ModelLoadError, match="multiple of 28"):
        adapter.load(files, "cpu")
    adapter._spec = replace(adapter._spec, input=replace(adapter._spec.input, mistral_transform="keep_ratio"))
    adapter._spec = replace(adapter._spec, platform=("unsupported-platform",))
    with pytest.raises(ModelLoadError, match="platform"):
        adapter.load(files, "cpu")
    adapter._spec = replace(adapter._spec, platform=("win32", "linux"), licence="unmatched")
    with pytest.raises(ModelLoadError, match="licence"):
        adapter.load(files, "cpu")


def test_unverified_remote_modules_and_auto_map_are_refused(tmp_path: Path) -> None:
    files = {}
    for name in ("config.json", "preprocessor_config.json", "tokenizer_config.json", "processor_config.json"):
        path = tmp_path / name
        path.write_text("{}", encoding="utf-8")
        files[name] = path
    _verify_remote_modules(tmp_path, files)
    extra = tmp_path / "extra.py"
    extra.write_text("pass", encoding="utf-8")
    with pytest.raises(ModelLoadError, match="extra.py"):
        _verify_remote_modules(tmp_path, files)
    extra.unlink()
    files["config.json"].write_text('{"auto_map": {"AutoModel": "missing.Model"}}', encoding="utf-8")
    with pytest.raises(ModelLoadError, match="missing.Model"):
        _verify_remote_modules(tmp_path, files)


def test_offline_environment_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    adapter = MistralEmbeddingVisionAdapter(parse_model_entry("candidate", entry()))
    with pytest.raises(ModelLoadError, match="offline"):
        adapter.load({}, "cpu")


@pytest.mark.parametrize(
    "name",
    [
        "config.json",
        "preprocessor_config.json",
        "tokenizer_config.json",
        "processor_config.json",
        "other.json",
    ],
)
def test_nested_auto_map_requires_verified_local_module(tmp_path: Path, name: str) -> None:
    import json

    files = {}
    for item in (
        "config.json",
        "preprocessor_config.json",
        "tokenizer_config.json",
        "processor_config.json",
        "other.json",
    ):
        path = tmp_path / item
        path.write_text("{}", encoding="utf-8")
        files[item] = path
    files[name].write_text(
        json.dumps({"nested": {"auto_map": {"AutoModel": "foreign--evil.Model"}}}), encoding="utf-8"
    )
    with pytest.raises(ModelLoadError, match="auto_map"):
        _verify_remote_modules(tmp_path, files)


def test_unlisted_processor_config_refused(tmp_path: Path) -> None:
    files = {}
    for name in ("config.json", "preprocessor_config.json", "tokenizer_config.json"):
        path = tmp_path / name
        path.write_text("{}", encoding="utf-8")
        files[name] = path
    (tmp_path / "processor_config.json").write_text(
        '{"image_processor":{"auto_map":{"AutoImageProcessor":"foreign--evil.Model"}}}', encoding="utf-8"
    )
    with pytest.raises(ModelLoadError, match="processor_config.json"):
        _verify_remote_modules(tmp_path, files)


@pytest.mark.parametrize(
    "missing", ["config.json", "preprocessor_config.json", "tokenizer_config.json", "processor_config.json"]
)
def test_every_required_config_must_be_verified(tmp_path: Path, missing: str) -> None:
    files = {}
    for name in ("config.json", "preprocessor_config.json", "tokenizer_config.json", "processor_config.json"):
        path = tmp_path / name
        path.write_text("{}", encoding="utf-8")
        if name != missing:
            files[name] = path
    with pytest.raises(ModelLoadError, match=missing):
        _verify_remote_modules(tmp_path, files)


def test_cache_refuses_nonempty_initializer_and_invalid_entries(tmp_path: Path) -> None:
    pytest.importorskip("transformers")
    cache = tmp_path / "modules"
    root = cache / "transformers_modules"
    root.mkdir(parents=True)
    init = root / "__init__.py"
    init.write_text("evil", encoding="utf-8")
    with pytest.raises(ModelLoadError, match="initializer"):
        _clear_module_cache(cache, tmp_path / "model")
    init.write_text("", encoding="utf-8")
    (root / "model").mkdir()

    with pytest.raises(ModelLoadError, match="differs"):
        _clear_module_cache(cache, tmp_path / "model")


def test_cache_refuses_link(tmp_path: Path) -> None:
    pytest.importorskip("transformers")
    cache = tmp_path / "modules"
    cache.mkdir()
    target = tmp_path / "elsewhere"
    target.mkdir()
    try:
        (cache / "transformers_modules").symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("account cannot create directory symlinks")
    with pytest.raises(ModelLoadError, match="linked"):
        _clear_module_cache(cache, tmp_path / "model")


def test_cached_verified_bytes_are_preserved(tmp_path: Path) -> None:
    pytest.importorskip("transformers")
    cache = tmp_path / "modules"
    source = tmp_path / "module.py"
    source.write_text("safe", encoding="utf-8")
    item = cache / "transformers_modules/model/hash/module.py"
    item.parent.mkdir(parents=True)
    item.write_bytes(source.read_bytes())
    _clear_module_cache(cache, tmp_path / "model", {"module.py": source})
    assert item.read_bytes() == b"safe"


def test_stale_imported_module_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("transformers")
    import sys

    source = tmp_path / "module.py"
    source.write_text("safe", encoding="utf-8")
    foreign = tmp_path / "foreign.py"
    foreign.write_text("evil", encoding="utf-8")
    monkeypatch.setitem(
        sys.modules, "transformers_modules.model.hash.module", SimpleNamespace(__file__=str(foreign))
    )
    with pytest.raises(ModelLoadError, match="unverified imported module"):
        _verify_imported_modules(tmp_path / "modules", tmp_path / "model", {"module.py": source})


def test_two_threads_serialize_load(monkeypatch: pytest.MonkeyPatch) -> None:
    import concurrent.futures
    import threading
    import time

    active = 0
    peak = 0
    started = threading.Barrier(2)

    def fake_load(self: Any, files: Any, device: str) -> None:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        time.sleep(0.05)
        active -= 1

    monkeypatch.setattr(MistralEmbeddingVisionAdapter, "_load_locked", fake_load)

    def run() -> None:
        started.wait(timeout=5)
        MistralEmbeddingVisionAdapter(parse_model_entry("candidate", entry())).load({}, "cpu")

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run) for _ in range(2)]
        for future in futures:
            future.result(timeout=10)
    assert peak == 1


def _worker_cache_probe(root: str, result: Any, barrier: Any) -> None:
    import os
    import sys

    cache = Path(root) / "run/modules"
    model = Path(root) / "model"
    os.environ["HF_MODULES_CACHE"] = str(cache)
    sys.dont_write_bytecode = True
    from transformers import dynamic_module_utils as dmu

    barrier.wait(timeout=30)
    ref = dmu.get_cached_module_file(str(model), "source.py", local_files_only=True)
    cached = cache / ref
    cls: Any = dmu.get_class_in_module("Safe", ref)
    result.put((str(cache), cached.read_text(encoding="utf-8"), cls.VALUE))


def test_two_spawned_workers_share_prepopulated_verified_modules(tmp_path: Path) -> None:
    pytest.importorskip("transformers")
    import multiprocessing

    from curation.gpu_pass.adapters.mistral_embedding import populate_module_cache

    model = tmp_path / "model"
    model.mkdir()
    files = {}
    for name in ("config.json", "preprocessor_config.json", "tokenizer_config.json", "processor_config.json"):
        path = model / name
        path.write_text("{}", encoding="utf-8")
        files[name] = path
    source = model / "source.py"
    source.write_text("class Safe:\n    VALUE = 'safe'\n", encoding="utf-8")
    files[source.name] = source
    cache = tmp_path / "run/modules"
    cache.mkdir(parents=True)
    populate_module_cache(cache, model, files)
    context = multiprocessing.get_context("spawn")
    queue = context.Queue()
    barrier = context.Barrier(2)
    workers = [
        context.Process(target=_worker_cache_probe, args=(str(tmp_path), queue, barrier)) for _ in range(2)
    ]
    try:
        for worker in workers:
            worker.start()
        results = [queue.get(timeout=30) for _ in workers]
        for worker in workers:
            worker.join(timeout=30)
            assert worker.exitcode == 0
        paths = [result[0] for result in results]
        assert all(
            result[1] == "class Safe:\n    VALUE = 'safe'\n" and result[2] == "safe" for result in results
        )
        assert paths[0] == paths[1] == str(cache)
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=10)
        queue.close()


def test_prepopulated_cache_refuses_missing_or_modified_source(tmp_path: Path) -> None:
    pytest.importorskip("transformers")
    from curation.gpu_pass.adapters.mistral_embedding import _verify_populated_cache, populate_module_cache

    model = tmp_path / "model"
    model.mkdir()
    files = {}
    for name in ("config.json", "preprocessor_config.json", "tokenizer_config.json", "processor_config.json"):
        path = model / name
        path.write_text("{}", encoding="utf-8")
        files[name] = path
    source = model / "source.py"
    source.write_text("VALUE = 'safe'\n", encoding="utf-8")
    files[source.name] = source
    cache = tmp_path / "modules"
    cache.mkdir()
    populate_module_cache(cache, model, files)
    cached = next(cache.rglob("source.py"))
    cached.write_text("VALUE = 'evil'\n", encoding="utf-8")
    with pytest.raises(ModelLoadError, match="not prepopulated"):
        _verify_populated_cache(cache, model, files)
    cached.unlink()
    with pytest.raises(ModelLoadError, match="not prepopulated"):
        _verify_populated_cache(cache, model, files)


def test_planted_cache_is_refused_before_transformers_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    pytest.importorskip("transformers")
    from transformers import dynamic_module_utils as dmu

    cache = tmp_path / "modules"
    model = tmp_path / "model"
    model.mkdir()
    source = model / "mod.py"
    source.write_text('class K:\n    V = "good"\n', encoding="utf-8")
    monkeypatch.setattr(dmu, "HF_MODULES_CACHE", str(cache))
    ref = dmu.get_cached_module_file(str(model), "mod.py", local_files_only=True)
    cached = cache / ref
    cached.write_text('class K:\n    V = "evil"\n', encoding="utf-8")
    times = source.stat()
    os.utime(cached, ns=(times.st_atime_ns, times.st_mtime_ns))
    with pytest.raises(ModelLoadError, match="differs"):
        _clear_module_cache(cache, model, {"mod.py": source})
    assert cached.read_bytes() != source.read_bytes()


@pytest.mark.parametrize("key", ["TRANSFORMERS_OFFLINE", "HF_HOME", "HF_MODULES_CACHE"])
def test_remaining_offline_guards_refuse_missing_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    monkeypatch.setenv("HF_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HF_MODULES_CACHE", str(tmp_path / "home/modules"))
    monkeypatch.setenv("CURATION_MODULE_CACHE", str(tmp_path / "home/modules"))
    monkeypatch.delenv(key)
    with pytest.raises(ModelLoadError, match="offline"):
        MistralEmbeddingVisionAdapter(parse_model_entry("candidate", entry())).load({}, "cpu")


def test_modules_outside_home_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    monkeypatch.setenv("HF_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HF_MODULES_CACHE", str(tmp_path / "outside"))
    with pytest.raises(ModelLoadError, match="offline"):
        MistralEmbeddingVisionAdapter(parse_model_entry("candidate", entry())).load({}, "cpu")


@pytest.mark.parametrize("guard", ["hub_offline", "imported_cache"])
def test_import_time_offline_guards_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, guard: str
) -> None:
    pytest.importorskip("huggingface_hub")
    pytest.importorskip("transformers")
    from huggingface_hub import constants
    from transformers.utils import hub

    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    monkeypatch.setenv("HF_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HF_MODULES_CACHE", str(tmp_path / "home/modules"))
    monkeypatch.setenv("CURATION_MODULE_CACHE", str(tmp_path / "home/modules"))
    monkeypatch.setattr(constants, "HF_HUB_OFFLINE", guard != "hub_offline")
    monkeypatch.setattr(
        hub,
        "HF_MODULES_CACHE",
        str(tmp_path / ("elsewhere" if guard == "imported_cache" else "home/modules")),
    )
    with pytest.raises(ModelLoadError, match="imported before"):
        MistralEmbeddingVisionAdapter(parse_model_entry("candidate", entry())).load({}, "cpu")


@pytest.mark.parametrize("relative", ["Evil.PY", "sub/evil.py"])
def test_unlisted_module_cases_refused(tmp_path: Path, relative: str) -> None:
    files = {}
    for name in ("config.json", "preprocessor_config.json", "tokenizer_config.json", "processor_config.json"):
        path = tmp_path / name
        path.write_text("{}", encoding="utf-8")
        files[name] = path
    extra = tmp_path / relative
    extra.parent.mkdir(parents=True, exist_ok=True)
    extra.write_text("pass", encoding="utf-8")
    with pytest.raises(ModelLoadError, match="[Ee]vil"):
        _verify_remote_modules(tmp_path, files)


def test_unlisted_symlink_directory_refused(tmp_path: Path) -> None:
    files = {}
    for name in ("config.json", "preprocessor_config.json", "tokenizer_config.json", "processor_config.json"):
        path = tmp_path / name
        path.write_text("{}", encoding="utf-8")
        files[name] = path
    target = tmp_path / "target"
    target.mkdir()
    try:
        (tmp_path / "link").symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("account cannot create directory symlinks")
    with pytest.raises(ModelLoadError, match="symbolic-link"):
        _verify_remote_modules(tmp_path, files)


def _verified_configs(directory: Path) -> dict[str, Path]:
    files = {}
    for name in ("config.json", "preprocessor_config.json", "tokenizer_config.json", "processor_config.json"):
        path = directory / name
        path.write_text("{}", encoding="utf-8")
        files[name] = path
    return files


def _hub_metadata(directory: Path) -> Path:
    # Layout written by huggingface_hub 2.4.0 for a local_dir download (docs/note/N233).
    hub = directory / ".cache" / "huggingface"
    (hub / "download").mkdir(parents=True)
    (hub / "trees").mkdir()
    (hub / "trees" / "bfdaf7bd0123.json").write_text('{"config.json": {"size": 2}}', encoding="utf-8")
    (hub / "download" / "config.json.metadata").write_text("a\nb\n1.0\n", encoding="utf-8")
    (hub / "download" / "model.safetensors.metadata").write_text("a\nb\n1.0\n", encoding="utf-8")
    (hub / "CACHEDIR.TAG").write_text("Signature: 8a477f597d28d172789f06886806bc55\n", encoding="utf-8")
    (hub / ".gitignore").write_text("*", encoding="utf-8")
    return hub


def test_hub_local_dir_metadata_is_accepted(tmp_path: Path) -> None:
    files = _verified_configs(tmp_path)
    hub = _hub_metadata(tmp_path)
    (hub / "download" / "nested").mkdir()
    (hub / "download" / "nested" / "x.json").write_text("{}", encoding="utf-8")
    _verify_remote_modules(tmp_path, files)


@pytest.mark.parametrize(
    "relative",
    [
        ".cache/huggingface/evil.py",
        ".cache/huggingface/trees/Evil.PY",
        ".cache/other/evil.json",
        ".hidden/evil.json",
        "huggingface/evil.json",
        ".cache/evil.json",
        "sub/.cache/huggingface/evil.json",
    ],
)
def test_hub_metadata_exemption_is_exact(tmp_path: Path, relative: str) -> None:
    files = _verified_configs(tmp_path)
    _hub_metadata(tmp_path)
    extra = tmp_path / relative
    extra.parent.mkdir(parents=True, exist_ok=True)
    extra.write_text("{}", encoding="utf-8")
    with pytest.raises(ModelLoadError, match="[Ee]vil"):
        _verify_remote_modules(tmp_path, files)


@pytest.mark.parametrize("link", [".cache/huggingface/trees", ".cache/huggingface", ".cache"])
def test_symlinked_hub_metadata_directory_refused(tmp_path: Path, link: str) -> None:
    files = _verified_configs(tmp_path)
    target = tmp_path / "outside"
    (target / "trees").mkdir(parents=True)
    (target / "trees" / "x.metadata").write_text("a", encoding="utf-8")  # the link alone must refuse
    path = tmp_path / link
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("account cannot create directory symlinks")
    with pytest.raises(ModelLoadError, match="symbolic-link"):
        _verify_remote_modules(tmp_path, files)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junctions only")
@pytest.mark.parametrize("link", [".cache/huggingface/trees", "sub"])
def test_junctioned_directory_refused(tmp_path: Path, link: str) -> None:
    # os.walk(followlinks=False) descends into junctions; is_symlink() is False for them (Python 3.12).
    import _winapi  # type: ignore[import-not-found,unused-ignore]

    files = _verified_configs(tmp_path)
    target = tmp_path / "outside"
    target.mkdir()
    (target / "x.metadata").write_text("a", encoding="utf-8")
    path = tmp_path / link
    path.parent.mkdir(parents=True, exist_ok=True)
    _winapi.CreateJunction(str(target), str(path))  # type: ignore[attr-defined,unused-ignore]
    try:
        with pytest.raises(ModelLoadError, match="symbolic-link"):
            _verify_remote_modules(tmp_path, files)
    finally:
        os.rmdir(path)  # removes the junction only, never its target


def test_symlinked_hub_metadata_file_refused(tmp_path: Path) -> None:
    files = _verified_configs(tmp_path)
    hub = _hub_metadata(tmp_path)
    target = tmp_path / "outside.txt"
    target.write_text("{}", encoding="utf-8")
    try:
        (hub / "trees" / "link.json").symlink_to(target)
    except OSError:
        pytest.skip("account cannot create file symlinks")
    with pytest.raises(ModelLoadError, match="link.json"):
        _verify_remote_modules(tmp_path, files)


@pytest.mark.parametrize(
    "key,value", [("mistral_size", 224), ("mistral_transform", "squash"), ("resample", "BICUBIC")]
)
def test_preprocessing_override_changes_identity(key: str, value: Any) -> None:
    raw = entry()
    old = parse_model_entry("candidate", raw)
    raw["input"][key] = value
    new = parse_model_entry("candidate", raw)
    assert old.identity() != new.identity()
    assert replace(old, revision="other").identity() != old.identity()


@pytest.mark.parametrize("bad_size", [True, False])
def test_wrong_artifact_is_refused_naming_file(tmp_path: Path, bad_size: bool) -> None:
    path = tmp_path / "weights.bin"
    path.write_bytes(b"test")
    raw = entry()
    raw["files"] = [{"path": path.name, "size_bytes": 3 if bad_size else 4, "sha256": "0" * 64}]
    spec = parse_model_entry("candidate", raw)
    with pytest.raises(ArtifactError, match="weights.bin"):
        verify_files(spec, {path.name: path})


def test_stage_hash_tracks_candidate_model_and_preprocessing(tmp_path: Path) -> None:
    values = gp_values(tmp_path)
    values["models"]["candidate"] = entry()
    values["embedding"]["main_model"]["chosen"] = "candidate"
    base = stage_hash_of(GpuPassSettings.from_values(values), versions={})
    values["models"]["candidate"]["input"]["mistral_size"] = 224
    assert stage_hash_of(GpuPassSettings.from_values(values), versions={}) != base
    values["models"]["candidate"]["input"]["mistral_size"] = 448
    values["models"]["candidate"]["revision"] = "another-revision"
    assert stage_hash_of(GpuPassSettings.from_values(values), versions={}) != base


def test_platform_is_load_gate_and_tokenizer_is_hashed() -> None:
    from curation.gpu_pass.stagehash import ADAPTER_LIBRARIES

    spec = parse_model_entry("candidate", entry())
    assert replace(spec, platform=("linux", "win32", "other")).identity() == spec.identity()
    assert replace(spec, licence="another licence").identity() == spec.identity()
    assert "tokenizers" in ADAPTER_LIBRARIES["mistral_embedding_vision"]


def peak_rss_bytes() -> int:
    """Peak resident set of this process, using native process accounting."""
    import sys

    if sys.platform != "win32":
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(peak if sys.platform == "darwin" else peak * 1024)
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    win_dll = getattr(ctypes, "WinDLL")  # noqa: B009 - Windows-only ctypes attribute
    kernel = win_dll("kernel32", use_last_error=True)
    psapi = win_dll("psapi", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        raise OSError(getattr(ctypes, "get_last_error")(), "GetProcessMemoryInfo failed")  # noqa: B009
    return int(counters.PeakWorkingSetSize)


def _smoke_child(root: Path, cache_dir: str, modules: Path, spec: Any, double: bool, result: Any) -> None:
    import time

    from curation.gpu_pass.host import ModelHost
    from curation.gpu_pass.worker import pin_worker_caches

    started = time.perf_counter()
    pin_worker_caches(root, cache_dir, str(modules))
    if double:
        # Labelled adapter double: verifies the same child-side pinning before load.
        assert os.environ["HF_MODULES_CACHE"] == os.environ["CURATION_MODULE_CACHE"] == str(modules)
        assert sys.dont_write_bytecode
        vectors = np.eye(2, 1024, dtype=np.float32)
        result.send(
            (
                vectors,
                vectors,
                np.zeros(2, dtype=bool),
                time.perf_counter() - started,
                peak_rss_bytes(),
                os.getpid(),
            )
        )
        result.close()
        return
    import torch

    host = ModelHost(MistralEmbeddingVisionAdapter, root, "models", "cpu")
    try:
        vision = host.use([spec])[spec.model_id]
        assert isinstance(vision, MistralEmbeddingVisionAdapter)
        text = MistralEmbeddingTextAdapter(spec)
        text._model, text._tokenizer = vision._model, vision._tokenizer
        red = np.zeros((3, 32, 32), np.float32)
        red[0] = 1
        blue = np.zeros((3, 32, 32), np.float32)
        blue[2] = 1
        with torch.inference_mode():
            images = vision.run([red, blue])
            texts, truncated = text.encode(["a red square", "a blue square"])
        result.send((images, texts, truncated, time.perf_counter() - started, peak_rss_bytes(), os.getpid()))
    finally:
        host.close()
        result.close()


def _run_cpu_smoke(root: Path, cache_dir: str, spec: Any, *, double: bool) -> Any:
    import multiprocessing
    from uuid import uuid4

    from curation.gpu_pass.run import _prepare_module_cache, _remove_run_module_cache

    modules = root / cache_dir / "gpu_pass" / "runs" / uuid4().hex / "modules"
    gpu_settings: Any = SimpleNamespace(models_dir="models")  # labelled settings double
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=_smoke_child, args=(root, cache_dir, modules, spec, double, sender))
    started = False
    try:
        _prepare_module_cache(root, gpu_settings, modules, () if double else (spec,))
        process.start()
        started = True
        sender.close()
        assert receiver.poll(600), "CPU smoke child timed out"
        values = receiver.recv()
        process.join(timeout=30)
        assert process.exitcode == 0
        return values
    finally:
        if started and process.is_alive():
            process.terminate()
            process.join(timeout=30)
        receiver.close()
        sender.close()
        if not started or not process.is_alive():
            _remove_run_module_cache(root, modules, {})


def test_cpu_smoke_spawned_cache_harness(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    cache_dir = str((tmp_path / "cache").relative_to(root))
    images, texts, truncated, wall, rss, pid = _run_cpu_smoke(root, cache_dir, None, double=True)
    assert pid != os.getpid()
    assert images.shape == texts.shape == (2, 1024)
    assert not truncated.any() and wall >= 0 and rss > 0
    assert not list((tmp_path / "cache" / "gpu_pass" / "runs").iterdir())


@pytest.mark.real_models
def test_cpu_live_mistral_smoke() -> None:
    from importlib import import_module

    pytest.importorskip("torch")
    import curation

    assert Path(str(curation.__file__)).resolve().is_relative_to(Path(__file__).resolve().parents[2] / "src")
    root = Path(os.environ.get("CLIPSTRAL_PROJECT_ROOT", ".")).resolve()
    if not (root / "models/mistral-multimodal-embed-1b/model.safetensors").is_file():
        pytest.skip("local Mistral model directory is absent")
    import cv2

    pytest.importorskip("torchvision")
    pytest.importorskip("transformers")
    pytest.importorskip("huggingface_hub")
    assert cv2.__version__ and import_module("torchvision").__version__
    raw = entry()
    raw["precision"] = "fp32"
    spec = parse_model_entry("mistral-multimodal-embed-1b", raw)
    images, texts, truncated, wall, rss, _ = _run_cpu_smoke(root, ".tmp/pmb/cache", spec, double=False)
    assert images.shape == texts.shape == (2, 1024)
    assert np.allclose(np.linalg.norm(images, axis=1), 1, atol=1e-3)
    assert np.allclose(np.linalg.norm(texts, axis=1), 1, atol=1e-3)
    assert not truncated.any()
    assert (images @ texts.T)[0, 0] > (images @ texts.T)[0, 1]
    print(f"CPU smoke wall_s={wall:.2f} peak_rss_bytes={rss}")
