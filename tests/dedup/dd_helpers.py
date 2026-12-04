"""Helpers of the S4 tests: explicit profile values, a synthetic corpus with known duplicate groups, and a labelled
in-memory input provider (TEST DOUBLE of `StorageInputs`: it feeds the phases arrays instead of reading S1/S2 tables).
Every value is a test value, not a recommendation."""

from __future__ import annotations

import copy
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from curation.dedup import DedupSettings, RawInputs
from curation.dedup.centering import F16
from curation.storage import Storage
from gp_helpers import SSCD_DIM, gp_values
from stage_helpers import open_store

DIM = SSCD_DIM  # 8: the width of the descriptor double
CODE_BYTES = 18


def dd_values(root: Path, **overrides: Any) -> dict[str, Any]:
    """Every block `DedupSettings.from_values` reads (the GPU-pass blocks come from `gp_values`)."""
    values = gp_values(root)
    values["runtime"]["cpu_workers"] = 2
    values["features"] = {"phash_bits": 144}
    values["dedup"] = {
        "candidate_search": {
            "vram_reservation_gb": 1.0,
            "method": "faiss",
            "compute": "cpu",
            "k": 4,
            "hash_k": 4,
            "exact_below_occurrences": 1000,
            "block_rows": 4,
            "hash_chunks": 8,
            "index": {
                "factory": "IVF4,Flat",
                "nprobe": 4,
                "train_rows": 50,
                "gpu_layout": "replicate",
                "gpu_scratch_gb": 0.01,
            },
            "recall_probe": {"queries": 5, "seed": 1},
            "max_resident_gb": 1.0,
        },
        "near_dup": {
            "phash_hamming_max": 4,
            "sscd_cosine_min": 0.95,
            "start": {"phash_hamming_max": 8, "sscd_cosine_min": 0.8},
        },
        # the profile shape (S5 reads it, S4 does not): a band of the two signals and the action of the flag
        "possible_dup_band": {"phash_hamming_max": 8, "sscd_cosine_min": 0.8},
        "possible_dup_action": "flag",
        # T-CROP: off, with a real band (inside the test envelope 0.8 and under near_dup 0.95)
        "crop_copies": {"enabled": False, "band": {"sscd_cosine_min": 0.85, "semantic_cosine_min": 0.5}},
        "max_cluster_size": 10,
        "medoid_cosine_min": 0.5,
        "representative_order": ["resolution"],
    }
    for dotted, value in overrides.items():
        cur: Any = values
        parts = dotted.split(".")
        for part in parts[:-1]:
            cur = cur[part]
        cur[parts[-1]] = value
    return values


def settings_of(root: Path, **overrides: Any) -> DedupSettings:
    return DedupSettings.from_values(dd_values(root, **overrides))


def minus(values: dict[str, Any], dotted: str) -> dict[str, Any]:
    out = copy.deepcopy(values)
    cur: Any = out
    parts = dotted.split(".")
    for part in parts[:-1]:
        cur = cur[part]
    del cur[parts[-1]]
    return out


def code(seed: int) -> np.ndarray:
    return np.random.default_rng(seed).integers(0, 256, size=CODE_BYTES, dtype=np.uint8)


