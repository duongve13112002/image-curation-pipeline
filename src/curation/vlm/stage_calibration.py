"""The calibration of the S7 verifier probability: a fitted artifact (`vlm_calibration.v2`, contracts/schemas) that maps the
raw `P_present` of one answer to a calibrated probability, per (scoring mode, provider, model id, model revision,
prompt id, `vlm.image_max_side`, image source, request identity and request kind group). A calibration never transfers between modes, models,
prompts, image sizes or request kinds (VLM_VERIFIER_RULES 3, 6 and 7; docs/stages/S7-vlm.md; T-VLMKINDS: own, candidate
and keyword requests have different answer populations, so a map fitted on one degrades another), so the key is exact
and a missing entry is `None`, never a neighbour's. The `fit` mode (T-022b) writes the file; nothing here fits anything
or thresholds at 0.5."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

import numpy as np

# re-exported: S7's callers import them here
from curation.cuts import CUT_TOLERANCE as CUT_TOLERANCE
from curation.cuts import at_or_above as at_or_above
from curation.profile.enums import USE_ADJUDICATE as USE_ADJUDICATE
from curation.profile.enums import USE_COLLECT as USE_COLLECT
from curation.profile.enums import VLM_DIGEST_KEY as VLM_DIGEST_KEY
from curation.profile.enums import VLM_USE_KEY as VLM_USE_KEY
from curation.router.artifact import body_sha256, is_number, load_json
from curation.storage import Storage

from .errors import VlmConfigError

SCHEMA_ID = "vlm_calibration.v2"  # protocol-bound: the artifact format id
RETIRED_SCHEMA_IDS = (
    "vlm_calibration.v0",
    "vlm_calibration.v1",
)  # protocol-bound: the format before the request kind entered the key (T-VLMKINDS)
IMAGE_SOURCE_ORIGINAL = (
    "original"  # protocol-bound: S7 sends the original image, prepared by `vlm.image_max_side`
)
METHODS = ("platt", "isotonic")  # protocol-bound: the maps the artifact format carries
COLLECT_FIT_ID = "collect-identity"  # artifact-bound: `identity.fit_id` of the collection file (T-022b)
KEY_FIELDS = (
    "scoring_mode",
    "provider",
    "model_id",
    "model_revision",
    "prompt_id",
    "image_max_side",
    "image_source",
    "request_identity",
    "request_kind",  # the calibration group of the request kind (`vlm.stage.calibration_kinds`), not the raw kind
)

Key = tuple[str, str, str, str | None, str, int | None, str, str, str]


class CalibrationError(VlmConfigError):
    """The calibration file is missing, malformed or does not fit this run."""


@dataclass(frozen=True, slots=True)
class Entry:
    key: Key
    method: str
    a: float
    b: float
    x: tuple[float, ...]
    y: tuple[float, ...]

    def apply(self, raw: float) -> float:
        if self.method == "platt":
            z = self.a * raw + self.b
            return float(1.0 / (1.0 + np.exp(-z))) if z >= 0 else float(np.exp(z) / (1.0 + np.exp(z)))
        return float(np.interp(raw, self.x, self.y))


@dataclass(frozen=True, slots=True)
class Calibration:
    sha256: str
    fit_id: str
    evidence_report: str
    entries: dict[Key, Entry]

    def has(self, key: Key) -> bool:
        return key in self.entries

    @property
    def collect(self) -> bool:
        """The identity map of a collection run (`python -m curation.fit collect-artifact`): it exists so the stage can
        start and keep the raw answers for the fit. It never gives a probability, so no decision can read one from it."""
        return self.fit_id == COLLECT_FIT_ID

    def calibrate(self, key: Key, raw: float) -> float | None:
        """The calibrated probability, or None when no entry exists for exactly this key (and always None for the
        collection file: the rows keep `raw_p_present` and stay unadjudicated)."""
        entry = self.entries.get(key)
        return None if entry is None or self.collect else entry.apply(raw)


def load_calibration(store: Storage, name: str) -> Calibration:
    return parse_calibration(load_json(store, name, "vlm.stage.calibration_artifact", CalibrationError))


# T-VLMCAL (decision 513): which file S7 may read is bound by the profile, not by the file name alone. `calibration_use`
# says whether the run collects raw answers (the identity file) or adjudicates (a fitted file); `calibration_sha256` is the
# canonical-body digest of the file the fit wrote (`fit/artifacts.py`), adopted by the fit's overlay with the name.
# protocol-bound: the `calibration_use` tokens and profile keys (defined once in `curation.profile.enums`)
CALIBRATION_USES = (USE_COLLECT, USE_ADJUDICATE)
DIGEST_PATTERN = r"sha256:[0-9a-f]{64}"  # protocol-bound: `body_sha256` form
# protocol-bound: S7 chunk `hash_parts` names; `request` is the digest of `stage.request_identity` (fix round 1, F2)
PART_CALIBRATION, PART_USE, PART_REQUEST = "calibration", "calibration_use", "request"


@dataclass(frozen=True, slots=True)
class VlmBinding:
    """The profile's binding of the S7 calibration: the use and the digest (None while the digest is still `fit_from_gt`,
    allowed only under `collect`)."""

    use: str
    sha256: str | None

    def hash_parts(self) -> dict[str, str]:
        """The chunk `hash_parts` an S7 chunk written under this binding carries (S8 compares them, F4)."""
        if self.sha256 is None:
            raise CalibrationError(f"{VLM_DIGEST_KEY}: no digest, so no chunk binding exists")
        return {PART_CALIBRATION: self.sha256, PART_USE: use_digest(self.use)}


def use_digest(use: str) -> str:
    return "sha256:" + hashlib.sha256(f"vlm.calibration_use:{use}".encode()).hexdigest()


def check_binding(calibration: Calibration, binding: VlmBinding, name: str) -> None:
    """Refuse a file the profile does not bind: under `adjudicate` only a fitted file whose `sha256` member is the
    profile's digest; under `collect` only the collection identity file (and its digest when one is given)."""
    where = f"vlm calibration {name!r} (fit_id {calibration.fit_id!r}, sha256 {calibration.sha256})"
    if binding.use == USE_ADJUDICATE:
        if calibration.collect:
            raise CalibrationError(
                f"{where}: is the collection identity map, but {VLM_USE_KEY} is {USE_ADJUDICATE!r}; it gives no "
                "probability: point the profile at the fitted file through the fit overlay (name, digest and use together)"
            )
        if binding.sha256 is None:
            raise CalibrationError(
                f"{where}: {VLM_DIGEST_KEY} holds the sentinel 'fit_from_gt' under {VLM_USE_KEY} {USE_ADJUDICATE!r}: "
                "the fit overlay sets it with the name; a profile without that overlay never adjudicates"
            )
    elif binding.use == USE_COLLECT:
        if not calibration.collect:
            raise CalibrationError(
                f"{where}: is a fitted map, but {VLM_USE_KEY} is {USE_COLLECT!r}, which reads only the collection "
                "identity file (`python -m curation.fit collect-artifact`); adjudicate through the fit overlay instead"
            )
    else:
        raise CalibrationError(
            f"{VLM_USE_KEY}: expected one of {', '.join(CALIBRATION_USES)}, got {binding.use!r}"
        )
    if binding.sha256 is not None and binding.sha256 != calibration.sha256:
        raise CalibrationError(
            f"{where}: {VLM_DIGEST_KEY} expects {binding.sha256}, the file holds {calibration.sha256}: the file is not "
            "the one the fit adopted (another fit, a copy or a rewrite); rerun the fit or restore the file"
        )


