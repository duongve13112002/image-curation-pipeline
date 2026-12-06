"""The confirmation scope of the router fit (T-FITCV, R-004, R-007): how a fitted value is confirmed, and whether replicated
rows count once.

`fit.confirm_scope`: `test_split` (the default, today's rule: fit on `dev`, confirm on `test`) or `folds` (pooled `dev` and
`test` rows are cut into `fit.folds.k` folds of whole `split_group`s; each fold is refit on the others and scored at its own
cut; a value is confirmed when at least `fit.folds.min_confirming_folds` folds confirm it and the pooled out-of-fold counts
confirm it too). `fit.replicated_rows`: `every` (the default) counts every row; `once` keeps one row per (head, image,
concept) across the scenarios that replay the same gold images.

These are the only fit keys that have a default, and each default is today's behaviour: a profile that names none of them
fits exactly as before (the settings view, hence the stage hash and every result digest, is unchanged). The block
`fit.folds` has no default and is refused unless the scope is `folds` (a block that would be ignored is never accepted).
The fold seed is `ground_truth.seed`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .settings import CONFIRM_SCOPES, SCOPE_FOLDS, SCOPE_TEST, _bad, _block, _int, _text_in, pool_limits

REPLICATED_EVERY, REPLICATED_ONCE = "every", "once"
REPLICATED_ROWS = (REPLICATED_EVERY, REPLICATED_ONCE)  # protocol-bound: the values of `fit.replicated_rows`


def refuse_folds(fit: Mapping[str, Any], what: str) -> None:
    """For a fit that has no fold builder: refuse `fit.confirm_scope: folds` with the key path, never ignore it."""
    if fit.get("confirm_scope", SCOPE_TEST) != SCOPE_TEST:
        raise _bad(
            "fit.confirm_scope",
            f"{fit.get('confirm_scope')!r} is supported by the router fit only; the {what} fit confirms on the test "
            f"split, so set fit.confirm_scope to {SCOPE_TEST!r} or run `--router --calibration-only`",
        )


@dataclass(frozen=True)
class CvSettings:
    scope: str
    folds: int | None  # fit.folds.k, set only when the scope is `folds`
    min_confirming_folds: int | None
    replicated_rows: str
    seed: int  # ground_truth.seed
    limits: tuple[float, float] | None = None  # split confirmation opens no fold pool

    @property
    def by_folds(self) -> bool:
        return self.scope == SCOPE_FOLDS

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> CvSettings:
        fit = _block(values, "", "fit")
        truth = _block(values, "", "ground_truth")
        scope = (
            _text_in(fit, "fit", "confirm_scope", CONFIRM_SCOPES) if "confirm_scope" in fit else SCOPE_TEST
        )
        rows = (
            _text_in(fit, "fit", "replicated_rows", REPLICATED_ROWS)
            if "replicated_rows" in fit
            else REPLICATED_EVERY
        )
        seed = _int(truth, "ground_truth", "seed", 0)
        if scope == SCOPE_TEST:
            if "folds" in fit:
                raise _bad(
                    "fit.folds", f"is refused while fit.confirm_scope is {SCOPE_TEST!r}: it would be ignored"
                )
            return cls(scope, None, None, rows, seed)
        block = _block(fit, "fit", "folds")
        k = _int(block, "fit.folds", "k", 2)
        need = _int(block, "fit.folds", "min_confirming_folds", 1)
        if need > k:
            raise _bad("fit.folds.min_confirming_folds", f"{need} is more than fit.folds.k ({k})")
        unknown = sorted(set(block) - {"k", "min_confirming_folds"})
        if unknown:
            raise _bad("fit.folds", f"unknown keys {unknown}")
        return cls(scope, k, need, rows, seed, pool_limits(values))

    @classmethod
    def from_config(cls, config: Any) -> CvSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))

    def view(self) -> dict[str, Any]:
        """What changes a router fit result and is not in `CalSettings.view()`; empty at the defaults, so the stage hash of a
        run that names none of these keys is the one it had before T-FITCV."""
        out: dict[str, Any] = {}
        if self.by_folds:
            out["confirm_scope"] = [self.scope, self.folds, self.min_confirming_folds, self.seed]
        if self.replicated_rows != REPLICATED_EVERY:
            out["replicated_rows"] = self.replicated_rows
        return out
