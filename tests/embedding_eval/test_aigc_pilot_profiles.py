"""The two pilot profiles have disjoint stores and the same four input sources."""

from pathlib import Path

from curation.decode import DecodeSettings
from curation.gpu_pass import GpuPassSettings
from curation.profile import load_profile
from curation.storage import StorageSettings


def test_pilot_profiles_use_isolated_stores() -> None:
    root = Path(__file__).resolve().parents[2]
    first = load_profile(root / "experiments/aigc_pilot.siglip.example.yaml", project_root=root)
    second = load_profile(root / "experiments/aigc_pilot.qwen.example.yaml", project_root=root)
    # the SigLIP pilot extends the SigLIP dev example (Clipstral is the dev default since decision 722)
    first_parent = load_profile(root / "configs/curation.dev.siglip.example.yaml", project_root=root)
    assert first.get("storage.data_root") == "data/t021p/siglip"
    assert second.get("storage.data_root") == "data/t021p/qwen"
    assert first.get("embedding.main_model.chosen") == first_parent.get("embedding.main_model.chosen")
    assert second.get("embedding.main_model.chosen") == "qwen3-vl-embedding-2b"
    assert {source["id"] for source in first.get("input.sources")} == {"diffusion", "dalle3", "voc", "gold"}
    assert first.get("input.sources") == second.get("input.sources")
    assert first.get("model_store.download.enabled") is False
    assert second.get("model_store.download.enabled") is False


def test_pilot_stage_settings_are_ready() -> None:
    root = Path(__file__).resolve().parents[2]
    for name in ("siglip", "qwen"):
        profile = load_profile(root / f"experiments/aigc_pilot.{name}.example.yaml", project_root=root)
        assert DecodeSettings.from_config(profile).working_size_long_side == 512
        assert {slot.slot for slot in GpuPassSettings.from_config(profile).slots} == {
            "main_embedding",
            "copy_descriptor",
        }
        assert StorageSettings.from_config(profile)
