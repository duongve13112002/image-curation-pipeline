# T-030 final report (decision 446)

Written 2026-11-24, documentation only, no Git write. **Provenance:** every number below is copied from `tasks/STATUS.md` (line 74 and the T-030PP row), `tasks/active/T-030*.md`, `T-030PP.code-review.md` and `tasks/DECISIONS_INDEX.md`; I did not reopen `runs/` logs or rerun anything, so "source" means that record, not a fresh measurement. CI (PM, 24/11): run 45247214671 on `986c46d` **failed** on ubuntu-latest (3.11 and 3.12), windows-latest green; 4 Linux-only failures, fix task T-CIFIX6 (open item 8).

## 1. Scope and the decisions that shaped it

- 405 build command (lazy scoring, batching, GPU decode if CPU-bound); 407 small dev-GPU benchmarks, no paid call.
- 410 lazy scoring only if late slots on non-representatives take at least 10 % of S2 wall; decisions bit-identical; `eager` default.
- 411 FP8 VLM dropped. 414 a faster GPU JPEG decoder only if decode is CPU-bound.
- 415 design gate for lifecycle work. 417 cooperative cancellation. 418 a failing round means root cause plus a new plan.
- 420, 422 pre-existing lifecycle defects fixed after Part 1. 423 Parts 2-3 closed from post-merge reruns. 424 (S45) numbers with sources.
- 425 lazy scoring built as a profile option, default off, although 410 Q1 was not met. 426-428 extra code rounds, equality arm on the dev `llama-server`, rule R6, no batch-size change.
- 429, 432 teardown redesigned as "kill and abandon" (children killed by recorded PID, blocked native handles named unsettled, no proof that every CPython wait is bounded). 437-438, 445 dev clocks `runtime.teardown_timeout_s` 0.3 s, `storage.map_timeout_s` 1.7 s.
- 446 this report after the T-030PP merge. 450, 453 two extra rounds, then root cause first. 456-457 Claude builds, Codex reviews, Gemini Flash when Codex cannot.

## 2. What was built

- **Part 1** (merge `4b4b20b`, 22/11): Parquet timing sidecars `data_root/timings/<run>/<stage>/`, optional `nvidia-smi` sampler (`gpu_pass.profiling.sample_s`), `timings` CLI, one teardown sequence (`teardown.py`), cooperative cancellation (`cancel.py`). Timing never enters a committed shard file.
- **Part 2** (no code change): batch-size measurement only; profile values kept (decision 428).
- **Part 3** (merge `175a8f3`, 22/11; build `dd71664`, 37 files): profile option `gpu_pass.schedule.mode` (`eager` default), late pass, freshness chain L0-L5, S5 split, `tools/bench/compare_runs.py`; `fit` and the E2E export refuse `lazy`.
- **Side tasks:** T-S5S4 `c1884b4`, T-GATEADAPT `51a70a8`, T-CONFTEST `2764c6b`.
- **T-030PP** (merge `986c46d`, 24/11): kill-and-abandon teardown with producer-side diagnostic records, pending-start table frozen at seal, one formatter call; P-1/P-2 and the four decision-422 items fixed inside it; notes `docs/note/N206` (CPython `subprocess` reader threads) and `N207` (`nvidia-smi` unreported field).

## 3. Measured results (dev GPU, gold subset: 932 images reached S2 unless stated)

