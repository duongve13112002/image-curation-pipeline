"""Validated settings of the `aesthetic` block (T-AESSCORE phase B, decision 379): the optional `aesthetic_score` ranking
column of the S9 manifest. Ranking only: the value never reaches S8 (no reject, flag or reason) and never the apply script.

`enabled: false` (or no block at all) returns None: nothing is bound into any stage hash, so every table and manifest byte
equals that of a profile without the block (decision 373). `source` is a profile choice: `head` (a linear head over the S2
embedding, this package) or `vlm` (a separately committed rating request and fitted score mapping)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from curation.profile.config import canonical_bytes
from curation.profile.sentinels import Sentinel

# protocol-bound: the two sources the profile may name, and the column the S9 manifest gains
SOURCES: tuple[str, ...] = ("head", "vlm")
COLUMN = "aesthetic_score"
# artifact-bound: bumped when the scoring rule or the binding layout changes, so every export is rebuilt
CODE_VERSION = b"aesthetic.v1"
_KEYS = frozenset({"enabled", "source", "head", "vlm"})
_HEAD_KEYS = frozenset({"path", "sha256"})
_VLM_KEYS = frozenset({"role", "prompt", "scores"})
_DIGEST = re.compile(r"[0-9a-f]{64}")


class AestheticConfigError(ValueError):
    """The `aesthetic` block, its head file or its binding is refused; the message names the key or the difference."""


@dataclass(frozen=True, slots=True)
class VlmRef:
    """The `vlm` source of the block: the role, the two pinned files and what an answer means (`vlm.identity_of`)."""

    role: str  # `vlm.roles.<role>`: the backend, sampling and prompt id of the rating call
    prompt_path: str  # project-relative versioned prompt file (prompts/<id>.md)
    prompt_sha256: str
    scores_path: str  # project-relative fitted letter scores (Parquet, one record)
    scores_sha256: str
    identity: Mapping[str, Any]  # role, backend and image preparation of the ACTIVE profile (plain JSON)


@dataclass(frozen=True, slots=True)
class AestheticSettings:
    source: str  # `head` or `vlm`
    head_path: str  # project-relative path of the head Parquet file ("" for source `vlm`)
    head_sha256: str  # SHA-256 of that file (checked at load; artifact identity)
    vector_settings: Mapping[
        str, Any
    ]  # the S2 vector values of the ACTIVE profile (what the head must be bound to)
    model_ref: str  # the `model_id` column S2 writes for the main embedding (repository, revision, weight-file digest)
    vlm: VlmRef | None = None  # set exactly when source is `vlm`
    gpu_settings: Any = None  # active S2 settings, used only to validate committed embeddings

    @property
    def bound(self) -> bytes:
        """Canonical bytes appended to the S9 stage hash: the block, the code version and the active S2 vector values
        (source `head`) or the role, backend identity and the two pinned files (source `vlm`)."""
        if self.vlm is not None:
            v = self.vlm
            doc: dict[str, Any] = {
                "source": self.source,
                "role": v.role,
                "prompt_path": v.prompt_path,
                "prompt_sha256": v.prompt_sha256,
                "scores_path": v.scores_path,
                "scores_sha256": v.scores_sha256,
                "identity": dict(v.identity),
            }
            return CODE_VERSION + b"\0" + canonical_bytes(doc)
        doc = {
            "source": self.source,
            "head_path": self.head_path,
            "head_sha256": self.head_sha256,
            "vector_settings": dict(self.vector_settings),
            "model_ref": self.model_ref,
        }
        return CODE_VERSION + b"\0" + canonical_bytes(doc)

    @classmethod
    def from_values(
        cls,
        values: Mapping[str, Any],
        vector_settings: Mapping[str, Any] | None,
        model_ref: str | None = None,
        vlm_identity: Mapping[str, Any] | None = None,
    ) -> AestheticSettings | None:
        """None when the block is absent or `enabled` is false (still validated when present). `vector_settings` and
        `model_ref` are the active profile's S2 values (`head.active_vector_settings`, `head.model_ref_of`); required when
        the block is enabled with source `head`. `vlm_identity` (`vlm.identity_of`) is required with source `vlm`."""
        block = values.get("aesthetic")
        if block is None:
            return None
        if not isinstance(block, Mapping):
            raise AestheticConfigError("aesthetic must be a mapping")
        unknown = sorted(str(k) for k in block if k not in _KEYS)
        if unknown:
            raise AestheticConfigError(f"aesthetic has unknown keys: {', '.join(unknown)}")
        enabled = _get(block, "enabled")
        if not isinstance(enabled, bool):
            raise AestheticConfigError(f"aesthetic.enabled must be true or false, got {enabled!r}")
        source = _get(block, "source")
        if not isinstance(source, str) or source not in SOURCES:
            raise AestheticConfigError(
                f"aesthetic.source must be one of {', '.join(SOURCES)}, got {source!r}"
            )
        head = block.get("head")
        if head is not None and (not isinstance(head, Mapping) or set(head) - _HEAD_KEYS):
            raise AestheticConfigError(
                f"aesthetic.head must be a mapping with keys {sorted(_HEAD_KEYS)} or null"
            )
        if not enabled:
            return None
        if source == "vlm":
            return cls._vlm(block, vlm_identity)
        if head is None:
            raise AestheticConfigError("aesthetic.head is required when aesthetic.source is 'head'")
        path, digest = _get(head, "head.path", "path"), _get(head, "head.sha256", "sha256")
        if not isinstance(path, str) or not path.strip():
            raise AestheticConfigError(f"aesthetic.head.path must be a non-empty text, got {path!r}")
        if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
            raise AestheticConfigError("aesthetic.head.sha256 must be 64 lowercase hex digits")
        if vector_settings is None or model_ref is None:
            raise AestheticConfigError("aesthetic is enabled: build its settings from the profile config")
        return cls(source, path, digest, dict(vector_settings), model_ref)

    @classmethod
    def _vlm(cls, block: Mapping[str, Any], identity: Mapping[str, Any] | None) -> AestheticSettings:
        vlm = block.get("vlm")
        if not isinstance(vlm, Mapping):
            raise AestheticConfigError("aesthetic.vlm is required when aesthetic.source is 'vlm'")
        unknown = sorted(str(k) for k in vlm if k not in _VLM_KEYS)
        if unknown:
            raise AestheticConfigError(f"aesthetic.vlm has unknown keys: {', '.join(unknown)}")
        role = _get(vlm, "vlm.role", "role")
        if not isinstance(role, str) or not role.strip():
            raise AestheticConfigError(f"aesthetic.vlm.role must be a non-empty text, got {role!r}")
        files: dict[str, tuple[str, str]] = {}
        for name in ("prompt", "scores"):
            entry = _get(vlm, f"vlm.{name}", name)
            if not isinstance(entry, Mapping) or set(entry) != _HEAD_KEYS:
                raise AestheticConfigError(
                    f"aesthetic.vlm.{name} must be a mapping with keys {sorted(_HEAD_KEYS)}"
                )
            path = _get(entry, f"vlm.{name}.path", "path")
            digest = _get(entry, f"vlm.{name}.sha256", "sha256")
            if not isinstance(path, str) or not path.strip():
                raise AestheticConfigError(
                    f"aesthetic.vlm.{name}.path must be a non-empty text, got {path!r}"
                )
            if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
                raise AestheticConfigError(f"aesthetic.vlm.{name}.sha256 must be 64 lowercase hex digits")
            files[name] = (path, digest)
        if identity is None:
            raise AestheticConfigError("aesthetic is enabled: build its settings from the profile config")
        ref = VlmRef(
            role,
            files["prompt"][0],
            files["prompt"][1],
            files["scores"][0],
            files["scores"][1],
            dict(identity),
        )
        return cls("vlm", "", "", {}, "", ref)


def _get(block: Mapping[str, Any], key: str, name: str | None = None) -> Any:
    name = name or key
    if name not in block:
        raise AestheticConfigError(f"aesthetic.{key} is missing")
    value = block[name]
    if isinstance(value, Sentinel):
        raise AestheticConfigError(
            f"aesthetic.{key} holds the sentinel {value.name!r}; it needs a real value"
        )
    if value is None:
        raise AestheticConfigError(f"aesthetic.{key} must not be null")
    return value
