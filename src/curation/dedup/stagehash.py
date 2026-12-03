"""Stage hashes of S4 (docs/execution.md#stage-hash): `hash(values of the keys the phase reads, model identity, library
versions, code version)`. A changed descriptor model, hash width, envelope, engine choice or threshold changes exactly
the phases that read it; block size, devices, workers and budgets are not results and stay out (a block's size is in
its input digest instead, because it changes which rows the shard holds)."""

from __future__ import annotations

import hashlib
import json
from importlib import import_module, metadata
from typing import Any

from .settings import DedupSettings

CODE_VERSION = "dedup.v2"  # bump when a table layout, an edge rule or the guard changes: it enters every hash
# artifact-bound: the revision of the crop-copy rule (T-CROP, decision 213). It enters a hash only while the option is on,
# so every hash of the default-off path is what it was before the option existed (a shared CODE_VERSION bump would stale
# every committed S4 state of every run); advance it when the crop edge rule or its pairs column changes.
CROP_RULE = "dedup.crop.v1"


def faiss_version() -> str:
    """The version of the `faiss` that is imported (`faiss.__version__`, a str in 1.16.0), else of the installed
    distribution under any of its names (`faiss-cpu`, `faiss-gpu`, `faiss`: conda and wheels differ), else `absent`."""
    try:
        version: object = getattr(import_module("faiss"), "__version__", None)
    except ImportError:
        version = None
    if isinstance(version, str) and version:
        return version
    for dist in ("faiss-cpu", "faiss-gpu", "faiss"):
        try:
            return metadata.version(dist)
        except metadata.PackageNotFoundError:
            continue
    return "absent"


def library_versions(*names: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for name in sorted(set(names)):
        if name == "faiss":
            out[name] = faiss_version()
            continue
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = "absent"
    return out


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _hash(stage: str, keys: dict[str, Any], libraries: dict[str, str]) -> str:
    body = canonical({"stage": stage, "keys": keys, "libraries": libraries, "code_version": CODE_VERSION})
    return "sha256:" + hashlib.sha256(body).hexdigest()


def _descriptor(s: DedupSettings) -> dict[str, Any]:
    return {
        "model_ref": s.descriptor.model_ref,
        "identity": s.descriptor.identity(),
        "phash_bits": s.phash_bits,
    }


def center_hash(s: DedupSettings) -> str:
    return _hash("dedup_center", _descriptor(s), library_versions("numpy", "pyarrow"))


def _crop_pairs(s: DedupSettings) -> dict[str, Any]:
    """What the pairs phase adds while `dedup.crop_copies.enabled`: it stores the semantic cosine of every pair, so the
    main-embedding model decides the stored values. The band is not here: it is a threshold of the clusters phase."""
    assert s.semantic is not None  # DedupSettings.from_values sets it whenever the option is on
    return {"rule": CROP_RULE, "model_ref": s.semantic.model_ref, "identity": s.semantic.identity()}


def pairs_hash(s: DedupSettings, *, approximate: bool) -> str:
    """`approximate`: the corpus is at or above `exact_below_occurrences`, so the index engine and its parameters
    decide which pairs exist; below it the engine is exact and those keys cannot change a result."""
    keys: dict[str, Any] = {
        **_descriptor(s),
        "start_phash_hamming_max": s.start_phash_hamming_max,
        "start_sscd_cosine_min": s.start_sscd_cosine_min,
        "k": s.k,
        "hash_k": s.hash_k,
        "hash_tie_rule": "relative_path.v1",  # artifact-bound: capped Hamming tie rule
        "engine": {
            "method": s.method,
            "factory": s.index_factory,
            "nprobe": s.nprobe,
            "train_rows": s.train_rows,
        }
        if approximate
        else "exact",
    }
    if s.crop_enabled:
        keys["crop"] = _crop_pairs(s)
    if not approximate:
        keys["tie_rule"] = "relative_path.v1"  # artifact-bound: exact-neighbor tie rule
    libs = ("numpy", "pyarrow", "faiss") if approximate else ("numpy", "pyarrow")
    return _hash("dedup_pairs", keys, library_versions(*libs))


def recall_hash(s: DedupSettings) -> str:
    keys = {
        "pairs": pairs_hash(s, approximate=True),
        "queries": s.recall_queries,
        "seed": s.recall_seed,
        "exact_tie_rule": "relative_path.v1",  # artifact-bound: exact recall reference tie rule
    }
    return _hash("dedup_recall", keys, library_versions("numpy", "pyarrow"))


def clusters_hash(s: DedupSettings) -> str:
    keys: dict[str, Any] = {
        "guard_rule": "medoid_relative_path.v1",  # artifact-bound: deterministic medoid tie rule
        "phash_hamming_max": s.phash_hamming_max,
        "sscd_cosine_min": s.sscd_cosine_min,
        "max_cluster_size": s.max_cluster_size,
        "medoid_cosine_min": s.medoid_cosine_min,
    }
    if s.crop_enabled:  # only while on: the off hash is the pre-T-CROP one
        keys["crop"] = {
            "rule": CROP_RULE,
            "sscd_cosine_min": s.crop_sscd_cosine_min,
            "semantic_cosine_min": s.crop_semantic_cosine_min,
        }
    return _hash("dedup_clusters", keys, library_versions("numpy", "pyarrow"))
