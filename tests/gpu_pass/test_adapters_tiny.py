"""The real adapters against TINY RANDOM checkpoints built in the test (a few kilobytes each), on the CPU: the loaders of the
installed `transformers`, `timm` and `torch` run for real (config, safetensors, TorchScript, label map, softmax, L2 inputs),
and the whole pass runs through spawned worker processes with the default adapter factory. No downloaded model, no GPU:
the CUDA test of the real models is `test_gpu_smoke.py`. Skipped where torch, transformers or timm are not installed (CI
installs the CPU profile only).

Platform note (Linux and Python 3.11): the checkpoints are written under the temporary project root with pathlib; the
pass uses the `spawn` launcher like `test_spawn.py`; nothing selects a device other than `cpu`."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")
pytest.importorskip("timm")

import torch  # noqa: E402  (after the skip above; a real module so that TorchScript annotations are typed names)
from test_spawn import RecordingLauncher  # noqa: E402

from curation.gpu_pass import GpuPassSettings, read_tables, run_gpu_pass  # noqa: E402
from curation.gpu_pass import tables as T  # noqa: E402
from curation.gpu_pass.adapters import default_adapter_factory  # noqa: E402
from curation.gpu_pass.host import ModelHost  # noqa: E402
from curation.gpu_pass.preprocess import prepare  # noqa: E402
from gp_helpers import MODELS_DIR, build_decoded, gp_values  # noqa: E402

SIZE = 32  # test-only input side
VEC_DIM = 16
DESC_DIM = 8
TINY_TEXT = {
    "hidden_size": 16,
    "intermediate_size": 32,
    "num_attention_heads": 2,
    "num_hidden_layers": 1,
    "vocab_size": 64,
    "max_position_embeddings": 8,
}
TINY_VISION = {
    "hidden_size": VEC_DIM,
    "intermediate_size": 32,
    "num_attention_heads": 2,
    "num_hidden_layers": 1,
    "image_size": SIZE,
    "patch_size": 16,
}


class _TinyDescriptor(torch.nn.Module):  # type: ignore[misc,unused-ignore]  # Any base where torch is not installed (CI)
    """TEST DOUBLE of the SSCD file: a TorchScript module with the same call shape (n, 3, h, w) -> (n, 8)."""

    def __init__(self) -> None:
        super().__init__()
        self.fc = torch.nn.Linear(3, DESC_DIM)

    def forward(self, x: torch.Tensor) -> torch.Tensor:  # TorchScript needs real annotations
        return torch.nn.functional.normalize(self.fc(x.mean(dim=(2, 3))), dim=1)


def _entry(root: Path, model_id: str, adapter: str, names: list[str], **extra: Any) -> dict[str, Any]:
    files = []
    for name in names:
        data = (root / MODELS_DIR / model_id / name).read_bytes()
        files.append(
            {
                "path": name,
                "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    entry: dict[str, Any] = {
        "adapter": adapter,
        "source": "huggingface",
        "path": None,
        "repository": f"tiny/{model_id}",
        "revision": "rev-t",
        "files": files,
        "precision": "fp32",
        "batch_size": 3,
        "vram_gb": 1.0,
        "input": {
            "resize": "squash",
            "size": SIZE,
            "resample": "BILINEAR",
            "mean": [0.5] * 3,
            "std": [0.5] * 3,
        },
    }
    entry.update(extra)
    return entry


def tiny_registry(root: Path) -> dict[str, dict[str, Any]]:
    """Write the five tiny checkpoints and return the registry that describes them."""
    base = root / MODELS_DIR
    siglip = base / "siglip2-so400m"
    transformers.SiglipModel(
        transformers.SiglipConfig(text_config=TINY_TEXT, vision_config=TINY_VISION)
    ).save_pretrained(siglip)
    mark = base / "watermark-siglip2"
    transformers.SiglipForImageClassification(
        transformers.SiglipConfig(
            text_config=TINY_TEXT,
            vision_config=TINY_VISION,
            id2label={0: "clean", 1: "mark"},
            label2id={"clean": 0, "mark": 1},
        )
    ).save_pretrained(mark)
    nsfw = base / "freepik-nsfw"
    transformers.TimmWrapperForImageClassification(
        transformers.TimmWrapperConfig(
            architecture="resnet18", num_labels=3, id2label={0: "low", 1: "mid", 2: "high"}
        )
    ).save_pretrained(nsfw)
    sscd = base / "sscd-disc-mixup"
    sscd.mkdir(parents=True, exist_ok=True)
    torch.jit.save(torch.jit.script(_TinyDescriptor()), str(sscd / "tiny.torchscript.pt"))
    return {
        "siglip2-so400m": _entry(
            root, "siglip2-so400m", "siglip2_vision", ["config.json", "model.safetensors"], output_dim=VEC_DIM
        ),
        "sscd-disc-mixup": _entry(
            root, "sscd-disc-mixup", "torchscript_descriptor", ["tiny.torchscript.pt"], output_dim=DESC_DIM
        ),
        "freepik-nsfw": _entry(
            root, "freepik-nsfw", "hf_image_classifier", ["config.json", "model.safetensors"]
        ),
        "watermark-siglip2": _entry(
            root, "watermark-siglip2", "hf_image_classifier", ["config.json", "model.safetensors"]
        ),
    }


def tiny_settings(root: Path, **overrides: Any) -> GpuPassSettings:
    return GpuPassSettings.from_values(
        gp_values(
            root,
            models=tiny_registry(root),
            **{
                "gpu_pass.compute": "cpu",
                "gpu_pass.heads.iqa.enabled": False,
                "gpu_pass.heads.watermark_p.positive_label": "mark",
                **overrides,
            },
        )
    )


def test_each_loader_reads_its_checkpoint_and_answers_with_the_declared_shapes(root: Path) -> None:
    settings = tiny_settings(root)
    host = ModelHost(
        default_adapter_factory, root, settings.models_dir, "cpu"
    )  # size and SHA-256 checked first
    try:
        adapters = host.use(settings.models())
        rng = np.random.default_rng(1)
        pictures = [rng.random((3, SIZE, SIZE), dtype=np.float32) for _ in range(5)]
        vectors = adapters["siglip2-so400m"].run(pictures)
        assert vectors.shape == (5, VEC_DIM) and vectors.dtype == np.float32 and np.isfinite(vectors).all()
        assert not np.allclose(vectors[0], vectors[1])
        again = adapters["siglip2-so400m"].run(pictures[:2])
        assert np.allclose(again, vectors[:2], atol=1e-5)  # batch composition does not change an answer
        descriptors = adapters["sscd-disc-mixup"].run(pictures)
        assert descriptors.shape == (5, DESC_DIM) and np.allclose(
            np.linalg.norm(descriptors, axis=1), 1.0, atol=1e-5
        )
        for model_id, labels in (
            ("freepik-nsfw", ("low", "mid", "high")),
            ("watermark-siglip2", ("clean", "mark")),
        ):
            probs = adapters[model_id].run(pictures)
            assert adapters[model_id].labels == labels
            assert probs.shape == (5, len(labels)) and np.allclose(probs.sum(axis=1), 1.0, atol=1e-5)
            assert adapters[model_id].peak_vram_mb() is None  # CPU
    finally:
        host.close()
    assert host.loaded_ids == ()


def test_a_siglip_load_prints_no_load_report_and_a_checkpoint_that_misses_weights_is_refused(
    root: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    # review "noticed": the library's table of unused keys (the text tower of a SigLIP file) is silenced through its
    # own logging verbosity, which is restored afterwards; a MISSING weight is refused instead of run with random values
    from transformers.utils import logging as hf_logging

    from curation.gpu_pass import ModelLoadError
    from curation.gpu_pass.adapters import _torch

    class Collect(logging.Handler):
        def __init__(self) -> None:
            super().__init__(level=logging.DEBUG)
            self.lines: list[str] = []

        def emit(self, record: logging.LogRecord) -> None:
            self.lines.append(f"{record.levelname}: {record.getMessage()}")

    settings = tiny_settings(root)
    verbosity = hf_logging.get_verbosity()
    host = ModelHost(default_adapter_factory, root, settings.models_dir, "cpu")
    capfd.readouterr()  # whatever the setup printed
    # a handler on the library's own logger sees every record its level lets through (its stream handler may write to
    # a stream pytest does not capture, so the printed text alone could not prove anything)
    library = logging.getLogger("transformers")
    collector = Collect()
    library.addHandler(collector)
    try:
        host.use([settings.models()[0]])  # SiglipModel checkpoint, vision tower loaded, text tower unused
    finally:
        library.removeHandler(collector)
        host.close()
    seen = capfd.readouterr()
    assert "UNEXPECTED" not in seen.out + seen.err and "LOAD REPORT" not in seen.out + seen.err
    assert not [line for line in collector.lines if line.startswith(("WARNING", "ERROR"))], collector.lines
    assert hf_logging.get_verbosity() == verbosity  # the library's setting is put back
    folder = root / MODELS_DIR / "siglip2-so400m"
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    config["vision_config"]["num_hidden_layers"] += 1  # one layer the checkpoint does not hold
    (folder / "config.json").write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(ModelLoadError, match="does not fit the architecture"):
        _torch.from_pretrained_checked(
            transformers.SiglipVisionModel, folder, "siglip2-so400m", torch.float32
        )
    assert hf_logging.get_verbosity() == verbosity


def test_the_whole_pass_runs_through_spawned_workers_with_the_default_adapters(root: Path) -> None:
    store, _, _ = build_decoded(root, 6)
    settings = tiny_settings(root, **{"gpu_pass.cpu_processes": 2})
    launcher = RecordingLauncher()
    report = run_gpu_pass(
        store, settings, run_id="run-tiny", launcher=launcher
    )  # default factory, no probe on the CPU
    assert not report.failed and len(report.shards) == 2 and len(launcher.handles) == 2
    assert all(h.exitcode == 0 for h in launcher.handles)
    rows: dict[str, list[dict[str, Any]]] = {}
    for name in (T.INDEX_FILE, T.EMBEDDING_FILE, T.DESCRIPTOR_FILE, T.SCORES_FILE):
        rows[name] = [r for _, t in read_tables(store, settings, "main", name) for r in t.to_pylist()]
    assert {r["status"] for r in rows[T.INDEX_FILE]} == {T.STATUS_OK} and len(rows[T.INDEX_FILE]) == 6
    assert {len(r["vector"]) for r in rows[T.EMBEDDING_FILE]} == {VEC_DIM} and len(
        rows[T.EMBEDDING_FILE]
    ) == 6
    assert {len(r["vector"]) for r in rows[T.DESCRIPTOR_FILE]} == {DESC_DIM}
    by_signal = {
        s: [r for r in rows[T.SCORES_FILE] if r["signal"] == s] for s in ("nsfw_level", "watermark_p")
    }
    assert all(len(v) == 6 for v in by_signal.values())
    assert all(0.0 <= r["value"] <= 1.0 for r in by_signal["watermark_p"])  # a probability
    assert all(0.0 <= r["value"] <= 2.0 for r in by_signal["nsfw_level"])  # level 0..2 for three labels
    assert json.loads(by_signal["nsfw_level"][0]["extra"])["labels"] == ["low", "mid", "high"]
    # the vectors equal what the adapter computes for the same preprocessed thumbnail (the pass adds only the L2 step)
    host = ModelHost(default_adapter_factory, root, settings.models_dir, "cpu")
    try:
        from curation.decode import read_current_rows, read_thumbnail
        from curation.gpu_pass.preprocess import decode_thumbnail

        feature = next(iter(read_current_rows(store, "main", "features")))
        _, data = read_thumbnail(store, feature["thumb_shard"], feature["thumb_offset"])
        spec = settings.models()[0]
        raw = host.use([spec])[spec.model_id].run([prepare(decode_thumbnail(data), spec.input)])[0]
        want = (raw / np.linalg.norm(raw)).astype(np.float16)
        got = np.asarray(rows[T.EMBEDDING_FILE][0]["vector"], dtype=np.float16)
        assert rows[T.EMBEDDING_FILE][0]["content_id"] == feature["content_id"]
        assert np.allclose(got.astype(np.float32), want.astype(np.float32), atol=2e-3)
    finally:
        host.close()


class _FakeParameter:
    """TEST DOUBLE: a parameter that claims to live on another device than the one requested."""

    def __init__(self, device_type: str) -> None:
        self.device = type("Device", (), {"type": device_type})()


class _FakeModel:
    """TEST DOUBLE: `.to()` does not move anything, like a loader that ignored the requested device."""

    def __init__(self, device_type: str) -> None:
        self._parameters = [_FakeParameter(device_type)]

    def to(self, **_: Any) -> _FakeModel:
        return self

    def eval(self) -> _FakeModel:
        return self

    def parameters(self) -> Any:
        return iter(self._parameters)


def test_a_model_that_did_not_arrive_on_the_requested_device_is_refused() -> None:
    from curation.gpu_pass import ModelLoadError
    from curation.gpu_pass.adapters._torch import to_device

    with pytest.raises(ModelLoadError, match="not on cpu"):
        to_device(_FakeModel("cuda"), "cpu", torch.float32)
    kept = _FakeModel("cpu")
    assert to_device(kept, "cpu", torch.float32) is kept


class _LazyCuda:
    """TEST DOUBLE of `torch.cuda` that models its lazy initialisation as the installed torch 2.14 does (N131): the
    peak reset raises before `init()` and the peak read answers 0; both work after it."""

    def __init__(self) -> None:
        self.initialised = False
        self.calls: list[str] = []

    def is_available(self) -> bool:
        return True  # needs no context, like `cudaGetDeviceCount`

    def init(self) -> None:
        self.initialised = True
        self.calls.append("init")

    def reset_peak_memory_stats(self, device: Any) -> None:
        if not self.initialised:
            raise RuntimeError("Invalid device argument ")
        self.calls.append("reset")

    def max_memory_reserved(self, device: Any) -> int:
        return 5 * 1024 * 1024 if self.initialised else 0

    def empty_cache(self) -> None:
        self.calls.append("empty")


def _lazy_cuda_torch(monkeypatch: pytest.MonkeyPatch) -> _LazyCuda:
    """Replace `torch` for the adapter helpers only (they import it inside each function) by a namespace with the
    lazy CUDA double and just the names they use."""
    import sys
    import types

    cuda = _LazyCuda()
    fake = types.SimpleNamespace(
        cuda=cuda, device=lambda name: types.SimpleNamespace(type=str(name).split(":")[0])
    )
    monkeypatch.setitem(sys.modules, "torch", fake)
    return cuda


def test_the_peak_reset_of_a_load_runs_on_an_initialised_cuda_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from curation.gpu_pass.adapters._torch import to_device

    cuda = _lazy_cuda_torch(monkeypatch)
    model = _FakeModel("cuda")
    assert to_device(model, "cuda:0", None) is model
    assert cuda.calls == ["init", "reset"]


def test_a_cuda_load_still_refuses_a_model_that_stayed_on_the_cpu(monkeypatch: pytest.MonkeyPatch) -> None:
    from curation.gpu_pass import ModelLoadError
    from curation.gpu_pass.adapters._torch import to_device

    _lazy_cuda_torch(monkeypatch)
    with pytest.raises(ModelLoadError, match="not on cuda"):
        to_device(_FakeModel("cpu"), "cuda:0", None)


def test_the_peak_read_never_answers_the_zero_of_an_uninitialised_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from curation.gpu_pass.adapters._torch import peak_reserved_mb, release

    cuda = _lazy_cuda_torch(monkeypatch)
    assert peak_reserved_mb("cuda:0") == 5.0
    assert peak_reserved_mb("cpu") is None
    release(
        "cuda:0"
    )  # `empty_cache` is a no-op before initialisation in torch: nothing is cached, nothing to init
    assert cuda.calls == ["init", "empty"]
