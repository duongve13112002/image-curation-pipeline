# T-S3RESUME: root cause of `test_s3_overlap.py::test_resume` raising "unsettled writer ... worker"

## Brief header

- **Goal:** the root cause named with evidence; `test_resume` passes deterministically, including under the forced interleaving that reproduced it.
- **Done check:** deterministic repro before the fix and its pass after; `test_resume` x30 with `-n 2`; `tests/concepts`, `tests/storage`, top-level `tests/test_*.py`, importers of the changed module green; 3-6 mutants killed; ruff, format, mypy win32 then linux; four labels.
- **Scope:** root cause, fix in the owner, regression test, class audit (S2, S4), this file. R-031, R-040; decisions 77, 523, 613; S31.
- **Trivial:** no. Step 0 approved in the brief ("finish in this turn").

## Step 0

1. **Unknowns:** T-CIFIX-1205B's "close overran its cutoff" hypothesis is falsified (CI 47554849679 failed with 60 s headroom), so the claim must go unsettled some other way. The cause could be in the thread double, the lane fence, the worker close or the parent's admission.
2. **Questions:** none (Step 0 approved; CI defects are fixed unasked, decision 77).
3. **Plan:** read the claim lifecycle (worker close, lane fence, `CustodyRegistry.claims/admit/claim`); force the suspected interleaving with a scratch probe; fix in the owner; add a deterministic regression test; run the done-check suites.

## Steps

- S1 read: CI log 40-130; `run.py` 560-580 re-raises the S3 failure; parent steps (`schedule.py:254-306`) take `authority.claim("prepare", ...)`. A parent step's error ranks ahead of the pass failure (`schedule.py:720-725`, D3, by design). The worker reports the fatal error, then closes its store, which releases its claim (`worker.py:331-353`). After the thread ends, the lane's exit observer unlinks its gate file (`cancel.py:584-586`, `release_fence`).
- S2 hypothesis: `CustodyRegistry.claims()` reads a claim row (`authority.py:446`), then judges `_healthy(row)` later (`:455`, and again in the callers `admit` `:461` and `claim` `:601`). A worker that releases its claim and ends between those two steps looks unhealthy: its gate file is gone, or (real process) its PID is gone. The parent then refuses a claim that no longer exists.
- S3 repro (scratch plugin `.tmp/T-S3RESUME/probe/probe_plugin.py`, in-process, bounded waits). The failed worker's store close waits until a parent thread has read its claim. That parent's health check then waits until the claim is gone and the gate file is unlinked. Result 2/2: the log shows `claim exists=False gate file exists=False`, then `healthy -> False`, then `UNSETTLED raised`. The test failed with the CI message verbatim in shape: `StorageError: unsettled writer pid <test pid>, worker <gate> (registry/custody/...); data root refused ...`.
- S4 fix (`src/curation/storage/authority.py`): new `CustodyRegistry._unsettled_now(key, row)` checks health first and existence after (`backend.stat(key) is not None`). `claims()` (worker rows), `admit()` and `claim()` use it in place of the bare `_healthy`. A clean end always releases the claim before the PID or gate goes, so an unhealthy observation of a clean end is followed by a missing record. A claim still recorded stays refused (fail-closed kept).
- S5 after the fix, the same forced probe passes (log: `healthy -> False` on a released claim, no `UNSETTLED`). New test `tests/storage/test_writer_authority.py::test_a_claim_released_after_it_was_listed_is_not_unsettled[claim|admit x worker|peer]` forces the interleaving in-line (no thread, no sleep). On the pre-fix source (scratch copy): 4 failed, with the same message from `authority.py:602` (claim) and `:464` (admit). After the fix: 4 passed. Counterpart in the same test: a worker claim that is still recorded with its gate fenced is refused.
- S6 checks: see below.

## Root cause

