"""Reference evidence of S3 (T-REFINFO B4; decisions 273-276; R-011, R-013, R-001, R-005, R-030, R-031, R-032).

Two stages read the selected references of the committed `concept_references` shard that the CURRENT plan names (never a
shard found by listing, so a source that lost its references never reads an old one):

- `reference_stats` (one shard per source): per concept with references, the exact median and MAD over every image of
  the source of the cosine to the concept's reference centroid (column blocks bounded by `concepts.stats.host_memory_gb`,
  the `concept_stats` slab code), and the median and MAD of `ref_max` and `ref_topm` computed leave-one-out among the
  concept's own selected references (k x k per concept). An exact all-image `ref_max` column would be N x R image pairs,
  the brute force R-032 forbids.
- `reference_scores` (one shard per S2 image shard): the `concepts.references.ann.neighbors` nearest selected references
  of every image (FAISS on both sides of `exact_below_references`, which changes the query batching; an empty or
  singleton reference set needs no index); their concepts join the image's own concepts and its text top-K (from the committed `concept_scores`
  shard); per candidate concept the exact `ref_max`, `ref_topm` (mean of the top `top_m`), `ref_centroid` and their z,
  and the text score, z and rank recomputed exactly. Null means "no reference", never 0.

Exactness and order: every stored reference value is a row sum of float64 products (`pair_cosines`), which does not
depend on how rows are blocked; the search only proposes candidates: every row within `tie_band` of FAISS's k-th
score (asking for more rows while the band stays open), which `nearest` rescores by
`pair_cosines`, rounds to float32 and cuts at k with ties by the reference row (as `concepts/tree/neighbors.py`), so the
hits never depend on the block size. They equal the exact search's hits only for an uncompressed (`Flat`) FAISS code
probed in full (`nprobe` = nlist): a partial probe or a lossy code (PQ, SQ) can miss a true neighbour, whose error lies
far outside the band, so FAISS's recall there is measured (E1), never assumed (T-REFINFO B5, G3). A reference row is its
place in (concept ordinal, selection rank) order, so a tie goes to the lower concept ordinal.

Own content: an image that is itself a reference (allowed since B1) is never its own evidence; its content is left out
of its ANN hits and of its `ref_*` values, as `concept_references` leaves a content out by content."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .errors import ConceptsConfigError
from .references import EPS, tie_band
from .settings import ReferenceAnnSettings
from .tables import FOUND_ANN, FOUND_OWN, FOUND_TEXT

F32 = np.float32


def unit64(x: np.ndarray) -> np.ndarray:
    """Rows as float64 unit vectors (a row shorter than EPS stays as it is: it has no direction)."""
    v = np.asarray(x, dtype=np.float64)
    norms = np.linalg.norm(v, axis=1, keepdims=True)
    return v / np.where(norms > EPS, norms, 1.0)


def pair_cosines(v: np.ndarray, rows: np.ndarray) -> np.ndarray:
    """Cosine of the unit vector `v` to every unit row: an elementwise product summed per row (float64), so a value
    never depends on how many rows are scored together."""
    return np.asarray((rows * v).sum(axis=1), dtype=np.float64)


# ---- the selected references of one source ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ReferenceSet:
    concept: np.ndarray  # (R,) int64: the concept ordinal of each reference row
    content_ids: tuple[str, ...]
    units: np.ndarray  # (R, d) float64 unit vectors
    rows_of: dict[int, np.ndarray] = field(default_factory=dict)  # concept ordinal -> rows, ascending
    rows_of_content: dict[str, np.ndarray] = field(default_factory=dict)  # content id -> rows, ascending

    @classmethod
    def build(
        cls,
        concept: Sequence[int],
        rank: Sequence[int],
        content_ids: Sequence[str],
        vectors: np.ndarray,
        dim: int,
    ) -> ReferenceSet:
        """Rows sorted by (concept ordinal, selection rank): the stored row order never matters."""
        order = sorted(range(len(content_ids)), key=lambda i: (int(concept[i]), int(rank[i])))
        ordinals = np.asarray([int(concept[i]) for i in order], dtype=np.int64)
        cids = tuple(str(content_ids[i]) for i in order)
        units = unit64(np.asarray(vectors, dtype=np.float64)[order]) if order else np.zeros((0, dim))
        rows_of: dict[int, list[int]] = {}
        by_content: dict[str, list[int]] = {}
        for r, (o, c) in enumerate(zip(ordinals.tolist(), cids, strict=True)):
            rows_of.setdefault(o, []).append(r)
            by_content.setdefault(c, []).append(r)
        return cls(
            ordinals,
            cids,
            units,
            {o: np.asarray(v, dtype=np.int64) for o, v in rows_of.items()},
            {c: np.asarray(v, dtype=np.int64) for c, v in by_content.items()},
        )

    def __len__(self) -> int:
        return len(self.content_ids)

    def centroid_ordinals(self) -> tuple[int, ...]:
        return tuple(sorted(self.rows_of))

    def centroid_units(self, ordinals: Sequence[int]) -> tuple[np.ndarray, np.ndarray]:
        """(unit centroids (len, d) float64, has_direction (len,) bool) of the given concepts."""
        parts = [self.units[self.rows_of[o]].sum(axis=0) for o in ordinals]
        sums = np.stack(parts) if parts else self.units[:0]
        norms = np.linalg.norm(sums, axis=1)
        ok = norms > EPS
        return sums / np.where(ok, norms, 1.0)[:, None], ok


@dataclass(frozen=True, slots=True)
class PairFeatures:
    ref_max: float | None
    ref_topm: float | None
    ref_centroid: float | None


NO_FEATURES = PairFeatures(None, None, None)


def concept_features(
    v: np.ndarray, content_id: str, refs: ReferenceSet, ordinal: int, top_m: int
) -> PairFeatures:
    """The reference evidence of one (image, concept) pair, without the image's own content; all null when the concept
    has no selected reference or none is left."""
    rows = refs.rows_of.get(ordinal)
    if rows is None:
        return NO_FEATURES
    keep = rows[np.asarray([refs.content_ids[r] != content_id for r in rows.tolist()], dtype=bool)]
    if keep.size == 0:
        return NO_FEATURES
    sub = refs.units[keep]
    cos = np.sort(pair_cosines(v, sub))[::-1]
    m = min(top_m, len(cos))
    total = sub.sum(axis=0)
    norm = float(np.linalg.norm(total))
    centroid = None if norm <= EPS else float((total * v).sum() / norm)
    return PairFeatures(float(cos[0]), float(cos[:m].mean()), centroid)


# ---- statistics --------------------------------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class ConceptScale:
    """Raw medians and MADs (no scale factor) of one concept; None where undefined."""

    n_references: int
    centroid_median: float | None
    centroid_mad: float | None
    max_median: float | None
    max_mad: float | None
    topm_median: float | None
    topm_mad: float | None


def median_mad(values: Sequence[float]) -> tuple[float, float] | None:
    """Exact median and raw MAD; None below 2 values (one value has no spread)."""
    if len(values) < 2:
        return None
    arr = np.asarray(values, dtype=np.float64)
    med = float(np.median(arr))
    return med, float(np.median(np.abs(arr - med)))


def leave_one_out_scales(
    refs: ReferenceSet, top_m: int, ordinals: Sequence[int] | None = None
) -> dict[int, tuple[tuple[float, float] | None, ...]]:
    """Per concept (`ordinals`, else every concept with references): (median, MAD) of `ref_max` and of `ref_topm` of
    each selected reference against the concept's other selected references (each without its own content); None below
    2 measured references. Each concept depends only on its own rows, so a block of concepts gives the same values."""
    out: dict[int, tuple[tuple[float, float] | None, ...]] = {}
    for o in refs.centroid_ordinals() if ordinals is None else ordinals:
        maxes: list[float] = []
        topms: list[float] = []
        for r in refs.rows_of[o].tolist():
            f = concept_features(refs.units[r], refs.content_ids[r], refs, o, top_m)
            if f.ref_max is not None and f.ref_topm is not None:
                maxes.append(f.ref_max)
                topms.append(f.ref_topm)
        out[o] = (median_mad(maxes), median_mad(topms))
    return out


def robust_z(value: float | None, median: float | None, mad: float | None, mad_scale: float) -> float | None:
    """(value - median) / (mad_scale x MAD); None without a value or a scale (MAD 0 or unknown)."""
    if value is None or median is None or mad is None or mad <= 0.0:
        return None
    return (value - median) / (mad_scale * mad)


# ---- the nearest references of every image ---------------------------------------------------------------------
def _import_faiss() -> Any:
    try:
        import faiss
    except ImportError as exc:
        raise ConceptsConfigError(
            "the source has more than one selected reference vector but "
            "the package `faiss` is not installed (faiss-cpu in the CPU profile); the stage refuses instead of "
            "comparing all pairs"
        ) from exc
    return faiss


def within_band(scores: np.ndarray, rows: np.ndarray, k: int, band: float) -> tuple[np.ndarray, np.ndarray]:
    """The rows whose score is at least the k-th largest minus `band` (all of them when there are at most k)."""
    if len(scores) <= k:
        return scores, rows
    kth = float(np.partition(scores, len(scores) - k)[len(scores) - k])
    keep = scores >= kth - band
    return scores[keep], rows[keep]


def band_open(kept: np.ndarray, returned: np.ndarray, k: int, band: float) -> bool:
    """True when a full result could hide a row that belongs in the answer: fewer than k rows remain after dropping the
    image's own content, or the lowest returned score is still inside the band of the k-th remaining one."""
    if len(kept) < k:
        return True
    kth = float(np.partition(kept, len(kept) - k)[len(kept) - k])
    return float(returned.min()) >= kth - band


