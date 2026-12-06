"""Helpers of the fold-confirmation tests (test-only code): synthetic rows with split groups and a labelled crafted fold."""

from __future__ import annotations

from concurrent.futures import Future
from dataclasses import replace
from typing import Any

from cal_helpers import cal_settings, router_world

from curation.fit.cv_settings import CvSettings
from curation.fit.pairs import PairRow

INFO: dict[str, Any] = {"embedding_model_id": "model-x"}


class SerialPool:
    """Labelled synchronous transport for differential tests and in-process spies."""

    def __init__(self, *_args: Any) -> None:
        pass

    def __enter__(self) -> SerialPool:
        return self

    def __exit__(self, *_args: Any) -> None:
        pass

    def submit(self, _name: str, compute: Any, *args: Any) -> Future[Any]:
        result: Future[Any] = Future()
        result.set_result(compute(*args))
        return result

    def collect(self, jobs: list[tuple[str, Future[Any]]]) -> list[Any]:
        return [future.result(timeout=0) for _, future in jobs]


def cv_settings(folds: int = 3, need: int = 2, rows: str = "every", seed: int = 3) -> CvSettings:
    return CvSettings("folds", folds, need, rows, seed, (60, 5))


def grouped_world(groups: int = 6, seed: int = 5) -> list[PairRow]:
    """The seeded router rows of two independent draws, each row in one of `groups` split groups (a test double: the
    groups are assigned by position, not by gold folders)."""
    rows = router_world(seed, same_test=False)
    return [replace(r, group=f"g{i % groups}", concept_key=f"c{r.ordinal}") for i, r in enumerate(rows)]


def fit_settings_for_cv(**overrides: Any) -> Any:
    return cal_settings(vlm=False, **overrides)
