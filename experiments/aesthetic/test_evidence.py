import json
from pathlib import Path

import pytest

from experiments.aesthetic.evidence import ImageScore, build_evidence, write_evidence, write_run_evidence


def test_evidence_includes_unknown_leak_and_unscored() -> None:
    rows = [ImageScore("a", 1, 1, "x"), ImageScore("b", 2, 2, "x"), ImageScore("c", 3, None, "y")]
    kwargs = {
        "candidate": "judge",
        "leak": "unknown",
        "leak_source": "N193",
        "elapsed_seconds": 6.0,
        "peak_vram_bytes": 0,
        "human_low_cut": 1.0,
        "flag_cut": 1.0,
    }
    evidence = build_evidence(rows, **kwargs)  # type: ignore[arg-type]
    assert evidence["leak"] == "unknown"
    assert evidence["unscored_count"] == 1
    assert evidence["wall_seconds_per_image"] == 2
    assert evidence["group_metrics"]["x"]["spearman"] == pytest.approx(1)
    with pytest.raises(ValueError, match="unique"):
        build_evidence([rows[0], rows[0]], **kwargs)  # type: ignore[arg-type]


def test_evidence_write_refuses_escape_and_overwrite(tmp_path: Path) -> None:
    (tmp_path / "evidence" / "aesthetic").mkdir(parents=True)
    target = write_evidence(tmp_path, "result.json", {"candidate": "x"})
    assert json.loads(target.read_text(encoding="utf-8"))["candidate"] == "x"
    with pytest.raises(FileExistsError):
        write_evidence(tmp_path, "result.json", {})
    with pytest.raises(ValueError):
        write_evidence(tmp_path, "../outside", {})


def test_run_evidence_binds_hashes_and_refuses_invalid(tmp_path: Path) -> None:
    (tmp_path / "evidence" / "aesthetic").mkdir(parents=True)
    path = write_run_evidence(
        tmp_path, "run.json", {"candidate": "x"}, profile_sha256="a" * 64, artifact_sha256={"model": "b" * 64}
    )
    assert json.loads(path.read_text())["artifact_sha256"] == {"model": "b" * 64}
    with pytest.raises(ValueError):
        write_run_evidence(
            tmp_path, "bad.json", {}, profile_sha256="invalid", artifact_sha256={"x": "a" * 64}
        )
