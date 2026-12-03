"""Helpers of the calibration-fit tests (test-only code): explicit profile values and seeded synthetic worlds.

Every number is a test value, not a recommendation; the rows are labelled doubles of the S3 `concept_scores` features and of
the raw answers of a collection run (no stage ran, no model was called).
"""

from __future__ import annotations

import math
import random
from dataclasses import replace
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
                "isotonic_min_block_rows": 1,
                "reliability_bins": 5,
                "bootstrap_resamples": 50,
                "ece_max": 0.2,
            },
            "vlm_precision_min": {"present": 0.9, "keyword": 0.9, "candidate": 0.9},
            "vlm_artifact": "vlm_fitted.json",  # T-VLMKINDS: the fit's output, never the collection file below
            "vlm_runs": [{"id": "main", "data_root": None, "chunk_set": None}],
            "keyword_labels": {"cross_concept_rows": "keep"},
            "vlm_label_exclusions": {"file": None},  # T-KWREFIT: the example profile's value
        },
        "router": {
            "calibrator": {
                "features": FEATURES,
                "keyword_features": KEYWORD_FEATURES,
                "artifact": "router_cal.json",
            },
            "candidates": {"reference_ann": False},  # T-REFINFO B5: the examples' value
            "precision_target": 0.9,
            "candidate_recall_target": 0.85,  # T-CANDKEYS: differs from decision.recall_target (0.9) on purpose
        },
        "vlm": {
            "stage": {
                "calibration_artifact": "vlm_cal.json",
                "calibration_kinds": {"own": "own", "candidate": "candidate", "keyword": "keyword"},
                "request_kinds": ["own", "candidate", "keyword"],
            }
        },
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
    SCORER: RoleIdentity(
        "p-scorer", "rev-1", 1024, "score_first_token", ("score_first_token",), "sha256:" + "1" * 64
    ),
    KEYWORD_SCORER: RoleIdentity(
        "p-keyword", "rev-1", 1024, "score_first_token", ("score_first_token",), "sha256:" + "1" * 64
    ),
}


KIND_ROLES = (("own", SCORER), ("candidate", SCORER), ("keyword", KEYWORD_SCORER))  # request kind -> its role
GROUPS = {
    "own": "own",
    "candidate": "candidate",
    "keyword": "keyword",
}  # `vlm.stage.calibration_kinds` of cal_values


def vlm_world(
    seed: int = 9,
    *,
    mode: str = "score_first_token",
    per_class: int = 60,
    groups: dict[str, str] | None = None,
    kinds: tuple[str, ...] = ("own", "candidate", "keyword"),
    shift: dict[str, float] | None = None,
) -> list[VlmRow]:
    """Raw answers of every request kind on both splits: present items answer high, absent items low, with overlap. A kind
    has its own seeded stream (`seed`, kind), so changing one kind's rows (`shift`: added to that kind's mean answers) or
    leaving it out (`kinds`) never moves another kind's rows."""
    rows: list[VlmRow] = []
    for kind, role in KIND_ROLES:
        if kind not in kinds:
            continue
        rng = random.Random(f"{seed}-{kind}")
        move = (shift or {}).get(kind, 0.0)
        key = calibration_key_of(ROLES[role], mode, "openai_compatible", "model-a", (groups or GROUPS)[kind])
        mine: list[VlmRow] = []
        for i in range(per_class):
            for label, mean, sd in ((True, 0.8, 0.15), (False, 0.25, 0.2)):
                mine.append(
                    VlmRow(
                        "s",
                        f"dev-{kind}-{'p' if label else 'n'}{i}",
                        "dev",
                        role,
                        kind,
                        key,
                        min(1.0, max(0.0, rng.gauss(mean + move, sd))),
                        label,
                        "gold" if label else "construction",
                        words=(kind,),
                        ask_key=f"ak-{kind}-{'p' if label else 'n'}{i}",
                    )
                )
        # the test split repeats the dev answers: every dev cut is confirmed exactly
        rows += mine + [
            replace(r, content_id="t" + r.content_id, split="test", ask_key="t" + r.ask_key) for r in mine
        ]
    return rows
