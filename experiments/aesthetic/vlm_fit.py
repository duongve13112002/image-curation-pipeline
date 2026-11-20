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

from curation.vlm.client import BACKEND_STOP_STATUSES
from curation.vlm.errors import ImageError, MalformedResponse, ProviderRejected, RequestTooLarge

from .metrics import _correlation, _ranks

# The only errors that are an ANSWER about one item (T-AESCAND4 fix round 2): the provider received the request and
# rejected it (a 4xx other than the stop statuses) or returned a body that is not the documented shape. An outcome is
# classified by whether the item was served, not by its class alone: anything else (unsent, transport failure, 5xx or
# 429 after the retries, a failed role probe, an image the client could not prepare, a bug, a spent budget, a refused
# key, a ledger, credential or configuration error, a result that is not a VlmError) is a stop. Table: the
# implementation notes, "classification of client outcomes".
_ANSWERED_REJECTIONS = (
    ProviderRejected,
    MalformedResponse,
)  # protocol-bound: the pipeline client's error classes
# PM decision (fix round 2 addendum): the client's own refusal of one item before the ledger draws a unit is also an
# answer about that item (unscored, with its reason code), unless the error object is a COPY of another item's (`copied`).
_ITEM_REFUSALS = (ImageError, RequestTooLarge)  # protocol-bound: the pipeline client's error classes


class VlmStop(ValueError):
    """A stop of the whole backend or of this dispatch (budget, quota, refused key, outage, unsent request,
    configuration): the stage saves what was answered and raises, so a rerun asks the rest again. `cause` is the
    client's error."""

    def __init__(self, cause: object) -> None:
        super().__init__(f"VLM request failed: {type(cause).__name__}")
        self.cause = cause


def is_item_refusal(error: object, sent: bool) -> bool:
    """A refusal of the client itself that is a property of one item and costs nothing: the image cannot be prepared
    or the prepared images are too large, raised before the ledger draws a unit (`client.py:606`, `:649`; the
    preparation `images.py:105-138`), so the request is never sent. It is deterministic: asking again fails again."""
    return not sent and isinstance(error, _ITEM_REFUSALS)


def is_request_failure(error: object, sent: bool, copied: bool = False) -> bool:
    """True when `error` is an answer about THIS request (the provider's rejection, or the client's own refusal of
    this item; recorded as an unscored item, never asked again); False for everything that says nothing about the item
    (a stop). `copied`: the error object is a copy of another item's, the failed role probe the client copied onto
    requests it never took (see `vlm_scorer.copied_refusals`), so it says nothing about this item."""
    if (
        not sent
    ):  # never reached the transport: a down backend, a failed role probe, or a refusal before the send
        return is_item_refusal(error, sent) and not copied
    if isinstance(error, ProviderRejected):
        return error.status not in BACKEND_STOP_STATUSES
    return isinstance(error, MalformedResponse)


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
    # False when a structured answer named a valid choice but not every letter's confidence: the choice form can use
    # it, the confidence form cannot. The vector then holds 0.0 for every letter and is not a feature row. The flag is
    # stored in the shard and partial files (`VECTOR_SCHEMA`), so a vector read back keeps it.
    confidence_complete: bool = True