Production defect, not a harness defect (R-031: a worker's clean end made a concurrent parent step fail, and the D3 ranking then surfaced that storage refusal instead of the fatal worker error). `CustodyRegistry` evaluates a claim in two steps, read then health check. A writer that releases its claim and ends between them is read as an unsettled writer. With the thread double, the "end" is the gate unlink by `release_fence`. With real processes, it is `_gone(pid)` in `_healthy` (and the same unlink), so production has the same window. Load widens the window, which explains why it shows only on CI runners. T-CIFIX-1205B's fenced-close path is real but was not this failure (60 s headroom did not help).

## Class audit

| Stage | Verdict | Evidence |
|---|---|---|
| S3 | fixed | the defect is in shared `storage/authority.py`; forced probe and `test_resume` pass |
| S2 (`gpu_pass`) | same race, fixed by the same change | its workers open stores with `worker_session`/`worker_fence` (`gpu_pass/worker.py:92`) through the same `WorkerLane` (`gpu_pass/custody.py:102-113`); parent claims run through the same `claim`/`admit` |
| S4 (`dedup`) | no worker claims; the peer-writer variant (a `prepare`/`publish` claim released after listing) is fixed by the same change | `src/curation/dedup` starts no worker lanes (T-CIFIX-1205B audit); the `peer` cases of the new test cover non-worker claims |

## Checks

All through `tools/agent-workflow/test_slot.py`, project `.venv`, Windows, `PYTHONPATH` = worktree `src`, CPU only, basetemp under `.tmp/T-S3RESUME/`. Scratch runners: `.tmp/T-S3RESUME/run.sh`, `mutants.sh`, `suites.sh`, `refail.sh`. Probe logs: `p2.log`, `p3.log` (before), `p4.log` (after).

| Check | Result |
|---|---|
| forced interleaving, before fix | 2/2 failed, CI message shape (`p2.log`, `p3.log`) |
| forced interleaving, after fix | 1/1 passed (`p4.log`) |
| new test on pre-fix source (scratch copy, `-o pythonpath=`) | 4 failed (`authority.py:602` claim, `:464` admit) |
| new test after fix | 4 passed |
| `test_resume` x30, `-n 2` (repeat plugin, short tmp names), run while `tests/concepts` loaded the machine | 30 passed, 0 failed (422 s) |
| `tests/storage` + `tests/export/test_publication_race.py` + every top-level `tests/test_*.py` (incl. `test_unbounded_waits.py`, `test_hang_bounds.py`), `-n 2` | 958 passed, 8 skipped |
| `tests/concepts`, `-n 2` | 664 passed, 11 failed: every failure is the Windows key-path limit (`StorageError: the path for key ... is 260-263 characters, over the Windows limit of 259`, or worker failures caused by it). This worktree's root is longer than CI's (T-CIFIX-1205B saw the same). The same 11 passed serially (no `popen-gwN` dir): 11 passed |
| mutants on changed lines (scratch copy, `tests/storage/test_writer_authority.py -x`) | 5/5 killed: M1 drop the existence check; M2 invert it; M3 `claim` caller back to `_healthy`; M4 `admit` caller back to `_healthy`; M5 drop the health check. M3 and M4 survived the first test version (worker rows only), so the `peer` cases were added, which kill them |
| `ruff check` (3 files) | `All checks passed!` |
| `ruff format --check` | `3 files already formatted` |
| mypy `--platform win32`, then `linux` (3 files) | `Success: no issues found in 3 source files` (each) |

`not_run`: Linux execution, which needs a hosted CI run. Other importers of `curation.storage` (every stage suite) were not run, because the change only narrows when an unhealthy claim is refused. The configs sweep and digest pins were not run (no profile key changed).

## Configuration impact and audit

None: no setting, profile key or operational literal is added or changed. `_unsettled_now` adds one existence read (`backend.stat`) per claim judged unhealthy, never on a healthy one.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| refusal of an unhealthy claim only while it is still recorded | n/a (behaviour, no value) | n/a | n/a | acceptance: new test (4 cases); refusal: its fenced counterpart plus existing `unsettled writer` tests in `test_writer_authority.py` | safety-bound (fail-closed kept for a recorded claim) |

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Does a released record read as absent on Windows? | `src/curation/storage/posix.py:246-283,375` | raw | `retire_record` removes the public name; `stat` then returns None and `read` raises `ObjectNotFound` | source-verified |
| Order of a worker's clean end | `concepts/worker.py:341-353`, `storage/layer.py:357-400`, `storage/authority.py:506-514`, `cancel.py:558-587` | raw | the claim is released in the store close before the thread or process ends; the gate file is unlinked only after the exit is observed | source-verified |
| pytest `pythonpath` ini vs `PYTHONPATH` | `pyproject.toml:75`; observed run | raw | ini `src` precedes `PYTHONPATH`, so scratch copies need `-o pythonpath=` | experiment |

## Noticed, not done

- `claims()` also recovers a claim whose owner died between listing and `_recoverable` (it writes a revocation marker for a claim that was already released); harmless (idempotent removal, the epoch floor rises by one). Not fixed.
- `test_resume` under `-n 2` needs a basetemp of 4 or more characters shorter than `.tmp/T-S3RESUME/bt/<tag>` on this worktree (key path 262 > 259); environment, as T-CIFIX-1205B noted.

## Limits

- The fenced-close path of T-CIFIX-1205B remains: a thread worker that overruns its close cutoff keeps its claim while the test process lives. `test_resume` keeps the 60 s headroom for it. This is by design and was not observed in this task.

## Handoff

- **Current status:** done. Production fix plus a regression test. Not committed. Changed: `src/curation/storage/authority.py`, `tests/storage/test_writer_authority.py` (new test, 4 cases), `tests/concepts/test_s3_overlap.py` (docstring only), this file (new).
- **What was already done:** root cause proven by a forced interleaving, before and after the fix; fix; regression test; 5 mutants; listed suites; lint and types; S2/S4 class audit.
- **What the next agent must do:** PM: review the diff, commit, and run hosted CI (Linux not run locally). A reviewer can rerun `PROBE=1 bash .tmp/T-S3RESUME/run.sh <tag> -q tests/concepts/test_s3_overlap.py::test_resume` (the probe applies only to the fatal worker of `test_resume`).
- **What must not be repeated:** do not add more close or stop headroom to `test_resume`; that hypothesis is falsified. Do not loop `test_resume` on an idle machine to reproduce; use the probe or the new storage test. Under `-n 2`, use a short basetemp: the worktree root goes past the 259-character key limit.

Cost: about 85 tool calls, about 1 h 40 min wall (mostly the 25-min concepts suite and the 7-min loop).

## Review reviewer-sonnet-5.5

Step 0 (read-only): no unknowns; plan = read the diff and `authority.py`, check the four safety questions, run at most 3 probes.

**Verdict: PASS.** No P0-P2. Two P3 notes.

1. **Safety (never two writers).** The new order cannot admit a live holder. A claim key is a fresh `uuid4` per claim, so a re-created claim never reuses the old key (`authority.py:530,583`); a stat on the old key sees only a release or a recovery. The release paths run only after the owner's operation or store has ended (`close` `:515-516`, `claim` `finally` `:642-645`). A fenced worker or a gate removed under a live process keeps its claim recorded, so `stat` is not None and it is refused (the test's counterpart, `:672-680`). A recovered claim is fenced by its revocation marker, as before. Windows: `_release` uses `retire_record`, so the public name goes at once and `os.stat` returns None (`posix.py:276-283`); no delete-pending window on the public name.
2. **Genuine unsettled claims still refused.** Every caller of the old bare check is converted: `claims` `:455`, `admit` `:467`, `claim` `:607` (grep: no other `_healthy` caller in `src`; `layer.py:164,244` go through `admit`). Worker rows are checked twice (in `claims`, then in the caller); harmless.
3. **Regression test.** No thread and no sleep: the hook runs inside the first `_healthy` call. On HEAD's `authority.py` (my scratch copy): 4 failed (`:464`, `:602`); on the fix: 4 passed. Reorder mutant (existence first, then health; my probe): the 2 `peer` cases fail, the 2 `worker` cases still pass, because the caller's second check rescues them. The order is therefore covered by `peer` only; adequate.
4. **Class audit.** Confirmed by grep: only `concepts` and `gpu_pass` open worker stores (`worker_fence`); `dedup` opens none. Verdicts hold.
5. **Concepts failures.** Reproduced the cause: `tests/concepts/test_s3_overlap.py -n 2` with this worktree's long basetemp gave `StorageError: the path for key 'shards/.../concept_references/c' is 260 characters, over the Windows limit of 259` (4 failures, 3 passed, incl. `test_resume`). Environmental, not the change.
6. **Tests run.** `tests/storage -n 2`: 905 passed, 1 failed, 1 error, both in `test_storage_sweep.py [object]` (young temporary / named attempt); not reproduced: that file alone, 9 passed on the fix and on HEAD, and with `test_live_fence`, `test_custody_retired_record`, `test_cr1_publication` under `-n 2`, 30 passed. Treated as a load flake; unrelated to custody judgement. The configs sweep, `test_config_key_effect` and digest pins are not applicable (no profile key changed).

