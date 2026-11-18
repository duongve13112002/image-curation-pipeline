import hashlib
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("torch")  # absent from the CPU CI profile
pytest.importorskip("transformers")
import torch
from transformers import (
    CLIPConfig,
    CLIPImageProcessor,
    CLIPModel,
    CLIPTextConfig,
    CLIPVisionConfig,
    SiglipImageProcessor,
    SiglipVisionConfig,
    SiglipVisionModel,
)

from experiments.aesthetic.laion_head import LaionHead
from experiments.aesthetic.local_models import load_laion_head, load_local_tower, verify_local_files


@pytest.mark.parametrize("kind", ["clip", "siglip"])
def test_verified_local_random_tower(tmp_path: Path, kind: str) -> None:
    directory = tmp_path / kind
    directory.mkdir()
    model: Any
    processor: Any
    if kind == "clip":
        vision = CLIPVisionConfig(
            hidden_size=16,
            intermediate_size=32,
            num_hidden_layers=1,
            num_attention_heads=2,
            image_size=16,
            patch_size=4,
        )
        text = CLIPTextConfig(
            vocab_size=32, hidden_size=16, intermediate_size=32, num_hidden_layers=1, num_attention_heads=2
        )
        model = CLIPModel(
            CLIPConfig(text_config=text.to_dict(), vision_config=vision.to_dict(), projection_dim=8)
        )
        processor = CLIPImageProcessor(size={"shortest_edge": 16}, crop_size={"height": 16, "width": 16})
    else:
        model = SiglipVisionModel(
            SiglipVisionConfig(
                hidden_size=16,
                intermediate_size=32,
                num_hidden_layers=1,
                num_attention_heads=2,
                image_size=16,
                patch_size=4,
            )
        )
        processor = SiglipImageProcessor(size={"height": 16, "width": 16})
    model.save_pretrained(directory)
    processor.save_pretrained(directory)
    entries = [
        {"path": path, "size": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        for path in directory.iterdir()
    ]
    loaded, _ = load_local_tower(
        directory,
        entries,
        kind=kind,
        device="cpu",
        precision="float32",
        cache_dir=tmp_path / "cache",
        chunk_bytes=128,
    )
    assert not loaded.training
    altered = [dict(item) for item in entries]
    altered[0]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="mismatch"):
        verify_local_files(directory, altered, chunk_bytes=7)
    with pytest.raises(ValueError):
        verify_local_files(directory, entries[:-1], chunk_bytes=7)


def test_laion_pinned_state_dict(tmp_path: Path) -> None:
    head = LaionHead(8)
    path = tmp_path / "weights.pth"
    torch.save(head.state_dict(), path)
    entries = [
        {"path": path, "size": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    ]
    loaded = load_laion_head(
        tmp_path, entries, filename=path.name, input_size=8, device="cpu", chunk_bytes=256
    )
    assert not loaded.training
    assert all(torch.equal(head.state_dict()[key], loaded.state_dict()[key]) for key in head.state_dict())
    entries[0]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="mismatch"):
        load_laion_head(tmp_path, entries, filename=path.name, input_size=8, device="cpu", chunk_bytes=256)
