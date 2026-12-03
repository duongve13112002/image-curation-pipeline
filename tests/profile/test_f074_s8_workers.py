"""F-074: worker concurrency is excluded from S8 identity."""

from pathlib import Path

import yaml

from curation.profile import load_profile


def test_worker_count_does_not_invalidate_s8(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    data = yaml.safe_load((root / "configs/curation.example.yaml").read_text(encoding="utf-8"))
    file = tmp_path / "profile.yaml"
    file.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    before = load_profile(file, project_root=root)
    data["decision"]["run"]["workers"] += 1
    file.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    after = load_profile(file, project_root=root)
    assert before.stage_hash_input("S8") == after.stage_hash_input("S8")
    assert before.stage_hash_inputs()["S8"] == after.stage_hash_inputs()["S8"]
