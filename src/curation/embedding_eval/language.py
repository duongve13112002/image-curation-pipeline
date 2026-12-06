"""Validation of fastText language labels for the offline A5 evaluation."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


class Predictor(Protocol):
    def predict(self, text: str, k: int, threshold: float, errors: str) -> list[tuple[float, str]]: ...


@dataclass(frozen=True, slots=True)
class LanguageSettings:
    model_path: str
    model_size: int
    model_sha256: str
    labels: frozenset[str] | str
    min_probability: float | None
    probability_evidence: str | None = None

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> LanguageSettings:
        path, size, digest = values.get("model_path"), values.get("model_size"), values.get("model_sha256")
        labels, minimum = values.get("labels"), values.get("min_probability")
        if "min_probability" not in values:
            raise ValueError("language.min_probability is required")
        evidence = values.get("probability_evidence")
        if not isinstance(path, str) or not path or path == "pin_required":
            raise ValueError("language.model_path must name a model file")
        if isinstance(size, bool) or not isinstance(size, int) or size < 1:
            raise ValueError("language.model_size must be a positive integer")
        if (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(c not in "0123456789abcdef" for c in digest)
        ):
            raise ValueError("language.model_sha256 must be a lowercase SHA-256")
        if labels != "model" and (
            not isinstance(labels, list)
            or not labels
            or any(not isinstance(x, str) or not x or x == "pin_required" for x in labels)
        ):
            raise ValueError("language.labels must be a nonempty list of language identifiers")
        if isinstance(labels, list) and len(set(labels)) != len(labels):
            raise ValueError("language.labels must be distinct")
        if evidence is not None and (not isinstance(evidence, str) or not evidence):
            raise ValueError("language.probability_evidence must be null or a path")
        if minimum is not None and (
            isinstance(minimum, bool) or not isinstance(minimum, int | float) or not 0 < minimum < 1
        ):
            raise ValueError("language.min_probability must be a probability strictly between zero and one")
        return cls(
            path,
            size,
            digest,
            "model" if labels == "model" else frozenset(labels),
            None if minimum is None else float(minimum),
            evidence,
        )

    def verified_model(self, root: Path) -> Path:
        root = root.resolve()
        path = (root / self.model_path).resolve()
        if not path.is_relative_to(root):
            raise ValueError("language.model_path resolves outside the project root")
        if path.stat().st_size != self.model_size:
            raise ValueError("language model size mismatch")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != self.model_sha256:
            raise ValueError("language model SHA-256 mismatch")
        return path

    def verify_evidence(self, root: Path) -> None:
        if self.probability_evidence is not None:
            root = root.resolve()
            evidence = (root / self.probability_evidence).resolve()
            if not evidence.is_relative_to(root) or not evidence.is_file():
                raise ValueError("language.probability_evidence must be a file within the project root")


def parse_label(label: str, allowed: Collection[str]) -> str:
    """Return the configured language identifier from a fastText classifier label."""
    prefix = "__label__"  # fastText wire format
    if not isinstance(label, str) or not label.startswith(prefix):
        raise ValueError("fastText prediction has no label prefix")
    language = label[len(prefix) :]
    if not language or language not in allowed:
        raise ValueError(f"fastText language is not configured: {language!r}")
    return language


def label_keyword(
    predictor: Predictor, keyword: str, settings: LanguageSettings
) -> tuple[str, float, bool | None]:
    """Keep the keyword verbatim; the model receives the wrapper's newline-terminated input."""
    if "\n" in keyword:
        raise ValueError("fastText prediction requires a single line")
    prediction = predictor.predict(keyword + "\n", 1, 0.0, "strict")
    if len(prediction) != 1:
        raise ValueError("fastText returned no unique top prediction")
    probability, label = prediction[0]
    if not math.isfinite(probability) or probability < 0:
        raise ValueError("fastText returned an invalid probability")
    if isinstance(settings.labels, str):
        raise ValueError("model language labels have not been loaded")
    low = None if settings.min_probability is None else probability < settings.min_probability
    return parse_label(label, settings.labels), probability, low


def evaluate(
    key_dir: Path, arms: list[Any], bake: Any, settings: LanguageSettings, predictor: Predictor
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Score each image/keyword unit using A4's common units and group bootstrap."""
    import numpy as np
    import pyarrow.parquet as pq

    from .compare import EXACT, SPLITS, common_units, load_key, outcomes
    from .stats import group_interval

    key = load_key(key_dir, bake.scenario)
    units = common_units(arms, key)
    scenarios = pq.read_table(key_dir / "ground_truth_scenarios.parquet").to_pylist()
    ids = {r["scenario_id"] for r in scenarios if r["kind"] == bake.scenario and r["skipped_reason"] is None}
    rows = pq.read_table(key_dir / "labels_gt.parquet").to_pylist()
    tags = {
        row["occurrence_id"]["relative_path"]: row["expected_tags"]
        for row in rows
        if row["scenario_id"] in ids
        and row["label_certainty"] == EXACT
        and row["expected_tags"]
        and row["occurrence_id"]["relative_path"] in key
    }
    keywords = sorted({keyword for values in tags.values() for keyword in values})
    predictions = {keyword: label_keyword(predictor, keyword, settings) for keyword in keywords}
    first = arms[0]
    concept = {folder: i for i, folder in enumerate(first.folder_order)}
    covered: set[str] = set()
    unit_languages: list[str] = []
    for image, slot in zip(units.kw_image, units.kw_slot, strict=True):
        path = units.image_paths[image]
        text = tags[path][slot]
        encoded = first.keyword_texts[first.concept_keywords[concept[units.image_folder[image]]][slot]]
        if text.casefold() != encoded.casefold():
            raise ValueError(f"gold keyword differs from arm keyword for {path!r}")
        covered.add(text)
        unit_languages.append(predictions[text][0])
    table = [
        {
            "keyword": keyword,
            "language": predictions[keyword][0],
            "probability": predictions[keyword][1],
            "low_confidence": predictions[keyword][2],
            "arm_covered": keyword in covered,
        }
        for keyword in keywords
    ]
    metrics: list[dict[str, Any]] = []
    for arm in arms:
        result = outcomes(arm, units, bake)
        for language in sorted(set(unit_languages)):
            for split in SPLITS:
                selection = np.asarray(
                    [
                        lang == language and part == split
                        for lang, part in zip(unit_languages, units.split_of("keyword"), strict=True)
                    ]
                )
                groups = [
                    group for group, keep in zip(units.group_of("keyword"), selection, strict=True) if keep
                ]
                for k in bake.top_ks:
                    picked = result[f"keyword@{k}"][selection]
                    low: float | None
                    high: float | None
                    rate: float | None
                    if picked.size:
                        low, high = group_interval(
                            picked,
                            groups,
                            resamples=bake.resamples,
                            seed=bake.seed,
                            confidence=bake.confidence,
                        )
                        rate = float(picked.mean())
                    else:
                        low, high, rate = None, None, None
                    metrics.append(
                        {
                            "arm": arm.name,
                            "language": language,
                            "split": split,
                            "k": k,
                            "n": int(picked.size),
                            "groups": len(set(groups)),
                            "rate": rate,
                            "low": low,
                            "high": high,
                        }
                    )
    return table, metrics
