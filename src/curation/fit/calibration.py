"""The numerics of the calibration fits (T-022b): a ridge logistic regression by Newton steps (S6), Platt scaling and
isotonic regression by pool-adjacent-violators (S7), the Platt-or-isotonic choice by K-fold Brier score, and the
reliability table with the expected calibration error (ECE) and its seeded bootstrap interval.

NumPy only: the project environment carries no scikit-learn or SciPy and installs nothing outside it (AGENTS.md section 4).
Every function is pure; a degenerate input raises `CalibrationRefused` with the reason, never returns a guessed model.
`apply_platt` and `apply_isotonic` are the arithmetic of the readers (`vlm/stage_calibration.py` `Entry.apply`,
`router/calibrator.py` `Head.predict`); a test pins the equality.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray

from .errors import FitError
from .intervals import interval

F64 = NDArray[np.float64]
PLATT, ISOTONIC = "platt", "isotonic"  # protocol-bound: the `method` values of `vlm_calibration.v0`
_HALVINGS = 30  # algorithmic: step halvings of the Newton line search before the step is declared failed


class CalibrationRefused(FitError):
    """The data cannot support this calibration (one class, too few rows, no convergence...); the message says why."""


def _as_matrix(x: Any, y: Any) -> tuple[F64, NDArray[np.bool_]]:
    xs = np.asarray(x, dtype=np.float64)
    ys = np.asarray(y, dtype=bool)
    if xs.ndim != 2 or ys.ndim != 1 or xs.shape[0] != ys.shape[0]:
        raise CalibrationRefused(f"features {xs.shape} and labels {ys.shape} do not match")
    if xs.shape[0] < 2 or xs.shape[1] < 1:
        raise CalibrationRefused(f"{xs.shape[0]} rows and {xs.shape[1]} features: nothing to fit")
    if not np.isfinite(xs).all():
        raise CalibrationRefused("a feature is not finite (fills must be applied before the fit)")
    if ys.all() or not ys.any():
        raise CalibrationRefused("one class only: a calibrator needs both present and absent labels")
    return xs, ys


@dataclass(frozen=True)
class Logistic:
    coef: tuple[float, ...]
    intercept: float
    iterations: int


def _objective(xs: F64, ys: NDArray[np.bool_], w: F64, l2: float) -> float:
    z = xs @ w[:-1] + w[-1]
    # log(1 + exp(z)) - y z, stable form
    nll = float(np.sum(np.logaddexp(0.0, z) - ys * z))
    return nll + 0.5 * l2 * float(w[:-1] @ w[:-1])


def fit_logistic(x: Any, y: Any, *, l2: float, max_iter: int, tolerance: float) -> Logistic:
    """Ridge logistic regression (the intercept is not penalised) by damped Newton steps. `l2 > 0` keeps the problem
    strictly convex, so separable data still has a finite solution."""
    if not l2 > 0 or max_iter < 1 or not tolerance > 0:
        raise CalibrationRefused("l2 and tolerance must be above 0 and max_iter at least 1")
    xs, ys = _as_matrix(x, y)
    n, d = xs.shape
    design = np.hstack([xs, np.ones((n, 1))])
    w = np.zeros(d + 1)
    penalty = np.diag([l2] * d + [0.0])
    current = _objective(xs, ys, w, l2)
    for iteration in range(1, max_iter + 1):
        z = design @ w
        p = 1.0 / (1.0 + np.exp(-np.clip(z, -700, 700)))
        grad = design.T @ (p - ys) + penalty @ w
        hess = design.T @ (design * (p * (1 - p))[:, None]) + penalty
        try:
            step = np.linalg.solve(hess, grad)
        except np.linalg.LinAlgError:
            raise CalibrationRefused(
                "the Newton system is singular (constant or collinear features)"
            ) from None
        scale = 1.0
        for _ in range(_HALVINGS):
            trial = _objective(xs, ys, w - scale * step, l2)
            if trial <= current:
                break
            scale /= 2
        else:
            raise CalibrationRefused("the line search found no descent step")
        w = w - scale * step
        current = trial
        if float(np.max(np.abs(scale * step))) < tolerance:
            return Logistic(tuple(float(v) for v in w[:-1]), float(w[-1]), iteration)
    raise CalibrationRefused(f"no convergence in {max_iter} Newton steps (tolerance {tolerance})")


def predict_logistic(model: Logistic, x: Any) -> F64:
    z = np.asarray(x, dtype=np.float64) @ np.asarray(model.coef) + model.intercept
    out: F64 = 0.5 * (1.0 + np.tanh(0.5 * z))  # the stable sigmoid
    return out


# ---- the two S7 maps ---------------------------------------------------------------------------------------------
def _raw_scores(raw: Any, y: Any) -> tuple[F64, NDArray[np.bool_]]:
    r = np.asarray(raw, dtype=np.float64)
    ys = np.asarray(y, dtype=bool)
    if r.ndim != 1 or r.shape != ys.shape or r.size < 2:
        raise CalibrationRefused(f"scores {r.shape} and labels {ys.shape} do not match")
    if not np.isfinite(r).all() or r.min() < 0 or r.max() > 1:
        raise CalibrationRefused("a raw P_present is not a finite number in [0, 1]")
    if ys.all() or not ys.any():
        raise CalibrationRefused("one class only: a calibrator needs both present and absent labels")
    return r, ys


@dataclass(frozen=True)
class PlattMap:
    a: float
    b: float


@dataclass(frozen=True)
class IsotonicBlock:
    """One level of an isotonic map, as the fit's evidence (T-KWFIX): the raw range of its rows, how many, how many present."""

    raw_lo: float
    raw_hi: float
    rows: int
    present: int

    @property
    def level(self) -> float:
        return self.present / self.rows

    def view(self) -> dict[str, Any]:
        return {
            "raw_lo": self.raw_lo,
            "raw_hi": self.raw_hi,
            "rows": self.rows,
            "present": self.present,
            "level": self.level,
        }


