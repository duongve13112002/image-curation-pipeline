from pathlib import Path

import pytest

from experiments.aesthetic.datasets import Label, read_aadb_normalized, read_tad66k


def test_tad66k_synthetic_official_splits(tmp_path: Path) -> None:
    for part, contents in [("train", "a.jpg,2\nb.jpg,4\nc.jpg,7\n"), ("test", "d.jpg,8\n")]:
        (tmp_path / "merge").mkdir(exist_ok=True)
        (tmp_path / "unmerge" / part).mkdir(parents=True)
        (tmp_path / "merge" / f"{part}.csv").write_text("image,score\n" + contents, encoding="utf-8")
        (tmp_path / "unmerge" / part / "art.csv").write_text("image,score\n" + contents, encoding="utf-8")
    labels = read_tad66k(tmp_path, seed=17, tune_count=1)
    assert len(labels) == 4
    assert [x.identity for x in labels if x.split == "test"] == ["d.jpg"]
    assert sum(x.split == "tune" for x in labels) == 1
    assert labels == read_tad66k(tmp_path, seed=17, tune_count=1)
    varied = {
        tuple(x.identity for x in read_tad66k(tmp_path, seed=i, tune_count=1) if x.split == "tune")
        for i in range(10)
    }
    assert len(varied) > 1
    test_theme = tmp_path / "unmerge" / "test" / "art.csv"
    test_theme.write_text("image,score\n", encoding="utf-8")
    train_theme = tmp_path / "unmerge" / "train" / "art.csv"
    with train_theme.open("a", encoding="utf-8") as output:
        output.write("d.jpg,8\n")
    assert [x.identity for x in read_tad66k(tmp_path, seed=17, tune_count=1) if x.split == "test"] == [
        "d.jpg"
    ]
    with pytest.raises(ValueError):
        read_tad66k(tmp_path, seed=17, tune_count=3)


def test_real_tad66k_labels_when_present() -> None:
    root = Path(__file__).resolve().parents[2] / ".tmp/T-AESTHETIC/labels/labels"
    if not root.exists():
        pytest.skip("PM-provided label files are absent")
    labels = read_tad66k(root, seed=17, tune_count=100)
    assert len(labels) == 66327
    assert sum(item.split == "test" for item in labels) == 14079
    assert sum(item.split == "tune" for item in labels) == 100


def test_aadb_normalized_fixture_and_duplicate_refusal() -> None:
    fixture = [Label("a.jpg", 0.4, ("attribute-a",), "test")]
    assert read_aadb_normalized(fixture) == fixture
    with pytest.raises(ValueError, match="unique"):
        read_aadb_normalized(fixture * 2)
