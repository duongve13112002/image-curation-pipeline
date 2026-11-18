import hashlib
from pathlib import Path

import pytest

pytest.importorskip("torch")  # absent from the CPU CI profile
import torch

from experiments.aesthetic.local_models import load_v25_head
from experiments.aesthetic.v25_head import V25Head


def test_v25_synthetic_mapping_and_normalization(tmp_path: Path) -> None:
    shapes = [(1024, 1152), (128, 1024), (64, 128), (16, 64), (1, 16)]
    state = {}
    for index, (out_width, in_width) in zip((0, 2, 4, 6, 8), shapes, strict=True):
        state[f"scoring_head.{index}.weight"] = torch.ones((out_width, in_width), dtype=torch.bfloat16) / 128
        state[f"scoring_head.{index}.bias"] = torch.zeros(out_width, dtype=torch.bfloat16)
    path = tmp_path / "head.pth"
    torch.save(state, path)
    entries = [
        {"path": path, "size": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    ]
    head = load_v25_head(tmp_path, entries, filename=path.name, device="cpu", chunk_bytes=73)
    assert all(torch.equal(head.state_dict()[key], value) for key, value in state.items())
    assert torch.equal(head(torch.ones(1, 1152)), head(torch.full((1, 1152), 2.0)))
    with pytest.raises(ValueError, match="nonzero"):
        head(torch.zeros(1, 1152))
    state.pop("scoring_head.8.bias")
    with pytest.raises(RuntimeError):
        V25Head().load_state_dict(state, strict=True)


def test_v25_pm_checkpoint_strictly_loads() -> None:
    path = Path(__file__).resolve().parents[2] / ".tmp/v25-head/aesthetic_predictor_v2_5.pth"
    if not path.is_file():
        pytest.skip("PM-supplied checkpoint is absent")
    assert path.stat().st_size == 2644834
    assert (
        hashlib.sha256(path.read_bytes()).hexdigest()
        == "a6caf256b3dc434273c98dcb12f6bf17c5d4fc647d8df11f038386923dd06220"
    )
    state = torch.load(path, map_location="cpu", weights_only=True)
    assert all(value.dtype == torch.bfloat16 for value in state.values())
    V25Head().load_state_dict(state, strict=True)
