"""The S6 calibrator: a fitted artifact (`router_calibrator.v0`, contracts/schemas) turned into `p_present`.

The `fit` mode (T-022b) writes the file; this module only reads and evaluates it. Two heads share one file: `concept`
(the composite check of a concept, own and candidate) and `keyword` (one keyword of a multi-keyword concept, decisions
79 and 81). A head is a logistic regression (`coef`, `intercept`) or a gradient-boosted tree ensemble written as plain
arrays; the file holds the fitted fill value of every feature that can be null, so no value is imputed here (R-004).
Anything that does not match this run (the kind, the feature lists, the embedding model, the body hash) is refused."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from curation.storage import Storage

from .artifact import body_sha256, is_number, load_json
from .errors import CalibratorError
from .settings import FEATURES, KEYWORD_FEATURES, REFERENCE_FEATURES, RouterSettings

SCHEMA_ID = "router_calibrator.v0"  # protocol-bound: the artifact format id
# protocol-bound: features that can be null in the S3 tables; each needs a fitted fill (the fit's dev median). The
# reference z values are null for a pair without reference evidence (`has_references` 0) or without a scale
NULLABLE = ("z", "margin", "proto_cos", *REFERENCE_FEATURES)

F64 = NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class Trees:
    """One tree as node arrays; a leaf has `left == -1` and its value in `value`. A child index is always above its
    parent's, so a walk cannot loop."""

    feature: NDArray[np.int64]
    threshold: F64
    left: NDArray[np.int64]
    right: NDArray[np.int64]
    value: F64


@dataclass(frozen=True, slots=True)
class Head:
    features: tuple[str, ...]
    fill: dict[str, float]
    coef: F64 | None  # logistic
    intercept: float  # logistic intercept, or the initial log-odds of a tree ensemble
    learning_rate: float
    trees: tuple[Trees, ...]

    def predict(self, x: F64) -> F64:
        """Calibrated probabilities of the rows of `x` (columns in `features` order; NaN = null, replaced by the fill)."""
        x = np.array(x, dtype=np.float64, copy=True)
        if x.ndim != 2 or x.shape[1] != len(self.features):
            raise CalibratorError(f"expected {len(self.features)} feature columns, got shape {x.shape}")
        for j, name in enumerate(self.features):
            if name in self.fill:
                col = x[:, j]
                col[np.isnan(col)] = self.fill[name]
        if np.isnan(x).any():
            raise CalibratorError("a feature is null and the artifact holds no fill for it")
        if self.coef is not None:
            logit = x @ self.coef + self.intercept
        else:
            logit = np.full(x.shape[0], self.intercept, dtype=np.float64)
            for tree in self.trees:
                logit += self.learning_rate * _walk(tree, x)
        return _sigmoid(logit)


def _sigmoid(z: F64) -> F64:
    out = np.empty_like(z)
    pos = z >= 0
    out[pos] = 1.0 / (1.0 + np.exp(-z[pos]))
    e = np.exp(z[~pos])
    out[~pos] = e / (1.0 + e)
    return out


def _walk(tree: Trees, x: F64) -> F64:
    node = np.zeros(x.shape[0], dtype=np.int64)
    rows = np.arange(x.shape[0])
    while True:
        internal = tree.left[node] >= 0
        if not internal.any():
            return tree.value[node]
        feat = tree.feature[node]
        go_left = x[rows, np.where(internal, feat, 0)] <= tree.threshold[node]
        nxt = np.where(go_left, tree.left[node], tree.right[node])
        node = np.where(internal, nxt, node)


@dataclass(frozen=True, slots=True)
class Calibrator:
    kind: str
    model_id: str
    fit_id: str
    evidence_report: str
    sha256: str
    concept: Head
    keyword: Head


def load_calibrator(store: Storage, settings: RouterSettings, *, model_id: str) -> Calibrator:
    """The fitted calibrator named by `router.calibrator.artifact`, checked against the profile and the embedding model
    S3 scored with; a missing or mismatched file raises `CalibratorError` (decision 138)."""
    doc = load_json(store, settings.artifact, "router.calibrator.artifact", CalibratorError)
    return parse_calibrator(doc, settings, model_id=model_id)


def parse_calibrator(doc: dict[str, Any], settings: RouterSettings, *, model_id: str) -> Calibrator:
    where = "router calibrator"
    if doc.get("schema") != SCHEMA_ID:
        raise CalibratorError(f"{where}: schema must be {SCHEMA_ID!r}, got {doc.get('schema')!r}")
    expected = {"schema", "kind", "identity", "heads", "sha256"}
    if set(doc) != expected:
        raise CalibratorError(f"{where}: members must be exactly {sorted(expected)}, got {sorted(doc)}")
    digest = doc["sha256"]
    if not isinstance(digest, str) or digest != body_sha256(doc):
        raise CalibratorError(
            f"{where}: sha256 does not match the body (the file was changed or is incomplete)"
        )
    kind = doc["kind"]
    if kind != settings.kind:
        raise CalibratorError(f"{where}: kind {kind!r} differs from router.calibrator.kind {settings.kind!r}")
    ident = doc["identity"]
    required = {"embedding_model_id", "fit_id", "evidence_report"}
    # `reference_ann` (T-REFINFO B5 F5): written only when the fit's candidate set held the reference-ANN concepts; an
    # artifact without it was fitted on the top-K candidates alone (its pre-B5 meaning)
    if not isinstance(ident, dict) or not required <= set(ident) <= {*required, "reference_ann"}:
        raise CalibratorError(
            f"{where}: identity must hold embedding_model_id, fit_id and evidence_report (and may hold reference_ann)"
        )
    for key in required:
        if not isinstance(ident[key], str) or not ident[key]:
            raise CalibratorError(f"{where}: identity.{key} must be a non-empty text")
    fitted_ann = ident.get("reference_ann", False)
    if not isinstance(fitted_ann, bool):
        raise CalibratorError(f"{where}: identity.reference_ann must be a boolean, got {fitted_ann!r}")
    if fitted_ann != settings.reference_ann:
        raise CalibratorError(
            f"{where}: fitted with reference_ann={fitted_ann}, but router.candidates.reference_ann is "
            f"{settings.reference_ann}: the head was fitted on another candidate set; refit or change the toggle"
        )
    if ident["embedding_model_id"] != model_id:
        raise CalibratorError(
            f"{where}: fitted on embedding model {ident['embedding_model_id']!r}, S3 scored with {model_id!r}"
        )
    heads = doc["heads"]
    if not isinstance(heads, dict) or set(heads) != {"concept", "keyword"}:
        raise CalibratorError(f"{where}: heads must be exactly concept and keyword")
    return Calibrator(
        kind=kind,
        model_id=model_id,
        fit_id=ident["fit_id"],
        evidence_report=ident["evidence_report"],
        sha256=digest,
        concept=_head(heads["concept"], "concept", kind, settings.features, FEATURES),
        keyword=_head(heads["keyword"], "keyword", kind, settings.keyword_features, KEYWORD_FEATURES),
    )