- **P3-1** `authority.py:467-469`: the object-backend rule "another session's `publish` claim refuses admission" still judges the listed row, so a foreign publish claim released after listing is refused spuriously. Same shape, deliberate rule, fail-closed, not the S3 path. Accepted limit; no fix.
- **P3-2** `_unsettled_now` adds one `backend.stat` per unhealthy claim; an unexpected `OSError` there (not FileNotFound) would surface raw instead of as a refusal. Fail-closed, same exposure as `read`. Accepted limit.

Not run: Linux execution, full `tests/concepts` (25 min), importers beyond `tests/storage`. Scratch under `.tmp/rev/` (removed by the PM with the worktree).

## Review s3resrv2

**Step 0 (approved).** Check claim identity, release and failure ordering at each admission caller. Verify the S2/S4 class audit, CI evidence and Windows path diagnosis with the scoped suite and three scratch checks. No open questions. R-031, R-040. Decisions 77, 347, 523, 613.

**Verdict — FAIL.** One P2 blocks merge.

- **F1 · P2 · Released publish rows still block admission** (`src/curation/storage/authority.py:467–470,607–618`). List a publish from another session, then complete it and close its owner at the start of the observer's health check. The scratch probe asserted the claim was absent and health was false. Object-policy `admit()` raised “unsettled writer … publish,” and same-target POSIX `claim("sweep", …)` raised “housekeeping deferred while publish owns scores/example.” Both should proceed after release. Skip absent records before applying foreign-publish or same-target contention. Preserve refusal for recorded unhealthy claims and exclusion for recorded conflicting claims. The object case used real custody records with the observer's backend name switched to exercise its policy.
- **F2 · P3 · The S3 docstring overstates the CI diagnosis** (`tests/concepts/test_s3_overlap.py:246`). Compare the quoted traceback, the forced clean-release probe, and T-CIFIX-1205B-2's forced fenced-close probe. The two mechanisms can produce the same message. Both historical runs are assigned the clean-release cause in the docstring. Describe the reproduced mechanism and leave the historical interleavings undetermined.

