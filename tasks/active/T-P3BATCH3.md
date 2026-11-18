# T-P3BATCH3: residual P3 findings from T-CTXGEN, T-POPCHECK2, T-TEARDOWN9 and T-SILVERKEY

Status: assigned 2026-11-19 (PM); built in worktree `p3b3`, uncommitted. Kind: code (lite lane, decision 329). R-IDs: R-001, R-013, R-029, R-031, R-034 (decisions 291, 330).

## Brief header
- Items: (1) `context.py` stale mirror file; (2) `_write_in_place` raw `mkdir`; (3) S8 `main()` end-to-end and `review-import` CLI tests (+ docs P3s); (4) `FakeHub` launch-failure gap; (5) T-SILVERKEY CD1-CD3.
- Out of scope: everything else, GPU, live or paid calls, downloads.

## Step 0 (before any edit)
1. Plan: fix each item the minimal complete way, each with a regression test that fails with the fix reverted.
2. Unknowns: none needing a product decision (no question to the user).
3. Finish line: tests of the six listed sets pass on the final bytes, ruff and mypy clean, 6 mutants killed.

## Task brief
### Research required before code
Project-owned code only. One library fact, source-verified: `socketserver.BaseServer.shutdown()` waits on an event only `serve_forever` sets (a server that never served would hang), and `math.isfinite(10**400)` raises `OverflowError` (int to float conversion).

### Configuration impact
No configuration change: no profile key added, removed or read differently. Literals touched: `LAUNCH_WAIT_S = 2.0` in `tests/gpu_pass/fake_hub.py` (`test-only`).

## RCA (S31)
| Item | Root cause | Same gap elsewhere in the module |
| --- | --- | --- |
| 1 | The export step removed a mirror file only for a folder S3 reads as non-generated (`superseded`); a folder whose stored text is no longer `ok`, or that has no current row, never reached that branch, so the index dropped it while its file stayed. | Yes, found and fixed by one sweep (`_sweep_mirror`) over the listed mirror files of the source: every file the new index does not hold goes through the same contained, link-refusing `_remove_stale_mirror`. In place mode writes only, no mirror. |
| 2 | `_write_in_place` guarded `open` and `os.link` against `OSError` but not `Path.mkdir` of the info folder. | No: the other filesystem writes of the module are `open`, `os.link` (both guarded) and the store writers (raise by design); `_remove_stale_mirror` uses `store.delete`. |
| 3 | The S8 and review CLI tests used labelled stage runners only, so the composition with the real stage, and `review-import`, had no test. | `review-export` shares `_review` and is covered; `route` has `test_route_population.py` (doubles only, not changed: out of scope). |
| 4 | `FakeHub.__init__` bound and launched two servers without a failure path, and `close()` called `shutdown()` on a server whose thread might never have run (hangs). | No other server double: `Double` (tests/vlm) was fixed in T-TEARDOWN9; `_InputsDouble`/`TextDouble` are not servers. |
| 5 CD1 | `_is_number` called `math.isfinite` on an int: it converts to float and raises `OverflowError` beyond float range, before the keyed range check. | `ground_truth/config.py:62` has the same `math.isfinite` on an int (noticed, not changed: another module, a separate path). |
| 5 CD2 | The doc, the module docstring and the rejection reason said a concept disagreement costs agent review; `concept` makes neither silver row nor review item (`silver.py` "`concept` makes neither: gold already labels it"). | The same sentence was in three places in `silver.py`/the doc; all three fixed. |
| 5 CD3 | The silver-2 test only changed `FORMAT_VERSION`, so the old run wrote the current check schema. | No other test builds a silver-2 run. |

## Completion report
**Fixes.**
1. `src/curation/concepts/context.py`: `_sweep_mirror` (called per source in export mode after the loop; listing never follows links; each removal through `_remove_stale_mirror`; reported in `removed`). Tests: `test_a_mirror_file_whose_stored_text_is_no_longer_ok_is_removed_and_a_listed_orphan_too` (`tests/concepts/test_ctxgen_fixes.py`).
2. `_write_in_place`: `mkdir` guarded, `refused` with the reason `the info folder cannot be created: EACCES, ...`. Test: `test_an_info_folder_that_cannot_be_created_is_refused_with_its_reason_never_raw`.
3. `tests/cli/test_decide_e2e.py` (3 tests): `decide` through `main()` with the real `run_decisions` and the real store (a `MemInputs` double stands in for the storage reader; the S9 runner is a double): shards committed, rerun `resumed`; `decide` on an empty store through the real reader is `not_run` (exit 4); `review-export` then `review-import` through `main()` (real stages): `done`, then `resumed`, and a verdict file without its batch is refused (exit not 0, names `batch-9.parquet`). Docs P3: the S8 policy and run docs already say `failed` (exit 3) for a population refusal (fixed at integration, `docs/stages/S8-policy.md` line 37; the e2e and `test_decide_population.py` pin it); the missing mypy quote is supplied below.
4. `tests/gpu_pass/fake_hub.py`: the constructor closes what it built on any failure (`BaseException`), `close()` shuts down only a server whose thread reached `serve_forever` (per-server `serving` event) and only closes the others. Tests: `tests/gpu_pass/test_fake_hub_lifecycle.py` (thread cannot start; interruption after the native launch; second server cannot bind; normal close).
5. CD1 `silver.py` `_is_number` (int never calls `isfinite`); tests: four new `test_a_bad_value_is_refused_with_its_key` rows (`10**400`, `-(10**400)` on the budget, recall target and confidence). CD2 wording in `docs/stages/G-ground-truth.md`, the `silver.py` docstring and the rejection reason. CD3 the silver-2 test now builds a run with the silver-2 check schema (`review_budget_fraction`) and asserts the readers still read it.

