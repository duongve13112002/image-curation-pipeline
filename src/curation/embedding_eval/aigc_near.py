"""Group pilot inputs using the production S4 candidate and near-edge definitions."""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import yaml

from curation.dedup.centering import corpus_mean
from curation.dedup.clusters import signal_masks
from curation.dedup.corpus import OK, Corpus, StorageInputs
from curation.dedup.mih import MultiIndexHash
from curation.dedup.pairs import compute_block
from curation.dedup.search import make_searcher
from curation.dedup.settings import DedupSettings
from curation.dedup.unionfind import UnionFind
from curation.gpu_pass import read_tables
from curation.gpu_pass.tables import DESCRIPTOR_FILE
from curation.profile import thaw

from .aigc_s2 import duplicate_deviations


def fitted_cuts(root: Path, path: str) -> tuple[int, float, dict[str, Any]]:
    """Read the named fitted overlay and bind its bytes to the report."""
    base = root.resolve(strict=True)
    requested = Path(path)
    if requested.is_absolute() or ".." in requested.parts:
        raise ValueError("fitted cuts profile must be project-relative")
    source = (base / requested).resolve(strict=True)
    if not source.is_relative_to(base):
        raise ValueError("fitted cuts profile escapes project root")
    raw = source.read_bytes()
    data = yaml.safe_load(raw)
    try:
        near = data["dedup"]["near_dup"]
        phash, cosine = near["phash_hamming_max"], near["sscd_cosine_min"]
        fitted = data["fitted"]["keys"]
        origin = data["fitted"]["origin"]
    except (KeyError, TypeError) as exc:
        raise ValueError("fitted cuts profile lacks dedup evidence") from exc
    keys = {"dedup.near_dup.phash_hamming_max", "dedup.near_dup.sscd_cosine_min"}
    if origin != "dev" or not isinstance(fitted, list) or not keys.issubset(fitted):
        raise ValueError("fitted cuts profile does not declare both fitted keys")
    if (
        type(phash) is not int
        or phash < 0
        or isinstance(cosine, bool)
        or not isinstance(cosine, (int, float))
        or not math.isfinite(cosine)
        or not -1 <= cosine <= 1
    ):
        raise ValueError("invalid fitted near-duplicate cuts")
    return (
        phash,
        float(cosine),
        {
            "label": "dev-fitted near-duplicate cuts",
            "source": path,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "phash_hamming_max": phash,
            "sscd_cosine_min": cosine,
        },
    )


def merge_groups(
    store: Any,
    pipeline: Any,
    search_profile: Any,
    manifest: pa.Table,
    features: pa.Table,
    phash_cut: int,
    cosine_cut: float,
) -> tuple[pa.Table, dict[str, Any]]:
    """Union existing groups and S4 near edges; refuse incomplete or saturated evidence."""
    values = thaw(pipeline.values)
    values["dedup"]["candidate_search"] = thaw(search_profile.values["dedup"]["candidate_search"])
    settings = replace(DedupSettings.from_values(values), crop_enabled=False, semantic=None)
    if phash_cut > settings.start_phash_hamming_max or cosine_cut < settings.start_sscd_cosine_min:
        raise ValueError("fitted cuts exceed candidate search envelope")
    corpus = Corpus(StorageInputs(store, settings).load(int(settings.max_resident_gb * 2**30)))
    descriptor_counts: Counter[str] = Counter()
    for source in settings.source_ids:
        for _, table in read_tables(store, settings.gpu_pass, source, DESCRIPTOR_FILE):
            descriptor_counts.update(table["content_id"].to_pylist())
    descriptor_rows = []
    for source in settings.source_ids:
        for _, table in read_tables(store, settings.gpu_pass, source, DESCRIPTOR_FILE):
            for row in table.to_pylist():
                if descriptor_counts[row["content_id"]] > 1:
                    descriptor_rows.append((row["content_id"], row["vector"]))
    node_of = {cid: i for i, cid in enumerate(corpus.content_ids)}
    paths = {(r["source_id"], r["relative_path"]): r["content_id"] for r in features.to_pylist()}
    rows = manifest.to_pylist()
    missing = sum(1 for row in rows if paths.get((row["source_id"], row["relative_path"])) not in node_of)
    if missing:
        raise ValueError(f"{missing} pilot rows lack S0 pHash or S2 content")
    nodes = np.asarray(
        [node_of[paths[(row["source_id"], row["relative_path"])]] for row in rows], dtype=np.int64
    )
    unavailable = int(np.count_nonzero(corpus.status[nodes] != OK))
    if unavailable:
        raise ValueError(f"{unavailable} pilot rows lack a usable S2 copy descriptor")
    corpus.apply_mean(corpus_mean(corpus.vectors, settings.block_rows), settings.block_rows)
    unavailable = int(np.count_nonzero(corpus.status[nodes] != OK))
    if unavailable:
        raise ValueError(f"{unavailable} pilot rows lack a usable S2 copy descriptor")
    uf = UnionFind(corpus.n)
    first: dict[str, int] = {}
    for row, node in zip(rows, nodes, strict=True):
        group = row["group"]
        if group in first:
            uf.union_batch(np.array([first[group]], dtype=np.int64), np.array([node], dtype=np.int64))
        else:
            first[group] = int(node)
    index = make_searcher(corpus, corpus.ok_nodes, settings)
    mih = MultiIndexHash(corpus.phash, settings.hash_chunks)
    saturated = 0
    edges = 0
    for lo in range(0, corpus.n, settings.block_rows):
        block = compute_block(
            corpus,
            np.arange(lo, min(lo + settings.block_rows, corpus.n), dtype=np.int64),
            mih,
            index,
            settings,
        )
        saturated += block.meta["saturated"] + block.meta["hash_saturated"]
        hash_ok, desc_ok = signal_masks(block.phash_dist, block.cos, phash_cut, cosine_cut)
        near = hash_ok & desc_ok
        uf.union_batch(block.a[near], block.b[near])
        edges += int(near.sum())
    if saturated:
        raise ValueError(f"candidate search saturated for {saturated} queries; split refused")
    labels = uf.labels()
    members: dict[int, str] = {}
    for node in nodes:
        label = int(labels[node])
        cid = corpus.content_ids[node]
        members[label] = min(members.get(label, cid), cid)
    for row, node in zip(rows, nodes, strict=True):
        row["group"] = members[int(labels[node])]
    return pa.Table.from_pylist(rows, schema=manifest.schema), {
        "near_edges": edges,
        "missing_descriptors": unavailable,
        "saturated_queries": saturated,
        "descriptor_duplicates": {
            "ordering": "configured source order, decode shard listing order, table row order",
            "comparison": "each later vector against the first representative",
            "identities": duplicate_deviations(descriptor_rows),
        },
    }