**Research evidence (source-verified).** Read the full authority module, diff, both task files and CI 47554849679 lines 40–130. The scan found all three former health checks in `claims`, `admit` and `claim`. A missing gate with a live owner and a recorded claim still refuses admission, as does a fenced worker until recovery is eligible. A replacement visible at the existence check still causes an unhealthy observation to refuse. New owners use fresh UUID keys. The publish turn rewrite retains its owner, and the publication guard checks revocation and current ownership. Windows retires the public name before delete-pending cleanup. POSIX unlinks the public name, and a removed gate may leave a mapping alive, so the retained custody record matters. Supported release transitions showed no new concurrent admission. S2 shares worker registration and close through `WorkerLane`. S4 has no worker-lane claims and uses the shared peer-write protocol, so its `prepare` case is covered and the broader claim needs the F1 qualification. Recall searches used `writer custody fence claims admission`, `fenced worker S2 S3 S4`, `custody`, `fenced`, `worker fence`, `authority`, `347` and `77`.

**Windows CPU evidence.** All commands used project Python with verified worktree package origin and `python -B tools/agent-workflow/test_slot.py -- python -X faulthandler -m pytest -q -p no:cacheprovider`. Basetemps below are relative to the worktree here and were passed as absolute paths.

| Selection and arguments | Result |
|---|---|
| `--basetemp=.tmp/s3r/b tests/storage/ tests/concepts/test_s3_overlap.py tests/export/test_publication_race.py` | 917 passed, 7 skipped, 1 failure and 2 setup errors in Moto-backed object tests. The loopback setup reported WinError 10048. All six direct authority importers were selected. The new regression's four cases, including the retained-fence assertion, and the S3 overlap module passed. |
| `-o "pythonpath=<worktree>/src <worktree>/.tmp/s3r" -p baseline --basetemp=.tmp/s3r/o tests/storage/test_writer_authority.py::test_a_claim_released_after_it_was_listed_is_not_unsettled --tb=short` | Four expected failures with “unsettled writer.” Verified the import of the scratch copy from HEAD. The test ends the owner inline from the patched health check, without sleeps. |
| `--basetemp=.tmp/s3r/p .tmp/s3r/test_stale_contention.py --tb=short` | Two expected failures proving F1. |
| `-n 1 --basetemp=.tmp/s3r/pathcheck tests/concepts/test_info_tree.py::test_nested_info_ref --tb=short` | The sampled failure reported 263 characters against the 259-character Windows limit. |
| `--basetemp=.tmp/s3r/r --tb=short --show-capture=no` with the three unsuccessful `tests/storage/test_storage_object.py` nodes | 3 passed in 8.88 s. Nodes were `test_listing_pages_through_more_than_one_thousand_keys`, `test_server_side_copy_and_delete` and `test_an_input_root_on_the_object_backend_is_read_only`. |

