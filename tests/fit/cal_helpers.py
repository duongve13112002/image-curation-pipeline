"""Helpers of the calibration-fit tests (test-only code): explicit profile values and seeded synthetic worlds.

Every number is a test value, not a recommendation; the rows are labelled doubles of the S3 `concept_scores` features and of
the raw answers of a collection run (no stage ran, no model was called).
"""

from __future__ import annotations

import math
import random
from typing import Any

from curation.fit.cal_settings import CalSettings
from curation.fit.pairs import (
    CONCEPT_HEAD,
    KEYWORD_HEAD,
    KEYWORD_SCORER,
    SCORER,
    PairRow,
    RoleIdentity,
    VlmRow,
    calibration_key_of,
)

NAN = math.nan
FEATURES = ["rank_fraction", "z", "margin", "proto_cos", "is_own"]
KEYWORD_FEATURES = ["rank_fraction", "z", "is_own"]


def cal_values(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "decision": {"recall_target": 0.9, "review_budget_fraction": 0.2},
        "ground_truth": {
            "intervals": {"method": "wilson", "confidence": 0.95},
            "min_items_per_class": 5,
            "seed": 3,
        },
        "fit": {
            "confirm": "point_estimate",
            "calibration": {
                "l2": 1.0,
                "max_iter": 100,
                "tolerance": 1e-8,
                "cv_folds": 3,
                "isotonic_min_per_class": 20,
                "reliability_bins": 5,
                "bootstrap_resamples": 50,
                "ece_max": 0.2,
            },
            "vlm_precision_min": {"present": 0.9, "keyword": 0.9},
            "keyword_labels": {"cross_concept_rows": "keep"},
        },
        "router": {
            "calibrator": {
                "features": FEATURES,
                "keyword_features": KEYWORD_FEATURES,
                "artifact": "router_cal.json",
            },
            "precision_target": 0.9,
            "candidate_recall_target": 0.85,  # T-CANDKEYS: differs from decision.recall_target (0.9) on purpose
        },
        "vlm": {"stage": {"calibration_artifact": "vlm_cal.json"}},
        "concepts": {"top_k": 3},
    }
    for dotted, value in overrides.items():
        cur: Any = values
        *parents, leaf = dotted.split(".")
        for part in parents:
            cur = cur[part]
        cur[leaf] = value
    return values


def cal_settings(*, router: Any = True, vlm: Any = True, **overrides: Any) -> CalSettings:
    return CalSettings.from_values(cal_values(**overrides), router=router, vlm=vlm)


