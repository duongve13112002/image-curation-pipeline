"""Candidate 4 maths: letter vectors, the nested seeded sample, the fit of the choice scores and its artifact.

Pure functions only (no client, no I/O except the one artifact table). R-004: every score of a choice letter is fitted
on train rows and selected on tune rows; a test row is refused by identity. R-006: a first-token vector and a
structured-answer vector are different modes, and one fit never mixes them."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .metrics import _correlation, _ranks

# Answer modes of a result (curation.vlm.types.MODE_*); the strings are the pipeline's wire constants.
MODE_FIRST_TOKEN = "score_first_token"
MODE_STRUCTURED = "structured_answer"
# Fit forms. `expected`: probabilities times the fitted letter scores. `choice`: the chosen letter's fitted score.
# `confidence`: the normalised verbal confidences (a feature vector, never a probability) times the fitted scores.
FORM_EXPECTED, FORM_CHOICE, FORM_CONFIDENCE = "expected", "choice", "confidence"
FORMS_OF_MODE = {
    MODE_FIRST_TOKEN: (FORM_EXPECTED,),
    MODE_STRUCTURED: (FORM_CHOICE, FORM_CONFIDENCE),
}  # protocol-bound
FIT_SPLITS = ("train", "tune")  # protocol-bound: the only rows a fit may read
_EPSILON_WEIGHT = 1e-12  # numeric floor of a pool weight (a letter nobody chose), not a deployment value


@dataclass(frozen=True, slots=True)
class LetterVector:
    """What one VLM answer says about the ordered letters. `vector` is None for an unscored answer (`status` says why)."""

    identity: str
    mode: str
    status: str
    vector: tuple[float, ...] | None
    choice: str | None
    outside_mass: float | None
    latency_ms: float
    attempts: int
    input_tokens: int | None
    output_tokens: int | None
    warnings: tuple[str, ...]


def read_vector(identity: str, outcome: Any, letters: Sequence[str]) -> LetterVector:
    """Turn one client outcome into a letter vector; a failed request (budget, quota, refused key) raises."""
    result = outcome.result
    if outcome.error is not None or result is None:
        raise ValueError("VLM request failed")
    base: dict[str, Any] = {
        "identity": identity,
        "mode": result.scoring_mode,
        "choice": None,
        "outside_mass": None,
        "latency_ms": float(result.latency_ms),
        "attempts": int(result.attempts),
        "input_tokens": result.tokens.input,
        "output_tokens": result.tokens.output,
        "warnings": tuple(sorted({w.code for w in result.warnings})),
    }
    unscored = {**base, "vector": None}
    if result.status != "ok":
        return LetterVector(status=result.status, **unscored)
    if result.scoring_mode == MODE_FIRST_TOKEN:
        first = result.first_token
        if first is None:
            return LetterVector(status="no_first_token", **unscored)
        base["outside_mass"] = float(first.outside_mass)
        if first.p is None:  # a letter is missing from the returned logprobs: the normaliser is unknown
            return LetterVector(
                status="incomplete_letters", **{**unscored, "outside_mass": base["outside_mass"]}
            )
        return LetterVector(status="ok", vector=tuple(float(first.p[x]) for x in letters), **base)
    if result.scoring_mode == MODE_STRUCTURED:
        answer = result.structured
        if answer is None:
            return LetterVector(status="no_structured_answer", **unscored)
        confidence = answer.verbal_confidence
        if answer.choice not in letters or set(confidence) != set(letters):
            return LetterVector(status="incomplete_confidence", **unscored)
        base["choice"] = answer.choice
        return LetterVector(status="ok", vector=tuple(float(confidence[x]) for x in letters), **base)
    raise ValueError(f"unsupported answer mode {result.scoring_mode!r}")


def features(item: LetterVector, form: str, letters: Sequence[str]) -> np.ndarray | None:
    """The feature row of `form` for one scored answer; None when it cannot be built (an all-zero confidence)."""
    if item.vector is None:
        return None
    if form == FORM_EXPECTED:
        return np.asarray(item.vector, dtype=np.float64)
    if form == FORM_CHOICE:
        row = np.zeros(len(letters))
        row[list(letters).index(str(item.choice))] = 1.0
        return row
    if form == FORM_CONFIDENCE:
        values = np.asarray(item.vector, dtype=np.float64)
        total = float(values.sum())
        return values / total if total > 0 and np.all(values >= 0) else None
    raise ValueError(f"unknown fit form {form!r}")


def sample_rows(
    rows: Sequence[Mapping[str, Any]], count: int, seed: int, strata: int
) -> list[dict[str, Any]]:
    """The first `count` rows of one seeded, human-score-stratified order, so a smaller sample is a prefix of a larger
    one (nested: the local fit set lies inside the cloud fit set, and both routes share one test set)."""
    if count < 1 or strata < 1 or count > len(rows):
        raise ValueError("sample size must be between 1 and the number of rows")
    if any(type(r["score"]) not in (int, float) or not math.isfinite(r["score"]) for r in rows):
        raise ValueError("human scores must be finite")

    def draw(key: str) -> str:
        return hashlib.sha256(f"{seed}\0{key}".encode()).hexdigest()

    ordered = sorted(rows, key=lambda r: (r["score"], r["identity"]))
    bins: dict[int, list[dict[str, Any]]] = {}
    for index, row in enumerate(ordered):
        bins.setdefault(index * strata // len(ordered), []).append(dict(row))
    for members in bins.values():
        members.sort(key=lambda r: draw(r["identity"]))
    names = sorted(bins, key=lambda b: draw(f"bin{b}"))
    out: list[dict[str, Any]] = []
    for depth in range(max(len(members) for members in bins.values())):
        out.extend(bins[name][depth] for name in names if depth < len(bins[name]))
    return out[:count]


def spearman(human: Sequence[float], predicted: Sequence[float]) -> float | None:
    return _correlation(_ranks(list(human)), _ranks(list(predicted)))


def pool_adjacent(values: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Weighted isotonic (non-decreasing) regression by pooling adjacent violators."""
    blocks: list[list[float]] = []  # [mean, weight, size]
    for value, weight in zip(values, np.maximum(weights, _EPSILON_WEIGHT), strict=True):
        blocks.append([float(value), float(weight), 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            m2, w2, n2 = blocks.pop()
            m1, w1, n1 = blocks.pop()
            blocks.append([(m1 * w1 + m2 * w2) / (w1 + w2), w1 + w2, n1 + n2])
    return np.repeat([b[0] for b in blocks], [int(b[2]) for b in blocks])


def _ridge(x: np.ndarray, y: np.ndarray, lam: float) -> np.ndarray:
    """Least squares shrunk toward the mean human score (the letters' scores are anchored, never toward 0)."""
    mean = float(y.mean())
    gram = x.T @ x + lam * np.eye(x.shape[1])
    return np.linalg.solve(gram, x.T @ y + lam * mean)


def _class_means(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Mean human score of the answers that chose each letter; a letter nobody chose is interpolated."""
    counts = x.sum(axis=0)
    seen = np.flatnonzero(counts > 0)
    means = (x.T @ y)[seen] / counts[seen]
    return np.asarray(np.interp(np.arange(x.shape[1]), seen, means), dtype=np.float64)


@dataclass(frozen=True, slots=True)
class Fit:
    form: str
    lam: float | None
    scores: tuple[float, ...]
    raw_scores: tuple[float, ...]
    monotone_adjusted: bool
    tune_spearman: float | None


def _matrix(
    items: Sequence[tuple[LetterVector, float]], form: str, letters: Sequence[str]
) -> tuple[np.ndarray, np.ndarray]:
    rows = [(features(item, form, letters), human) for item, human in items]
    kept = [(row, human) for row, human in rows if row is not None]
    if not kept:
        return np.zeros((0, len(letters))), np.zeros(0)
    return np.vstack([row for row, _ in kept]), np.asarray([human for _, human in kept], dtype=np.float64)


def fit_choice_scores(
    train: Sequence[tuple[LetterVector, float]],
    tune: Sequence[tuple[LetterVector, float]],
    *,
    letters: Sequence[str],
    lambda_grid: Sequence[float],
    min_items: int,
) -> tuple[str, Fit]:
    """Fit on train, choose form and lambda on tune Spearman, force the letter scores non-decreasing along the letter
    order. Returns the answer mode and the winning fit. Refuses a mixed mode and too few scored rows."""
    modes = {item.mode for item, _ in (*train, *tune)}
    if len(modes) != 1 or next(iter(modes)) not in FORMS_OF_MODE:
        raise ValueError("train and tune answers must come from one supported answer mode (modes never mix)")
    mode = next(iter(modes))
    best: tuple[float, Fit] | None = None
    for form in FORMS_OF_MODE[mode]:
        x_train, y_train = _matrix(train, form, letters)
        x_tune, y_tune = _matrix(tune, form, letters)
        if len(y_train) < min_items or len(y_tune) < min_items:
            raise ValueError("too few scored train or tune answers for the fit")
        for lam in (None,) if form == FORM_CHOICE else tuple(lambda_grid):
            raw = _class_means(x_train, y_train) if lam is None else _ridge(x_train, y_train, lam)
            scores = pool_adjacent(raw, x_train.sum(axis=0))
            tune_rho = spearman(y_tune.tolist(), (x_tune @ scores).tolist())
            fit = Fit(
                form,
                lam,
                tuple(map(float, scores)),
                tuple(map(float, raw)),
                not bool(np.allclose(raw, scores)),
                tune_rho,
            )
            rank = -math.inf if tune_rho is None else tune_rho
            if best is None or rank > best[0]:  # strict: a tie keeps the earlier form and the smaller lambda
                best = (rank, fit)
    assert best is not None
    return mode, best[1]


def predict(artifact: Mapping[str, Any], item: LetterVector) -> float | None:
    """The score of one answer under a fitted artifact; None for an unscored answer."""
    if item.mode != artifact["mode"]:
        raise ValueError("answer mode differs from the fitted choice scores (modes never mix)")
    row = features(item, artifact["form"], artifact["letters"])
    if row is None:
        return None
    return float(row @ np.asarray(artifact["scores"], dtype=np.float64))


def identities_digest(identities: Sequence[str]) -> str:
    return hashlib.sha256("\n".join(sorted(identities)).encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class ScoreKey:
    """What a fitted artifact is bound to; a different value anywhere refuses the artifact (R-006: per mode, provider,
    model). `mode` is the answer mode the fit saw; it is compared with the mode of every scored answer instead."""

    letters: tuple[str, ...]
    provider: str
    model_id: str
    prompt_id: str
    pipeline_profile_sha256: str
    image_max_side: int | None


def write_artifact(
    path: Path,
    key: ScoreKey,
    mode: str,
    fit: Fit,
    train: Sequence[tuple[LetterVector, float]],
    tune: Sequence[tuple[LetterVector, float]],
    *,
    test_identities: set[str],
) -> None:
    """Persist the fit. Refuses a row that is a test identity (the disjointness assert) and an existing file."""
    ids = [item.identity for item, _ in (*train, *tune)]
    if len(set(ids)) != len(ids) or test_identities.intersection(ids):
        raise ValueError("fit rows must be unique and disjoint from the test rows")
    scored = [item for item, _ in (*train, *tune) if item.outside_mass is not None]
    record = {
        "letters": list(key.letters),
        "provider": key.provider,
        "model_id": key.model_id,
        "prompt_id": key.prompt_id,
        "pipeline_profile_sha256": key.pipeline_profile_sha256,
        "image_max_side": key.image_max_side,
        "mode": mode,
        "form": fit.form,
        "lambda": fit.lam,
        "scores": list(fit.scores),
        "raw_scores": list(fit.raw_scores),
        "monotone_adjusted": fit.monotone_adjusted,
        "tune_spearman": fit.tune_spearman,
        "n_train": sum(item.vector is not None for item, _ in train),
        "n_tune": sum(item.vector is not None for item, _ in tune),
        "unscored_train": sum(item.vector is None for item, _ in train),
        "unscored_tune": sum(item.vector is None for item, _ in tune),
        "train_items_sha256": identities_digest([item.identity for item, _ in train]),
        "tune_items_sha256": identities_digest([item.identity for item, _ in tune]),
        "outside_mass_mean": float(np.mean([item.outside_mass for item in scored])) if scored else None,
    }
    nullable = {  # a null value must keep its numeric column type
        "image_max_side": pa.int64(),
        "lambda": pa.float64(),
        "tune_spearman": pa.float64(),
        "outside_mass_mean": pa.float64(),
    }
    table = pa.Table.from_pylist([record])
    for name, kind in nullable.items():
        table = table.set_column(table.schema.get_field_index(name), name, table.column(name).cast(kind))
    with path.open("xb") as stream:
        pq.write_table(table, stream)


def load_artifact(path: Path, key: ScoreKey) -> dict[str, Any]:
    """Read a fitted artifact and refuse it unless it is bound to exactly `key`."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("fitted choice scores are missing (fit_from_train: run the fit-vlm stage first)")
    rows = pq.read_table(path).to_pylist()
    if len(rows) != 1:
        raise ValueError("fitted choice scores must hold exactly one record")
    record: dict[str, Any] = rows[0]
    bound = {
        "letters": list(key.letters),
        "provider": key.provider,
        "model_id": key.model_id,
        "prompt_id": key.prompt_id,
        "pipeline_profile_sha256": key.pipeline_profile_sha256,
        "image_max_side": key.image_max_side,
    }
    if any(record.get(name) != value for name, value in bound.items()):
        raise ValueError(
            "fitted choice scores belong to another provider, model, prompt, letters or pipeline profile"
        )
    if (
        record.get("mode") not in FORMS_OF_MODE
        or record.get("form") not in FORMS_OF_MODE[record["mode"]]
        or len(record["scores"]) != len(key.letters)
        or any(not math.isfinite(v) for v in record["scores"])
        or any(b < a for a, b in zip(record["scores"], record["scores"][1:], strict=False))
    ):
        raise ValueError("fitted choice scores are malformed")
    return record
