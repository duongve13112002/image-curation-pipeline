"""Settings of S4: every key has a non-default override that reaches the settings and a refusal; the fitted values may
be a `fit_from_*` sentinel (then `None`), nothing else may be; the stage hashes move with exactly the keys they read.

(Named `test_dedup_settings` because `tests/stages/test_settings.py` exists and mypy refuses two modules of one name.)"""

from __future__ import annotations

from importlib import metadata
from pathlib import Path
from typing import Any

import pytest

from curation.dedup import DedupConfigError, DedupSettings, stagehash
from curation.dedup.stagehash import (
    center_hash,
    clusters_hash,
    faiss_version,
    library_versions,
    pairs_hash,
    recall_hash,
)
from curation.profile.sentinels import Sentinel
from dd_helpers import dd_values, minus, settings_of

OVERRIDES: list[tuple[str, Any, str, Any]] = [
    ("dedup.candidate_search.compute", "gpu", "compute", "gpu"),
    ("dedup.candidate_search.k", 9, "k", 9),
    ("dedup.candidate_search.hash_k", 7, "hash_k", 7),
    ("dedup.candidate_search.exact_below_occurrences", 7, "exact_below_occurrences", 7),
    ("dedup.candidate_search.block_rows", 3, "block_rows", 3),
    ("dedup.candidate_search.hash_chunks", 12, "hash_chunks", 12),
    ("dedup.candidate_search.index.factory", "IVF8,Flat", "index_factory", "IVF8,Flat"),
    ("dedup.candidate_search.index.nprobe", 2, "nprobe", 2),
    ("dedup.candidate_search.index.train_rows", 77, "train_rows", 77),
    ("dedup.candidate_search.recall_probe.queries", 0, "recall_queries", 0),
    ("dedup.candidate_search.recall_probe.seed", 42, "recall_seed", 42),
    ("dedup.candidate_search.max_resident_gb", 2.5, "max_resident_gb", 2.5),
    ("dedup.near_dup.start.phash_hamming_max", 10, "start_phash_hamming_max", 10),
    ("dedup.near_dup.start.sscd_cosine_min", 0.7, "start_sscd_cosine_min", 0.7),
    ("dedup.near_dup.phash_hamming_max", 3, "phash_hamming_max", 3),
    ("dedup.near_dup.sscd_cosine_min", 0.97, "sscd_cosine_min", 0.97),
    ("dedup.max_cluster_size", 5, "max_cluster_size", 5),
    ("dedup.medoid_cosine_min", 0.6, "medoid_cosine_min", 0.6),
    ("runtime.cpu_workers", 3, "workers", 3),
    ("runtime.retry_limit", 4, "retry_limit", 4),
]


@pytest.mark.parametrize(("path", "value", "attr", "expected"), OVERRIDES, ids=[o[0] for o in OVERRIDES])
def test_a_non_default_value_reaches_the_settings(
    root: Path, path: str, value: Any, attr: str, expected: Any
) -> None:
    assert getattr(settings_of(root, **{path: value}), attr) == expected


REFUSALS: list[tuple[str, Any, str]] = [
    ("dedup.candidate_search.method", "annoy", "dedup.candidate_search.method"),
    ("dedup.candidate_search.compute", "tpu", "dedup.candidate_search.compute"),
    ("dedup.candidate_search.k", 0, "dedup.candidate_search.k"),
    ("dedup.candidate_search.k", True, "dedup.candidate_search.k"),
    ("dedup.candidate_search.hash_k", 0, "dedup.candidate_search.hash_k"),
    ("dedup.candidate_search.hash_k", True, "dedup.candidate_search.hash_k"),
    ("dedup.candidate_search.exact_below_occurrences", -1, "exact_below_occurrences"),
    ("dedup.candidate_search.block_rows", 0, "block_rows"),
    ("dedup.candidate_search.hash_chunks", 0, "hash_chunks"),
    ("dedup.candidate_search.hash_chunks", 145, "hash_chunks"),
    ("dedup.candidate_search.index.factory", "  ", "index.factory"),
    ("dedup.candidate_search.index.nprobe", 0, "index.nprobe"),
    ("dedup.candidate_search.index.train_rows", 0, "index.train_rows"),
    ("dedup.candidate_search.recall_probe.queries", -1, "recall_probe.queries"),
    ("dedup.candidate_search.recall_probe.seed", 1.5, "recall_probe.seed"),
    ("dedup.candidate_search.max_resident_gb", 0, "max_resident_gb"),
    ("dedup.near_dup.start.phash_hamming_max", 200, "start.phash_hamming_max"),
    ("dedup.near_dup.start.sscd_cosine_min", 1.5, "start.sscd_cosine_min"),
    ("dedup.near_dup.phash_hamming_max", 9, "above the search envelope"),
    ("dedup.near_dup.sscd_cosine_min", 0.5, "below the search envelope"),
    ("dedup.max_cluster_size", 1, "max_cluster_size"),
    ("dedup.medoid_cosine_min", 2.0, "medoid_cosine_min"),
    ("runtime.cpu_workers", 0, "cpu_workers"),
    ("runtime.retry_limit", -1, "retry_limit"),
]


