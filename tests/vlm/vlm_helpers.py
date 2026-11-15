"""Helpers of the VLM tests (test-only code, never imported by the package).

Profiles are built with the real loader from the shipped example profiles (the helper of `tests/profile`), so every
settings test starts from a profile the loader accepts. Key files are DUMMY files in the test's own temporary
project root; the real `.secrets/` folder of the repository is never read."""

from __future__ import annotations

import copy
import io
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PIL import Image

_TESTS = Path(__file__).resolve().parents[1]
for _sub in ("profile", "storage"):
    _path = str(_TESTS / _sub)
    if _path not in sys.path:
        sys.path.insert(0, _path)

from curation.profile import Config  # noqa: E402
from curation.profile.config import thaw  # noqa: E402
from curation.vlm import VlmSettings  # noqa: E402
from profile_helpers import load_data, make_root, ready_data  # noqa: E402

DUMMY_KEYS = {
    "cloud_claude": ".secrets/claude.api-key",  # the dev example's names (decisions 233, 236)
    "cloud_gemini": ".secrets/gemini.api-key",
    "main": ".secrets/main.key",
}
LETTERS = ("A", "B", "C", "D")
FOUR = {"A": 0.05, "B": 0.1, "C": 0.7, "D": 0.15}


def write_key(root: Path, rel: str, value: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value + "\n", encoding="utf-8")
    return path


def make_profile(
    root: Path,
    *,
    urls: dict[str, str] | None = None,
    scorer: str = "main",
    budgets: dict[str, int] | None = None,
    tweak: Callable[[dict[str, Any]], None] | None = None,
) -> Config:
    """A ready profile whose backends point to the given double URLs (backend name -> base URL)."""
    data = copy.deepcopy(ready_data(root))
    vlm = data["vlm"]
    for name, url in (urls or {}).items():
        if name == "main":
            vlm["backends"][name]["base_urls"] = [url.rstrip("/") + "/v1"]
        else:
            vlm["backends"][name]["base_urls"] = [url]
    for backend in vlm["backends"].values():
        backend["timeout_s"] = 5
        backend["retries"] = {
            "max": 2,
            "backoff_s": 0.0,
            "retry_429_without_retry_after": True,
            "max_retry_after_s": 30,
            "jitter": 0.0,
            "backoff_shape": "linear",
        }
        backend["max_concurrency"] = 4
    vlm["budget_calls"].update(budgets or {})
    vlm["roles"]["scorer"]["backend"] = scorer
    if tweak is not None:
        tweak(data)
    return load_data(root, data)


def make_settings(root: Path, roles: tuple[str, ...] = ("scorer",), **kw: Any) -> VlmSettings:
    return VlmSettings.from_config(make_profile(root, **kw), root, roles)


class DictConfig:
    """A mutable stand-in for `Config` with the same `.get`, so a test can put a sentinel or a bad value anywhere."""

    def __init__(self, values: dict[str, Any]) -> None:
        self.values = values

    def get(self, dotted: str) -> Any:
        cur: Any = self.values
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                raise KeyError(f"no key {dotted!r}")
            cur = cur[part]
        return cur

    def set(self, dotted: str, value: Any) -> DictConfig:
        *head, last = dotted.split(".")
        cur = self.values
        for part in head:
            cur = cur[part]
        cur[last] = value
        return self

    def delete(self, dotted: str) -> DictConfig:
        *head, last = dotted.split(".")
        cur = self.values
        for part in head:
            cur = cur[part]
        del cur[last]
        return self


def dict_config(root: Path, **kw: Any) -> DictConfig:
    return DictConfig(thaw(make_profile(root, **kw).values))


def new_root(base: Path) -> Path:
    return make_root(base / "project")


_DEFAULT_COLOR: dict[str, Any] = {"RGB": (10, 120, 200), "RGBA": (10, 120, 200, 128), "L": 128}


def image_bytes(
    size: tuple[int, int] = (64, 32), fmt: str = "PNG", mode: str = "RGB", color: Any = None
) -> bytes:
    img = Image.new(mode, size, color if color is not None else _DEFAULT_COLOR[mode])
    out = io.BytesIO()
    img.save(out, format=fmt)
    return out.getvalue()
