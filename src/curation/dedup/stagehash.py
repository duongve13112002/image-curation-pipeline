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


def pairs_hash(s: DedupSettings, *, approximate: bool) -> str:
    """`approximate`: the corpus is at or above `exact_below_occurrences`, so the index engine and its parameters
    decide which pairs exist; below it the engine is exact and those keys cannot change a result."""
    keys: dict[str, Any] = {
        **_descriptor(s),
        "start_phash_hamming_max": s.start_phash_hamming_max,
        "start_sscd_cosine_min": s.start_sscd_cosine_min,
        "k": s.k,
        "hash_k": s.hash_k,
        "engine": {
            "method": s.method,
            "factory": s.index_factory,
            "nprobe": s.nprobe,
            "train_rows": s.train_rows,
        }
        if approximate
        else "exact",
    }
    libs = ("numpy", "pyarrow", "faiss") if approximate else ("numpy", "pyarrow")
    return _hash("dedup_pairs", keys, library_versions(*libs))


def recall_hash(s: DedupSettings) -> str:
    keys = {"pairs": pairs_hash(s, approximate=True), "queries": s.recall_queries, "seed": s.recall_seed}
    return _hash("dedup_recall", keys, library_versions("numpy", "pyarrow"))


def clusters_hash(s: DedupSettings) -> str:
    keys = {
        "phash_hamming_max": s.phash_hamming_max,
        "sscd_cosine_min": s.sscd_cosine_min,
        "max_cluster_size": s.max_cluster_size,
        "medoid_cosine_min": s.medoid_cosine_min,
    }
    return _hash("dedup_clusters", keys, library_versions("numpy", "pyarrow"))
