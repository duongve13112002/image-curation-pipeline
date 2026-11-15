"""T-REFITFIX (A): the keyword head is trained, calibrated and ECE-gated on the own-concept keywords S6 scores; the
`keyword_cross` rows leave the fit. Plain rows and labelled doubles; no stores."""

from __future__ import annotations

import dataclasses
from typing import Any

import numpy as np
import pytest
from cal_helpers import cal_settings, router_world
from cv_helpers import cv_settings, fit_settings_for_cv, grouped_world

from curation.fit.calibration import Logistic, predict_logistic, reliability
from curation.fit.cv import fit_router_folds
from curation.fit.pairs import (
    KEYWORD_HEAD,
    KEYWORD_OWN_ROLES,
    KIND_KEYWORD_CROSS,
    PairRow,
)
from curation.fit.router import OWN_IMBALANCE_NOTE, fit_router, keyword_rows
from curation.fit.run import RULE_REVISIONS

INFO = {"embedding_model_id": "emb-1"}


def with_cross(
    world: list[PairRow], *, per_split: int = 60, features: tuple[float, ...] = (0.1, 3.0)
) -> list[PairRow]:
    """The world plus cross keyword rows: mostly negative, a few positive, on both splits (a prior that differs by split)."""
    extra: list[PairRow] = []
    for split, n_pos in (("dev", 20), ("test", 2)):
        for i in range(per_split):
            extra.append(
                PairRow(
                    "s",
                    f"{split}-x{i}",
                    split,
                    KEYWORD_HEAD,
                    KIND_KEYWORD_CROSS,
                    1,
                    0,
                    (features[0] + 0.01 * (i % 7), features[1] - 0.05 * (i % 5), 1.0),
                    None,
                    i < n_pos,
                )
            )
    return [*world, *extra]


def keyword_head(result: Any, name: str) -> Any:
    art = next(iter(result.artifacts.values()))
    return art["heads"][name]


def test_keyword_rows_are_the_own_roles_and_the_cross_rows_are_counted() -> None:
    world = with_cross(router_world())
    own, left_out = keyword_rows(world)
    assert own and all(r.head == KEYWORD_HEAD and r.role in KEYWORD_OWN_ROLES for r in own)
    assert left_out == {"dev": 60, "test": 60}
    assert not any(r.role == KIND_KEYWORD_CROSS for r in own)


def test_cross_rows_do_not_move_the_keyword_head_or_its_ece() -> None:
    """The head and the ECE of a world with 120 cross rows equal those of the world without them (the fit never sees them)."""
    s = cal_settings(vlm=False)
    plain = fit_router(s, router_world(), INFO)[0]
    mixed = fit_router(s, with_cross(router_world()), INFO)[0]
    assert plain.status == mixed.status, (plain.reason, mixed.reason)
    assert keyword_head(plain, "keyword") == keyword_head(mixed, "keyword")
    for key in ("test_ece", "test_ece_lower", "test_ece_upper", "dev_present", "dev_absent", "test_present"):
        assert plain.counts["keyword"][key] == mixed.counts["keyword"][key], key
    assert mixed.counts["keyword"]["cross_rows_not_fitted"] == {"dev": 60, "test": 60}
    assert plain.counts["keyword"]["cross_rows_not_fitted"] == {"dev": 0, "test": 0}
    assert OWN_IMBALANCE_NOTE in mixed.notes


def test_the_reported_keyword_ece_is_the_own_population_ece_not_the_pooled_one() -> None:
    s = cal_settings(vlm=False)
    world = with_cross(router_world())
    result = fit_router(s, world, INFO)[0]
    head = keyword_head(result, "keyword")
    model = Logistic(tuple(head["coef"]), head["intercept"], 0)

    def ece(rows: list[PairRow]) -> float:
        p = predict_logistic(model, np.array([r.features for r in rows], dtype=np.float64))
        rel = reliability(
            p,
            [r.label for r in rows],
            bins=s.reliability_bins,
            resamples=s.bootstrap_resamples,
            seed=s.seed,
            method=s.interval_method,
            confidence=s.confidence,
        )
        return float(rel.ece)

    test_rows = [r for r in world if r.head == KEYWORD_HEAD and r.split == "test"]
    own = [r for r in test_rows if r.role in KEYWORD_OWN_ROLES]
    assert result.counts["keyword"]["test_ece"] == pytest.approx(ece(own))
    assert ece(own) != pytest.approx(ece(test_rows))  # the pooled mix is a different number


def test_the_fit_revision_moves_so_a_resume_never_replays_the_pooled_head() -> None:
    assert RULE_REVISIONS["router"] >= 3


def test_the_folds_scope_fits_and_gates_the_keyword_head_on_the_own_rows_too() -> None:
    s = fit_settings_for_cv(**{"fit.calibration.ece_max": 1.0})
    world = grouped_world()
    crossed = [
        dataclasses.replace(r, group=f"g{i % 6}", concept_key="x")
        for i, r in enumerate(with_cross(world)[len(world) :])
    ]
    plain = fit_router_folds(s, world, INFO, cv_settings(6, 4))[0]
    mixed = fit_router_folds(s, [*world, *crossed], INFO, cv_settings(6, 4))[0]
    own_count = len(keyword_rows(world)[0])
    assert mixed.counts["keyword"]["rows"] == plain.counts["keyword"]["rows"] == own_count
    # review finding 3: the folds report carries the cross-row count like the split path
    assert mixed.counts["keyword"]["cross_rows_not_fitted"] == {"dev": 60, "test": 60}
    assert plain.counts["keyword"]["cross_rows_not_fitted"] == {"dev": 0, "test": 0}
    assert mixed.counts["folds"]["rows_with_out_of_fold_probability"]["keyword"] <= own_count
    assert mixed.counts["folds"]["pooled"]["keyword"] == pytest.approx(
        plain.counts["folds"]["pooled"]["keyword"]
    )
