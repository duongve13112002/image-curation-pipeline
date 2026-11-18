"""The real `siglip2_text` adapter against a TINY RANDOM checkpoint and a tiny word-level tokenizer, both built in the test
(a few kilobytes), on the CPU: the loaders of the installed `transformers` and `tokenizers` run for real. It checks the
contract that S3 relies on (unit float32 vectors of the declared width, pooling of the LAST position over a text padded to
the config's maximum length, truncation flag, determinism, batch independence, files verified before the load). No
downloaded model, no GPU. Skipped where torch, transformers or tokenizers are not installed (CI has the CPU profile only).
The real SigLIP 2 checkpoint is NOT exercised here: that check is `not_run` until the dev-GPU smoke is authorised.

Platform note (Linux and Python 3.11): files are written with pathlib under the temporary project root; the device is `cpu`."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")
tokenizers = pytest.importorskip("tokenizers")

import torch  # noqa: E402

from c_helpers import s3_values  # noqa: E402
from curation.concepts.settings import ConceptsSettings  # noqa: E402
from curation.gpu_pass import ModelContractError, ModelLoadError  # noqa: E402
from curation.gpu_pass.adapters import default_adapter_factory  # noqa: E402
from curation.gpu_pass.host import ModelHost  # noqa: E402
from gp_helpers import MODELS_DIR  # noqa: E402

WIDTH = 16  # test-only text width
MAX_LEN = 8  # test-only max_position_embeddings of the tiny text config
WORDS = ["<pad>", "<unk>", "cat", "dog", "owl", "a", "photo", "of", "the", "big", "red", "nón", "lá", "猫"]


def write_tiny_text_checkpoint(folder: Path) -> list[str]:
    """A tiny SiglipModel (the text tower is what S3 loads) plus a word-level fast tokenizer; returns the file names."""
    folder.mkdir(parents=True, exist_ok=True)
    text = {
        "hidden_size": WIDTH,
        "intermediate_size": 32,
        "num_attention_heads": 2,
        "num_hidden_layers": 1,
        "vocab_size": len(WORDS),
        "max_position_embeddings": MAX_LEN,
        "pad_token_id": 0,
    }
    vision = {
        "hidden_size": WIDTH,
        "intermediate_size": 32,
        "num_attention_heads": 2,
        "num_hidden_layers": 1,
        "image_size": 32,
        "patch_size": 16,
    }
    torch.manual_seed(0)
    transformers.SiglipModel(
        transformers.SiglipConfig(text_config=text, vision_config=vision)
    ).save_pretrained(folder)
    tok = tokenizers.Tokenizer(
        tokenizers.models.WordLevel({w: i for i, w in enumerate(WORDS)}, unk_token="<unk>")
    )
    tok.pre_tokenizer = tokenizers.pre_tokenizers.Whitespace()
    tok.save(str(folder / "tokenizer.json"))
    (folder / "tokenizer_config.json").write_text(
        json.dumps(
            {"tokenizer_class": "PreTrainedTokenizerFast", "pad_token": "<pad>", "unk_token": "<unk>"}
        ),
        encoding="utf-8",
    )
    return ["config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json"]


def text_values(root: Path) -> tuple[dict[str, Any], str]:
    values = s3_values(root)
    names = write_tiny_text_checkpoint(root / MODELS_DIR / "siglip2-so400m")
    files = []
    for name in names:
        data = (root / MODELS_DIR / "siglip2-so400m" / name).read_bytes()
        files.append({"path": name, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    entry = values["models"]["siglip2-so400m-text"]
    entry.update(
        {
            "files": files,
            "output_dim": WIDTH,
            "precision": "fp32",
            "repository": "tiny/text",
            "revision": "rev-t",
        }
    )
    main = values["models"]["siglip2-so400m"]
    main.update({"repository": "tiny/text", "revision": "rev-t", "output_dim": WIDTH})
    return values, "siglip2-so400m-text"


@pytest.fixture
def adapter(root: Path) -> Any:
    values, key = text_values(root)
    settings = ConceptsSettings.from_values(values)
    host = ModelHost(
        default_adapter_factory, root, settings.gpu.models_dir, "cpu"
    )  # size and SHA-256 checked first
    try:
        yield host.use(settings.models())[key]
    finally:
        host.close()


def test_vectors_are_unit_float32_of_the_declared_width_and_deterministic(adapter: Any) -> None:
    v, truncated = adapter.encode(["cat", "a photo of the dog", "nón lá", "猫"])
    assert v.shape == (4, WIDTH) and v.dtype == np.float32 and truncated.dtype == bool
    assert np.allclose(np.linalg.norm(v, axis=1), 1.0, atol=1e-5)
    assert not truncated.any()
    again, _ = adapter.encode(["cat", "a photo of the dog", "nón lá", "猫"])
    assert np.array_equal(v, again)
    assert not np.allclose(v[0], v[1])  # different texts give different vectors


def test_one_text_gives_the_same_vector_alone_and_inside_a_batch(adapter: Any) -> None:
    alone, _ = adapter.encode(["big red cat"])
    batch, _ = adapter.encode(["owl", "big red cat", "a photo of the dog"])
    assert np.allclose(alone[0], batch[1], atol=1e-5)  # padding to the maximum length makes rows independent


def test_the_limit_is_the_loaded_configs_and_a_longer_text_is_flagged_and_cut(adapter: Any) -> None:
    assert adapter.max_length == MAX_LEN
    long = " ".join(["cat"] * (MAX_LEN + 3))
    cut = " ".join(["cat"] * MAX_LEN)
    v, truncated = adapter.encode([long, cut, "cat"])
    assert truncated.tolist() == [True, False, False]
    assert np.allclose(v[0], v[1], atol=1e-5)  # the tail beyond the limit never reached the model


def test_an_empty_batch_gives_an_empty_array_and_run_is_refused(adapter: Any) -> None:
    v, t = adapter.encode([])
    assert v.shape == (0, WIDTH) and t.shape == (0,)
    with pytest.raises(ModelContractError, match="encode"):
        adapter.run([np.zeros((3, 4, 4), np.float32)])


def test_an_unknown_word_still_encodes(adapter: Any) -> None:
    v, _ = adapter.encode(["zebra", "cat"])
    assert np.isfinite(v).all() and np.allclose(np.linalg.norm(v, axis=1), 1.0, atol=1e-5)


def test_a_tampered_file_is_refused_before_anything_loads(root: Path) -> None:
    values, _ = text_values(root)
    settings = ConceptsSettings.from_values(values)
    (root / MODELS_DIR / "siglip2-so400m" / "tokenizer.json").write_bytes(b"{}")
    host = ModelHost(default_adapter_factory, root, settings.gpu.models_dir, "cpu")
    try:
        with pytest.raises(Exception, match="tokenizer.json"):
            host.use(settings.models())
    finally:
        host.close()


def test_a_declared_width_that_differs_from_the_checkpoint_is_refused(root: Path) -> None:
    values, key = text_values(root)
    values["models"][key]["output_dim"] = WIDTH * 2
    values["models"]["siglip2-so400m"]["output_dim"] = WIDTH * 2
    settings = ConceptsSettings.from_values(values)
    host = ModelHost(default_adapter_factory, root, settings.gpu.models_dir, "cpu")
    try:
        with pytest.raises(ModelLoadError, match="output_dim"):
            host.use(settings.models())
    finally:
        host.close()