@pytest.mark.parametrize(("path", "value", "needle"), REFUSALS, ids=[f"{r[0]}={r[1]!r}" for r in REFUSALS])
def test_a_bad_value_is_refused_naming_the_key(root: Path, path: str, value: Any, needle: str) -> None:
    with pytest.raises(DedupConfigError, match=needle):
        settings_of(root, **{path: value})


@pytest.mark.parametrize(
    "path",
    [
        "dedup.candidate_search.method",
        "dedup.candidate_search.compute",
        "dedup.candidate_search.k",
        "dedup.candidate_search.hash_k",
        "dedup.candidate_search.exact_below_occurrences",
        "dedup.candidate_search.block_rows",
        "dedup.candidate_search.hash_chunks",
        "dedup.candidate_search.index.factory",
        "dedup.candidate_search.index.nprobe",
        "dedup.candidate_search.index.train_rows",
        "dedup.candidate_search.recall_probe.queries",
        "dedup.candidate_search.recall_probe.seed",
        "dedup.candidate_search.max_resident_gb",
        "dedup.near_dup.start.phash_hamming_max",
        "dedup.near_dup.start.sscd_cosine_min",
        "dedup.near_dup.phash_hamming_max",
        "dedup.near_dup.sscd_cosine_min",
        "dedup.max_cluster_size",
        "dedup.medoid_cosine_min",
        "features.phash_bits",
        "runtime.cpu_workers",
        "runtime.retry_limit",
    ],
)
def test_a_missing_key_is_refused_never_defaulted(root: Path, path: str) -> None:
    with pytest.raises(DedupConfigError, match="missing"):
        DedupSettings.from_values(minus(dd_values(root), path))


@pytest.mark.parametrize(
    "path",
    [
        "dedup.candidate_search.k",
        "dedup.candidate_search.hash_k",
        "dedup.candidate_search.block_rows",
        "dedup.candidate_search.hash_chunks",
        "dedup.candidate_search.index.nprobe",
        "dedup.candidate_search.max_resident_gb",
        "dedup.near_dup.start.sscd_cosine_min",
    ],
)
def test_a_sentinel_is_refused_where_no_experiment_fits_the_value_inside_this_stage(
    root: Path, path: str
) -> None:
    values = dd_values(root)
    cur: Any = values
    parts = path.split(".")
    for part in parts[:-1]:
        cur = cur[part]
    cur[parts[-1]] = Sentinel("fit_from_bench")
    with pytest.raises(DedupConfigError, match="sentinel"):
        DedupSettings.from_values(values)


def test_the_fitted_values_accept_a_fit_sentinel_only(root: Path) -> None:
    values = dd_values(root)
    for key in ("phash_hamming_max", "sscd_cosine_min"):
        values["dedup"]["near_dup"][key] = Sentinel("fit_from_audit")
    values["dedup"]["max_cluster_size"] = Sentinel("fit_from_audit")
    values["dedup"]["medoid_cosine_min"] = Sentinel("fit_from_audit")
    s = DedupSettings.from_values(values)
    assert s.unfitted() == [
        "dedup.near_dup.phash_hamming_max",
        "dedup.near_dup.sscd_cosine_min",
        "dedup.max_cluster_size",
        "dedup.medoid_cosine_min",
    ]
    values["dedup"]["max_cluster_size"] = Sentinel("design_required")
    with pytest.raises(DedupConfigError, match="sentinel"):
        DedupSettings.from_values(values)


def test_the_descriptor_model_must_be_a_descriptor_slot(root: Path) -> None:
    values = dd_values(root)
    values["embedding"]["copy_descriptor"]["model"] = "siglip2-so400m"
    with pytest.raises(
        DedupConfigError, match="needs 'torchscript_descriptor'"
    ):  # refused by the S2 settings
        DedupSettings.from_values(values)


# ---- stage hashes ------------------------------------------------------------------------------------------------
PHASES = ("center", "pairs_exact", "pairs_ann", "recall", "clusters")


