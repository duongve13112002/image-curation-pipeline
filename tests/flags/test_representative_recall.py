"""F-005, R-001/R-005 and decision 667: a too-small folder copy must not beat a healthy copy."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import yaml

from curation.flags.rep import elect


def test_healthy_occurrence_wins(tmp_path: Path) -> None:
    profile = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "configs/curation.example.yaml").read_text(encoding="utf-8")
    )
    settings = SimpleNamespace(
        representative_order=profile["dedup"]["representative_order"],
        source_modes={"a": "folder", "b": "free_style"},
    )
    # test double: S4 has already identified these two tiny synthetic contents as one near cluster.
    x = SimpleNamespace(
        clusters=SimpleNamespace(cluster_id=["cluster", "cluster"]),
        below_min_side=np.array([True, False]),
        zero_variance=np.array([False, False]),
        scores={},
        content_ids=["small", "healthy"],
        occ_node=np.array([0, 1]),
        occ_source=["a", "b"],
        occ_path=["dogs/small.jpg", "healthy.jpg"],
        occ_status=["ok", "ok"],
        width=np.array([5, 100]),
        height=np.array([5, 100]),
        size_bytes=np.array([10, 100]),
    )
    result = elect(settings, x, np.array([False, False])).table.to_pylist()
    assert next(row for row in result if row["is_rep"])["content_id"] == "healthy"
