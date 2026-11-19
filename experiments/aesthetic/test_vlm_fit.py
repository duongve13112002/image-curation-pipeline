"""The candidate-4 maths and its artifact: expected score, ridge fit, monotone step, disjointness, key binding."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from experiments.aesthetic.vlm_fit import (
    MODE_FIRST_TOKEN,
    MODE_STRUCTURED,
    LetterVector,
    ScoreKey,
    features,
    fit_choice_scores,
    identities_digest,
    load_artifact,
    pool_adjacent,
    predict,
    read_vector,
    sample_rows,
    write_artifact,
)

LETTERS = ("A", "B", "C", "D")
KEY = ScoreKey(LETTERS, "openai_compatible", "m", "p0", "p" * 64, "a" * 64, 1024)
GRID = (0.01, 0.1, 1.0, 10.0)


def vec(
    identity: str, mode: str, vector: tuple[float, ...] | None, choice: str | None = None
) -> LetterVector:
    return LetterVector(
        identity, mode, "ok" if vector is not None else "incomplete_letters", vector, choice,
        0.0 if vector is not None else None, 1.0, 1, 3, 1, (),
    )  # fmt: skip


def first_token_rows(count: int, prefix: str, seed: int = 0) -> list[tuple[LetterVector, float]]:
    """Human scores 1..9 whose letter probabilities peak at the matching letter (a synthetic, labelled fixture)."""
    rng = np.random.RandomState(seed)
    rows = []
    for n in range(count):
        human = 1.0 + 8.0 * (n % 9) / 8.0
        peak = min(3, int((human - 1.0) / 8.0 * 4.0))
        raw = rng.uniform(0.01, 0.2, 4)
        raw[peak] += 1.0
        rows.append((vec(f"{prefix}{n}", MODE_FIRST_TOKEN, tuple(float(x) for x in raw / raw.sum())), human))
    return rows


def structured_rows(count: int, prefix: str) -> list[tuple[LetterVector, float]]:
    rows = []
    for n in range(count):
        human = 1.0 + 8.0 * (n % 9) / 8.0
        peak = min(3, int((human - 1.0) / 8.0 * 4.0))
        conf = [0.1, 0.1, 0.1, 0.1]
        conf[peak] = 0.7
        rows.append((vec(f"{prefix}{n}", MODE_STRUCTURED, tuple(conf), LETTERS[peak]), human))
    return rows


def test_expected_score_is_the_probability_weighted_fitted_letter_score() -> None:
    artifact = {
        "mode": MODE_FIRST_TOKEN,
        "form": "expected",
        "letters": list(LETTERS),
        "scores": [1.0, 2.0, 3.0, 4.0],
    }
    item = vec("a", MODE_FIRST_TOKEN, (0.1, 0.2, 0.3, 0.4))
    assert predict(artifact, item) == pytest.approx(0.1 + 0.4 + 0.9 + 1.6)
    assert predict(artifact, vec("b", MODE_FIRST_TOKEN, None)) is None  # unscored, never 0
    with pytest.raises(ValueError, match="modes never mix"):
        predict(artifact, vec("c", MODE_STRUCTURED, (0.1, 0.2, 0.3, 0.4), "A"))


def test_fit_first_token_is_monotone_and_ranks_the_tune_rows() -> None:
    mode, fit = fit_choice_scores(
        first_token_rows(60, "t"),
        first_token_rows(40, "u", seed=1),
        letters=LETTERS,
        lambda_grid=GRID,
        min_items=30,
    )
    assert mode == MODE_FIRST_TOKEN and fit.form == "expected" and fit.lam in GRID
    assert list(fit.scores) == sorted(fit.scores)
    assert fit.tune_spearman is not None and fit.tune_spearman > 0.8


def test_fit_structured_chooses_between_the_choice_map_and_the_confidence_ridge() -> None:
    mode, fit = fit_choice_scores(
        structured_rows(60, "t"), structured_rows(40, "u"), letters=LETTERS, lambda_grid=GRID, min_items=30
    )
    assert mode == MODE_STRUCTURED and fit.form in {"choice", "confidence"}
    assert list(fit.scores) == sorted(fit.scores)
    assert (fit.form == "choice") == (fit.lam is None)


def test_fit_forces_a_non_decreasing_map_and_reports_the_adjustment() -> None:
    train = structured_rows(60, "t")
    flipped = [
        (vec(v.identity, v.mode, v.vector, v.choice), 10.0 - h) for v, h in train
    ]  # higher letter, lower score
    _, fit = fit_choice_scores(flipped, flipped, letters=LETTERS, lambda_grid=GRID, min_items=30)
    assert list(fit.scores) == sorted(fit.scores) and fit.monotone_adjusted
    assert fit.scores != fit.raw_scores


def test_fit_refuses_mixed_modes_too_few_rows_and_unknown_modes() -> None:
    train, tune = first_token_rows(40, "t"), structured_rows(40, "u")
    with pytest.raises(ValueError, match="one supported answer mode"):
        fit_choice_scores(train, tune, letters=LETTERS, lambda_grid=GRID, min_items=30)
    with pytest.raises(ValueError, match="too few"):
        fit_choice_scores(
            train[:5], first_token_rows(40, "u"), letters=LETTERS, lambda_grid=GRID, min_items=30
        )
    unscored = [(vec(f"x{n}", MODE_FIRST_TOKEN, None), 5.0) for n in range(40)]
    with pytest.raises(ValueError, match="too few"):  # unscored rows are counted out, never scored 0
        fit_choice_scores(train, unscored, letters=LETTERS, lambda_grid=GRID, min_items=30)
    other = [(vec(f"x{n}", "generate", (1.0, 0.0, 0.0, 0.0)), 5.0) for n in range(40)]
    with pytest.raises(ValueError, match="one supported answer mode"):
        fit_choice_scores(other, other, letters=LETTERS, lambda_grid=GRID, min_items=30)
    with pytest.raises(
        ValueError, match="no scored train or tune answer"
    ) as none_scored:  # P3-c: its own message
        fit_choice_scores(unscored, unscored, letters=LETTERS, lambda_grid=GRID, min_items=30)
    assert "modes never mix" not in str(none_scored.value)


def test_lambda_is_chosen_on_tune_not_on_train() -> None:
    train = first_token_rows(60, "t")
    tune = first_token_rows(40, "u", seed=1)
    _, fit = fit_choice_scores(train, tune, letters=LETTERS, lambda_grid=(1e-6, 1e6), min_items=30)
    assert fit.lam == 1e-6  # a huge lambda collapses every score to the mean and ranks worse
    _, huge = fit_choice_scores(train, tune, letters=LETTERS, lambda_grid=(1e6,), min_items=30)
    assert fit.tune_spearman is not None and huge.tune_spearman is not None
    assert fit.tune_spearman >= huge.tune_spearman


def test_the_winning_lambda_is_the_best_on_tune_even_where_train_prefers_another() -> None:
    wide = (1e-6, 1e-2, 1.0, 1e2, 1e4)
    found = 0
    for seed in range(40):  # noisy labels: some seeds make train and tune disagree about the best lambda
        rng = np.random.RandomState(seed)
        rows = []
        for n in range(80):
            raw = rng.uniform(0.01, 1.0, 4)
            rows.append(
                (
                    vec(f"r{n}", MODE_FIRST_TOKEN, tuple(float(x) for x in raw / raw.sum())),
                    float(rng.uniform(1, 9)),
                )
            )
        train, tune = rows[:40], rows[40:]

        def best(
            fit_rows: list[tuple[LetterVector, float]], eval_rows: list[tuple[LetterVector, float]]
        ) -> float | None:
            rho = {
                lam: fit_choice_scores(
                    fit_rows, eval_rows, letters=LETTERS, lambda_grid=(lam,), min_items=30
                )[1].tune_spearman
                for lam in wide
            }
            return max(rho, key=lambda lam: -math.inf if rho[lam] is None else float(rho[lam] or 0.0))

        on_tune, on_train = best(train, tune), best(train, train)
        chosen = fit_choice_scores(train, tune, letters=LETTERS, lambda_grid=wide, min_items=30)[1].lam
        assert chosen == on_tune
        found += on_tune != on_train
    assert found > 0  # the check is only meaningful where the two criteria differ


def test_forms_are_compared_on_the_tune_rows_both_can_score_and_unusable_rows_are_counted_out() -> None:
    """P3-4 rule: choice needs a valid choice; confidence needs the full map; forms compete on shared tune rows."""
    train, tune = structured_rows(60, "t"), structured_rows(40, "u")
    partial = [
        (replace(item, confidence_complete=False, vector=(0.0, 0.0, 0.0, 0.0)), human)
        for item, human in train[:20]
    ]
    failed = [
        (vec(f"f{n}", "", None), 5.0) for n in range(5)
    ]  # request_failed vectors carry no mode and no vector
    mixed_train = partial + train[20:] + failed
    mode, fit = fit_choice_scores(mixed_train, tune, letters=LETTERS, lambda_grid=GRID, min_items=30)
    assert mode == MODE_STRUCTURED and fit.form in {"choice", "confidence"}
    assert features(partial[0][0], "confidence", LETTERS) is None  # not a confidence row ...
    assert features(partial[0][0], "choice", LETTERS) is not None  # ... but a choice row
    only_choice = [(replace(i, confidence_complete=False), h) for i, h in train]
    _, choice_fit = fit_choice_scores(only_choice, tune, letters=LETTERS, lambda_grid=GRID, min_items=30)
    assert choice_fit.form == "choice"  # a form with too few usable train rows is not eligible
    path_scores = {
        "mode": MODE_STRUCTURED,
        "form": "confidence",
        "letters": list(LETTERS),
        "scores": [1, 2, 3, 4],
    }
    assert (
        predict(path_scores, failed[0][0]) is None
    )  # an unscored request is None whatever the artifact says


def test_all_zero_confidence_has_no_feature_row() -> None:
    item = vec("z", MODE_STRUCTURED, (0.0, 0.0, 0.0, 0.0), "A")
    assert features(item, "confidence", LETTERS) is None
    assert features(vec("n", MODE_STRUCTURED, (1.0, -0.5, 0.0, 0.0), "A"), "confidence", LETTERS) is None
    with pytest.raises(ValueError, match="unknown fit form"):
        features(item, "other", LETTERS)


def test_sample_is_seeded_nested_and_stratified() -> None:
    rows: list[dict[str, Any]] = [
        {"identity": f"i{n}", "score": float(n % 10) + n / 1000} for n in range(200)
    ]
    first = sample_rows(rows, 40, 7, 10)
    assert first == sample_rows(rows, 40, 7, 10)
    assert sample_rows(rows, 80, 7, 10)[:40] == first  # nested: the small fit set lies inside the larger one
    assert first != sample_rows(rows, 40, 8, 10)
    assert len({r["identity"] for r in first}) == 40
    ordered = sorted(float(r["score"]) for r in rows)
    bins = {ordered.index(float(r["score"])) * 10 // 200 for r in first}
    assert len(bins) == 10  # every score decile is represented
    for count, strata in ((0, 10), (201, 10), (5, 0)):
        with pytest.raises(ValueError, match="between 1"):
            sample_rows(rows, count, 7, strata)
    with pytest.raises(ValueError, match="finite"):
        sample_rows([{"identity": "x", "score": float("nan")}], 1, 0, 1)


def _write(path: Path, test_ids: set[str] | None = None) -> tuple[Any, Any]:
    train, tune = first_token_rows(40, "t"), first_token_rows(40, "u", seed=1)
    mode, fit = fit_choice_scores(train, tune, letters=LETTERS, lambda_grid=GRID, min_items=30)
    write_artifact(path, KEY, mode, fit, train, tune, test_identities=test_ids or {"test0"})
    return fit, train


def test_artifact_round_trips_and_binds_every_key_field(tmp_path: Path) -> None:
    path = tmp_path / "scores.parquet"
    fit, _ = _write(path)
    record = load_artifact(path, KEY)
    assert (
        record["scores"] == list(fit.scores)
        and record["mode"] == MODE_FIRST_TOKEN
        and record["n_train"] == 40
    )
    assert record["train_items_sha256"] == identities_digest([f"t{n}" for n in range(40)])
    for change in (
        {"letters": ("A", "B", "C")},
        {"provider": "gemini"},
        {"model_id": "other"},
        {"prompt_id": "p1"},
        {"prompts_sha256": "q" * 64},  # same label, other prompt text (P2-2)
        {"pipeline_profile_sha256": "b" * 64},
        {"image_max_side": 512},
        {"image_max_side": None},
    ):
        with pytest.raises(ValueError, match="belong to another"):
            load_artifact(path, replace(KEY, **change))


def test_artifact_refuses_missing_existing_and_test_rows(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="fit_from_train"):
        load_artifact(tmp_path / "none.parquet", KEY)
    path = tmp_path / "scores.parquet"
    _write(path)
    with pytest.raises(FileExistsError):
        _write(path)
    other = tmp_path / "other.parquet"
    with pytest.raises(ValueError, match="disjoint"):  # a test identity inside the fit rows
        _write(other, {"u7"})
    assert not other.exists()
    train = first_token_rows(40, "t")
    with pytest.raises(ValueError, match="unique"):  # the same identity in train and tune
        write_artifact(
            tmp_path / "dup.parquet", KEY, MODE_FIRST_TOKEN,
            fit_choice_scores(train, train, letters=LETTERS, lambda_grid=GRID, min_items=30)[1],
            train, train, test_identities=set(),
        )  # fmt: skip


@pytest.mark.parametrize(
    "change",
    [
        {"scores": [3.0, 2.0, 1.0, 0.0]},
        {"scores": [1.0, 2.0]},
        {"scores": [1.0, 2.0, 3.0, math.inf]},
        {"mode": "other"},
        {"form": "choice"},
    ],
)
def test_artifact_refuses_a_malformed_record(tmp_path: Path, change: dict[str, Any]) -> None:
    path = tmp_path / "scores.parquet"
    _write(path)
    record = pq.read_table(path).to_pylist()[0]
    bad = tmp_path / "bad.parquet"
    pq.write_table(pa.Table.from_pylist([{**record, **change}]), bad)
    with pytest.raises(ValueError, match="malformed"):
        load_artifact(bad, KEY)
    two = tmp_path / "two.parquet"
    pq.write_table(pa.Table.from_pylist([record, record]), two)
    with pytest.raises(ValueError, match="exactly one"):
        load_artifact(two, KEY)


def _outcome(mode: str, **fields: Any) -> Any:
    base: dict[str, Any] = {"first_token": None, "structured": None}
    result = SimpleNamespace(
        status="ok", scoring_mode=mode, latency_ms=1.0, attempts=1,
        tokens=SimpleNamespace(input=1, output=1), warnings=(), **{**base, **fields},
    )  # fmt: skip
    return SimpleNamespace(error=None, result=result)


_UNIT = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)


@settings(derandomize=True, deadline=None, max_examples=60)
@given(st.lists(_UNIT, min_size=4, max_size=4), st.floats(0.0, 1.0, allow_nan=False))
def test_reader_keeps_the_letter_order_and_the_outside_mass(values: list[float], outside: float) -> None:
    p = dict(zip(LETTERS, values, strict=True))
    first = SimpleNamespace(p=p, outside_mass=outside)
    got = read_vector("x", _outcome(MODE_FIRST_TOKEN, first_token=first), ("D", "A", "C", "B"))
    assert (
        got.vector == (p["D"], p["A"], p["C"], p["B"]) and got.outside_mass == outside and got.status == "ok"
    )
    missing = SimpleNamespace(p=None, outside_mass=outside)
    assert read_vector("x", _outcome(MODE_FIRST_TOKEN, first_token=missing), LETTERS).vector is None


@settings(derandomize=True, deadline=None, max_examples=60)
@given(st.lists(st.floats(0.001, 1.0, allow_nan=False), min_size=4, max_size=4))
def test_confidence_features_sum_to_one_and_preserve_the_ratios(values: list[float]) -> None:
    item = vec("x", MODE_STRUCTURED, tuple(values), "A")
    row = features(item, "confidence", LETTERS)
    assert row is not None and float(row.sum()) == pytest.approx(1.0)
    assert list(np.argsort(row, kind="stable")) == list(np.argsort(values, kind="stable"))


@settings(derandomize=True, deadline=None, max_examples=60)
@given(
    st.lists(st.floats(-1e3, 1e3, allow_nan=False), min_size=1, max_size=12),
    st.lists(st.floats(1e-3, 1e3, allow_nan=False), min_size=12, max_size=12),
)
def test_pool_adjacent_is_non_decreasing_and_keeps_the_weighted_mean(
    values: list[float], weights: list[float]
) -> None:
    y, w = np.asarray(values), np.asarray(weights[: len(values)])
    out = pool_adjacent(y, w)
    assert len(out) == len(y) and np.all(np.diff(out) >= -1e-9)
    assert float((out * w).sum() / w.sum()) == pytest.approx(float((y * w).sum() / w.sum()), abs=1e-6)
    if np.all(np.diff(y) >= 0):
        assert out == pytest.approx(y)  # an already monotone map is unchanged


@settings(derandomize=True, deadline=None, max_examples=25)
@given(st.integers(0, 50), st.lists(st.floats(1.0, 9.0, allow_nan=False), min_size=60, max_size=60))
def test_fitted_scores_are_always_non_decreasing(seed: int, humans: list[float]) -> None:
    rng = np.random.RandomState(seed)
    rows = []
    for n, human in enumerate(humans):
        raw = rng.uniform(0.01, 1.0, 4)
        rows.append((vec(f"r{n}", MODE_FIRST_TOKEN, tuple(float(x) for x in raw / raw.sum())), human))
    _, fit = fit_choice_scores(rows[:30], rows[30:], letters=LETTERS, lambda_grid=GRID, min_items=30)
    assert list(fit.scores) == sorted(fit.scores) and all(math.isfinite(x) for x in fit.scores)
