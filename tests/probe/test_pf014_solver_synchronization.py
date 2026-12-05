"""PF-014: synchronize logarithmically and preserve the first serial solution."""

from typing import Any

import numpy as np
import pytest

from curation.probe.errors import ProbeNotConverged
from curation.probe.solver import TorchSolver

# every test drives TorchSolver; an environment without torch (the CPU CI profile) skips the module cleanly
torch = pytest.importorskip("torch")


def test_float32_gradient_compares_to_float64_tolerance() -> None:
    x = np.array([[1.0]], dtype=np.float32)
    y = np.array([[0.0]], dtype=np.float32)
    s = np.array([[1.0]], dtype=np.float32)
    tolerance = float(np.nextafter(np.float64(0.5), np.float64(1.0)))
    fit = TorchSolver("cpu", "float32").fit(x, y, s, l2=0.1, max_iter=1, tolerance=tolerance)
    assert fit.iterations == 1
    assert fit.max_grad == 0.5


def test_gradient_equal_to_tolerance_does_not_converge() -> None:
    x = np.array([[1.0]], dtype=np.float32)
    y = np.array([[0.0]], dtype=np.float32)
    s = np.array([[1.0]], dtype=np.float32)
    with pytest.raises(ProbeNotConverged):
        TorchSolver("cpu", "float32").fit(x, y, s, l2=0.1, max_iter=1, tolerance=0.5)


def test_solver_does_not_extract_scalar_each_iteration(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    transfers = 0
    original_item, original_cpu = torch.Tensor.item, torch.Tensor.cpu

    def counted_item(tensor: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        return original_item(tensor, *args, **kwargs)

    def counted_cpu(tensor: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal transfers
        transfers += 1
        return original_cpu(tensor, *args, **kwargs)

    x = np.array([[1.0, 0.0], [-1.0, 0.0]], dtype=np.float32)
    y = np.array([[1.0, 0.0]], dtype=np.float32)
    s = np.array([[0.5, 0.5]], dtype=np.float32)
    xs, ys, ss = (torch.from_numpy(a) for a in (x, y, s))
    w, b = torch.zeros((1, 2)), torch.zeros(1)
    wy, by = w.clone(), b.clone()
    t = 1.0
    for _k in range(1, 201):
        r = ss * (torch.sigmoid(wy @ xs.T + by[:, None]) - ys)
        gw, gb = r @ xs + 0.1 * wy, r.sum(dim=1)
        grad = float(torch.maximum(gw.abs().max(), gb.abs().max()).item())
        if grad < 1e-4:
            break
        wn, bn = wy - (1 / 0.6) * gw, by - (1 / 0.6) * gb
        tn = (1 + (1 + 4 * t * t) ** 0.5) / 2
        wy, by = wn + (t - 1) / tn * (wn - w), bn + (t - 1) / tn * (bn - b)
        w, b, t = wn, bn, tn
    monkeypatch.setattr(torch.Tensor, "item", counted_item)
    monkeypatch.setattr(torch.Tensor, "cpu", counted_cpu)
    fit = TorchSolver("cpu", "float32").fit(x, y, s, l2=0.1, max_iter=200, tolerance=1e-4)
    assert fit.iterations > 2
    assert calls <= 1
    assert transfers <= fit.iterations.bit_length() + 3
    assert fit.iterations == _k and fit.max_grad == grad
    assert np.array_equal(fit.coef, wy.numpy().astype(np.float64))
    assert np.array_equal(fit.intercept, by.numpy().astype(np.float64))
