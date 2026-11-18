"""The author's v2.5 scoring head and normalized pooled-feature contract."""

from typing import cast

import torch
from torch import nn


class V25Head(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        # Artifact-bound layout from N026; checkpoint tensors are bfloat16.
        self.scoring_head = nn.Sequential(
            nn.Linear(1152, 1024),
            nn.Dropout(0.5),
            nn.Linear(1024, 128),
            nn.Dropout(0.5),
            nn.Linear(128, 64),
            nn.Dropout(0.5),
            nn.Linear(64, 16),
            nn.Dropout(0.2),
            nn.Linear(16, 1),
        )
        self.to(dtype=torch.bfloat16)

    def forward(self, pooled: torch.Tensor) -> torch.Tensor:
        norm = torch.linalg.vector_norm(pooled, dim=-1, keepdim=True)
        if not bool(torch.isfinite(pooled).all()) or bool((norm == 0).any()):
            raise ValueError("pooled features must be finite and nonzero")
        normalized = (pooled / norm).to(dtype=self.scoring_head[0].weight.dtype)
        return cast(torch.Tensor, self.scoring_head(normalized))
