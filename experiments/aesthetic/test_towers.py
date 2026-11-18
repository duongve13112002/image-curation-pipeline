import numpy as np
import pytest

pytest.importorskip("torch")  # absent from the CPU CI profile
pytest.importorskip("transformers")
import torch
from PIL import Image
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
from experiments.aesthetic.towers import enforce_vram_budget, image_features


def test_vram_budget_applies_to_selected_device(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = []
    monkeypatch.setattr(
        torch.cuda, "get_device_properties", lambda device: type("Props", (), {"total_memory": 1000})()
    )
    monkeypatch.setattr(
        torch.cuda,
        "set_per_process_memory_fraction",
        lambda fraction, device: seen.append((fraction, device)),
    )
    enforce_vram_budget("cuda:1", 250)
    assert seen == [(0.25, "cuda:1")]
    with pytest.raises(ValueError):
        enforce_vram_budget("cpu", 0)


def test_tiny_random_towers_and_laion_state_dict() -> None:
    image = Image.fromarray(np.full((16, 16, 3), 128, dtype=np.uint8))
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
    clip = CLIPModel(
        CLIPConfig(text_config=text.to_dict(), vision_config=vision.to_dict(), projection_dim=8)
    ).eval()  # type: ignore[no-untyped-call]
    processor = CLIPImageProcessor(size={"shortest_edge": 16}, crop_size={"height": 16, "width": 16})
    clip_features = image_features(clip, processor, [image], kind="clip", device="cpu")
    assert tuple(clip_features.shape) == (1, 8)
    assert torch.linalg.vector_norm(clip_features).item() == pytest.approx(1)
    restored = LaionHead(8).eval()
    # Key names and shapes come from pyiqa 0.1.16 laion_aes_arch.MLP, not the class under test.
    shapes = [(0, 1024, 8), (2, 128, 1024), (4, 64, 128), (6, 16, 64), (7, 1, 16)]
    state = {}
    for index, outputs, inputs in shapes:
        state[f"layers.{index}.weight"] = torch.zeros(outputs, inputs)
        state[f"layers.{index}.bias"] = torch.zeros(outputs)
    restored.load_state_dict(state, strict=True)
    with torch.inference_mode():
        assert tuple(restored(clip_features).shape) == (1, 1)
    siglip = SiglipVisionModel(
        SiglipVisionConfig(
            hidden_size=16,
            intermediate_size=32,
            num_hidden_layers=1,
            num_attention_heads=2,
            image_size=16,
            patch_size=4,
        )
    ).eval()  # type: ignore[no-untyped-call]
    sig_processor = SiglipImageProcessor(size={"height": 16, "width": 16})
    sig_features = image_features(siglip, sig_processor, [image], kind="siglip", device="cpu")
    assert tuple(sig_features.shape) == (1, 16)