def _head(raw: Any, name: str, kind: str, expected: tuple[str, ...], allowed: tuple[str, ...]) -> Head:
    where = f"router calibrator head {name!r}"
    if not isinstance(raw, dict):
        raise CalibratorError(f"{where}: must be an object")
    features = raw.get("features")
    if not isinstance(features, list) or tuple(features) != expected:
        raise CalibratorError(
            f"{where}: features {features!r} differ from the profile's {list(expected)!r} (same names, same order)"
        )
    if any(f not in allowed for f in features):
        raise CalibratorError(f"{where}: features must come from {list(allowed)!r}")
    fill = raw.get("fill")
    needed = [f for f in features if f in NULLABLE]
    if not isinstance(fill, dict) or set(fill) != set(needed) or not all(is_number(v) for v in fill.values()):
        raise CalibratorError(f"{where}: fill must hold a finite number for exactly {needed!r}, got {fill!r}")
    if kind == "logistic":
        if set(raw) != {"features", "fill", "coef", "intercept"}:
            raise CalibratorError(f"{where}: a logistic head holds features, fill, coef and intercept only")
        coef, intercept = raw["coef"], raw["intercept"]
        if (
            not isinstance(coef, list)
            or len(coef) != len(features)
            or not all(is_number(c) for c in coef)
            or not is_number(intercept)
        ):
            raise CalibratorError(
                f"{where}: coef must be {len(features)} finite numbers and intercept a finite number"
            )
        return Head(
            tuple(features),
            {k: float(v) for k, v in fill.items()},
            np.asarray(coef, np.float64),
            float(intercept),
            1.0,
            (),
        )
    if set(raw) != {"features", "fill", "init", "learning_rate", "trees"}:
        raise CalibratorError(f"{where}: a gbm head holds features, fill, init, learning_rate and trees only")
    if not is_number(raw["init"]) or not is_number(raw["learning_rate"]) or raw["learning_rate"] <= 0:
        raise CalibratorError(f"{where}: init must be finite and learning_rate a finite number above 0")
    trees_raw = raw["trees"]
    if not isinstance(trees_raw, list) or not trees_raw:
        raise CalibratorError(f"{where}: trees must be a non-empty list")
    trees = tuple(_tree(t, len(features), f"{where} tree {i}") for i, t in enumerate(trees_raw))
    return Head(
        tuple(features),
        {k: float(v) for k, v in fill.items()},
        None,
        float(raw["init"]),
        float(raw["learning_rate"]),
        trees,
    )


def _tree(raw: Any, n_features: int, where: str) -> Trees:
    keys = ("feature", "threshold", "left", "right", "value")
    if not isinstance(raw, dict) or set(raw) != set(keys):
        raise CalibratorError(f"{where}: must hold exactly {list(keys)!r}")
    arrays = {k: raw[k] for k in keys}
    n = len(arrays["value"]) if isinstance(arrays["value"], list) else -1
    if n < 1 or any(not isinstance(a, list) or len(a) != n for a in arrays.values()):
        raise CalibratorError(f"{where}: the five arrays must be lists of one length >= 1")
    for k in ("threshold", "value"):
        if not all(is_number(v) for v in arrays[k]):
            raise CalibratorError(f"{where}: {k} must hold finite numbers")
    for k in ("feature", "left", "right"):
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in arrays[k]):
            raise CalibratorError(f"{where}: {k} must hold integers")
    for i in range(n):
        left, right, feat = arrays["left"][i], arrays["right"][i], arrays["feature"][i]
        if left == -1:
            if right != -1:
                raise CalibratorError(f"{where}: node {i} is a leaf (left -1) and must have right -1")
            continue
        if not (i < left < n and i < right < n):
            raise CalibratorError(f"{where}: node {i} children must be nodes after it")
        if not 0 <= feat < n_features:
            raise CalibratorError(f"{where}: node {i} feature index {feat} is out of range")
    return Trees(
        feature=np.asarray(arrays["feature"], np.int64),
        threshold=np.asarray(arrays["threshold"], np.float64),
        left=np.asarray(arrays["left"], np.int64),
        right=np.asarray(arrays["right"], np.int64),
        value=np.asarray(arrays["value"], np.float64),
    )
