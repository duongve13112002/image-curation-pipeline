"""The profile rejects an S4 reservation above the per-device budget."""

from pathlib import Path

from profile_helpers import get_path, make_root, problems_of, ready_data, set_path


def test_s4_reservation_at_and_above_budget(tmp_path: Path) -> None:
    root = make_root(tmp_path / "r")
    values = ready_data(root)
    budget = get_path(values, "runtime.vram_budget_gb")
    key = "dedup.candidate_search.vram_reservation_gb"
    set_path(values, key, budget)
    assert not problems_of(root, values)
    set_path(values, key, budget + 0.5)
    assert any(key in str(problem) for problem in problems_of(root, values))