def flip(c: np.ndarray, bits: list[int]) -> np.ndarray:
    out = c.copy()
    for bit in bits:
        out[bit // 8] ^= np.uint8(1 << (bit % 8))
    return out


def basis() -> np.ndarray:
    """Eight orthonormal directions: items of different groups are orthogonal before centering."""
    q: np.ndarray = np.linalg.qr(np.random.default_rng(7).standard_normal((DIM, DIM)))[0]
    return q.astype(np.float32)


def unit(v: np.ndarray) -> np.ndarray:
    out: np.ndarray = (v / np.linalg.norm(v)).astype(np.float32)
    return out


class MemoryInputs:
    """TEST DOUBLE of `StorageInputs`: serves a prepared `RawInputs` and a settable digest."""

    def __init__(self, raw: RawInputs, digest: str = "sha256:test-corpus-1") -> None:
        self.raw, self._digest = raw, digest
        self.loads = 0

    def digest(self) -> str:
        return self._digest

    def load(self, max_vector_bytes: int) -> RawInputs:
        self.loads += 1
        sem = self.raw.sem_vectors.nbytes if self.raw.sem_vectors is not None else 0
        if self.raw.vectors.nbytes + sem > max_vector_bytes:
            from curation.dedup import DedupInputError

            raise DedupInputError("the descriptor matrix exceeds dedup.candidate_search.max_resident_gb")
        return copy.deepcopy(self.raw)


def make_raw(
    items: Sequence[tuple[str, np.ndarray, np.ndarray | None, int]],
    sem: dict[str, np.ndarray] | None = None,
) -> RawInputs:
    """`items`: (content id, 18-byte code, descriptor or None, number of occurrences). `sem` (T-CROP): the main-model
    embedding of the content ids that have one (a TEST DOUBLE of the `embedding.parquet` rows); None: the option is off."""
    ids = [i[0] for i in items]
    with_vec = [i for i in items if i[2] is not None]
    vectors: F16 = (
        np.stack([i[2] for i in with_vec if i[2] is not None]).astype(np.float16)
        if with_vec
        else np.zeros((0, DIM), dtype=np.float16)
    )
    sem_ids = [cid for cid in ids if sem is not None and cid in sem]
    sem_vectors = (
        np.stack([sem[cid] for cid in sem_ids]).astype(np.float16)
        if sem is not None and sem_ids
        else (np.zeros((0, DIM), dtype=np.float16) if sem is not None else None)
    )
    return RawInputs(
        content_ids=ids,
        phash=np.stack([i[1] for i in items]).astype(np.uint8),
        n_occurrences=np.array([i[3] for i in items], dtype=np.int64),
        first_source=["main"] * len(items),
        first_path=[f"folder/{cid.split(':')[-1]}.jpg" for cid in ids],
        min_path=[f"folder/{cid.split(':')[-1]}.jpg" for cid in ids],
        thumb_shard=[f"shard/{n}.tar" for n in range(len(items))],
        thumb_offset=[512 * n for n in range(len(items))],
        desc_ids=[i[0] for i in with_vec],
        vectors=vectors,
        model_id="repo/sscd-disc-mixup@rev-a:0000000000000000",
        notes={"descriptor_spread": 0.0},
        sem_ids=sem_ids,
        sem_vectors=sem_vectors,
        sem_model_id="repo/siglip2@rev-a:0000000000000000" if sem is not None else None,
    )


def committed(store: Storage, stage: str, shard_name: str, file: str) -> list[dict[str, Any]]:
    """Rows of one file of a committed global shard (`stage`/`shard_name` as the stage names them)."""
    from curation.dedup.run import key_of
    from curation.storage.keys import shard_id_for

    state = store.read_state(stage, shard_id_for(stage, shard_name))
    assert state is not None, f"no committed {stage}/{shard_name}"
    return list(store.read_table(state, key_of(state, file)).to_pylist())


def fresh_store(root: Path, *, resume: bool = True) -> Storage:
    return open_store(root, resume=resume)


def corpus_with_groups() -> tuple[list[tuple[str, np.ndarray, np.ndarray | None, int]], dict[str, str]]:
    """Six groups on orthogonal directions with a hash base each; returns the items and a name for each id:

    g0: two near copies (both signals)            -> merged (`near`)
    g1: two items with equal hash, orthogonal vectors -> `possible` (hash only)
    g2: two items with close vectors, far hashes      -> `possible` (embedding only)
    g3: a lone item; g4: an item with no descriptor; g5: a lone item
    g0 has one content id with two occurrences (an exact duplicate of two files)."""
    b = basis()
    rng = np.random.default_rng(11)
    items: list[tuple[str, np.ndarray, np.ndarray | None, int]] = []
    names: dict[str, str] = {}

    def add(name: str, c: np.ndarray, v: np.ndarray | None, occ: int = 1) -> None:
        cid = f"sha256:{name}"
        items.append((cid, c, None if v is None else unit(v), occ))
        names[cid] = name

    c0, c1, c2a, c2b = code(100), code(101), code(102), code(103)
    add("g0a", c0, b[0], 2)
    add("g0b", flip(c0, [1, 40]), b[0] + 0.01 * rng.standard_normal(DIM))
    add("g1a", c1, b[1])
    add("g1b", c1, b[2])  # same hash, orthogonal descriptor
    add("g2a", c2a, b[3])
    add("g2b", c2b, b[3] + 0.01 * rng.standard_normal(DIM))  # close descriptor, hash far (random 144 bits)
    add("g3", code(104), b[4])
    add("g4", code(105), None)
    add("g5", code(106), b[5])
    return items, names