def parse_calibration(doc: dict[str, Any]) -> Calibration:
    where = "vlm calibration"
    if doc.get("schema") in RETIRED_SCHEMA_IDS:
        raise CalibrationError(
            f"{where}: schema {doc.get('schema')!r} lacks request_identity (and v0 lacks request_kind); "
            f"rerun `python -m curation.fit collect-artifact` for collection or refit the fitted artifact "
            f"to produce {SCHEMA_ID!r}"
        )
    if doc.get("schema") != SCHEMA_ID:
        raise CalibrationError(f"{where}: schema must be {SCHEMA_ID!r}, got {doc.get('schema')!r}")
    if set(doc) != {"schema", "identity", "entries", "sha256"}:
        raise CalibrationError(f"{where}: members must be exactly schema, identity, entries and sha256")
    if doc["sha256"] != body_sha256(doc):
        raise CalibrationError(
            f"{where}: sha256 does not match the body (the file was changed or is incomplete)"
        )
    ident = doc["identity"]
    if not isinstance(ident, dict) or set(ident) != {"fit_id", "evidence_report"}:
        raise CalibrationError(f"{where}: identity must hold fit_id and evidence_report")
    if not all(isinstance(v, str) and v for v in ident.values()):
        raise CalibrationError(f"{where}: identity values must be non-empty texts")
    raw_entries = doc["entries"]
    if not isinstance(raw_entries, list) or not raw_entries:
        raise CalibrationError(f"{where}: entries must be a non-empty list")
    entries: dict[Key, Entry] = {}
    for i, raw in enumerate(raw_entries):
        entry = _entry(raw, f"{where} entry {i}")
        if entry.key in entries:
            raise CalibrationError(f"{where}: entry {i} repeats the key {entry.key!r}")
        entries[entry.key] = entry
    return Calibration(doc["sha256"], ident["fit_id"], ident["evidence_report"], entries)


