# T-WINERR5: root cause and fix of Windows `PermissionError: [WinError 5]` in ground-truth builds

## Brief header

- **Goal:** S31: root-cause the `[WinError 5] Access is denied` in `_realise`'s `work` (CI run 47485195357, main 6c4a6c85, Windows 3.12) and land one complete fix.
- **Done check:** root cause with evidence; fix green; GT family looped >= 20 times green with `-n 2`; 2-5 mutants killed; ruff, `ruff format --check`, mypy win32 and linux on changed files; lean tests (decision 710).
- **Scope:** `src/curation/ground_truth/build.py`, `src/curation/storage/` (pool, anchored, retry), their tests, this file.
- **Out of scope:** other stages, refactors, commits.
- **Output:** report under 10 lines; details here.
- **Step budget:** about 90 tool calls.
- **Run limit:** CPU only; no GPU, network, paid calls, downloads.
- **Trivial:** no (Step 0 approved by the PM in the brief).

## Step 0

1. **Unknowns and failure modes:** the failing call is hidden (pool strips the traceback); it may not reproduce locally (CI runner has Defender, different disk timing); a retry tweak would only mask it (T-CIFIX-1205 already raised retries without effect).
2. **Questions:** none open (Step 0 approved; decision 77 authorizes CI defect fixes).
3. **Plan:** (a) loop the GT tests with a temporary traceback recorder inside `work`; (b) in parallel, list every Windows open/rename/delete reachable from `work`, its share mode and its retry coverage, and match the CI message shape; (c) fix the uncovered or conflicting call and add a deterministic handle test; (d) keep the original traceback on the pool re-raise if its documented behaviour allows; (e) checks per the done check.

## Task brief

- **Task name:** T-WINERR5
- **Responsible role:** implementer (dev)
- **Task difficulty and assigned model:** set by the PM (not stated to this agent)
- **Reasoning effort and reason:** set by the PM (not stated to this agent)
- **Preloaded skills:** none
- **Current status:** in progress
- **What was already done:** T-CIFIX-1205 raised `replace_retries` in `tests/ground_truth/gt_helpers.py` (6, 0.02 s); CI still fails.
- **Expected output:** brief header.
- **Constraints and security cautions:** no `.secrets/`, no Git writes, no `git stash`, tests through `test_slot.py`.
- **What must not be repeated:** raising test retries alone.
- **Ignored evidence paths:** `.tmp/ci-47485195357-failed.log` (CI log, Git-ignored), `.tmp/T-WINERR5/` loop output.

### Research required before code

`ground_truth/build.py` `_realise`/`work`; `storage/pool.py` 440-500; `storage/anchored.py` Windows open/rename share modes; the storage retry policy and its wrapped calls; `tests/ground_truth/gt_helpers.py`.

### Configuration impact

None: the fix filters listed names by the existing protocol-bound record-name grammar (`keys.ATTEMPT_ID`); no setting, default or profile key is added, read or changed. `storage.posix.replace_retries` keeps its meaning (it now no longer has to cover a name that cannot heal).

## Steps