### Research evidence
| Claim | Class | Source |
| --- | --- | --- |
| `BaseServer.shutdown` blocks until `serve_forever` ran | source-verified | installed `socketserver.py` (venv Python) |
| `math.isfinite(10**400)` raises `OverflowError` | experiment | the pre-fix test run showed the error at `silver.py` (mutant M4 run: `OverflowError`) |

### Mutants (scratch copy `.tmp/p3c/mut`, each run on the named tests)
| # | Mutant | Killed by |
| --- | --- | --- |
| M1 | sweep lists the wrong prefix | `test_a_mirror_file_whose_stored_text_is_no_longer_ok_is_removed_and_a_listed_orphan_too` |
| M2 | sweep call removed | same test |
| M3 | `mkdir` guard catches another exception | `test_an_info_folder_that_cannot_be_created_is_refused_with_its_reason_never_raw` |
| M4 | `_is_number` back to `math.isfinite` first | five rows of `test_a_bad_value_is_refused_with_its_key` |
| M5 | `FakeHub.__init__` failure path removed | the three failure tests of `test_fake_hub_lifecycle.py` |
| M6 | sweep keeps the stale files (`in kept`) | the superseded, link and stale-text tests (3 failures) |
M1 first run: a direct removal in the not-`ok` branch survived (the sweep covers it), so the direct call was removed as redundant and M1 redefined; no other survivor. 6/6 killed.

### Configuration audit
No configuration change (no key touched). Literal classification in the changed path: `LAUNCH_WAIT_S` `test-only`; `CONTEXT` export file name and `.ctxgen.tmp` suffix unchanged (`artifact-bound`); no new `defect`.

### Checks (final bytes; one `test_slot.py -- python -m pytest tests/<dir> -n 2 -rs` command at a time, base temp `.tmp/p3c/bt`)
| Set | Result |
| --- | --- |
| `tests/concepts` | 532 passed, 0 skipped |
| `tests/decision` | 276 passed, 0 skipped |
| `tests/review` | 485 passed, 3 skipped (`not_run`: symlink creation not allowed for this account; POSIX-only process group and launcher tests) |
| `tests/cli` | 110 passed, 0 skipped |
| `tests/gpu_pass` | 699 passed, 14 skipped (`not_run`: opt-in `gpu_smoke` and `real_models` tests, symlinks, two onnxruntime CUDA-build refusal paths) |
| `tests/ground_truth` | 628 passed, 1 skipped (`not_run`: symlink creation) |
Total 2730 passed, 18 skipped, 0 failed. Not run (not applicable): the configs sweep, `tests/profile/test_config_key_effect.py` (no profile key changed) and the digest-pin suites (no hash input changed). Targeted runs before the final formatting: `test_ctxgen_fixes.py` 19 passed; `test_decide_e2e.py` 3; `test_fake_hub_lifecycle.py` 4; `test_silver.py` 66.
- ruff check on the 7 changed Python files: `All checks passed!`; `ruff format --check`: `7 files already formatted`.
- mypy (Windows): `Success: no issues found in 585 source files`; `mypy --platform linux`: `Success: no issues found in 585 source files` (the quote the T-POPCHECK2 docs P3 asked for; both runs include the new tests).

### Noticed, not done
- `ground_truth/config.py:62` uses `math.isfinite` on an int (same overflow class as CD1; another module).
- A mirror file behind a link or junction is never listed by the sweep (links are not listed); only the direct superseded path reports it as `refused`.
- Tooling P3 (already in STATUS): `brief_lint.py` names tests that do not exist.

## Handoff
- **Current status:** all five items fixed, uncommitted in worktree `p3b3`; no item needed a product decision, none skipped.
- **What was already done:** fixes, regression tests, RCA, 6/6 mutants killed, six test sets green on the final bytes, lint and mypy clean (see above). Changed: `src/curation/concepts/context.py`, `src/curation/ground_truth/silver.py`, `docs/stages/G-ground-truth.md`, `tests/concepts/test_ctxgen_fixes.py`, `tests/gpu_pass/fake_hub.py`, `tests/ground_truth/test_silver.py`; new: `tests/cli/test_decide_e2e.py`, `tests/gpu_pass/test_fake_hub_lifecycle.py`, this file.
- **What the next agent must do:** PM review and commit; no document, STATUS or decision entry was edited by this task (PM-owned). The `_sweep_mirror` behaviour (a mirror file absent from the new index is removed, for a not-`ok`, not-current or vanished folder) is a small behaviour extension of fix round 2: record it as "PM decision pending user review" if wanted.
- **What must not be repeated:** do not call the direct removal in the not-`ok` branch (the sweep covers it; the mutant that left it unkilled proved it redundant); do not run these sets in parallel on the shared machine; the `.tmp/p3c` scratch is removed.
