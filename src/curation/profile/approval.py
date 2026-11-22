"""Expose the complete validated profile to the run approval gate."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import Config, to_json_data
from .load import load_profile


@dataclass(frozen=True)
class ApprovalSettings:
    config: Config

    def model_dump(self, *, mode: str) -> dict[str, Any]:
        if mode != "json":
            raise ValueError("approval settings require JSON mode")
        return dict(to_json_data(self.config.values))


@dataclass(frozen=True)
class ApprovalProfile:
    settings: ApprovalSettings


def load_runtime_settings(profile: str, root: Path) -> ApprovalProfile:
    return ApprovalProfile(ApprovalSettings(load_profile(profile, project_root=root)))