class ReferenceSearch:
    """The `k` nearest selected references, excluding own content, using FAISS for nontrivial populations."""

    def __init__(self, refs: ReferenceSet, ann: ReferenceAnnSettings) -> None:
        self.refs = refs
        self.ann = ann
        self.k = ann.neighbors
        self._index: Any = None

    @property
    def approximate(self) -> bool:
        return self.ann.approximate(len(self.refs))

    def nearest(self, x: np.ndarray, content_ids: Sequence[str], block: int) -> list[np.ndarray]:
        """Per image row: reference rows, best first (rescored score descending, row ascending), at most `k`."""
        n, size = len(content_ids), len(self.refs)
        if size == 0:
            return [np.zeros(0, np.int64) for _ in range(n)]
        if size == 1:
            return [
                np.array([0], dtype=np.int64) if cid != self.refs.content_ids[0] else np.zeros(0, np.int64)
                for cid in content_ids
            ]
        xs = unit64(x)
        found = self._faiss(
            xs, content_ids, block if self.approximate else min(block, self.ann.exact_below_references)
        )
        out: list[np.ndarray] = []
        for i, rows in enumerate(found):
            if rows.size == 0:
                out.append(rows)
                continue
            scores = pair_cosines(xs[i], self.refs.units[rows]).astype(F32)
            order = np.lexsort((rows, -scores))[: self.k]
            out.append(rows[order])
        return out

    def _own_rows(self, content_id: str) -> np.ndarray:
        return self.refs.rows_of_content.get(content_id, np.zeros(0, np.int64))

    def _exact(self, xs: np.ndarray, content_ids: Sequence[str], block: int) -> list[np.ndarray]:
        """Every row whose blocked score is within `tie_band` of the k-th (never only the first k: a blocked product
        may differ from the exact one in its last bits, which would decide a tie by block position)."""
        units = self.refs.units
        size = len(self.refs)
        k = min(self.k, size)
        band = tie_band(units.shape[1])
        out: list[np.ndarray] = []
        for q0 in range(0, len(xs), block):
            q1 = min(q0 + block, len(xs))
            kept_s = [np.zeros(0, F32) for _ in range(q1 - q0)]
            kept_i = [np.zeros(0, np.int64) for _ in range(q1 - q0)]
            for r0 in range(0, size, block):
                r1 = min(r0 + block, size)
                s = (xs[q0:q1] @ units[r0:r1].T).astype(F32)
                ids = np.arange(r0, r1, dtype=np.int64)
                for i in range(q1 - q0):
                    own = self._own_rows(content_ids[q0 + i])
                    keep = ~np.isin(ids, own) if own.size else np.ones(len(ids), dtype=bool)
                    cat_s = np.concatenate([kept_s[i], s[i][keep]])
                    cat_i = np.concatenate([kept_i[i], ids[keep]])
                    kept_s[i], kept_i[i] = within_band(cat_s, cat_i, k, band)
            out += kept_i
        return out

    def _build(self) -> Any:
        faiss = _import_faiss()
        units = np.ascontiguousarray(self.refs.units, dtype=F32)
        size, dim = units.shape
        index = faiss.index_factory(dim, self.ann.index_factory, faiss.METRIC_INNER_PRODUCT)
        if not index.is_trained:
            picks = np.linspace(0, size - 1, min(self.ann.train_rows, size)).astype(np.int64)
            sample = units[np.unique(picks)]
            try:
                index.train(np.ascontiguousarray(sample))
            except RuntimeError as exc:
                raise ConceptsConfigError(
                    f"concepts.references.ann.index.factory {self.ann.index_factory!r} cannot be trained on "
                    f"{len(sample)} references (concepts.references.ann.index.train_rows is {self.ann.train_rows}): {exc}"
                ) from exc
        index.add(units)
        try:
            faiss.ParameterSpace().set_index_parameter(index, "nprobe", self.ann.nprobe)
        except RuntimeError as exc:  # an index with no `nprobe` (Flat, HNSW)
            raise ConceptsConfigError(
                f"concepts.references.ann.index.factory {self.ann.index_factory!r} has no nprobe parameter, so "
                "concepts.references.ann.index.nprobe would be ignored: use an IVF factory"
            ) from exc
        return index

    def _faiss(self, xs: np.ndarray, content_ids: Sequence[str], block: int) -> list[np.ndarray]:
        if self._index is None:
            self._index = self._build()
        size = len(self.refs)
        copies = max((len(v) for v in self.refs.rows_of_content.values()), default=0)
        first = min(self.k + copies, size)  # room for the image's own content, which is dropped
        band = tie_band(self.refs.units.shape[1])
        out: list[np.ndarray] = []
        for q0 in range(0, len(xs), block):
            q1 = min(q0 + block, len(xs))
            dist, found = self._index.search(np.ascontiguousarray(xs[q0:q1], dtype=F32), first)
            for i in range(q1 - q0):
                q, ask = xs[q0 + i : q0 + i + 1], first
                d, f = dist[i], found[i]
                own = self._own_rows(content_ids[q0 + i])
                while True:
                    valid = f >= 0
                    rows, scores = f[valid].astype(np.int64), d[valid].astype(F32)
                    keep = ~np.isin(rows, own) if own.size else np.ones(len(rows), dtype=bool)
                    # more rows can only change the answer when the result is full and its last score is still
                    # inside the band of the k-th (a tie that may go on past `ask`): ask again for twice as many
                    if ask >= size or valid.sum() < ask or not band_open(scores[keep], scores, self.k, band):
                        break
                    ask = min(2 * ask, size)
                    dd, ff = self._index.search(np.ascontiguousarray(q, dtype=F32), ask)
                    d, f = dd[0], ff[0]
                out.append(np.unique(rows[keep]))
        return out


