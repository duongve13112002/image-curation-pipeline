"""Crop copies as near-duplicates (T-CROP, decision 213): the edge rule, the stored semantic cosine, the stage hashes and the
settings of `dedup.crop_copies`. The corpus is synthetic; the semantic embeddings are a labelled in-memory double of
`embedding.parquet` (`dd_helpers.make_raw(sem=...)`). Every value is a test value, not a recommendation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.dedup import DedupConfigError, DedupSettings, read_audit, run_dedup
from curation.dedup.clusters import crop_mask
from curation.dedup.stagehash import CROP_RULE, center_hash, clusters_hash, pairs_hash, recall_hash
from curation.dedup.tables import CLUSTERS_STAGE, PAIRS_STAGE
from curation.profile.sentinels import Sentinel
from dd_helpers import (
    DIM,
    MemoryInputs,
    basis,
    code,
    committed,
    dd_values,
    fresh_store,
    make_raw,
    settings_of,
    unit,
)

BAND = {"sscd_cosine_min": 0.7, "semantic_cosine_min": 0.8}
ON: dict[str, Any] = {
    "dedup.crop_copies.enabled": True,
    "dedup.crop_copies.band": BAND,
    "dedup.near_dup.start.sscd_cosine_min": 0.6,  # the test envelope: the band must lie inside it
}


def tilted(v: np.ndarray, w: np.ndarray, cosine: float) -> np.ndarray:
    """A unit vector at the given cosine to the unit vector `v` (`w` is orthogonal to it)."""
    return unit(cosine * v + float(np.sqrt(1 - cosine**2)) * w)


def crop_corpus() -> tuple[
    list[tuple[str, np.ndarray, np.ndarray | None, int]], dict[str, np.ndarray], dict[str, str]
]:
    """Four pairs of contents on separate axes, every hash far from every other (a crop breaks the pHash):

    c0: SSCD close AND semantic close           -> `crop` (two signals agree)
    c1: SSCD close, semantic orthogonal         -> no edge (one signal: look-alike scene, R-001)
    c2: SSCD orthogonal, semantic identical     -> no edge (one signal)
    c3: SSCD close, the second has no embedding -> no edge (NaN never passes)"""
    b = basis()
    items: list[tuple[str, np.ndarray, np.ndarray | None, int]] = []
    sem: dict[str, np.ndarray] = {}
    names: dict[str, str] = {}

    def add(name: str, c: np.ndarray, desc: np.ndarray, s: np.ndarray | None) -> None:
        cid = f"sha256:{name}"
        items.append((cid, c, unit(desc), 1))
        names[cid] = name
        if s is not None:
            sem[cid] = unit(s)

    for k, (sscd_close, sem_close, has_sem) in enumerate(
        [(True, True, True), (True, False, True), (False, True, True), (True, True, False)]
    ):
        u, w = b[2 * k], b[2 * k + 1]
        d_second = tilted(u, w, 0.9) if sscd_close else w
        s_second = tilted(u, w, 0.9) if sem_close else w
        add(f"c{k}a", code(200 + 2 * k), u, u)
        add(f"c{k}b", code(201 + 2 * k), d_second, s_second if has_sem else None)
    return items, sem, names


def run(root: Path, sem: dict[str, np.ndarray] | None, **overrides: Any) -> tuple[Any, Any]:
    items, _, _ = crop_corpus()
    store = fresh_store(root)
    summary = run_dedup(store, settings_of(root, **overrides), provider=MemoryInputs(make_raw(items, sem)))
    return store, summary


def edge_kinds(store: Any, names: dict[str, str]) -> dict[tuple[str, str], str]:
    rows = committed(store, CLUSTERS_STAGE, "all", "dup_edges.parquet")
    return {tuple(sorted((names[r["a"]], names[r["b"]]))): r["kind"] for r in rows}  # type: ignore[misc]


# ---- the edge rule ----------------------------------------------------------------------------------------------
def test_a_crop_pair_merges_only_when_the_sscd_band_and_the_semantic_cosine_agree(root: Path) -> None:
    _, sem, names = crop_corpus()
    store, summary = run(root, sem, **ON)
    assert [p.status for p in summary.phases] == ["done", "done", "done"]
    assert edge_kinds(store, names) == {("c0a", "c0b"): "crop"}
    clusters = {
        names[r["content_id"]]: r for r in committed(store, CLUSTERS_STAGE, "all", "clusters.parquet")
    }
    assert (
        clusters["c0a"]["cluster_id"] == clusters["c0b"]["cluster_id"]
        and clusters["c0a"]["cluster_size"] == 2
    )
    for lone in ("c1a", "c1b", "c2a", "c2b", "c3a", "c3b"):  # a look-alike or a missing signal never merges
        assert clusters[lone]["cluster_size"] == 1, lone
    edge = committed(store, CLUSTERS_STAGE, "all", "dup_edges.parquet")[0]
    assert (
        edge["in_cluster"] is True
        and 0.7 <= edge["sscd_cos"] < 0.95
        and edge["sem_cos"] == pytest.approx(0.9, abs=1e-2)
    )
    assert edge["phash_dist"] > 8  # the hash failed: that is the case the option exists for


def test_the_pairs_table_stores_the_semantic_cosine_with_nan_as_null(root: Path) -> None:
    items, sem, names = crop_corpus()
    store, _ = run(root, sem, **ON)
    rows = {
        tuple(sorted((names[items[r["a"]][0]], names[items[r["b"]][0]]))): r
        for r in committed(store, PAIRS_STAGE, "0", "pairs.parquet")
        + committed(store, PAIRS_STAGE, "1", "pairs.parquet")
    }
    assert rows[("c0a", "c0b")]["sem_cos"] == pytest.approx(0.9, abs=1e-2)
    assert rows[("c1a", "c1b")]["sem_cos"] == pytest.approx(0.0, abs=1e-2)
    assert rows[("c3a", "c3b")]["sem_cos"] is None  # one side has no embedding


def test_the_same_corpus_with_the_option_off_has_no_crop_edge_and_no_extra_column(root: Path) -> None:
    _, sem, names = crop_corpus()
    store, _ = run(root, sem)  # the embeddings are offered; an off run does not use them
    assert edge_kinds(store, names) == {}
    pairs = committed(store, PAIRS_STAGE, "0", "pairs.parquet")
    assert pairs and "sem_cos" not in pairs[0]
    edges = committed(store, CLUSTERS_STAGE, "all", "dup_edges.parquet")
    assert all("sem_cos" not in r for r in edges)


def test_a_tighter_semantic_cut_drops_the_pair_and_a_tighter_sscd_cut_drops_it_too(root: Path) -> None:
    _, sem, names = crop_corpus()
    store, _ = run(root, sem, **{**ON, "dedup.crop_copies.band": {**BAND, "semantic_cosine_min": 0.95}})
    assert edge_kinds(store, names) == {}
    second = root / "b"
    second.mkdir()
    store2, _ = run(second, sem, **{**ON, "dedup.crop_copies.band": {**BAND, "sscd_cosine_min": 0.94}})
    assert edge_kinds(store2, names) == {}


def test_an_enabled_option_with_an_unfitted_band_runs_the_pairs_and_reports_the_clusters_not_run(
    root: Path,
) -> None:
    _, sem, _ = crop_corpus()
    _, summary = run(root, sem, **{**ON, "dedup.crop_copies.band": Sentinel("fit_from_audit")})
    assert [p.status for p in summary.phases] == ["done", "done", "not_run"]
    assert "dedup.crop_copies.band" in summary.phases[2].detail


def test_the_audit_export_carries_the_semantic_cosine_only_while_the_option_is_on(root: Path) -> None:
    _, sem, _ = crop_corpus()
    store, _ = run(root, sem, **ON)
    audit = read_audit(store, settings_of(root, **ON))
    assert "sem_cos" in audit.column_names and audit.column_names[-2:] == ["sem_cos", "via"]
    off_root = root / "off"
    off_root.mkdir()
    store_off, _ = run(off_root, None)
    assert "sem_cos" not in read_audit(store_off, settings_of(off_root)).column_names


def test_changing_only_the_band_recomputes_the_clusters_and_keeps_the_pairs(root: Path) -> None:
    items, sem, _ = crop_corpus()
    store = fresh_store(root)
    provider = MemoryInputs(make_raw(items, sem))
    run_dedup(store, settings_of(root, **ON), provider=provider)
    again = run_dedup(
        store,
        settings_of(root, **{**ON, "dedup.crop_copies.band": {**BAND, "semantic_cosine_min": 0.85}}),
        provider=MemoryInputs(make_raw(items, sem)),
    )
    assert [p.status for p in again.phases] == ["resumed", "resumed", "done"]


def test_a_crop_edge_bridges_clusters_through_the_same_union_find(root: Path) -> None:
    """Two crop pairs that share a member form one cluster of three (cap 10); the six fillers stay singletons."""
    b = basis()
    u, w = b[0], b[1]
    items: list[tuple[str, np.ndarray, np.ndarray | None, int]] = [
        ("sha256:x", code(300), unit(u), 1),
        ("sha256:y", code(301), tilted(u, w, 0.95), 1),
        ("sha256:z", code(302), tilted(u, -w, 0.95), 1),
        *[(f"sha256:f{k}", code(310 + k), unit(b[k]), 1) for k in range(2, 8)],  # fillers keep the mean small
    ]
    sem = {cid: unit(u) for cid, *_ in items[:3]}
    loose = {
        **ON,
        "dedup.near_dup.start.sscd_cosine_min": 0.3,
        "dedup.crop_copies.band": {**BAND, "sscd_cosine_min": 0.5},
    }
    store = fresh_store(root)
    run_dedup(store, settings_of(root, **loose), provider=MemoryInputs(make_raw(items, sem)))
    kinds = {r["kind"] for r in committed(store, CLUSTERS_STAGE, "all", "dup_edges.parquet")}
    sizes = {
        r["content_id"]: r["cluster_size"]
        for r in committed(store, CLUSTERS_STAGE, "all", "clusters.parquet")
    }
    assert kinds == {"crop"}
    assert sizes["sha256:x"] == sizes["sha256:y"] == sizes["sha256:z"] == 3
    assert all(sizes[f"sha256:f{k}"] == 1 for k in range(2, 8))


# ---- the pure rule ----------------------------------------------------------------------------------------------
@given(
    cos=st.lists(st.floats(-1, 1), min_size=1, max_size=40),
    sscd_min=st.floats(-0.99, 1),
    sem_min=st.floats(-1, 1),
    seed=st.integers(0, 2**16),
)
def test_a_crop_edge_needs_both_signals_never_overlaps_near_and_never_passes_on_nan(
    cos: list[float], sscd_min: float, sem_min: float, seed: int
) -> None:
    rng = np.random.default_rng(seed)
    c = np.array(cos, dtype=np.float32)
    c[rng.random(len(c)) < 0.1] = np.nan  # a side without a descriptor
    sem = np.where(rng.random(len(c)) < 0.2, np.nan, rng.uniform(-1, 1, len(c))).astype(np.float32)
    near = rng.random(len(c)) < 0.3
    got = crop_mask(c, sem, near, sscd_min, sem_min)
    assert not (got & near).any()
    assert (c[got] >= sscd_min).all() and (sem[got] >= sem_min).all()  # both signals pass
    assert not np.isnan(c[got]).any() and not np.isnan(sem[got]).any()
    only_one = ((c >= sscd_min) ^ (sem >= sem_min)) & ~near
    assert not (got & only_one).any()  # one signal alone is never an edge


def test_there_is_no_crop_edge_without_a_band_or_without_the_semantic_cosine() -> None:
    cos = np.array([0.9, 0.99], dtype=np.float32)
    sem = np.array([0.9, 0.9], dtype=np.float32)
    near = np.zeros(2, dtype=bool)
    assert crop_mask(cos, sem, near, 0.7, 0.8).all()
    assert not crop_mask(cos, None, near, 0.7, 0.8).any()
    assert not crop_mask(cos, sem, near, None, 0.8).any()
    assert not crop_mask(cos, sem, near, 0.7, None).any()


# ---- stage hashes -----------------------------------------------------------------------------------------------
def hashes(s: DedupSettings) -> dict[str, str]:
    return {
        "center": center_hash(s),
        "pairs_exact": pairs_hash(s, approximate=False),
        "pairs_ann": pairs_hash(s, approximate=True),
        "recall": recall_hash(s),
        "clusters": clusters_hash(s),
    }


def moved(root: Path, base: DedupSettings, **overrides: Any) -> set[str]:
    after = hashes(settings_of(root, **overrides))
    before = hashes(base)
    return {k for k in before if before[k] != after[k]}


def test_the_crop_entries_enter_the_hashes_only_while_the_option_is_on(root: Path) -> None:
    off = settings_of(root)
    # off: neither the switch's neighbours nor the band move a hash (the pins in test_crop_off_path_pins hold the values)
    assert (
        moved(root, off, **{"dedup.crop_copies.band": {"sscd_cosine_min": 0.9, "semantic_cosine_min": 0.1}})
        == set()
    )
    # turning it on moves exactly the pairs hashes (+ recall, which follows pairs) and the clusters hash
    assert moved(root, off, **ON) == {"pairs_exact", "pairs_ann", "recall", "clusters"}


def test_the_band_moves_only_the_clusters_hash_and_the_semantic_model_only_the_pairs_hashes(
    root: Path,
) -> None:
    on = settings_of(root, **ON)
    assert moved(root, on, **{**ON, "dedup.crop_copies.band": {**BAND, "sscd_cosine_min": 0.75}}) == {
        "clusters"
    }
    assert moved(root, on, **{**ON, "dedup.crop_copies.band": {**BAND, "semantic_cosine_min": 0.85}}) == {
        "clusters"
    }


def test_a_changed_semantic_model_changes_the_pairs_hash_when_on_and_not_when_off(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.dedup import stagehash

    on = settings_of(root, **ON)
    off = settings_of(root)
    before_on, before_off = pairs_hash(on, approximate=False), pairs_hash(off, approximate=False)
    assert on.semantic is not None and off.semantic is None
    changed = type(on.semantic)(**{**_fields(on.semantic), "revision": "rev-other"})
    on2 = _replace(on, semantic=changed)
    assert pairs_hash(on2, approximate=False) != before_on
    assert clusters_hash(on2) == clusters_hash(on)  # the clusters hash reads the band, not the model
    assert pairs_hash(off, approximate=False) == before_off
    assert CROP_RULE in stagehash.canonical({"rule": CROP_RULE}).decode()


def _fields(obj: Any) -> dict[str, Any]:
    import dataclasses

    return {f.name: getattr(obj, f.name) for f in dataclasses.fields(obj)}


def _replace(s: DedupSettings, **changes: Any) -> DedupSettings:
    import dataclasses

    return dataclasses.replace(s, **changes)


# ---- settings: override and refusal -----------------------------------------------------------------------------
def test_the_option_defaults_to_the_values_the_profile_gives_and_loads_the_override(root: Path) -> None:
    off, on = settings_of(root), settings_of(root, **ON)
    assert off.crop_enabled is False and off.semantic is None
    assert on.crop_enabled is True and on.semantic is not None
    assert (on.crop_sscd_cosine_min, on.crop_semantic_cosine_min) == (0.7, 0.8)


def test_a_sentinel_band_is_none_and_listed_as_unfitted_only_while_on(root: Path) -> None:
    values = dd_values(root)
    values["dedup"]["crop_copies"]["band"] = Sentinel("fit_from_audit")
    off = DedupSettings.from_values(values)
    assert off.crop_sscd_cosine_min is None and "dedup.crop_copies.band" not in off.unfitted()
    values["dedup"]["crop_copies"]["enabled"] = True
    on = DedupSettings.from_values(values)
    assert on.unfitted() == ["dedup.crop_copies.band"]


@pytest.mark.parametrize(
    ("path", "value", "match"),
    [
        ("dedup.crop_copies.enabled", "yes", "true or false"),
        ("dedup.crop_copies.enabled", 1, "true or false"),
        (
            "dedup.crop_copies.band",
            {"sscd_cosine_min": 0.5, "semantic_cosine_min": 0.8},
            "below the search envelope",
        ),
        ("dedup.crop_copies.band", {"sscd_cosine_min": 0.96, "semantic_cosine_min": 0.8}, "tighter than"),
        ("dedup.crop_copies.band", {"sscd_cosine_min": -1, "semantic_cosine_min": 0.8}, "\\(-1, 1\\]"),
        ("dedup.crop_copies.band", {"sscd_cosine_min": 0.9, "semantic_cosine_min": 1.5}, "\\[-1, 1\\]"),
        ("dedup.crop_copies.band", {"sscd_cosine_min": 0.9}, "exactly"),
        ("dedup.crop_copies.band", {"sscd_cosine_min": 0.9, "semantic_cosine_min": 0.8, "x": 1}, "exactly"),
        ("dedup.crop_copies.band", "design_required", "band"),
    ],
)
def test_a_bad_crop_value_is_refused_with_its_key(root: Path, path: str, value: Any, match: str) -> None:
    values = dd_values(root)
    values["dedup"]["near_dup"]["start"]["sscd_cosine_min"] = 0.6
    cur: Any = values
    parts = path.split(".")
    for part in parts[:-1]:
        cur = cur[part]
    cur[parts[-1]] = Sentinel("design_required") if value == "design_required" else value
    with pytest.raises(DedupConfigError, match=match):
        DedupSettings.from_values(values)


def test_a_missing_crop_block_is_refused(root: Path) -> None:
    values = dd_values(root)
    del values["dedup"]["crop_copies"]
    with pytest.raises(DedupConfigError, match="crop_copies"):
        DedupSettings.from_values(values)
    values = dd_values(root)
    del values["dedup"]["crop_copies"]["enabled"]
    with pytest.raises(DedupConfigError, match="enabled"):
        DedupSettings.from_values(values)


def test_the_dimension_constant_of_the_helpers_is_what_the_semantic_double_uses() -> None:
    assert DIM == 8