**Configuration audit.** Unhealthy-record refusal is a safety-bound rule. The no-profile diff adds no configurable value. Schema, example, override and config-refusal columns are inapplicable. The regression covers release and recorded worker refusal. F1 covers the two stale contention rules. Config sweep, standalone config-key-effect and digest-pin suites were inapplicable. Evidence-hash-scopes and JSON-depth tests were absent. Linux execution, live object store and duplicate lint/type runs were `not_run`. Scoped `git diff --check` passed.

**Current status** REVIEWING, FAIL. **What was already done** Reviewed the runtime diff and S2/S4, ran the scoped Windows checks and recorded both findings. The role allowlist prevented a task-file append, so this section is in the requested fallback. The checked-out footer SHA-256 was `0c084dff…` (brief `33d449f5…`). I read and followed the checked-out footer. **What the next agent must do** Address F1 and verify both branches against a released and a retained claim. **What must not be repeated** The targeted repro already distinguishes the clean-release case from timeout headroom. Removed the review scratch directory. This report is the only review artifact. Scoped Git status still shows the three implementation edits and the untracked task file.

## Worker completion

- [x] **Changes** Recorded the independent FAIL verdict and findings F1 (P2) and F2 (P3) in this fallback review report.
- [x] **Checks** Ran the scoped Windows suite, a targeted rerun of three Moto tests, the pre-fix regression check, the stale-publish probe, and the Windows path-limit sample. Scoped Git diff check passed.
- [x] **Cleanup** Removed the review scratch directory and retained this report. All owned test commands exited.
- [x] **Remaining** F1 blocks merge. Recheck claim presence before applying foreign-publish or same-target contention, then verify both released and retained claims. F2 is a documentation finding.

## Fix round 1