# ---- aggregation to concepts ------------------------------------------------------------------------------------
def candidate_concepts(
    own: Sequence[int], text_topk: Sequence[int], ann_concepts: Sequence[int]
) -> list[tuple[int, int]]:
    """(concept ordinal, found_by bitmask) of one image, deduplicated, in ascending ordinal order."""
    bits: dict[int, int] = {}
    for group, bit in ((own, FOUND_OWN), (text_topk, FOUND_TEXT), (ann_concepts, FOUND_ANN)):
        for o in group:
            bits[int(o)] = bits.get(int(o), 0) | bit
    return sorted(bits.items())


def reference_row(
    content_id: str,
    v: np.ndarray,
    candidates: Sequence[tuple[int, int]],
    refs: ReferenceSet,
    scales: Mapping[int, ConceptScale],
    top_m: int,
    mad_scale: float,
) -> dict[str, list[Any]]:
    """The reference columns of one image over its candidate concepts (`candidates` order)."""
    cols: dict[str, list[Any]] = {
        k: [] for k in ("ref_max", "ref_topm", "ref_centroid", "ref_max_z", "ref_topm_z", "ref_centroid_z")
    }
    for o, _bits in candidates:
        f = concept_features(v, content_id, refs, o, top_m)
        s = scales.get(o)
        cols["ref_max"].append(f.ref_max)
        cols["ref_topm"].append(f.ref_topm)
        cols["ref_centroid"].append(f.ref_centroid)
        if s is None:
            cols["ref_max_z"].append(None)
            cols["ref_topm_z"].append(None)
            cols["ref_centroid_z"].append(None)
            continue
        cols["ref_max_z"].append(robust_z(f.ref_max, s.max_median, s.max_mad, mad_scale))
        cols["ref_topm_z"].append(robust_z(f.ref_topm, s.topm_median, s.topm_mad, mad_scale))
        cols["ref_centroid_z"].append(robust_z(f.ref_centroid, s.centroid_median, s.centroid_mad, mad_scale))
    return cols