def read_vector(identity: str, outcome: Any, letters: Sequence[str], copied: bool = False) -> LetterVector:
    """Turn one client outcome into a letter vector. A failure of that one request is an unscored vector whose status
    names the error class (`request_failed:<class>`) and whose `attempts` is what reached the transport (0 for a
    refusal before the send); a stop of the backend (budget, quota, refused key) raises `VlmStop`."""
    result = outcome.result
    if outcome.error is not None or result is None:
        sent = bool(getattr(outcome, "sent", False))
        if outcome.error is not None and is_request_failure(outcome.error, sent, copied):
            return LetterVector(
                identity, "", f"request_failed:{type(outcome.error).__name__}", None, None, None, 0.0,
                int(getattr(outcome, "attempts_sent", 1 if sent else 0)), None, None, (),
            )  # fmt: skip
        raise VlmStop(outcome.error)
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
        if answer.choice not in letters:
            return LetterVector(status="invalid_choice", **unscored)
        confidence = answer.verbal_confidence
        complete = set(confidence) == set(letters)
        base["choice"] = answer.choice
        values = tuple(float(confidence[x]) if complete else 0.0 for x in letters)
        return LetterVector(status="ok", vector=values, confidence_complete=complete, **base)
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
        if not item.confidence_complete:
            return None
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
    order. Returns the answer mode and the winning fit. Refuses a mixed mode and too few scored rows.

    Form rule (P3-4): every form is fitted on the train rows it can use (the choice form needs only a valid choice, the
    confidence form a full confidence map), but the forms are COMPARED on the same tune rows, the ones every eligible
    form can score, so a form is never preferred for dropping its hard rows. A form with fewer than `min_items` train
    or tune rows is not eligible."""
    modes = {item.mode for item, _ in (*train, *tune) if item.vector is not None}
    if not modes:
        raise ValueError(
            "no scored train or tune answer to fit: every answer is unscored (see the status column of the "
            "vlm.work_dir vector shards)"
        )
    if len(modes) != 1 or next(iter(modes)) not in FORMS_OF_MODE:
        raise ValueError("train and tune answers must come from one supported answer mode (modes never mix)")
    mode = next(iter(modes))
    eligible = [
        form
        for form in FORMS_OF_MODE[mode]
        if len(_matrix(train, form, letters)[1]) >= min_items
        and len(_matrix(tune, form, letters)[1]) >= min_items
    ]
    shared = [
        (item, human)
        for item, human in tune
        if all(features(item, form, letters) is not None for form in eligible)
    ]
    best: tuple[float, Fit] | None = None
    for form in eligible:
        x_train, y_train = _matrix(train, form, letters)
        x_tune, y_tune = _matrix(shared, form, letters)
        if len(y_tune) < min_items:
            break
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
    if best is None:
        raise ValueError("too few scored train or tune answers for the fit")
    return mode, best[1]


def predict(artifact: Mapping[str, Any], item: LetterVector) -> float | None:
    """The score of one answer under a fitted artifact; None for an unscored answer (never 0)."""
    if item.vector is None:
        return None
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
    prompts_sha256: str  # digest of the text sent (`vlm.prompt`, `vlm.fallback_prompt`), not only its label
    pipeline_profile_sha256: (
        str  # digest of the RESOLVED `vlm` settings of the pipeline profile (extends included)
    )
    image_max_side: int | None
    # digest of the pipeline role's full identity (`curation.aesthetic.vlm.identity_digest(role_identity(...))`: role,
    # backend revision, wire fields, image block) recorded by `write_artifact` for the aesthetic `vlm` source, which refuses
    # an artifact whose digest differs; the experiment's own `load_artifact` does not compare it (None: not recorded)
    identity_sha256: str | None = None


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
        "prompts_sha256": key.prompts_sha256,
        "pipeline_profile_sha256": key.pipeline_profile_sha256,
        "image_max_side": key.image_max_side,
        "identity_sha256": key.identity_sha256,
        "mode": mode,
        "form": fit.form,
        "lambda": fit.lam,
        "scores": list(fit.scores),
        "raw_scores": list(fit.raw_scores),
        "monotone_adjusted": fit.monotone_adjusted,
        "tune_spearman": fit.tune_spearman,
        "n_train": sum(features(item, fit.form, key.letters) is not None for item, _ in train),
        "n_tune": sum(features(item, fit.form, key.letters) is not None for item, _ in tune),
        "unscored_train": sum(features(item, fit.form, key.letters) is None for item, _ in train),
        "unscored_tune": sum(features(item, fit.form, key.letters) is None for item, _ in tune),
        "train_items_sha256": identities_digest([item.identity for item, _ in train]),
        "tune_items_sha256": identities_digest([item.identity for item, _ in tune]),
        "outside_mass_mean": float(np.mean([item.outside_mass for item in scored])) if scored else None,
    }
    nullable = {  # a null value must keep its numeric column type
        "image_max_side": pa.int64(),
        "identity_sha256": pa.string(),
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
        "prompts_sha256": key.prompts_sha256,
        "pipeline_profile_sha256": key.pipeline_profile_sha256,
        "image_max_side": key.image_max_side,
    }
    if any(record.get(name) != value for name, value in bound.items()):
        raise ValueError(
            "fitted choice scores belong to another provider, model, prompt text, letters or pipeline settings"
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
