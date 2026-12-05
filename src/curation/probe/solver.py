"""Batched L2-regularised logistic regression for the probe (T-032): many one-vs-rest models trained at once on one
shared row matrix, on the host (numpy) or a torch device (one GPU per worker, or `cpu` for the parity test).

Model m minimises sum_i s[m, i] * (log(1 + exp(z)) - y[m, i] * z) + l2 / 2 * |w_m|^2 with z = x_i . w_m + b_m, where
the weights s[m] of each model sum to 1 (balanced classes: half the mass on its positives, half on its negatives; 0
for a row outside its training set). With unit rows the gradient is Lipschitz with constant at most
0.25 * (|x|^2 + 1) + l2 = 0.5 + l2, so a fixed step 1 / (0.5 + l2) needs no line search, and accelerated gradient
descent (Nesterov, FISTA momentum) converges for every model of the batch. The loop stops when the largest absolute
gradient component of every model is below `tolerance`; past `max_iter` it raises (never a silently unconverged
model). Both backends run the same arithmetic in the configured precision; a host and a device run differ only in the
rounding of the matrix products, which the parity test measures."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

from .errors import ProbeNotConverged

# safety-bound: 0.25 * (|x|^2 + 1) for unit rows plus the intercept column (module docstring)
LIPSCHITZ_UNIT = 0.5


@dataclass(frozen=True)
class BatchFit:
    coef: np.ndarray  # (m, d) float64 on the host
    intercept: np.ndarray  # (m,) float64
    iterations: int
    max_grad: float  # the largest absolute gradient component at the returned point
    peak_mb: float | None  # device memory peak of the fit (torch on a GPU), None on the host


class Solver(Protocol):
    name: str

    def fit(
        self, x: np.ndarray, y: np.ndarray, s: np.ndarray, *, l2: float, max_iter: int, tolerance: float
    ) -> BatchFit: ...

    def logits(self, x: np.ndarray, coef: np.ndarray, intercept: np.ndarray) -> np.ndarray:
        """(n,) logits of the rows `x` (n, d) under the models (n, d) / (n,) paired row by row."""
        ...


def _check(x: np.ndarray, y: np.ndarray, s: np.ndarray, l2: float, max_iter: int, tolerance: float) -> None:
    if x.ndim != 2 or y.shape != s.shape or y.ndim != 2 or y.shape[1] != x.shape[0]:
        raise ValueError(f"shapes x {x.shape}, y {y.shape}, s {s.shape} do not form a batch")
    if not l2 > 0 or max_iter < 1 or not tolerance > 0:
        raise ValueError("l2 and tolerance must be above 0 and max_iter at least 1")
    norms = np.linalg.norm(np.asarray(x, dtype=np.float64), axis=1)
    if x.shape[0] and not np.allclose(norms, 1.0, atol=1e-3):
        raise ValueError("probe rows must be unit vectors (the step size assumes |x| = 1)")


class NumpySolver:
    def __init__(self, precision: str) -> None:
        self.dtype = np.dtype(precision)
        self.name = f"numpy:{precision}"

    def fit(
        self, x: np.ndarray, y: np.ndarray, s: np.ndarray, *, l2: float, max_iter: int, tolerance: float
    ) -> BatchFit:
        _check(x, y, s, l2, max_iter, tolerance)
        dt = self.dtype
        xs, ys, ss = (np.ascontiguousarray(a, dtype=dt) for a in (x, y, s))
        m, d = ys.shape[0], xs.shape[1]
        eta = dt.type(1.0 / (LIPSCHITZ_UNIT + l2))
        lam = dt.type(l2)
        w, b = np.zeros((m, d), dt), np.zeros(m, dt)
        wy, by = w.copy(), b.copy()
        t = 1.0
        for k in range(1, max_iter + 1):
            z = wy @ xs.T + by[:, None]
            r = ss * (_sigmoid_np(z) - ys)
            gw = r @ xs + lam * wy
            gb = r.sum(axis=1)
            gmax = float(max(np.max(np.abs(gw), initial=0.0), np.max(np.abs(gb), initial=0.0)))
            if gmax < tolerance:
                return BatchFit(wy.astype(np.float64), by.astype(np.float64), k, gmax, None)
            w_new, b_new = wy - eta * gw, by - eta * gb
            t_new = (1.0 + (1.0 + 4.0 * t * t) ** 0.5) / 2.0
            mom = dt.type((t - 1.0) / t_new)
            wy, by = w_new + mom * (w_new - w), b_new + mom * (b_new - b)
            w, b, t = w_new, b_new, t_new
        raise ProbeNotConverged(
            f"the probe solver did not reach tolerance {tolerance} in {max_iter} iterations (largest gradient "
            f"{gmax:.3g}); raise concepts.probe.max_iter or concepts.probe.l2"
        )

    def logits(self, x: np.ndarray, coef: np.ndarray, intercept: np.ndarray) -> np.ndarray:
        dt = self.dtype
        xs, cs = np.asarray(x, dtype=dt), np.asarray(coef, dtype=dt)
        return np.asarray(np.einsum("ij,ij->i", xs, cs) + np.asarray(intercept, dtype=dt), dtype=np.float64)


def _sigmoid_np(z: np.ndarray) -> np.ndarray:
    return 0.5 * (1.0 + np.tanh(0.5 * z))  # the stable sigmoid, no overflow for large |z|


class TorchSolver:
    """The same loop on a torch device. `device` is `cuda:0` in a GPU worker (it sees one GPU) or `cpu` (the parity
    test's labelled stand-in for a device)."""

    def __init__(self, device: str, precision: str) -> None:
        import torch

        self._t = torch
        self._device = torch.device(device)
        self._dtype = {"float32": torch.float32, "float64": torch.float64}[precision]
        torch.set_float32_matmul_precision("highest")  # full float32 products, never TF32
        self.name = f"torch:{device}:{precision}"

    def _on(self, a: np.ndarray) -> Any:
        return self._t.from_numpy(np.ascontiguousarray(a)).to(device=self._device, dtype=self._dtype)

    def fit(
        self, x: np.ndarray, y: np.ndarray, s: np.ndarray, *, l2: float, max_iter: int, tolerance: float
    ) -> BatchFit:
        _check(x, y, s, l2, max_iter, tolerance)
        t_ = self._t
        cuda = self._device.type == "cuda"
        if cuda:
            t_.cuda.reset_peak_memory_stats(self._device)
        with t_.inference_mode():
            xs, ys, ss = self._on(x), self._on(y), self._on(s)
            m, d = ys.shape[0], xs.shape[1]
            eta, lam = 1.0 / (LIPSCHITZ_UNIT + l2), l2
            w = t_.zeros((m, d), device=self._device, dtype=self._dtype)
            b = t_.zeros(m, device=self._device, dtype=self._dtype)
            wy, by = w.clone(), b.clone()
            if not m:
                peak = float(t_.cuda.max_memory_allocated(self._device)) / 2**20 if cuda else None
                return BatchFit(
                    wy.to(t_.float64).cpu().numpy(), by.to(t_.float64).cpu().numpy(), 1, 0.0, peak
                )
            found = t_.zeros((), device=self._device, dtype=t_.bool)
            first_k = t_.zeros((), device=self._device, dtype=t_.int64)
            first_grad = t_.zeros((), device=self._device, dtype=self._dtype)
            chosen_w, chosen_b = w.clone(), b.clone()
            t = 1.0
            k = 0
            block = 1
            while k < max_iter:
                for _ in range(min(block, max_iter - k)):
                    k += 1
                    z = wy @ xs.T + by[:, None]
                    r = ss * (t_.sigmoid(z) - ys)
                    gw = r @ xs + lam * wy
                    gb = r.sum(dim=1)
                    gmax = t_.maximum(gw.abs().max(), gb.abs().max())
                    first = (gmax.to(t_.float64) < tolerance) & ~found
                    chosen_w = t_.where(first, wy, chosen_w)
                    chosen_b = t_.where(first, by, chosen_b)
                    first_k = t_.where(first, k, first_k)
                    first_grad = t_.where(first, gmax, first_grad)
                    found = found | first
                    w_new, b_new = wy - eta * gw, by - eta * gb
                    t_new = (1.0 + (1.0 + 4.0 * t * t) ** 0.5) / 2.0
                    mom = (t - 1.0) / t_new
                    wy, by = w_new + mom * (w_new - w), b_new + mom * (b_new - b)
                    w, b, t = w_new, b_new, t_new
                if bool(found.cpu().numpy()):
                    metadata = t_.stack((first_k.to(t_.float64), first_grad.to(t_.float64))).cpu().numpy()
                    peak = float(t_.cuda.max_memory_allocated(self._device)) / 2**20 if cuda else None
                    return BatchFit(
                        chosen_w.to(t_.float64).cpu().numpy(),
                        chosen_b.to(t_.float64).cpu().numpy(),
                        int(metadata[0]),
                        float(metadata[1]),
                        peak,
                    )
                block *= 2
            final_grad = float(gmax.cpu().numpy())
        raise ProbeNotConverged(
            f"the probe solver did not reach tolerance {tolerance} in {max_iter} iterations (largest gradient "
            f"{final_grad:.3g}); raise concepts.probe.max_iter or concepts.probe.l2"
        )

    def logits(self, x: np.ndarray, coef: np.ndarray, intercept: np.ndarray) -> np.ndarray:
        t_ = self._t
        with t_.inference_mode():
            z = (self._on(x) * self._on(coef)).sum(dim=1) + self._on(intercept)
            return np.asarray(z.to(t_.float64).cpu().numpy(), dtype=np.float64)


def make_solver(backend_name: str, device: str, precision: str) -> Solver:
    """`numpy` or `torch` (the S3 worker's backend name, `kernels.make_backend`); `device` is the worker's."""
    if backend_name == "numpy":
        return NumpySolver(precision)
    if backend_name == "torch":
        return TorchSolver(device, precision)
    raise ValueError(f"unknown probe solver backend {backend_name!r}")