**Fix (F1, must-fix: false refusal breaks R-031 resume).** `authority.py`: new `CustodyRegistry._recorded(key)` (`backend.stat(key) is not None`); `_unsettled_now` uses it; `admit`'s foreign-publish (object backend) rule now also requires `_recorded(key)`; `claim` skips a same-target row that is no longer recorded before the sweep refusal and the publish/sweep wait. Recorded claims keep every refusal. **F2:** `test_resume` docstring now names both mechanisms (clean release, fixed; fenced close, T-CIFIX-1205B-2) and leaves the CI runs' interleaving undetermined. No new configuration.

**Bug-class audit (rows from `self.claims()` acted on in `src/curation/storage/`).**

| Site | Verdict |
|---|---|
| `claims` worker filter (`authority.py:455`) | fixed in T-S3RESUME (`_unsettled_now`). |
| `admit` unhealthy refusal (`:472`) | fixed in T-S3RESUME. |
| `admit` foreign publish, object backend (`:473-478`) | **fixed** (F1a). |
| `claim` unhealthy refusal (`:615-616`) | fixed in T-S3RESUME. |
| `claim` sweep "housekeeping deferred" (`:617-620`) | **fixed** (F1b). |
| `claim` wait branch (`:621-627`) | **fixed by the same skip**: the loop re-lists after each heartbeat, but a released row read when `admission` is already due raised "unsettled ... at admission cutoff" falsely; it is now skipped first. |
| `claim` publish turn (`:603-608`) | safe: a stale row only raises the turn number; order stays total by (turn, key). |
| `layer.py:164,244` (`admit` callers) | safe: covered by `admit`. |
| `verify` (`:568-584`) | safe: reads own held keys and refuses on absence by design (removal = recovered). |

**Checks (Windows, CPU; project `.venv`, `PYTHONPATH`=worktree `src`, via `test_slot.py`).**
- New `test_a_foreign_publish_released_after_it_was_listed_does_not_contend[admit|sweep × released|recorded]`: in-line owner end from the patched `_healthy`, no thread or sleep.
- Baseline (pre-fix diff served by scratch plugin `.tmp/T-S3RESUME/plug/swapauth.py`): 2 failed (`admit-released`, `sweep-released`), 6 passed. After fix: all pass.
- Mutants (6, scratch copies): drop `_recorded` in admit; drop it in claim; negate it in admit; invert `_recorded`; `and`→`or` in `_unsettled_now`; `or`→`and` in the claim skip: **6/6 killed**.
- `ruff check`: `All checks passed!`; `ruff format --check`: `3 files already formatted`; mypy `--platform win32` and `--platform linux`: `Success: no issues found in 3 source files`.
- `tests/storage/ tests/concepts/test_s3_overlap.py tests/export/test_publication_race.py -n 2`: 918 passed, 7 skipped, 6 failed, all in `test_s3_overlap.py`, all `path ... is 260 characters, over the Windows limit of 259` (basetemp `.tmp/T-S3RESUME/b3` + xdist level). Rerun with basetemp `.tmp/s3f`, `-n 2`: **7 passed**. All six authority importers included.
- `not_run`: Linux execution (no Linux host); live object store (none; object rule exercised by switching the observer's backend name on real custody records, as the reviewer did).

**Limits.** None new. Reviewer-sonnet P3-1 is now fixed (F1a); P3-2 (one extra `stat` per contending row, raw unexpected `OSError`) stays accepted.

**Current status** Fix round 1 done; awaiting delta re-review. **What was already done** F1 (both rules plus the wait cutoff) and F2 fixed, regression and retention tests added, baseline and 6 mutants checked, lint/format/types, scoped suites. **What the next agent must do** Re-review the delta only (`authority.py` `_recorded` and its three uses, the new test, the docstring); commit. **What must not be repeated** The pre-fix baseline and mutant runs; the Windows path-limit diagnosis (use a short basetemp such as `.tmp/s3f` for `test_s3_overlap.py -n 2`).
