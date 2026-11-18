# T-GTFINITE: keyed refusal of an out-of-range integer in the ground-truth config

Status: assigned 2026-11-19 (PM); noticed by T-P3BATCH3 (STATUS row). The worker copies the sections of `.agents/policy/AGENT_TASK_TEMPLATE.md` below this line and fills them.

## Step 0 (lite lane, decision 329)
1. Fix `config.py::_number`: `float()` guarded by `OverflowError` -> keyed `_bad`. 2. Audit `ground_truth/` for `isfinite`/`float(` on possible ints. 3. Parametrized tests + mutants.

## Audit (isfinite / float( on a possible int)
- `config.py:_number` (hit, fixed; serves v_fraction_closed, v_fraction_open, v_positive, v_finite).
- `silver.py:_is_number` (already fixed, T-P3BATCH3); `silver.py:171-174` `float()` runs after the range check (safe).
- `voc_import.py:121,141` int/float compared by `0 <= x <= 1` (exact int compare, no float conversion), `float()` only on an in-range value (safe; test added).
- `user_verdicts.py:_number` is a different, string-cell parser (not a hit).

## Result
Fix: `config.py::_number` guards `float()` with `OverflowError` -> keyed `_bad`. Tests: new `tests/ground_truth/test_gt_number_range.py` (4 validators x ±10**400, non-finite, normal values) + `test_voc_import.py` huge-fraction test. `tests/ground_truth`: 659 passed, 1 skipped (symlinks not creatable, test_gt_safety.py:109), 0 failed (before the 2 voc tests were counted in; one run). ruff check/format, mypy (host and `--platform linux`) clean.

| Mutant (scratch copy) | Killed by |
|---|---|
| `except OverflowError` -> `ZeroDivisionError` | `test_huge_int_is_refused_with_the_key` (8 fail) |
| drop `math.isfinite(num)` check | `test_non_finite_or_non_number_is_still_refused` (5 fail) |
| `return abs(num)` | `test_normal_int_and_float_pass` |

Configuration: no configuration change (no profile key, no hash input, no literal added).

## Handoff
- **Current status:** fix, tests, lint and mypy done; edits uncommitted in worktree `gtfin`; `.tmp/gtf/` removed.
- **What was already done:** `_number` fix; audit (only `_number` was a hit; `voc_import` and `silver` safe, tests added for voc); 3 mutants killed.
- **What the next agent must do:** PM review and commit. `not_run`: configs sweep, `test_config_key_effect.py`, digest pins (no profile key or hash input changed); `tests/profile`, `tests/review`, `tests/fit` importers not run.
- **What must not be repeated:** the mutant check needs `-o pythonpath=<scratch src>`; pytest's `pythonpath = ["src"]` otherwise loads the real source.
