"""The numeric core of S3: image blocks x concept matrices, deterministic ranks, exact median and MAD, z-scores and the
leave-one-out folder prototype. Two backends compute the same thing: `NumpyBackend` (host, tests and `compute: cpu`) and
`TorchBackend` (a device; torch is imported inside it, so a machine without torch imports this module).

Determinism: scores accumulate in float32 (the stored image vectors are float16 and are widened first; the matrix product
is never run in half precision, which cannot order concepts that differ by less than 1e-3); ties rank by concept
ordinal ascending (a stable sort), so a rerun on one backend is bit-identical. A host and a device run may differ in the
last bits of a score, which is why the tests compare them with a tolerance and never claim bit equality."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

Prepared = Sequence[
    Any
]  # backend-specific: one matrix per query kind (shape C x d), already on the backend's device


@dataclass(frozen=True, slots=True)
class RankFeatures:
    """Per image: the top-k concepts and, for the requested columns, score, 0-based position in the descending order
    and the score of the next column in that order (NaN when the column is last). Padding columns (-1) give NaN / -1."""

    topk_idx: np.ndarray  # (n, k) int32
    topk_val: np.ndarray  # (n, k) float32
    col_val: np.ndarray  # (n, m) float32
    col_pos: np.ndarray  # (n, m) int32
    col_next: np.ndarray  # (n, m) float32


class Backend(Protocol):
    name: str

    def prepare(self, mats: Sequence[np.ndarray]) -> Prepared: ...

    def scores(self, x: np.ndarray, prepared: Prepared) -> np.ndarray:
        """(n, C) float32 on the host: the best (max over `prepared`) cosine of every image row to every column."""
        ...

    def rank_features(self, x: np.ndarray, prepared: Prepared, cols: np.ndarray, k: int) -> RankFeatures: ...

    def prepare_units(self, mat: np.ndarray) -> Any:
        """`mat` (C x d float64 unit rows) on the backend's device, in float64 (`reference_stats`, T-REFINFO B4)."""
        ...

    def unit_cosines(self, units: np.ndarray, prepared: Any) -> np.ndarray:
        """(n, C) float32 on the host: float64 products of the unit rows `units` with `prepare_units` columns, rounded
        to float32 (the rounding hides the last float64 bits of another image block size or device)."""
        ...