@dataclass(frozen=True)
class IsotonicMap:
    x: tuple[float, ...]
    y: tuple[float, ...]
    # the fit's evidence, not part of the artifact (`KeyFit.entry` writes x and y only)
    blocks: tuple[IsotonicBlock, ...] = field(default=(), compare=False)


def fit_platt(raw: Any, y: Any, *, l2: float, max_iter: int, tolerance: float) -> PlattMap:
    r, ys = _raw_scores(raw, y)
    model = fit_logistic(r[:, None], ys, l2=l2, max_iter=max_iter, tolerance=tolerance)
    if not model.coef[0] > 0:
        raise CalibrationRefused(
            f"the Platt slope is {model.coef[0]:.6g}, not above 0: the raw score does not rise with the label"
        )
    return PlattMap(model.coef[0], model.intercept)


def _pool(blocks: list[list[float]], a: int) -> None:
    """Pool blocks a and a + 1 in place (a block is [sum of labels, count, x_lo, x_hi])."""
    lo, hi = blocks[a], blocks[a + 1]
    blocks[a : a + 2] = [[lo[0] + hi[0], lo[1] + hi[1], lo[2], hi[3]]]


def _pool_small(blocks: list[list[float]], min_rows: int) -> None:
    """T-KWFIX: no level rests on fewer than `min_rows` rows. The smallest such block (the lowest raw on a tie) is pooled
    into the neighbour whose pooling adds the least squared error, n_i n_j / (n_i + n_j) (m_i - m_j)^2 (a tie goes to the
    lower neighbour, the stricter level for a precision cut), until every block reaches the minimum or one block is left.
    Pool-adjacent-violators leaves strictly increasing levels, and pooling two adjacent blocks gives a level strictly
    between their outer neighbours' levels, so the levels stay strictly increasing: no equal neighbours arise to pool (the
    property test of `tests/fit/test_kwfix_isotonic.py` checks it)."""
    while len(blocks) > 1:
        small = [i for i, b in enumerate(blocks) if b[1] < min_rows]
        if not small:
            break
        i = min(small, key=lambda k: (blocks[k][1], k))

        def cost(j: int, i: int = i) -> float:
            (si, ni), (sj, nj) = blocks[i][:2], blocks[j][:2]
            return ni * nj / (ni + nj) * (si / ni - sj / nj) ** 2

        j = min((k for k in (i - 1, i + 1) if 0 <= k < len(blocks)), key=lambda k: (cost(k), k))
        _pool(blocks, min(i, j))