def router_world(seed: int = 5, *, per_split: int = 1, same_test: bool = True) -> list[PairRow]:
    """Seeded concept and keyword pairs on both splits: present pairs have a low rank fraction, a high z and a high prototype
    cosine, absent pairs the opposite, with overlap so the calibrator is not perfect. With `same_test` the test split holds
    the dev rows again (so every dev cut is confirmed exactly: the rule is tested, not the luck of a draw)."""
    rng = random.Random(seed)
    own_rng = random.Random(
        seed + 1000
    )  # its own stream: the other rows keep the values they had before T-KWLEAK
    rows: list[PairRow] = []
    for split in ("dev", "test"):
        if split == "test" and same_test:
            rows += [
                type(r)(**{**r.__dict__, "split": "test", "content_id": "t" + r.content_id}) for r in rows
            ]
            break
        for i in range(40 * per_split):  # own, present, with a prototype cosine
            proto = rng.uniform(0.5, 0.95)
            rows.append(
                PairRow(
                    "s",
                    f"{split}-o{i}",
                    split,
                    CONCEPT_HEAD,
                    "own",
                    0,
                    None,
                    (rng.uniform(0, 0.3), rng.gauss(3, 1), rng.gauss(0.1, 0.05), proto, 1.0),
                    proto,
                    True,
                )
            )
        for i in range(10 * per_split):  # own, present, one-image folder (null prototype and margin)
            rows.append(
                PairRow(
                    "s",
                    f"{split}-n{i}",
                    split,
                    CONCEPT_HEAD,
                    "own",
                    0,
                    None,
                    (rng.uniform(0, 0.3), rng.gauss(3, 1), NAN, NAN, 1.0),
                    None,
                    True,
                )
            )
        for i in range(20 * per_split):  # candidates that are present
            rows.append(
                PairRow(
                    "s",
                    f"{split}-cp{i}",
                    split,
                    CONCEPT_HEAD,
                    "candidate",
                    1,
                    None,
                    (rng.uniform(0, 0.4), rng.gauss(2, 1), rng.gauss(0.05, 0.05), NAN, 0.0),
                    None,
                    True,
                )
            )
        for i in range(60 * per_split):  # candidates that are construction negatives
            rows.append(
                PairRow(
                    "s",
                    f"{split}-cn{i}",
                    split,
                    CONCEPT_HEAD,
                    "candidate",
                    2,
                    None,
                    (rng.uniform(0.2, 1.0), rng.gauss(0, 1), rng.gauss(0.01, 0.03), NAN, 0.0),
                    None,
                    False,
                )
            )
        for i in range(30 * per_split):
            rows.append(
                PairRow(
                    "s",
                    f"{split}-kp{i}",
                    split,
                    KEYWORD_HEAD,
                    "keyword",
                    0,
                    0,
                    (rng.uniform(0, 0.3), rng.gauss(3, 1), 1.0),
                    None,
                    True,
                )
            )
            rows.append(
                PairRow(
                    "s",
                    f"{split}-kn{i}",
                    split,
                    KEYWORD_HEAD,
                    "keyword",
                    1,
                    0,
                    (rng.uniform(0.2, 1.0), rng.gauss(0, 1), 1.0),
                    None,
                    False,
                )
            )
        # own pairs of an image the key places elsewhere: the S6-time negatives (T-KWLEAK). Appended last with a count
        # that is a multiple of 6, so the position-based groups of the fold tests keep the rows they had before
        for i in range(18 * per_split):
            rows.append(
                PairRow(
                    "s",
                    f"{split}-w{i}",
                    split,
                    CONCEPT_HEAD,
                    "own_wrong_folder",
                    0,
                    None,
                    (
                        own_rng.uniform(0.2, 1.0),
                        own_rng.gauss(0, 1),
                        own_rng.gauss(0.01, 0.05),
                        own_rng.uniform(0.0, 0.6),
                        1.0,
                    ),
                    None,
                    False,
                )
            )
    return rows


ROLES = {
    SCORER: RoleIdentity("p-scorer", "rev-1", 1024, "score_first_token"),
    KEYWORD_SCORER: RoleIdentity("p-keyword", "rev-1", 1024, "score_first_token"),
}


def vlm_world(seed: int = 9, *, mode: str = "score_first_token", per_class: int = 60) -> list[VlmRow]:
    """Raw answers of both roles on both splits: present items answer high, absent items low, with overlap."""
    rng = random.Random(seed)
    rows: list[VlmRow] = []
    for role, kind in ((SCORER, "own"), (KEYWORD_SCORER, "keyword")):
        key = calibration_key_of(ROLES[role], mode, "openai_compatible", "model-a")
        for split in ("dev", "test"):
            if split == "test":  # the test split repeats the dev answers: every dev cut is confirmed exactly
                rows += [
                    VlmRow(r.source_id, "t" + r.content_id, "test", r.role, r.kind, r.key, r.raw, r.label)
                    for r in rows
                    if r.role == role
                ]
                break
            for i in range(per_class):
                rows.append(
                    VlmRow(
                        "s",
                        f"{split}-{role}-p{i}",
                        split,
                        role,
                        kind,
                        key,
                        min(1.0, max(0.0, rng.gauss(0.8, 0.15))),
                        True,
                    )
                )
                rows.append(
                    VlmRow(
                        "s",
                        f"{split}-{role}-n{i}",
                        split,
                        role,
                        kind,
                        key,
                        min(1.0, max(0.0, rng.gauss(0.25, 0.2))),
                        False,
                    )
                )
    return rows