def _features_from_sorted(
    order: np.ndarray, svals: np.ndarray, cols: np.ndarray, k: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    n, total = order.shape
    kk = min(k, total)
    rows = np.arange(n)[:, None]
    inv = np.empty_like(order)
    np.put_along_axis(inv, order, np.broadcast_to(np.arange(total), order.shape), axis=1)
    valid = cols >= 0
    safe = np.where(valid, cols, 0)
    pos = np.take_along_axis(inv, safe, axis=1)
    nxt_pos = np.minimum(pos + 1, total - 1)
    val = svals[rows, pos]
    nxt = np.where(pos + 1 < total, svals[rows, nxt_pos], np.nan)
    return (
        order[:, :kk].astype(np.int32),
        svals[:, :kk].astype(np.float32),
        np.where(valid, val, np.nan).astype(np.float32),
        np.where(valid, pos, -1).astype(np.int32),
        np.where(valid, nxt, np.nan).astype(np.float32),
    )


class NumpyBackend:
    name = "numpy"

    def prepare(self, mats: Sequence[np.ndarray]) -> Prepared:
        return [np.ascontiguousarray(m, dtype=np.float32) for m in mats]

    def scores(self, x: np.ndarray, prepared: Prepared) -> np.ndarray:
        xf = np.ascontiguousarray(x, dtype=np.float32)
        out: np.ndarray | None = None
        for mat in prepared:
            s = xf @ mat.T
            out = s if out is None else np.maximum(out, s)
        assert out is not None
        return np.asarray(out, dtype=np.float32)

    def rank_features(self, x: np.ndarray, prepared: Prepared, cols: np.ndarray, k: int) -> RankFeatures:
        s = self.scores(x, prepared)
        n, total = s.shape
        kk = min(k, total)
        top_idx = np.empty((n, kk), np.int32)
        top_val = np.empty((n, kk), np.float32)
        col_val = np.full(cols.shape, np.nan, np.float32)
        col_pos = np.full(cols.shape, -1, np.int32)
        col_next = np.full(cols.shape, np.nan, np.float32)
        indices = np.arange(total)
        for i, row in enumerate(s):
            # NaNs sort last, with ordinal order among equal scores.
            missing = np.isnan(row)
            keys = np.where(missing, np.inf, -row)
            if kk:
                boundary = np.partition(keys, kk - 1)[kk - 1]
                before = np.flatnonzero(keys < boundary)
                tied = np.flatnonzero((keys == boundary) & ~missing)
                tied = np.concatenate((tied, np.flatnonzero(missing & (keys == boundary))))[
                    : kk - len(before)
                ]
                selected = np.concatenate((before, tied))
                selected = selected[np.lexsort((selected, keys[selected], missing[selected]))]
                top_idx[i] = selected
                top_val[i] = row[selected]
            for j, column in enumerate(cols[i]):
                if column < 0:
                    continue
                key = keys[column]
                equal = missing if missing[column] else ((keys == key) & ~missing)
                earlier = ~missing if missing[column] else ((keys < key) & ~missing)
                pos = np.count_nonzero(earlier) + np.count_nonzero(equal & (indices < column))
                col_pos[i, j] = pos
                col_val[i, j] = row[column]
                later_ties = equal & (indices > column)
                if np.any(later_ties):
                    col_next[i, j] = row[column]
                else:
                    later = np.zeros(total, bool) if missing[column] else ((keys > key) | missing)
                    if np.any(later):
                        finite_later = later & ~missing
                        candidates = np.flatnonzero(finite_later if np.any(finite_later) else later)
                        col_next[i, j] = row[candidates[np.argmin(keys[candidates])]]
        return RankFeatures(top_idx, top_val, col_val, col_pos, col_next)

    def prepare_units(self, mat: np.ndarray) -> Any:
        return np.ascontiguousarray(mat, dtype=np.float64)

    def unit_cosines(self, units: np.ndarray, prepared: Any) -> np.ndarray:
        return np.asarray(np.asarray(units, dtype=np.float64) @ prepared.T, dtype=np.float32)


class TorchBackend:
    """The same arithmetic on a torch device. `device` is a torch device string (`cuda:0` in a worker that sees one GPU,
    `cpu` for the parity test)."""

    def __init__(self, device: str) -> None:
        import torch

        self._torch = torch
        self._device = torch.device(device)
        torch.set_float32_matmul_precision("highest")  # full float32, never TF32, for the scores
        self.name = f"torch:{device}"

    def prepare(self, mats: Sequence[np.ndarray]) -> Prepared:
        t = self._torch
        return [t.from_numpy(np.ascontiguousarray(m, dtype=np.float32)).to(self._device) for m in mats]

    def _scores(self, x: np.ndarray, prepared: Prepared) -> Any:
        t = self._torch
        xt = t.from_numpy(np.ascontiguousarray(x, dtype=np.float32)).to(self._device)
        out = None
        for mat in prepared:
            s = xt @ mat.T
            out = s if out is None else t.maximum(out, s)
        return out

    def scores(self, x: np.ndarray, prepared: Prepared) -> np.ndarray:
        with self._torch.inference_mode():
            return np.asarray(self._scores(x, prepared).cpu().numpy(), dtype=np.float32)

    def prepare_units(self, mat: np.ndarray) -> Any:
        return self._torch.from_numpy(np.ascontiguousarray(mat, dtype=np.float64)).to(self._device)

    def unit_cosines(self, units: np.ndarray, prepared: Any) -> np.ndarray:
        t = self._torch
        with t.inference_mode():
            ut = t.from_numpy(np.ascontiguousarray(units, dtype=np.float64)).to(self._device)
            return np.asarray((ut @ prepared.T).cpu().numpy(), dtype=np.float32)

    def rank_features(self, x: np.ndarray, prepared: Prepared, cols: np.ndarray, k: int) -> RankFeatures:
        t = self._torch
        with t.inference_mode():
            s = self._scores(x, prepared)
            if bool(t.isfinite(s).all()):
                n, total = s.shape
                kk = min(k, total)
                idx = t.arange(total, device=self._device).expand(n, total)
                if kk:
                    boundary = t.topk(s, kk, dim=1, sorted=False).values.min(dim=1, keepdim=True).values
                    better = s > boundary
                    need = kk - better.sum(dim=1, keepdim=True)
                    equal = s == boundary
                    selected = better | (equal & (equal.cumsum(dim=1) <= need))
                    chosen = idx[selected].reshape(n, kk)
                    values = s.gather(1, chosen)
                    topval, order = t.sort(values, dim=1, descending=True, stable=True)
                    topidx = chosen.gather(1, order)
                else:
                    topidx = idx[:, :0]
                    topval = s[:, :0]
                ct = t.from_numpy(np.ascontiguousarray(cols, dtype=np.int64)).to(self._device)
                valid = ct >= 0
                safe = ct.clamp(min=0)
                val = s.gather(1, safe)
                pos = t.empty_like(ct)
                nxt = t.empty_like(val)
                for j in range(ct.shape[1]):
                    v = val[:, j : j + 1]
                    c = safe[:, j : j + 1]
                    equal = s == v
                    pos[:, j] = ((s > v) | (equal & (idx < c))).sum(dim=1)
                    later_equal = (equal & (idx > c)).any(dim=1)
                    lower = s < v
                    lower_max = t.where(lower, s, t.full_like(s, -float("inf"))).max(dim=1).values
                    nxt[:, j] = t.where(later_equal, v[:, 0], lower_max)
                    nxt[:, j] = t.where(
                        later_equal | lower.any(dim=1), nxt[:, j], t.full_like(nxt[:, j], float("nan"))
                    )
                nan = t.full_like(val, float("nan"))
                return RankFeatures(
                    topidx.to(t.int32).cpu().numpy(),
                    topval.cpu().numpy().astype(np.float32),
                    t.where(valid, val, nan).cpu().numpy().astype(np.float32),
                    t.where(valid, pos, t.full_like(pos, -1)).to(t.int32).cpu().numpy(),
                    t.where(valid, nxt, nan).cpu().numpy().astype(np.float32),
                )
            # a stable descending sort: equal scores keep ascending column order (topk documents no tie order)
            svals, order = t.sort(s, dim=1, descending=True, stable=True)
            n, total = order.shape
            kk = min(k, total)
            inv = t.empty_like(order)
            inv.scatter_(1, order, t.arange(total, device=self._device).expand(n, total))
            ct = t.from_numpy(np.ascontiguousarray(cols, dtype=np.int64)).to(self._device)
            valid = ct >= 0
            pos = inv.gather(1, ct.clamp(min=0))
            nxt = svals.gather(1, (pos + 1).clamp(max=total - 1))
            val = svals.gather(1, pos)
            nan = t.full_like(val, float("nan"))
            nxt = t.where(valid & (pos + 1 < total), nxt, nan)
            val = t.where(valid, val, nan)
            pos = t.where(valid, pos, t.full_like(pos, -1))
            return RankFeatures(
                order[:, :kk].to(t.int32).cpu().numpy(),
                svals[:, :kk].cpu().numpy().astype(np.float32),
                val.cpu().numpy().astype(np.float32),
                pos.to(t.int32).cpu().numpy(),
                nxt.cpu().numpy().astype(np.float32),
            )


def make_backend(name: str, device: str) -> Backend:
    """`numpy` or `torch`; the worker passes the device string of its GPU or `cpu`."""
    if name == "numpy":
        return NumpyBackend()
    if name == "torch":
        return TorchBackend(device)
    raise ValueError(f"unknown backend {name!r}")


# ---- statistics -------------------------------------------------------------------------------------------------
def exact_median_mad(slab: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Exact median and MAD of every ROW of `slab` (rows are concepts, columns are the N images). Medians of an even
    count are the mean of the two middle values (`numpy.median`). The slab is partitioned in place and ends up holding
    absolute deviations: the caller must not use it afterwards. Memory is the slab itself, nothing proportional to it
    is copied, which is what bounds a block by `concepts.stats.host_memory_gb` (R-037)."""
    if slab.ndim != 2 or slab.shape[1] == 0:
        raise ValueError("the slab needs at least one image per concept")
    med = np.median(
        slab, axis=1, overwrite_input=True
    )  # a partition, not a sort; the multiset of each row is kept
    slab -= med[:, None].astype(slab.dtype)
    np.abs(slab, out=slab)
    mad = np.median(slab, axis=1, overwrite_input=True)
    return med.astype(np.float64), mad.astype(np.float64)


def z_scores(values: np.ndarray, median: np.ndarray, mad: np.ndarray, mad_scale: float) -> np.ndarray:
    """z = (value - median) / (mad_scale * MAD), float32; NaN where MAD is 0 (a constant concept has no scale: null in
    the table, never an infinity). `median` and `mad` broadcast against `values`."""
    scale = mad_scale * np.asarray(mad, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = (np.asarray(values, dtype=np.float64) - median) / scale
    return np.where(scale > 0, z, np.nan).astype(np.float32)


# ---- leave-one-out folder prototype -------------------------------------------------------------------------------
def leave_one_out_cosine(x: np.ndarray, sums: np.ndarray, counts: np.ndarray) -> np.ndarray:
    """Cosine of each image vector to the prototype of its folder without the image itself.

    `x` (m, d) are float32 vectors, `sums` (m, d) float64 are the folder sums of distinct contents INCLUDING the image,
    `counts` (m,) are those folders' distinct-content counts. A folder with one content has no other image: NaN (null in
    the table), never a placeholder. The prototype is a direction, so the mean's scale cancels: cos(x, S - x)."""
    xx = x.astype(np.float64)
    rest = sums - xx
    norm_rest = np.linalg.norm(rest, axis=1)
    norm_x = np.linalg.norm(xx, axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        cos = np.einsum("ij,ij->i", xx, rest) / (norm_x * norm_rest)
    ok = (counts >= 2) & (norm_rest > 0) & (norm_x > 0)
    return np.where(ok, cos, np.nan).astype(np.float32)