def fit_isotonic(raw: Any, y: Any, *, min_block_rows: int) -> IsotonicMap:
    """Pool-adjacent-violators on the distinct raw values (equal raws share one weighted mean), then every block with fewer
    than `min_block_rows` rows pooled into a neighbour (`fit.calibration.isotonic_min_block_rows`, T-KWFIX), written as
    knots: each block gives its lowest and highest raw value at its level. Between two blocks no row lies, so the map
    extends neither neighbour's level into that empty range (no ramp, no step): from one float above the lower block's
    highest row to one float below the upper block's lowest row it holds the level of the two blocks pooled,
    (s_lo + s_hi) / (n_lo + n_hi), strictly between both levels (fix round 1, R-001). A fitted cut is a block level
    (`cal_cuts` cuts on dev values), so an unseen raw in a gap clears neither a present cut at the upper level nor an
    absent cut at the lower level: it stays doubt, which is kept. x is strictly increasing, y non-decreasing; `blocks`
    carries each level's rows for the evidence."""
    if isinstance(min_block_rows, bool) or not isinstance(min_block_rows, int) or min_block_rows < 1:
        raise CalibrationRefused(f"min_block_rows must be an integer of at least 1, not {min_block_rows!r}")
    r, ys = _raw_scores(raw, y)
    order = np.argsort(r, kind="stable")
    r, t = r[order], ys[order].astype(np.float64)
    blocks: list[list[float]] = []  # [sum of labels, count, x_lo, x_hi]
    i = 0
    while i < r.size:
        j = i
        while j < r.size and r[j] == r[i]:
            j += 1
        blocks.append([float(t[i:j].sum()), float(j - i), float(r[i]), float(r[i])])
        i = j
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] >= blocks[-1][0] / blocks[-1][1]:
            _pool(blocks, len(blocks) - 2)
    _pool_small(blocks, min_block_rows)
    if len(blocks) < 2:
        raise CalibrationRefused("isotonic regression collapsed to one constant level: no informative map")
    xs: list[float] = []
    out: list[float] = []
    for k, (s, c, lo, hi) in enumerate(blocks):
        if k:
            # the gap's open interior, at the pooled level of its two neighbours; floats the gap does not hold are skipped
            level = (blocks[k - 1][0] + s) / (blocks[k - 1][1] + c)
            start, end = float(np.nextafter(xs[-1], np.inf)), float(np.nextafter(lo, -np.inf))
            for x in (start, end) if start < end else (start,) if start == end else ():
                xs.append(x)
                out.append(level)
        for x in (lo,) if lo == hi else (lo, hi):
            xs.append(x)
            out.append(s / c)
    if len(xs) < 2:
        raise CalibrationRefused("isotonic regression found one raw value only: no map between two knots")
    found = tuple(IsotonicBlock(lo, hi, int(c), int(s)) for s, c, lo, hi in blocks)
    return IsotonicMap(tuple(xs), tuple(out), found)


def apply_platt(m: PlattMap, raw: Any) -> F64:
    z = m.a * np.asarray(raw, dtype=np.float64) + m.b
    out: F64 = 0.5 * (1.0 + np.tanh(0.5 * z))
    return out


def apply_isotonic(m: IsotonicMap, raw: Any) -> F64:
    out: F64 = np.interp(np.asarray(raw, dtype=np.float64), m.x, m.y)
    return out


def brier(p: Any, y: Any) -> float:
    ps, ys = np.asarray(p, dtype=np.float64), np.asarray(y, dtype=np.float64)
    if ps.size == 0 or ps.shape != ys.shape:
        raise CalibrationRefused("a Brier score needs matching, non-empty probabilities and labels")
    return float(np.mean((ps - ys) ** 2))


@dataclass(frozen=True)
class MethodChoice:
    method: str
    platt: PlattMap
    isotonic: IsotonicMap | None
    cv_brier: dict[str, float]  # method -> K-fold Brier score of the methods that could be tried
    skipped: dict[str, str]  # method -> why it was not compared