1. Diagnosis from the message shape: the CI text `[WinError 5] Access is denied` has no trailing period and no filename, and `pool.detached_failure` keeps `str(exc)` verbatim (`kind(text)`). This rules out every ctypes path in `anchored.py` (`ctypes.WinError` + `.filename`: `'... denied.: 'name''`, probed) and every path-based `os.*` call. It leaves `_winapi.CreateFile` in `posix._open_snapshot` (probed: no period, no filename), which returns ERROR_ACCESS_DENIED when it opens a delete-pending file.
2. Reachability: `work` -> `authority.claim` -> `_new_claim` -> `_floor` -> `PosixBackend.read` -> `_open_snapshot`. `_floor` read every listed name in `registry/custody` and `registry/custody-revoked`, including `retire_record`'s `<id>.<hex>.tmp` and `create_exclusive`'s temporary. `claims()` already skipped those names. A retired name stays listed but delete-pending while any other handle (a sibling unit's `_floor` read, Defender on the CI runner) is open, so the read fails for as long as that handle lives and the 6-retry budget (1.26 s) cannot heal it. `_floor` tolerates only `CommitError`/`ObjectNotFound`.
3. Evidence: the new deterministic test (hold a read handle sharing all, release the claim so it is retired, then claim again) fails on the 6c4a6c85 bytes with exactly `PermissionError: [WinError 5] Access is denied` via `authority.py:573 claim -> :539 _new_claim -> :321 _floor -> posix.py:257 read -> :253 attempt`. The local GT loop (1 full rep of tests/ground_truth before the fix, `-n 2`, with a traceback recorder in `work`) did not reproduce: no scanner holds handles locally. The recorder was removed and `build.py` is back to its original bytes.
4. Fix (`storage/authority.py` `_floor`): count only record names (`ATTEMPT_ID.fullmatch`) in both directories, the rule `claims()` already applies. Semantics: a retired record is released (as if already unlinked) and a temporary is unpublished (as if not yet written), so the floor equals what it would read a moment earlier or later.
5. Pool traceback (brief item 3): not done. `BoundedPool.map` re-raises a failure that `converted_failure` already rebuilt in the owner ("the received object is never returned", decision 523, T-FAILCONV), so no original traceback is left to chain, and rendering one would run received code. See `Noticed, not done`.

## Completion report

- **Work completed:** root cause found and fixed; deterministic regression test added; 5 targeted mutants run.
- **Result and evidence:** steps 1-3. Fixed: the new tests pass (2 passed). The GT loop and lean results are under `Checks`.
- **Important changes and reasons:** `src/curation/storage/authority.py` `_floor` skips non-record names (2 guards plus a docstring). New `tests/storage/test_custody_retired_record.py` (a cross-platform floor test covering both directories, and a Windows delete-pending handle test).
- **Problems, risks and remaining work:** CI confirmation needs a CI run (not run here). T-CIFIX-1205's raised retries in `gt_helpers.py` are now unnecessary for this cause but harmless; left as is.

### Checks

- New tests before the fix: `2 failed` (`assert 100 == 1`; `PermissionError: [WinError 5] Access is denied`). After the fix: `2 passed`.
- Mutants (scratch copy of `authority.py` only, loaded through a meta-path plugin; control `2 passed`): m1 custody filter off, m2 revoked filter off, m3 custody prefix kept, m4 revoked prefix kept, m5 negation dropped: all killed.
- `ruff check`: `All checks passed!`. `ruff format --check`: `2 files already formatted`. `mypy --platform win32`: `Success: no issues found in 2 source files`. `mypy --platform linux`: `Success: no issues found in 2 source files`.
- GT loop, fixed code, 20x `tests/ground_truth/test_gt_composed.py tests/ground_truth/test_gt_config.py -n 2`: `0 failing of 20` (163 passed each, 74-90 s). The whole of `tests/ground_truth` ran in the lean set (below), plus one full-family rep before the fix (900 passed, 3 skipped).
- Lean set (decision 710), once, `-n 2`: `tests/ground_truth tests/storage tests/export/test_publication_race.py`: `1792 passed, 10 skipped in 390.95s`. The configs sweep, `test_config_key_effect.py` and digest pins are `not_run`: no profile key or hashed record changed.
- Not run: a CI run (the PM commits; CI confirms the Defender case).

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Text of a `_winapi` vs `ctypes.WinError` vs path `os` error | local probe `.tmp/T-WINERR5/fmt.py`, CPython 3.12 in `.venv` | raw | `_winapi`: `[WinError 5] Access is denied` (no period, no filename); `ctypes.WinError(5)` + filename: `[WinError 5] Access is denied.: 'x.tmp'` | experiment |
| Does the pool keep the message | `src/curation/storage/pool.py` 132-180 | raw | `detached_failure` -> `PermissionError(str(exc))`; traceback dropped at 490 | source-verified |
| Opening a delete-pending file | new test, Windows 11 NTFS | raw | `CreateFile(GENERIC_READ, share 7)` on a retired name behind an open handle -> WinError 5, persists beyond retries | experiment |
| Which names `claims()` skips | `authority.py` 427-435 | raw | `<id>.<id>.tmp` skipped; `_floor` had no such rule | source-verified |
| Retry coverage of reads | `posix.py` 234-257, `pool.py` 74-94 | raw | `read` retries PermissionError `max` times with `backoff_s * 2**k`; heals only a transient | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Record-name rule in `_floor` (`ATTEMPT_ID`) | none (key grammar) | regex fullmatch | n/a | n/a: not a user value | protocol-bound |
| `storage.posix.replace_retries` | unchanged | unchanged | unchanged | existing tests | configurable (unchanged) |
| Test literal `7` (share read/write/delete) | n/a | n/a | n/a | n/a | test-only |

### Noticed, not done

- `BoundedPool.map` (`pool.py:490`) drops the unit's traceback by design (T-FAILCONV, decision 523). A diagnosable variant would need a trusted, primitive-only traceback record made where the failure is converted; that is a design change for the PM.
- `tests/ground_truth/gt_helpers.py` keeps T-CIFIX-1205's `replace_retries` 6 / 0.02 s, now not needed for this cause.

## Handoff

- **Current status:** fix and tests done in the worktree, not committed.
- **What was already done:** root cause proven (deterministic test red on 6c4a6c85 with the CI text); fix; mutants; lint and type checks; loops (see Checks).
- **What the next agent must do:** review `authority.py` `_floor` and the new test; commit; confirm on a CI run (windows-latest 3.11/3.12).
- **What must not be repeated:** raising retries to chase this error; looping locally to reproduce it (it needs a long-lived foreign handle; the handle test reproduces it deterministically).

## Review

**Step 0 (read-only reviewer):** unknowns: does anything persist an epoch after a normal release; did the old `.tmp` read ever guard monotonicity. Plan: read claim/release/recover/verify/`_floor`; probe old (6c4a6c85 `authority.py` in a scratch tree, `-o pythonpath=`) against new; class sweep; red check; 3 mutants. Finish line: executed evidence per claim and a verdict.

**Verdict: PASS (P0-P2: 0; P3: 2).** Evidence in `.tmp/review/` (`probe.py`, `mk.py`, `summ.py`).

- **Fencing monotonicity: refuted.** Epochs persist only in live real-name claims and `registry/custody-revoked/<claim name>` markers. A normally released claim persists nothing in the old code either: `probe.py single` gives `floor_after_release 0`, `epoch1 1`, `epoch2 1` on both old and new bytes (a later claim reuses a released epoch by design). Counter-test for the stale holder: `probe.py stale` (A holds the highest epoch, a recoverer revokes it, the claim is retired, A calls `verify`) is identical on old and new: `A.epoch 1`, `marker_epoch 2`, `stale fenced: CommitError`, next claim epoch 3. The fence is the marker name checked by `verify` plus `(epoch, session)` of the same key, not a global counter. The `.tmp` read could only see a retired claim in the rename-to-unlink window; on Windows with a foreign handle it cannot be read at all (`WinError 5`), so no behaviour could depend on it. `recover` writes its marker before it retires the claim, so a concurrent second recoverer reads the winner's marker (above the claim's epoch) even though the claim name is gone.
- **P3 `authority.py:323`: fewer accidental epoch bumps under concurrent issue.** Two processes in a hot claim/release loop (200 each, `probe.py worker`): old max epoch 128 (floor ratcheted by in-flight `.tmp` writer temporaries), new 15; claims issued with epoch <= a concurrently live peer's: old 178/400, new 356/400. This is the documented limit (T-AF-02 Limit 4: epochs not unique under concurrent issue; recovery epochs strictly above the recovered claim's), and the old ratchet was incidental, so no fix. One line in T-AF-02 Limits is optional.
- **P3 `tests/storage/test_custody_retired_record.py:44`:** the Windows handle test covers only `registry/custody`; the `REVOKED` guard is covered by the cross-platform test alone (mutant m2 is killed by it, so this is covered).
- **Red check on 6c4a6c85 bytes** (scratch tree, `-o pythonpath=` because the repository's `pythonpath = ["src"]` otherwise wins): 2 failed. The Windows test fails with `PermissionError: [WinError 5] Access is denied` at `posix.py:54`, the stated reason. The cross-platform test fails with `assert 100 == 1` (the stray `.tmp` epoch was read). Green on the fix: 2 passed.
- **Mutants (3, all killed):** m1 drops the `DIRECTORY` guard (both tests fail); m2 drops the `REVOKED` guard (cross-platform test fails); m3 matches the full key instead of the name (cross-platform test fails).
- **Class sweep:** `rg` shows `registry/custody` and `custody-revoked` read only in `authority.py` (`_floor`, `claims`, `verify`, `recover`). `claims()` already skips `<id>.<hex>.tmp`; `verify` reads only its own real-name key; the other `list_pages` callers (`compose.py:1239`, review, ground_truth) never touch these directories. No other reader can hit the temp name.
- Extra: `tests/storage -k "custody or authority or recover or claim or epoch or revok or fence"` gives 113 passed. Not run: the full suite, CI on windows-latest (needs a CI run). Probes were run once.