| Item | Result | Source |
|---|---|---|
| B0, 2 repeats (unmerged `d5ffe85`) | score wall 176 s and 154 s; S2 132.0 s and 115.7 s; decode wait 0.7-0.8 % of S2 wall; siglip2 27-29 %, topiq 16-21 % of S2; 73 of 74 tables byte-identical (the other differs, cause assumed) | STATUS line 74 |
| Decision 414 | decode not the bottleneck (0.7-0.8 %; B2 0.007-0.031): no GPU decoder installed | same |
| B1, 1 repeat | S2 wall 113.3 s (batch 8), 132.0/115.7 (16), 110.7 (32), 120.8 (64) | same |
| B2, merged source | medians 122.7 s (8), 140.8 (16), 127.0 (32), 124.4 (64); median spread 18.1 s < largest repeat spread 20.6 s, so no size proven faster; GPU utilization mean 43.8-53.5 %; peak GPU memory 2,908 to 4,848 MiB | `runs/b2/*.log` |
| Decision 410 Q1 | **not met**: non-representative share 0.040, lazy bound 0.031-0.033 of S2 wall on 668-672 near-duplicate images; 0.000 on gold. Built anyway (425) | same |
| Part 3 arm A, 932 contents | score wall eager 216/170 s, lazy 171/163 s; S2 eager 175.1/128.4 s, lazy 127.9/123.4 s; eager spread 46 s, so within noise; 4 of 4 score-table comparisons equal | `runs/b2p3/` |
| Part 3 arm B (0 paid calls) | decisions identical on 1,374 keys; review queue 931 in both arms; lazy `route` 1,332 s | `runs/b2p3/armb-report.md` |
| Eager identity | 0 differences over 104 committed files | `T-030.md` |
| Stage hash inputs | 273/273 equal to main `8e5f5ec` (Codex at `af47fef`); Claude at `d15b99b`: 344 equal, 12 whole-profile `config_hash` differ | `T-030PP.code-review.md` |
| Group suite on `986c46d` | tests + experiments **11,385 passed, 39 skipped, 1 failed, 1 error** (2,605.82 s); tools **4,053 passed, 15 skipped** (383.89 s); prepush mypy **670 files**, win32 and linux | STATUS T-030PP row |
| The failure and the error | `experiments/aesthetic/test_head_binding.py::test_scoring_does_not_prove_fit_time_claims` (Windows file handle in `_drop_column`, `:332-336`; 53 passed alone); error is the moto `storage-` leak, `tests/storage/storage_fixtures.py:64`, also on main | same |

**Review verdicts per round.** Part 1 (10 rounds): Codex FAIL in rounds 1-9, PASS in round 10; Gemini PASS in 1, 5, 8, 9, 10 and FAIL in 7; merged after round 10 (both PASS). CI 44990463411 on `4b4b20b` green on ubuntu and windows (STATUS). Part 3 design: Codex CHANGES in re-reviews 1-3. Part 3 code: review 1 Codex FAIL (4 P2), Gemini PASS; re-review 1 FAIL (2 P2); re-review 2 PASS (2 P3, fixed `6690496`). T-030PP design: Codex CHANGES in 5 rounds, Gemini PASS. T-030PP code: review 1 Codex FAIL (4 P2), Gemini PASS; re-reviews 2-4 Codex FAIL (3, 3, 4 P2), Claude FAIL in 2 and 4, PASS in 3; re-review 5 Claude PASS (2 P3), Gemini PASS (0 findings), Codex `not_run` (cybersecurity flag).

## 4. Cost of the work

- **Dollar cost: `unmeasured`.** No record states one; planned measurement: read the provider billing pages, which no agent may do.
- **Rounds recorded.** Part 1: 3 counted fix rounds, 2 extra rounds and 4 further fixes under 418. Part 3: 3 design revisions, 4 build turns (3 partial), 2 fix rounds, 1 P3 fix. T-030PP: 5 design rounds and a redesign, 7 implementation turns, 3 fix rounds, 2 extra rounds.
- **Quota (shared across three PMs, decision 449, so not attributable to T-030):** Claude weekly 90 % at 22/11 19:30 and 98 % at 23/11 11:48; Codex weekly 21 % then 77 % then 79 % at 24/11 00:5x (decisions 431, 444, 456, 457).

## 5. Open items and `not_run`

