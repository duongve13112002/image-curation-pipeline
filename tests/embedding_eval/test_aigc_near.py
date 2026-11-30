"""Synthetic S4 grouping checks; no model, store or GPU is used."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pyarrow as pa
import pytest

from curation.dedup.corpus import RawInputs
from curation.dedup.settings import DedupSettings
from curation.embedding_eval import aigc_near


def test_fitted_cuts_are_bound_to_file_and_refuse_escape(tmp_path: Path) -> None:
    source = tmp_path / "cuts.yaml"
    source.write_text(
        "dedup:\n  near_dup:\n    phash_hamming_max: 6\n    sscd_cosine_min: 0.9\nfitted:\n  origin: dev\n  keys: [dedup.near_dup.phash_hamming_max, dedup.near_dup.sscd_cosine_min]\n"
    )
    phash, cosine, evidence = aigc_near.fitted_cuts(tmp_path, "cuts.yaml")
    assert (phash, cosine) == (6, 0.9) and len(evidence["sha256"]) == 64
    with pytest.raises(ValueError):
        aigc_near.fitted_cuts(tmp_path, "../cuts.yaml")
    source.write_text("dedup: {}\n")
    with pytest.raises(ValueError):
        aigc_near.fitted_cuts(tmp_path, "cuts.yaml")


@pytest.mark.parametrize("phash,cosine", [("fit_from_gt", "0.9"), ("6", "fit_from_gt"), ("6", "null")])
def test_each_unfitted_cut_is_refused(tmp_path: Path, phash: str, cosine: str) -> None:
    (tmp_path / "cuts.yaml").write_text(
        f"dedup:\n  near_dup:\n    phash_hamming_max: {phash}\n    sscd_cosine_min: {cosine}\n"
        "fitted:\n  origin: dev\n  keys: [dedup.near_dup.phash_hamming_max, dedup.near_dup.sscd_cosine_min]\n"
    )
    with pytest.raises(ValueError):
        aigc_near.fitted_cuts(tmp_path, "cuts.yaml")


@pytest.mark.parametrize("cut", ["phash_hamming_max", "sscd_cosine_min"])
def test_each_missing_cut_is_refused(tmp_path: Path, cut: str) -> None:
    import yaml

    near = {"phash_hamming_max": 6, "sscd_cosine_min": 0.9}
    del near[cut]
    (tmp_path / "cuts.yaml").write_text(
        yaml.safe_dump(
            {
                "dedup": {"near_dup": near},
                "fitted": {
                    "origin": "dev",
                    "keys": ["dedup.near_dup.phash_hamming_max", "dedup.near_dup.sscd_cosine_min"],
                },
            }
        )
    )
    with pytest.raises(ValueError):
        aigc_near.fitted_cuts(tmp_path, "cuts.yaml")


def test_near_groups_and_missing_descriptor_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    ids = ["a", "b", "c"]
    raw = RawInputs(
        ids,
        np.zeros((3, 18), dtype=np.uint8),
        np.ones(3, dtype=np.int64),
        ["s"] * 3,
        ids,
        [None] * 3,
        [None] * 3,
        ids,
        np.array([[1, 0], [0.9, 0.1], [0, 1]], dtype=np.float16),
    )
    settings = SimpleNamespace(
        crop_enabled=False,
        semantic=None,
        start_phash_hamming_max=6,
        start_sscd_cosine_min=0.5,
        max_resident_gb=1,
        block_rows=3,
        hash_chunks=3,
        source_ids=["s"],
        gpu_pass=object(),
    )
    observed: list[dict[str, Any]] = []

    def settings_from_values(values: dict[str, Any]) -> SimpleNamespace:
        observed.append(values["dedup"]["candidate_search"])
        return settings

    monkeypatch.setattr(DedupSettings, "from_values", settings_from_values)
    monkeypatch.setattr(aigc_near, "replace", lambda obj, **_kw: obj)
    config = SimpleNamespace(values={"dedup": {"candidate_search": {"k": 3}}})
    search = SimpleNamespace(values={"dedup": {"candidate_search": {"k": 7}}})
    monkeypatch.setattr(aigc_near, "StorageInputs", lambda *_: SimpleNamespace(load=lambda _n: raw))
    descriptors = pa.table({"content_id": ["a", "a"], "vector": [[1.0, 0.0], [0.99, 0.01]]})
    monkeypatch.setattr(aigc_near, "read_tables", lambda *_: iter([(None, descriptors)]))
    monkeypatch.setattr(aigc_near, "make_searcher", lambda *_: object())
    monkeypatch.setattr(aigc_near, "MultiIndexHash", lambda *_: object())
    block = SimpleNamespace(
        a=np.array([0, 1]),
        b=np.array([1, 2]),
        phash_dist=np.array([1, 1]),
        cos=np.array([0.99, 0.4]),
        meta={"saturated": 0, "hash_saturated": 0},
    )
    monkeypatch.setattr(aigc_near, "compute_block", lambda *_: block)
    manifest = pa.Table.from_pylist([{"source_id": "s", "relative_path": cid, "group": cid} for cid in ids])
    features = pa.Table.from_pylist(
        [{"source_id": "s", "relative_path": cid, "content_id": cid} for cid in ids]
    )
    grouped, stats = aigc_near.merge_groups(None, config, search, manifest, features, 2, 0.9)
    groups = grouped.column("group").to_pylist()
    assert groups[0] == groups[1] and groups[1] != groups[2]
    assert stats["near_edges"] == 1
    deviation = stats["descriptor_duplicates"]["identities"][0]
    assert deviation["content_id"] == "a" and deviation["count"] == 2
    assert deviation["max_absolute_difference"] == pytest.approx(0.01)
    assert observed == [{"k": 7}]
    block.meta["hash_saturated"] = 1
    with pytest.raises(ValueError, match="saturated"):
        aigc_near.merge_groups(None, config, search, manifest, features, 2, 0.9)
    block.meta["hash_saturated"] = 0
    raw.desc_ids = ids[:2]
    raw.vectors = raw.vectors[:2]
    with pytest.raises(ValueError, match="1 pilot rows"):
        aigc_near.merge_groups(None, config, search, manifest, features, 2, 0.9)


def test_production_hash_candidates_and_centered_descriptor_agree(monkeypatch: pytest.MonkeyPatch) -> None:
    ids = ["a", "b", "c"]
    raw = RawInputs(
        ids,
        np.zeros((3, 18), dtype=np.uint8),
        np.ones(3, dtype=np.int64),
        ["s"] * 3,
        ids,
        [None] * 3,
        [None] * 3,
        ids,
        np.array([[1, 0], [0.9, 0.1], [0, 1]], dtype=np.float16),
    )
    raw.phash[1, 0] = 1
    settings = SimpleNamespace(
        crop_enabled=False,
        semantic=None,
        start_phash_hamming_max=2,
        start_sscd_cosine_min=0.5,
        max_resident_gb=1,
        block_rows=3,
        hash_chunks=3,
        k=5,
        hash_k=5,
        source_ids=[],
        compute="cpu",
        exact_below_occurrences=4,
    )
    monkeypatch.setattr(DedupSettings, "from_values", lambda _cfg: settings)
    monkeypatch.setattr(aigc_near, "replace", lambda obj, **_kw: obj)
    monkeypatch.setattr(aigc_near, "StorageInputs", lambda *_: SimpleNamespace(load=lambda _n: raw))

    config = SimpleNamespace(values={"dedup": {"candidate_search": {}}})
    manifest = pa.Table.from_pylist([{"source_id": "s", "relative_path": cid, "group": cid} for cid in ids])
    features = pa.Table.from_pylist(
        [{"source_id": "s", "relative_path": cid, "content_id": cid} for cid in ids]
    )
    grouped, stats = aigc_near.merge_groups(None, config, config, manifest, features, 2, 0.9)
    assert grouped.column("group").to_pylist() == ["a", "a", "c"]
    assert stats["near_edges"] > 0
    separate, _ = aigc_near.merge_groups(None, config, config, manifest, features, 0, 0.9)
    assert separate.column("group").to_pylist() == ids
    stricter, _ = aigc_near.merge_groups(None, config, config, manifest, features, 2, 1.0)
    assert stricter.column("group").to_pylist() == ids
    pytest.importorskip("faiss")
    settings.exact_below_occurrences = 3
    settings.index_factory, settings.dim, settings.nprobe, settings.train_rows = "IVF16,Flat", 2, 1, 3
    with pytest.raises(RuntimeError):
        aigc_near.merge_groups(None, config, config, manifest, features, 2, 0.9)