def _entry(raw: Any, where: str) -> Entry:
    if not isinstance(raw, dict) or "key" not in raw or "method" not in raw:
        raise CalibrationError(f"{where}: must hold key and method")
    key_raw = raw["key"]
    if not isinstance(key_raw, dict) or set(key_raw) != set(KEY_FIELDS):
        raise CalibrationError(f"{where}: key must hold exactly {list(KEY_FIELDS)!r}; refit the calibration")
    if (
        not isinstance(key_raw["request_identity"], str)
        or re.fullmatch(DIGEST_PATTERN, key_raw["request_identity"]) is None
    ):
        raise CalibrationError(
            f"{where}: key.request_identity must be a sha256 digest; refit the calibration"
        )
    side = key_raw["image_max_side"]
    if side is not None and (isinstance(side, bool) or not isinstance(side, int) or side < 1):
        raise CalibrationError(f"{where}: key.image_max_side must be null or a positive integer")
    for f in ("scoring_mode", "provider", "model_id", "prompt_id", "image_source", "request_kind"):
        if not isinstance(key_raw[f], str) or not key_raw[f]:
            raise CalibrationError(f"{where}: key.{f} must be a non-empty text")
    revision = key_raw["model_revision"]
    if revision is not None and (not isinstance(revision, str) or not revision):
        raise CalibrationError(f"{where}: key.model_revision must be null or a non-empty text")
    key: Key = (
        key_raw["scoring_mode"],
        key_raw["provider"],
        key_raw["model_id"],
        revision,
        key_raw["prompt_id"],
        side,
        key_raw["image_source"],
        key_raw["request_identity"],
        key_raw["request_kind"],
    )
    method = raw["method"]
    if method == "platt":
        if set(raw) != {"key", "method", "a", "b"} or not (is_number(raw["a"]) and is_number(raw["b"])):
            raise CalibrationError(f"{where}: a platt entry holds key, method and finite a and b")
        return Entry(key, method, float(raw["a"]), float(raw["b"]), (), ())
    if method == "isotonic":
        if set(raw) != {"key", "method", "x", "y"}:
            raise CalibrationError(f"{where}: an isotonic entry holds key, method, x and y")
        x, y = raw["x"], raw["y"]
        if (
            not isinstance(x, list)
            or not isinstance(y, list)
            or len(x) != len(y)
            or len(x) < 2
            or not all(is_number(v) for v in (*x, *y))
        ):
            raise CalibrationError(
                f"{where}: x and y must be lists of at least 2 finite numbers of one length"
            )
        if any(b <= a for a, b in zip(x, x[1:], strict=False)) or not 0 <= x[0] or x[-1] > 1:
            raise CalibrationError(f"{where}: x must be strictly increasing inside [0, 1]")
        if any(b < a for a, b in zip(y, y[1:], strict=False)) or y[0] < 0 or y[-1] > 1:
            raise CalibrationError(f"{where}: y must be non-decreasing inside [0, 1]")
        return Entry(key, method, 0.0, 0.0, tuple(float(v) for v in x), tuple(float(v) for v in y))
    raise CalibrationError(f"{where}: method must be one of {', '.join(METHODS)}, got {method!r}")