def _folds(y: NDArray[np.bool_], k: int) -> F64:
    """Stratified round-robin fold of every row, in input order: the i-th positive and the i-th negative go to fold i % k."""
    fold = np.zeros(y.size)
    for label in (True, False):
        idx = np.flatnonzero(y == label)
        fold[idx] = np.arange(idx.size) % k
    return fold


def _cv(raw: F64, y: NDArray[np.bool_], k: int, fit_apply: Any) -> float:
    fold = _folds(y, k)
    total = 0.0
    for f in range(k):
        test = fold == f
        if not test.any():
            continue
        p = fit_apply(raw[~test], y[~test], raw[test])
        total += float(np.sum((p - y[test]) ** 2))
    return total / raw.size


def choose_method(
    raw: Any,
    y: Any,
    *,
    l2: float,
    max_iter: int,
    tolerance: float,
    folds: int,
    isotonic_min_per_class: int,
    isotonic_min_block_rows: int,
) -> MethodChoice:
    """Platt or isotonic by the lower K-fold Brier score on the given rows (the dev split). Isotonic is compared only when
    both classes reach `isotonic_min_per_class`; a tie goes to Platt. A method whose fold cannot be fitted is skipped with
    the reason; when Platt itself cannot be fitted the choice is refused. The point Brier here only picks which map is
    offered, on dev rows alone; the decision-268 interval (`brier_difference`) is then taken on the test rows for that one map
    against raw, so choosing the method by the test interval would select on the test split."""
    r, ys = _raw_scores(raw, y)
    if folds < 2 or isotonic_min_per_class < 1 or isotonic_min_block_rows < 1:
        raise CalibrationRefused(
            "folds must be at least 2, isotonic_min_per_class and isotonic_min_block_rows at least 1"
        )
    platt = fit_platt(r, ys, l2=l2, max_iter=max_iter, tolerance=tolerance)
    scores: dict[str, float] = {}
    skipped: dict[str, str] = {}

    def platt_fold(tr: F64, ty: NDArray[np.bool_], te: F64) -> F64:
        return apply_platt(fit_platt(tr, ty, l2=l2, max_iter=max_iter, tolerance=tolerance), te)

    def iso_fold(tr: F64, ty: NDArray[np.bool_], te: F64) -> F64:
        return apply_isotonic(fit_isotonic(tr, ty, min_block_rows=isotonic_min_block_rows), te)

    try:
        scores[PLATT] = _cv(r, ys, folds, platt_fold)
    except CalibrationRefused as exc:
        skipped[PLATT] = str(exc)
    isotonic: IsotonicMap | None = None
    positives, negatives = int(ys.sum()), int((~ys).sum())
    if min(positives, negatives) < isotonic_min_per_class:
        skipped[ISOTONIC] = (
            f"{positives} present and {negatives} absent rows, fewer than {isotonic_min_per_class} of a class"
        )
    else:
        try:
            isotonic = fit_isotonic(r, ys, min_block_rows=isotonic_min_block_rows)
            scores[ISOTONIC] = _cv(r, ys, folds, iso_fold)
        except CalibrationRefused as exc:
            isotonic = None
            skipped[ISOTONIC] = str(exc)
    if PLATT not in scores and ISOTONIC not in scores:
        raise CalibrationRefused(f"neither method could be cross-validated: {skipped}")
    method = min(scores, key=lambda m: (scores[m], m != PLATT))
    return MethodChoice(method, platt, isotonic, scores, skipped)


# ---- reliability and ECE -----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Reliability:
    ece: float
    lower: float
    upper: float
    rows: tuple[dict[str, Any], ...]  # one per non-empty bin


def _ece(p: F64, y: F64, bins: int) -> float:
    idx = np.minimum((p * bins).astype(np.int64), bins - 1)
    total = 0.0
    for b in range(bins):
        m = idx == b
        if m.any():
            total += float(m.sum()) * abs(float(p[m].mean()) - float(y[m].mean()))
    return total / p.size


