# T-012d CI 21: collection differs between xdist workers

## Brief header

- **Goal:** every parameter id in `tests/vlm/test_vlm_settings.py` is identical across processes (R-031 CI stability).
- **Done check:** two separate `--collect-only -q` runs give identical ids; `tests/vlm/test_vlm_settings.py -n 2` passes.
- **Scope:** `tests/vlm/test_vlm_settings.py`, this file. **Out of scope:** source, other tests.
- **Trivial:** no (short RCA only, root cause given by the PM).

## RCA (proven)

`SLEEP_LIMIT = sleep_limit_s()` at import (`src/curation/profile/waits.py:57-66`: half of `INT64_MAX_NS` minus `monotonic_ns()`) differs per process on Linux; the parametrize lists put `SLEEP_LIMIT / 2 * 0.9` and `SLEEP_LIMIT / 4.5` into ids, so gw0 and gw1 collected different ids. On Windows `TIMEOUT_MAX` binds and the value is constant, so it passed.

## Task brief

- **Task name:** T-012d. **Role:** dev. **Model:** Sonnet 5.5 (not set explicitly by the PM brief).
- **Current status:** done, awaiting PM commit.
- **What was already done:** fix, sweep, tests, mutants (below).
- **Constraints:** test-only; no Git writes.
- **What must not be repeated:** never compute a parameter, id or `ids=` from a clock-derived value at collection.
- **Ignored evidence paths:** None (no verdict depends on Git-ignored files).

### Research required before code

None: project-owned test code; `sleep_limit_s` read in the repository at `waits.py:57-66`.

### Configuration impact

None: test-only change. No profile key, hash input or digest changes.

## Steps

1. Removed module-level `SLEEP_LIMIT`; rows now hold fixed factors (`0.45`, `0.55`; string divisors `"5.5"`, `"4.5"`), and the test body reads `sleep_limit_s()` and computes the value (same bounds: 90 % / 110 % of half the limit, limit/5.5 and limit/4.5).
2. Class sweep (below), proof by double collection, tests, mutants.

## Class sweep (all of `tests/` and `tools/`)

Method: Grep for module-level assignments and parametrize arguments using `sleep_limit_s`, `startable_sleep_s`, `unstartable_sleep_s`, `monotonic`, `time.time`, `random`, `getpid`; plus two full `--collect-only -q` runs over `tests tools` (8031 tests each) compared with `diff`: identical except the timing line.

| Location | Value | Verdict |
|---|---|---|
| `tests/vlm/test_vlm_settings.py` (was line 23, rows 241-242, 274-275) | `sleep_limit_s()` at import in ids | defect, fixed |
| `tests/profile/profile_helpers.py:358,363` | `startable_sleep_s`, `unstartable_sleep_s` call the clock inside functions; not used in any parametrize | ok |
| `tests/profile/test_wait_limits.py:311,463,482,507,520,527` | `sleep_limit_s()` in test bodies | ok |
| `tests/profile/profile_helpers.py:328` | `START_NS = 10**15` constant fake clock | ok |
| `tests/concepts/c_helpers.py:35` | `np.random.default_rng(7)` fixed seed | ok |
| `tools/agent-workflow/tests/test_pm_invariants.py:27` | `NOW = time.time()` at import; used in bodies and defaults, not in ids (ids identical in the two runs) | ok (not an id) |
| `tests/storage/test_storage_probe.py:18` | the word `random_write`, a constant | ok |

Limit: the double collection ran on Windows, where the sleep limit is constant, so it cannot reveal a Linux-only clock id by itself; the verdicts above rest on the Grep of sources, not on that diff alone.

## Completion report

- **Work completed:** as above.
- **Result and evidence:** `tests/vlm/test_vlm_settings.py -n 2`: 98 passed. Collection of `tests tools` twice: identical ids. `ruff check`: All checks passed; `ruff format --check`: 1 file already formatted. `tests/profile/test_wait_limits.py`: `not_run` (not changed, no changed module imports it; `profile_helpers` untouched).
- **Mutants (on a scratch copy, removed):** (1) `0.55 -> 0.45` for the refused floor row: killed (`[0.45-None-False]` fails); (2) `"4.5" -> "5.5"` refused settle row: killed (`[5.5-4-False]` fails); (3) `/ float(pause_s)` to `*`: killed (`[5.5-4-True]` fails).
- **Problems, risks:** none open. The Linux id difference is not reproduced here; the fix removes the only clock-derived id found.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| How is `sleep_limit_s` derived? | `src/curation/profile/waits.py:57-66` | raw | depends on `monotonic_ns()` | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| none: test-only change | n/a | n/a | n/a | n/a | test-only (factors 0.45, 0.55, 5.5, 4.5) |

## Handoff

- **Current status:** fix done in `tests/vlm/test_vlm_settings.py`; not committed.
- **What was already done:** fix, sweep, `-n 2` run, double collection, 3 mutants, lint.
- **What the next agent must do:** PM commits; the next Linux CI run confirms.
- **What must not be repeated:** module-level clock reads feeding parametrize ids.
