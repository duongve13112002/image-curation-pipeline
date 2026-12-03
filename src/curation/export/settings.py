"""Validated settings of stage S9 (docs/stages/S9-export.md). Every value comes from the `export` block of the profile; a
missing, mistyped, unknown or sentinel value is refused with its dotted key (AGENTS.md section 5).

The S9 stage hash covers the `export` block, effective purpose, code version and applicable provenance: the
decisions S9 reads are bound by the input digest, and through their own stage hash and input digest by
every profile key and table S8 read. A storage, runtime or model key therefore never rebuilds the manifest."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from curation.aesthetic import (
    AestheticConfigError,
    AestheticSettings,
    active_vector_settings,
    identity_of,
    model_ref_of,
)
from curation.profile.config import canonical_bytes
from curation.profile.enums import FLAGS, MANIFEST_EXTRA_COLUMNS, OUTCOMES
from curation.profile.sentinels import Sentinel

from .errors import ExportConfigError

# protocol-bound: the two encodings of R-030 (`export.format`) and the file name of each
FORMATS: dict[str, str] = {"parquet": "manifest.parquet", "arrow": "manifest.arrow"}
# protocol-bound: outcomes that have a dedicated key (decisions 65, 66) or are never removed as a whole (R-001);
# `export.remove.outcomes` may not list them. The value is the key that governs the outcome instead.
_NOT_IN_OUTCOMES: dict[str, str] = {
    "no_match": "export.remove.no_match",
    "review": "export.remove.unresolved_review",
    "keep": "export.remove.flags (removing every kept row is never a recall-first choice, R-001)",
}
# artifact-bound: bumped when the manifest layout or the remove rule changes, so every committed S9 shard is rebuilt
# v2 (T-NOREVIEW): the `uncertain` column and report counts; v3 (T-ROOTFREE, decision 307): the report's folder health
# leaves out the files directly in a folder-mode root (no concept folder); v4 (T-CTXGEN): the `generated_tags` column
# and the generated concept and tag counts of the report
CODE_VERSION = b"export.v4"
# protocol-bound: the key of the report and of the manifest's Parquet / Arrow schema metadata that names dev-tested values
# (T-DEVPROV, decision 355); present only when the profile declares `fitted.production_use`
PROVENANCE_KEY = "fitted_provenance"
PURPOSE_KEY = "profile_purpose"  # protocol-bound: effective profile purpose in export artifacts
_KEYS = frozenset({"format", "untagged_folder", "extra_columns", "remove"})
_REMOVE_KEYS = frozenset({"outcomes", "no_match", "unresolved_review", "flags"})


@dataclass(frozen=True, slots=True)
class ExportSettings:
    format: str  # `parquet` or `arrow`
    untagged_folder: str  # read by the apply script; in the stage hash only as part of the export block
    extra_columns: tuple[str, ...]  # in contract order (MANIFEST_EXTRA_COLUMNS), whatever the profile's order
    remove_outcomes: frozenset[str]
    remove_no_match: bool
    remove_unresolved_review: bool
    remove_flags: frozenset[str]
    stage_hash: str
    # canonical JSON of {fitted_origin, production_use, evidence} when the profile declares `fitted.production_use`, else None
    # (the report and the manifest then carry no key and every byte equals that of a profile without `fitted`)
    provenance: str | None = None
    # T-AESSCORE (decision 379): the `aesthetic_score` ranking column; None when the block is absent or disabled (the stage
    # hash, report and manifest bytes are then those of a profile without it)
    aesthetic: AestheticSettings | None = None
    purpose: str | None = None
    config_hash: str | None = None

    @property
    def manifest_file(self) -> str:
        return FORMATS[self.format]

    @classmethod
    def from_values(
        cls,
        values: Mapping[str, Any],
        vector_settings: Mapping[str, Any] | None = None,
        model_ref: str | None = None,
        vlm_identity: Mapping[str, Any] | None = None,
        *,
        config_hash: str | None = None,
    ) -> ExportSettings:
        block = _block(values, "export", "export")
        _no_unknown(block, "export", _KEYS)
        fmt = _get(block, "export", "format")
        if fmt not in FORMATS:
            raise ExportConfigError(f"export.format must be one of {', '.join(FORMATS)}, got {fmt!r}")
        untagged = _get(block, "export", "untagged_folder")
        if not isinstance(untagged, str) or not untagged.strip():
            raise ExportConfigError(f"export.untagged_folder must be a non-empty text, got {untagged!r}")
        extra = _names(block, "export", "extra_columns", MANIFEST_EXTRA_COLUMNS)
        remove = _block(block, "export.remove", "remove")
        _no_unknown(remove, "export.remove", _REMOVE_KEYS)
        outcomes = _names(remove, "export.remove", "outcomes", OUTCOMES)
        for name in outcomes:
            if name in _NOT_IN_OUTCOMES:
                raise ExportConfigError(
                    f"export.remove.outcomes must not list {name!r}: it is governed by {_NOT_IN_OUTCOMES[name]}"
                )
        flags = _names(remove, "export.remove", "flags", FLAGS)
        no_match = _bool(remove, "export.remove", "no_match")
        unresolved = _bool(remove, "export.remove", "unresolved_review")
        provenance = _provenance(values)
        bound = CODE_VERSION + b"\0" + canonical_bytes(block)
        purpose = values.get("purpose")
        if purpose is not None:
            if purpose not in ("production", "smoke"):
                raise ExportConfigError("purpose must be production or smoke")
            bound += b"\0" + canonical_bytes({PURPOSE_KEY: purpose})
        if provenance is not None:  # bound only when present, so a profile without it keeps its stage hash
            bound += b"\0" + provenance.encode("utf-8")
        try:
            aesthetic = AestheticSettings.from_values(values, vector_settings, model_ref, vlm_identity)
        except AestheticConfigError as exc:
            raise ExportConfigError(str(exc)) from exc
        if aesthetic is not None:  # bound only when on, so a profile without the column keeps its stage hash
            bound += b"\0" + aesthetic.bound
        stage_hash = "sha256:" + hashlib.sha256(bound).hexdigest()
        return cls(
            format=fmt,
            untagged_folder=untagged,
            extra_columns=tuple(c for c in MANIFEST_EXTRA_COLUMNS if c in extra),
            remove_outcomes=frozenset(outcomes),
            remove_no_match=no_match,
            remove_unresolved_review=unresolved,
            remove_flags=frozenset(flags),
            stage_hash=stage_hash,
            provenance=provenance,
            aesthetic=aesthetic,
            purpose=purpose,
            config_hash=config_hash,
        )

    @classmethod
    def from_config(cls, config: Any, project_root: Path | None = None) -> ExportSettings:
        """`project_root` is the project the profile belongs to; the `vlm` aesthetic source needs it (no ambient
        working directory is read), every other profile ignores it."""
        from curation.profile import thaw

        values = thaw(config.values)
        fitted = values.get("fitted")
        if (
            values.get("purpose") == "production"
            and isinstance(fitted, Mapping)
            and fitted.get("origin") == "production"
        ):
            if project_root is None:
                raise ExportConfigError(
                    "production fitted export requires the project root for profile binding"
                )
            if any(
                "profile hash" in problem.message for problem in config.check_mode("decide", project_root)
            ):
                raise ExportConfigError("production export evidence profile hash does not match the profile")
        block = values.get("aesthetic")
        enabled = isinstance(block, Mapping) and block.get("enabled") is True
        head = enabled and block.get("source") == "head"
        vlm = enabled and block.get("source") == "vlm" and isinstance(block.get("vlm"), Mapping)
        role = block["vlm"].get("role") if vlm else None
        if isinstance(role, str) and role and project_root is None:
            raise ExportConfigError("aesthetic.source 'vlm' needs the project root to read the VLM role")
        # the S2 vector values (head) or the role and backend identity (vlm) are read from the profile only when the
        # column is on with that source: the off path touches nothing new
        result = cls.from_values(
            values,
            active_vector_settings(config) if head else None,
            model_ref_of(config) if head else None,
            identity_of(config, role, project_root)
            if isinstance(role, str) and role and project_root
            else None,
            config_hash=config.config_hash(),
        )
        if head and result.aesthetic is not None:
            from curation.gpu_pass import GpuPassSettings

            result = replace(
                result, aesthetic=replace(result.aesthetic, gpu_settings=GpuPassSettings.from_config(config))
            )
        return result


def _provenance(values: Mapping[str, Any]) -> str | None:
    """The provenance of dev-tested values a profile declares (`fitted.production_use`), as canonical JSON, else None."""
    fitted = values.get("fitted")
    if not isinstance(fitted, Mapping) or not isinstance(fitted.get("production_use"), Mapping):
        return None
    evidence = fitted.get("evidence")
    doc = {
        "fitted_origin": fitted.get("origin"),
        "production_use": dict(fitted["production_use"]),
        "evidence": list(evidence) if isinstance(evidence, list | tuple) else [],
    }
    return json.dumps(doc, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _block(values: Mapping[str, Any], where: str, key: str) -> Mapping[str, Any]:
    if key not in values:
        raise ExportConfigError(f"{where} is missing")
    block = values[key]
    if not isinstance(block, Mapping):
        raise ExportConfigError(f"{where} must be a mapping")
    return block


def _no_unknown(block: Mapping[str, Any], where: str, known: frozenset[str]) -> None:
    unknown = sorted(str(k) for k in block if k not in known)
    if unknown:
        raise ExportConfigError(f"{where} has unknown keys: {', '.join(unknown)}")


def _get(block: Mapping[str, Any], where: str, key: str) -> Any:
    if key not in block:
        raise ExportConfigError(f"{where}.{key} is missing")
    value = block[key]
    if isinstance(value, Sentinel):
        raise ExportConfigError(f"{where}.{key} holds the sentinel {value.name!r}; S9 needs a real value")
    if value is None:
        raise ExportConfigError(f"{where}.{key} must not be null")
    return value


def _bool(block: Mapping[str, Any], where: str, key: str) -> bool:
    value = _get(block, where, key)
    if not isinstance(value, bool):
        raise ExportConfigError(f"{where}.{key} must be true or false, got {value!r}")
    return value


def _names(block: Mapping[str, Any], where: str, key: str, allowed: Sequence[str]) -> list[str]:
    value = _get(block, where, key)
    if not isinstance(value, list | tuple):
        raise ExportConfigError(f"{where}.{key} must be a list, got {value!r}")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str) or item not in allowed:
            raise ExportConfigError(f"{where}.{key}: {item!r} is not one of {', '.join(allowed)}")
        if item in out:
            raise ExportConfigError(f"{where}.{key} lists {item!r} twice")
        out.append(item)
    return out