def _bootstrap_interval(
    n: int, resamples: int, seed: int, confidence: float, stat: Callable[[Any], float], point: float
) -> tuple[float, float]:
    """The one seeded percentile bootstrap of the fit (T-VLMMAPTIE shares it with the ECE interval): `resamples` draws of `n`
    row indices with replacement from one stream of `seed`, `stat` of each draw, the `(1 - confidence) / 2` and
    `1 - (1 - confidence) / 2` quantiles, widened to contain `point` (the statistic on the rows themselves)."""
    rng = np.random.default_rng(seed)
    draws = np.empty(resamples)
    for i in range(resamples):
        draws[i] = stat(rng.integers(0, n, n))
    lo, hi = np.quantile(draws, [(1 - confidence) / 2, 1 - (1 - confidence) / 2])
    return float(min(lo, point)), float(max(hi, point))


@dataclass(frozen=True)
class BrierDifference:
    """Map minus raw test Brier (negative: the map is better) with its paired bootstrap interval."""

    diff: float
    lower: float
    upper: float

    @property
    def not_worse(self) -> bool:
        """Not significantly worse (decision 268): the interval contains 0 or lies below it."""
        return self.lower <= 0.0


def brier_difference(
    p_map: Any, p_raw: Any, y: Any, *, resamples: int, seed: int, confidence: float
) -> BrierDifference:
    """Paired bootstrap of the Brier difference (map minus raw): both scores use the same resampled rows."""
    pm, pr, ys = (np.asarray(a, dtype=np.float64) for a in (p_map, p_raw, y))
    if pm.ndim != 1 or pm.shape != pr.shape or pm.shape != ys.shape or pm.size == 0:
        raise CalibrationRefused("a Brier difference needs matching, non-empty probabilities and labels")
    if resamples < 1 or seed < 0 or not 0 < confidence < 1:
        raise CalibrationRefused("resamples must be at least 1, seed >= 0, confidence in (0, 1)")
    gap = (pm - ys) ** 2 - (pr - ys) ** 2  # per row; the Brier difference is its mean
    point = float(gap.mean())
    lo, hi = _bootstrap_interval(
        pm.size, resamples, seed, confidence, lambda pick: float(gap[pick].mean()), point
    )
    return BrierDifference(point, lo, hi)


def reliability(
    p: Any,
    y: Any,
    *,
    bins: int,
    resamples: int,
    seed: int,
    method: str,
    confidence: float,
) -> Reliability:
    """Equal-width reliability bins, the ECE and a seeded percentile-bootstrap interval of it. The per-bin present rate
    carries the interval method of `ground_truth.intervals`."""
    ps, ys = np.asarray(p, dtype=np.float64), np.asarray(y, dtype=bool)
    if ps.ndim != 1 or ps.shape != ys.shape or ps.size == 0:
        raise CalibrationRefused("reliability needs matching, non-empty probabilities and labels")
    if not np.isfinite(ps).all() or ps.min() < 0 or ps.max() > 1:
        raise CalibrationRefused("a probability is not a finite number in [0, 1]")
    if bins < 2 or resamples < 1 or seed < 0 or not 0 < confidence < 1:
        raise CalibrationRefused(
            "bins must be at least 2, resamples at least 1, seed >= 0, confidence in (0, 1)"
        )
    yf = ys.astype(np.float64)
    point = _ece(ps, yf, bins)
    lo, hi = _bootstrap_interval(
        ps.size, resamples, seed, confidence, lambda pick: _ece(ps[pick], yf[pick], bins), point
    )
    idx = np.minimum((ps * bins).astype(np.int64), bins - 1)
    rows: list[dict[str, Any]] = []
    for b in range(bins):
        m = idx == b
        n = int(m.sum())
        if n == 0:
            continue
        k = int(ys[m].sum())
        a, c = interval(k, n, method, confidence)
        rows.append(
            {
                "bin": b,
                "p_from": b / bins,
                "p_to": (b + 1) / bins,
                "n": n,
                "mean_p": float(ps[m].mean()),
                "present_rate": k / n,
                "rate_lower": a,
                "rate_upper": c,
            }
        )
    return Reliability(point, lo, hi, tuple(rows))


def ece_confirms(rel: Reliability, bound: float, rule: str) -> bool:
    """`fit.confirm` for a quantity where lower is better: `point_estimate` needs the ECE itself at or below `bound`,
    `ci_lower` (the strict rule) needs the upper end of its interval at or below it."""
    value = rel.ece if rule == "point_estimate" else rel.upper
    return value <= bound
