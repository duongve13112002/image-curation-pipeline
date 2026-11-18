# T-AESCI: experiment tests in CI without torch

R-031, R-040 (decisions 76, 77, 329; lite lane, test-only and import hygiene).

## Step 0
Plan: (1) find every import chain to torch/transformers (`requirements-cpu.txt` has neither); (2) importorskip heavy-subject tests, de-heavy the shared chain; (3) prove with a `sys.modules`-style blocker run and the full run with torch.
Configuration impact: none (no `src/`, `configs/`, profile value or literal changed).

## RCA
- `__main__` imported `embed_cli` and `score_cli` at module level (torch) -> `test_cli`, `test_judge_pilot`, `test_locking` (via `test_judge_pilot._paths/_setup`) failed at collection.
- `judge_pilot` imported `file_digest`, `shard_lock` from `embed_cli` (-> `local_models`, `towers`: torch).
- Tests with a torch/transformers subject imported them at top level: stage_effect, stage_effect_io, embed_cli, local_models, score_cli, towers, v25_head; `head.fit_head` imports torch lazily, so `test_head` and `test_fit_cli` failed at run time.

## Steps
1. `__main__.py`: `embed_profile` / `score_with_profile` imports moved into the `embed` / `score` branches (lazy import only).
2. `file_digest` and `shard_lock` moved (definitions, unchanged) from `embed_cli.py` to the light `locking.py`; `embed_cli` re-imports them (tests patch `embed_cli.file_digest`); `judge_pilot`, `score_cli` and `test_config_stage_effect` import from `locking`.
3. `pytest.importorskip("torch")` (+ `"transformers"` where used) after `import pytest` in 9 test files: the 7 above plus `test_head`, `test_fit_cli`.
4. Proof: `.tmp/aesci/blocked.py` (blocker, serial; with `-n` the workers would not inherit it).

## Handoff
- Torch hidden (serial): 223 passed, 12 skipped. Skips: 9 modules (torch absent: stage_effect, stage_effect_io, embed_cli, fit_cli, head, local_models, score_cli, towers, v25_head) and 3 existing environment skips (PM label files, symlinks on Windows, PM upstream source).
- Torch present (`-n 2`): 381 passed, 4 skipped (the 3 existing plus `test_v25_head` PM checkpoint absent).
- `test_locking.py`: 7 of 7 run with torch hidden. This is a Windows host: the flock branch is exercised through the fake `fcntl` tests only; the real `flock` run happens on the Linux CI job (`not_run` here).
- `tools/ci/tests/test_workflow_and_assert.py`: 14 passed. ruff check and format check: clean. mypy: 2 errors, `test_judge_pilot.py:214,230` (`pilot_module.os` implicit re-export), lines this task did not touch; not verified against the base (`not_run`).
- Mutants: `not_run` (budget; changes are import placement).
- Current status: done, uncommitted. Already done: all of the above. Next agent: PM commits and checks the Linux CI run. Must not be repeated: the xdist+blocker run (blocker does not reach workers).
- QA fix: `test_judge_pilot.py` now imports `os` and patches `os.replace` directly (was `pilot_module.os`, an implicit re-export); `test_locking.py:255` uses `getattr(os, "O_BINARY", 0)` like `locking.py` (mypy `--platform linux` error). mypy and `mypy --platform linux`: "Success: no issues found in 58 source files"; ruff check clean; format check "59 files already formatted"; full `experiments/aesthetic` with `-n 2`: 381 passed, 4 skipped (the O_BINARY edit was then rechecked on test_locking and test_judge_pilot: 25 passed, 1 skipped).
