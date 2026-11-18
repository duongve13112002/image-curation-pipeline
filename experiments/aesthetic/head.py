"""Small linear aesthetic head trained on frozen image embeddings."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass(frozen=True)
class HeadSettings:
    seed: int
    epochs: int
    learning_rate: float
    batch_size: int
    device: str

    def __post_init__(self) -> None:
        if type(self.seed) is not int or self.seed < 0:
            raise ValueError("seed must be a nonnegative integer")
        if type(self.epochs) is not int or self.epochs <= 0:
            raise ValueError("epochs must be positive")
        if not math.isfinite(self.learning_rate) or self.learning_rate <= 0:
            raise ValueError("learning rate must be finite and positive")
        if type(self.batch_size) is not int or self.batch_size <= 0:
            raise ValueError("batch size must be positive")
        if not self.device:
            raise ValueError("device is required")


@dataclass(frozen=True)
class HeadResult:
    weights: np.ndarray[Any, Any]
    bias: float
    best_epoch: int
    tune_mse: float
    settings: HeadSettings


def score_head(embeddings: np.ndarray[Any, Any], result: HeadResult) -> np.ndarray[Any, Any]:
    """Score pooled embeddings using the selected fitted head."""
    if embeddings.ndim != 2 or embeddings.shape[1] != result.weights.shape[0]:
        raise ValueError("embedding width does not match head")
    if (
        not np.isfinite(embeddings).all()
        or not np.isfinite(result.weights).all()
        or not math.isfinite(result.bias)
    ):
        raise ValueError("embeddings and head must be finite")
    scores: np.ndarray[Any, Any] = embeddings @ result.weights + result.bias
    if not np.isfinite(scores).all():
        raise ValueError("head produced non-finite scores")
    return scores


def fit_head(
    train_x: np.ndarray[Any, Any],
    train_y: np.ndarray[Any, Any],
    tune_x: np.ndarray[Any, Any],
    tune_y: np.ndarray[Any, Any],
    settings: HeadSettings,
) -> HeadResult:
    """Fit a linear head using minibatch SGD; select the epoch by tune MSE."""
    import torch

    if (
        train_x.ndim != 2
        or tune_x.ndim != 2
        or train_y.ndim != 1
        or tune_y.ndim != 1
        or not train_x.shape[0]
        or not tune_x.shape[0]
        or not train_x.shape[1]
        or train_x.shape[1] != tune_x.shape[1]
        or train_x.shape[0] != train_y.shape[0]
        or tune_x.shape[0] != tune_y.shape[0]
    ):
        raise ValueError("incompatible or empty head arrays")
    if not all(np.isfinite(value).all() for value in (train_x, train_y, tune_x, tune_y)):
        raise ValueError("head arrays must be finite")
    x, y, vx, vy = (
        torch.as_tensor(a, dtype=torch.float32, device=settings.device)
        for a in (train_x, train_y, tune_x, tune_y)
    )
    generator = torch.Generator(device="cpu").manual_seed(settings.seed)
    weights: Any = torch.zeros(
        train_x.shape[1], dtype=torch.float32, device=settings.device, requires_grad=True
    )
    bias: Any = torch.zeros((), dtype=torch.float32, device=settings.device, requires_grad=True)
    best_loss = math.inf
    best_weights: np.ndarray[Any, Any] | None = None
    best_bias = 0.0
    best_epoch = 0
    for epoch in range(settings.epochs):
        order: Any = torch.randperm(len(x), generator=generator)
        for indices in order.split(settings.batch_size):
            selected = indices.to(settings.device)
            loss = ((x[selected] @ weights + bias - y[selected]) ** 2).mean()
            loss.backward()
            with torch.no_grad():
                weights -= settings.learning_rate * weights.grad
                bias -= settings.learning_rate * bias.grad
                weights.grad = None
                bias.grad = None
        with torch.no_grad():
            tune_loss = float(((vx @ weights + bias - vy) ** 2).mean().item())
            if not math.isfinite(tune_loss):
                raise ValueError("training diverged")
            if tune_loss < best_loss:
                best_loss = tune_loss
                best_weights = weights.detach().cpu().numpy().copy()
                best_bias = float(bias.item())
                best_epoch = epoch + 1
    if best_weights is None:
        raise ValueError("training produced no checkpoint")
    return HeadResult(best_weights, best_bias, best_epoch, best_loss, settings)
