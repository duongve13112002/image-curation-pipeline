"""The fitted probe calibrator `probe_calibrator.v0` (T-032; contracts/schemas/probe_calibrator.v0.schema.json): a Platt
map from the out-of-fold logit to `p_probe`, written by `python -m curation.fit.probe` under the data root and bound to
the embedding model S3 scored with and to the probe's result settings (`ProbeSettings.view`). S6 refuses a file fitted
for another model or other probe settings, and a missing file while any probe cut is fitted (decision 138 analogue)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from curation.router.artifact import body_sha256, is_number, missing_artifact, parse_json
from curation.storage import ObjectNotFound, Storage

from .errors import ProbeCalibratorError
from .settings import ProbeSettings

SCHEMA_ID = "probe_calibrator.v0"  # protocol-bound
KIND = "platt"  # protocol-bound: the one map family the file carries
MEMBERS = {"schema", "kind", "a", "b", "model_id", "probe", "evidence", "sha256"}


@dataclass(frozen=True)
class ProbeCalibrator:
    a: float
    b: float
    sha256: str

    def p(self, logit: float | None) -> float | None:
        if logit is None:
            return None
        return 0.5 * (1.0 + math.tanh(0.5 * (self.a * logit + self.b)))  # the stable sigmoid


def build_doc(
    a: float, b: float, *, model_id: str, probe: ProbeSettings, evidence: dict[str, Any]
) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "schema": SCHEMA_ID,
        "kind": KIND,
        "a": float(a),
        "b": float(b),
        "model_id": model_id,
        "probe": probe.view(),
        "evidence": evidence,
    }
    doc["sha256"] = body_sha256(doc)
    return doc


def parse_doc(doc: dict[str, Any], probe: ProbeSettings, *, model_id: str) -> ProbeCalibrator:
    where = "probe calibrator"
    if doc.get("schema") != SCHEMA_ID:
        raise ProbeCalibratorError(f"{where}: schema must be {SCHEMA_ID!r}, got {doc.get('schema')!r}")
    if set(doc) != MEMBERS:
        raise ProbeCalibratorError(f"{where}: members must be exactly {sorted(MEMBERS)}, got {sorted(doc)}")
    if doc["sha256"] != body_sha256(doc):
        raise ProbeCalibratorError(f"{where}: sha256 does not match the body (changed or incomplete file)")
    if doc["kind"] != KIND:
        raise ProbeCalibratorError(f"{where}: kind must be {KIND!r}, got {doc['kind']!r}")
    if not is_number(doc["a"]) or not is_number(doc["b"]) or not doc["a"] > 0:
        raise ProbeCalibratorError(f"{where}: a and b must be finite numbers and a above 0")
    if doc["model_id"] != model_id:
        raise ProbeCalibratorError(
            f"{where}: fitted on embedding model {doc['model_id']!r}, but S3 scored with {model_id!r}: refit (R-004)"
        )
    if doc["probe"] != probe.view():
        old_hard = doc["probe"].get("hard_negatives") if isinstance(doc["probe"], dict) else None
        new_hard = probe.view().get("hard_negatives")
        if (
            isinstance(old_hard, dict)
            and isinstance(new_hard, dict)
            and old_hard.get("centroid_revision") != new_hard.get("centroid_revision")
        ):
            raise ProbeCalibratorError(
                f"{where}: fitted with an older hard-negative centroid revision "
                f"({old_hard.get('centroid_revision')!r} vs {new_hard.get('centroid_revision')!r}); "
                "refit with `python -m curation.fit.probe` (R-004)"
            )
        raise ProbeCalibratorError(
            f"{where}: fitted for other concepts.probe settings than the profile's; "
            "refit with `python -m curation.fit.probe` (R-004)"
        )
    return ProbeCalibrator(float(doc["a"]), float(doc["b"]), doc["sha256"])


def load_probe_calibrator(
    store: Storage, probe: ProbeSettings, *, model_id: str, required: bool
) -> ProbeCalibrator | None:
    """The calibrator, or None when the file is absent and no probe cut is fitted (`required` False): then every
    `p_probe` is null and every probe use inert."""
    return probe_calibrator_from(
        read_probe_artifact(store, probe), probe, model_id=model_id, required=required
    )


def read_probe_artifact(store: Storage, probe: ProbeSettings) -> bytes | None:
    """The bytes of `concepts.probe.calibrator_artifact` in the store, or None without the file: the ONE read a caller
    parses and hashes (T-032 RR2-1, S6 records the identity of exactly what it routed with)."""
    try:
        return store.backend.read(probe.calibrator_artifact)
    except ObjectNotFound:
        return None


def probe_calibrator_from(
    raw: bytes | None, probe: ProbeSettings, *, model_id: str, required: bool
) -> ProbeCalibrator | None:
    """`load_probe_calibrator` on bytes already read (`read_probe_artifact`)."""
    key = "concepts.probe.calibrator_artifact"
    if raw is None:
        if not required:
            return None
        raise missing_artifact(probe.calibrator_artifact, key, ProbeCalibratorError)
    doc = parse_json(raw, probe.calibrator_artifact, key, ProbeCalibratorError)
    return parse_doc(doc, probe, model_id=model_id)
