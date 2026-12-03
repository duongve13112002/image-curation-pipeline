"""AUD1-06, decision 624: profile documentation must not advertise null for the finite monitoring cap."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "profile"))
from profile_helpers import make_root, problems_of, ready_data


def test_documentation_agrees_with_null_refusal(tmp_path: Path) -> None:
    root = make_root(tmp_path / "project")
    values = ready_data(root)
    values["review"]["monitor_sample_max"] = None
    assert any(p.path == "review.monitor_sample_max" for p in problems_of(root, values))
    text = (Path(__file__).resolve().parents[2] / "configs/curation.example.yaml").read_text(encoding="utf-8")
    lines = text.splitlines()
    index = next(i for i, line in enumerate(lines) if line.strip().startswith("monitor_sample_max:"))
    comment = lines[index - 1]
    assert "null: no cap" not in comment
