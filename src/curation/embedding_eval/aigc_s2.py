"""Read fresh S2 results with S0 identities; a resume under another run ID is refused.

Never read A4 arm snapshots.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pyarrow as pa

from curation.gpu_pass import plan_jobs, read_tables
from curation.timing import read_evidence


def duplicate_deviations(items: list[tuple[str, list[float]]]) -> list[dict[str, Any]]:
    """Compare every duplicate to the first vector in caller-defined order."""
    groups: dict[str, list[list[float]]] = {}
    for cid, values in items:
        groups.setdefault(cid, []).append(values)
    result = []
    for cid, vectors in sorted(groups.items()):
        if len(vectors) < 2:
            continue
        reference = np.asarray(vectors[0], dtype=np.float64)
        cosines: list[float] = []
        differences = []
        for values in vectors[1:]:
            vector = np.asarray(values, dtype=np.float64)
            if vector.shape != reference.shape or not np.isfinite(vector).all():
                raise ValueError("invalid duplicate vector")
            denom = float(np.linalg.norm(reference) * np.linalg.norm(vector))
            if denom:
                cosines.append(float(np.dot(reference, vector) / denom))
            differences.append(float(np.max(np.abs(reference - vector))))
        result.append(
            {
                "content_id": cid,
                "count": len(vectors),
                "min_cosine": min(cosines) if len(cosines) == len(vectors) - 1 else None,
                "max_absolute_difference": max(differences),
            }
        )
    return result


def require_fresh_s2(store: Any, settings: Any, sources: list[str], run_id: str) -> None:
    """Require each current S2 attempt under this run ID; resuming under another ID is refused."""
    if not run_id or not sources or len(set(sources)) != len(sources):
        raise ValueError("fresh S2 run ID and distinct sources are required")
    expected = set()
    for job in plan_jobs(store, settings, sources):
        state = store.read_state("gpu_pass", job.shard_id)
        if state is None:
            raise ValueError(f"fresh S2 state missing for shard {job.shard_id}")
        expected.add((job.shard_id, state.attempt_id))
    evidence, unreadable = read_evidence(store, run_id, stages=("gpu_pass",))
    if unreadable:
        raise ValueError("fresh S2 timing evidence is unreadable")
    found = {
        (row["shard_id"], row["attempt_id"])
        for row in evidence.to_pylist()
        if row["stage"] == "gpu_pass" and row["timing"] == "recorded"
    }
    if not expected or not expected.issubset(found):
        raise ValueError("fresh S2 timing evidence does not bind every shard to this run")


def collect_s2_vectors(store: Any, settings: Any, source_id: str, expected_model: str) -> pa.Table:
    """Join current S0 paths to S2 vectors by the hash S0 computed from decoded bytes.

    The caller must use a newly populated isolated store; these readers establish freshness within that store, not
    whether its shards were produced by a particular run. `read_tables` checks current S2 shard and decode bindings.
    """
    if not source_id or not expected_model:
        raise ValueError("source and model identity are required")
    rows = []
    missing: list[str] = []
    seen: set[str] = set()
    for job, table in read_tables(store, settings, source_id, "embedding.parquet"):
        vectors: dict[str, list[float]] = {}
        for row in table.select(["content_id", "model_id", "vector"]).to_pylist():
            cid, model, vector = row["content_id"], row["model_id"], row["vector"]
            if model != expected_model:
                raise ValueError("S2 model identity mismatch")
            if (
                not isinstance(cid, str)
                or not cid.startswith("sha256:")
                or len(cid) != 71
                or any(ch not in "0123456789abcdef" for ch in cid[7:])
            ):
                raise ValueError("invalid S2 content identity")
            if not isinstance(vector, list) or not vector or not np.isfinite(vector).all():
                raise ValueError("invalid S2 vector")
            if cid in vectors:
                raise ValueError("duplicate S2 content identity within shard")
            vectors[cid] = vector
        state = store.read_state("decode", job.shard_id)
        if state is None or state.attempt_id != job.decode_attempt_id:
            raise ValueError("decode shard changed during S2 collection")
        key = next(f.key for f in state.files if f.key.rpartition("/")[2] == "files.parquet")
        for row in store.read_table(state, key).to_pylist():
            path, cid = row["relative_path"], row["content_id"]
            if row["status"] == "non_image":
                continue
            if path in seen:
                raise ValueError("duplicate source path")
            seen.add(path)
            if row["status"] != "ok" or cid not in vectors:
                missing.append(path)
                continue
            rows.append(
                {
                    "source_id": source_id,
                    "relative_path": path,
                    "content_id": cid,
                    "model_id": expected_model,
                    "vector": vectors[cid],
                }
            )
    if missing:
        raise ValueError(f"images missing usable S2 vectors: {missing}")
    if not rows:
        raise ValueError("source has no embedded images")
    return pa.Table.from_pylist(rows)