def only(*names: str) -> dict[str, bool]:
    return {n: n in names for n in PHASES}


def test_each_hash_moves_with_the_keys_its_phase_reads_and_with_no_others(root: Path) -> None:
    base = settings_of(root)

    def moved(path: str, value: Any) -> dict[str, bool]:
        s = settings_of(root, **{path: value})
        return {
            "center": center_hash(s) != center_hash(base),
            "pairs_exact": pairs_hash(s, approximate=False) != pairs_hash(base, approximate=False),
            "pairs_ann": pairs_hash(s, approximate=True) != pairs_hash(base, approximate=True),
            "recall": recall_hash(s) != recall_hash(base),
            "clusters": clusters_hash(s) != clusters_hash(base),
        }

    # the descriptor identity and the hash width are read by the first three phases (the clusters hash follows through
    # the attempt ids of its input digest, not through its own keys)
    assert moved("models.sscd-disc-mixup.revision", "rev-b") == only(
        "center", "pairs_exact", "pairs_ann", "recall"
    )
    assert moved("features.phash_bits", 160) == only("center", "pairs_exact", "pairs_ann", "recall")
    assert moved("dedup.near_dup.start.phash_hamming_max", 10) == only("pairs_exact", "pairs_ann", "recall")
    assert moved("dedup.near_dup.start.sscd_cosine_min", 0.7) == only("pairs_exact", "pairs_ann", "recall")
    assert moved("dedup.candidate_search.k", 9) == only("pairs_exact", "pairs_ann", "recall")
    assert moved("dedup.candidate_search.hash_k", 7) == only("pairs_exact", "pairs_ann", "recall")
    assert moved("dedup.candidate_search.index.nprobe", 2) == only("pairs_ann", "recall")
    assert moved("dedup.candidate_search.index.factory", "IVF8,Flat") == only("pairs_ann", "recall")
    assert moved("dedup.candidate_search.index.train_rows", 77) == only("pairs_ann", "recall")
    assert moved("dedup.candidate_search.recall_probe.queries", 9) == only("recall")
    assert moved("dedup.candidate_search.recall_probe.seed", 9) == only("recall")
    assert moved("dedup.near_dup.phash_hamming_max", 3) == only("clusters")
    assert moved("dedup.near_dup.sscd_cosine_min", 0.97) == only("clusters")
    assert moved("dedup.max_cluster_size", 5) == only("clusters")
    assert moved("dedup.medoid_cosine_min", 0.6) == only("clusters")
    # results do not depend on how the work is cut or where it runs
    for path, value in (
        ("dedup.candidate_search.block_rows", 3),
        ("dedup.candidate_search.hash_chunks", 12),
        ("dedup.candidate_search.compute", "gpu"),
        ("dedup.candidate_search.max_resident_gb", 2.5),
        ("runtime.cpu_workers", 3),
        ("runtime.retry_limit", 4),
    ):
        assert moved(path, value) == only(), path


def test_the_faiss_version_is_read_from_the_imported_module() -> None:
    faiss = pytest.importorskip("faiss")
    assert faiss_version() == faiss.__version__
    assert library_versions("faiss") == {"faiss": faiss.__version__}


def test_the_faiss_version_falls_back_to_the_distribution_under_any_of_its_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_module(name: str) -> Any:
        raise ImportError(name)

    monkeypatch.setattr(stagehash, "import_module", no_module)
    installed: dict[str, str] = {}

    def version(name: str) -> str:
        if name not in installed:
            raise metadata.PackageNotFoundError(name)
        return installed[name]

    monkeypatch.setattr(
        metadata, "version", version
    )  # the module the stage hash looks the distributions up in
    assert faiss_version() == "absent"  # neither importable nor installed: recorded, never a silent default
    installed["faiss"] = "9.9.9"  # a conda build names the distribution `faiss`
    assert faiss_version() == "9.9.9"
    installed["faiss-gpu"] = "8.8.8"
    assert faiss_version() == "8.8.8"
    installed["faiss-cpu"] = "7.7.7"
    assert faiss_version() == "7.7.7"


def test_the_pairs_hash_follows_the_faiss_version_only_for_an_approximate_run(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = settings_of(root)
    exact, approximate = pairs_hash(s, approximate=False), pairs_hash(s, approximate=True)
    monkeypatch.setattr(stagehash, "faiss_version", lambda: "0.0.1")
    assert pairs_hash(s, approximate=False) == exact
    assert pairs_hash(s, approximate=True) != approximate
