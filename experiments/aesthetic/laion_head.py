"""The LAION predictor head architecture from the installed pyiqa implementation."""

from __future__ import annotations

from typing import cast

import torch
from torch import nn


class LaionHead(nn.Module):
    def __init__(self, input_size: int) -> None:
        super().__init__()
        if type(input_size) is not int or input_size <= 0:
            raise ValueError("head input size must be positive")
        # Artifact-bound layer layout: pyiqa 0.1.16 laion_aes_arch.MLP.
        self.layers = nn.Sequential(
            nn.Linear(input_size, 1024),
            nn.Dropout(0.2),
            nn.Linear(1024, 128),
            nn.Dropout(0.2),
            nn.Linear(128, 64),
            nn.Dropout(0.1),
            nn.Linear(64, 16),
            nn.Linear(16, 1),
        )

    def forward(self, values: torch.Tensor) -> torch.Tensor:
        return cast(torch.Tensor, self.layers(values))