| # | Item | Owner or next step |
|---|---|---|
| 1 | Claude P3 RR5-1 (seal freeze in memory only, `exit_record.py:109-120`) and RR5-2 (`TimeoutExpired`/`CalledProcessError` copies drop `cmd`, `teardown.py:103-110`; reachability `unmeasured`) | PM: fold into the next lifecycle task or accept |
| 2 | `test_head_binding` Windows flake | Closed: T-TESTHYG `3b3b16c` |
| 3 | Known moto `storage-` leak, `tests/flags/test_t030p3_chain.py:406-418` (store never closed), pre-existing on main | Closed: T-TESTHYG `3b3b16c` (the leak was a session-long store, not moto) |
| 4 | N206 POSIX `_communicate` row is still an `assumption` | read the POSIX source on Linux, or CI |
| 5 | Native Linux runtime of the `pidfd` paths `not_run` (Win32 host); Claude's `pidfd_open` capture note | first Linux or server run |
| 6 | `runtime.teardown_timeout_s` and `storage.map_timeout_s` stay `deploy_required` in base and server profiles (decision 445) | user: measure on the server |
| 7 | 12 whole-profile `config_hash` differences explained only by inference (two new keys); recomputation not done | PM: recompute at the next checkpoint |
| 8 | CI 45247214671 on `986c46d`: ubuntu data job 3 failed / 924 passed / 19 skipped (`test_fix7_children.py` two `test_r7_2_*`, `test_fix8_helpers.py::test_r8_1_*`: kill error and exit code differ on the Linux `pidfd` path); ubuntu pipeline job 1 failed (`test_index_and_resume.py::test_no_index_is_written_when_a_shard_fails`, xdist worker got a `KeyboardInterrupt`); windows green; log `.tmp/pm-state/ci-45247214671-failed.log` | Closed: T-CIFIX6 merged `076bd7f` (root causes in `tasks/active/T-CIFIX6.md`); CI 45284495528 on `fa81136` green on both platforms |
| 9 | Re-review 5: Codex `not_run`, reviewer mutants `not_run` (decision 457) | none planned |
| 10 | Not done: Claude's scan extension (blocking `get()` without timeout, `Future.result()`, `acquire()`); 3 owner `rank` sites have a structural guard only; hard entry re-raises a non-`SystemExit` `BaseException` | follow-up task, needs a user command |
| 11 | Unmeasured: lazy gain on a crawl with many near-duplicates; eager `route` wall; sscd 18.8 s outlier in B2; deadline-to-first-runnable split; decode and projection observation lag; E1 runtime; batch sweep on the server | user may run B1/B2 on the server; `timings` reports the lazy bound every run |
| 12 | PM decisions pending user review: Arm B gate waiver, calibrator copy and eager-overlay identity map, local-only eager identity test (skipped without `T030_BASELINE_SRC`) | user |
| 13 | T-GATEADAPT 2 P3 (`T-GATEADAPT.review-gemini.md`); eager S8 accepts any committed `flags` state without a hash check (`decision/inputs.py:213-217`) | PM triage |
| 14 | Leftovers the purge tool refuses (`.tmp/worktrees/t030pp`, `t030pprv`, `.tmp/ppx2`, `.tmp/T-030PP/x2/*`) | user deletes by hand |

Open items: 14. FP8 VLM and the GPU decoder are not open: dropped by decision 411 and by measurement.

## 6. Handoff labels

**Current status.** T-030 Parts 1-3 and T-030PP are merged on main (`4b4b20b`, `175a8f3`, `986c46d`, STATUS at `99166e7`); the group suite has 1 failed and 1 error, both known and explained above; CI on `986c46d` failed on Linux only; fixed by T-CIFIX6, CI 45284495528 on `fa81136` green (open item 8).

**What was already done.** Timing evidence, cooperative cancellation, the kill-and-abandon teardown, lazy scoring as an off-by-default option with equal decisions on the dev GPU, batch sizes and decode measured, no change justified.

**What the next agent must do.** Route open items 1-3 and 13 to a small task; keep `schedule.mode: eager` until the user runs lazy on the server; measure the two `deploy_required` keys there; recompute the 12 `config_hash` values; run the `pidfd` paths on Linux.

**What must not be repeated.** Do not reopen the closed finding classes of T-030PP (deadline binding, terminal candidate, detached custody, foreign code on an owner); do not build FP8 or a GPU decoder; do not claim a lazy speed-up from the dev numbers; give fresh workers `T-030.p3build.md`, not the 1,700-line task file.
