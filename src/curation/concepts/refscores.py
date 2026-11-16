"""Reference evidence of S3 (T-REFINFO B4; decisions 273-276; R-011, R-013, R-001, R-005, R-030, R-031, R-032).

Two stages read the selected references of the committed `concept_references` shard that the CURRENT plan names (never a
shard found by listing, so a source that lost its references never reads an old one):

- `reference_stats` (one shard per source): per concept with references, the exact median and MAD over every image of
  the source of the cosine to the concept's reference centroid (column blocks bounded by `concepts.stats.host_memory_gb`,
  the `concept_stats` slab code), and the median and MAD of `ref_max` and `ref_topm` computed leave-one-out among the
  concept's own selected references (k x k per concept). An exact all-image `ref_max` column would be N x R image pairs,
  the brute force R-032 forbids.
- `reference_scores` (one shard per S2 image shard): the `concepts.references.ann.neighbors` nearest selected references
  of every image (exact blocked search below `exact_below_references` references, FAISS at or above it, never all pairs
  above the cut); their concepts join the image's own concepts and its text top-K (from the committed `concept_scores`
  shard); per candidate concept the exact `ref_max`, `ref_topm` (mean of the top `top_m`), `ref_centroid` and their z,
  and the text score, z and rank recomputed exactly. Null means "no reference", never 0.

Exactness and order: every stored reference value is a row sum of float64 products (`pair_cosines`), which does not
depend on how rows are blocked; the search ranks float64 products rounded to float32 with ties by the reference row (as
`concepts/tree/neighbors.py`), and only proposes candidates, which are rescored by `pair_cosines`. A reference row is its
place in (concept ordinal, selection rank) order, so a tie goes to the lower concept ordinal.

Own content: an image that is itself a reference (allowed since B1) is never its own evidence; its content is left out
of its ANN hits and of its `ref_*` values, as `concept_references` leaves a content out by content."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .errors import ConceptsConfigError
from .references import EPS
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


def leave_one_out_scales(refs: ReferenceSet, top_m: int) -> dict[int, tuple[tuple[float, float] | None, ...]]:
    """Per concept: (median, MAD) of `ref_max` and of `ref_topm` of each selected reference against the concept's other
    selected references (each without its own content); None below 2 measured references."""
    out: dict[int, tuple[tuple[float, float] | None, ...]] = {}
    for o in refs.centroid_ordinals():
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
            "the source has at least concepts.references.ann.exact_below_references selected reference vectors but "
            "the package `faiss` is not installed (faiss-cpu in the CPU profile); the stage refuses instead of "
            "comparing all pairs"
        ) from exc
    return faiss


class ReferenceSearch:
    """The `k` nearest selected references of image rows, never the image's own content; exact and blocked below the
    cut, FAISS (built once per source and worker, on first use) at or above it."""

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
        xs = unit64(x)
        engine = self._faiss if self.approximate else self._exact
        found = engine(xs, content_ids, block)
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
        units = self.refs.units
        size = len(self.refs)
        k = min(self.k, size)
        out: list[np.ndarray] = []
        for q0 in range(0, len(xs), block):
            q1 = min(q0 + block, len(xs))
            best_s = np.zeros((q1 - q0, 0), F32)
            best_i = np.zeros((q1 - q0, 0), np.int64)
            for r0 in range(0, size, block):
                r1 = min(r0 + block, size)
                s = (xs[q0:q1] @ units[r0:r1].T).astype(F32)
                for i in range(q1 - q0):
                    own = self._own_rows(content_ids[q0 + i])
                    own = own[(own >= r0) & (own < r1)]
                    s[i, own - r0] = -np.inf
                ids = np.broadcast_to(np.arange(r0, r1, dtype=np.int64), s.shape)
                cat_s = np.concatenate([best_s, s], axis=1)
                cat_i = np.concatenate([best_i, ids], axis=1)
                order = np.lexsort((cat_i, -cat_s), axis=-1)[:, :k]
                best_s = np.take_along_axis(cat_s, order, axis=1)
                best_i = np.take_along_axis(cat_i, order, axis=1)
            out += [best_i[i][np.isfinite(best_s[i])] for i in range(q1 - q0)]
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
        ask = min(self.k + copies, size)  # room for the image's own content, which is dropped
        out: list[np.ndarray] = []
        for q0 in range(0, len(xs), block):
            q1 = min(q0 + block, len(xs))
            _, found = self._index.search(np.ascontiguousarray(xs[q0:q1], dtype=F32), ask)
            for i in range(q1 - q0):
                rows = np.unique(found[i][found[i] >= 0].astype(np.int64))
                own = self._own_rows(content_ids[q0 + i])
                out.append(rows[~np.isin(rows, own)] if own.size else rows)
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
