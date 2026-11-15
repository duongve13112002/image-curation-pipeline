# T-SCRATCHRACE

## Brief header

- **Goal:** CI 59 (windows-latest, Python 3.11) failed `tests/storage/test_storage_scratch_races.py::test_three_processes_and_a_slow_fill_give_exactly_one_fill` with `assert ['fill', 'fill'] == ['fill']`; find the root cause and make one complete fix (R-031).
- **Trivial:** no.

## Step 0

**Unknowns and failure modes:** The CI failure may be a delayed heartbeat or a claim/mtime defect; the supplied lead is not yet evidence. Local scheduling and filesystem behavior may differ from Windows CI, and a stress run may not reproduce it. Timing changes must preserve takeover and single-fill properties without retries or skips (R-031).

**Questions, ranked:** 1. Which mechanism caused the duplicate fill? Proposed answer: decide from scratch-copy heartbeat gaps and claim counters, supplemented by source inspection; report inconclusive evidence rather than guess. 2. Does the class sweep expose other tight timing assumptions? Proposed answer: inspect every qualifying storage race and helper, including threaded F3, and record each result.

**Plan:**
1. Inspect scratch lease, heartbeat, claim break, race tests and helpers; identify all affected cases and configure the isolated test environment.
2. Instrument a scratch copy and run approximately 20 repetitions under two test slots and a recorded busy-loop PID; correlate counters and maximum heartbeat gaps, stopping owned processes afterward.
3. Based on evidence, widen test timing margins while preserving assertions, or fix a demonstrated product defect with a reproducer; complete configuration impact before any runtime edit.
4. Run the fixed cases 10 consecutive times under the same load, the requested test sets and Ruff checks; for a product fix run 3–6 targeted mutants. Record the class sweep, exact results, limitations and handoff labels.

**Research required before code:** Inspect project-owned scratch implementation, callers, tests and helpers; verify any external filesystem or timing behavior relied upon against installed primary sources. Record evidence and distinguish observations from assumptions.

**Configuration impact:** Pending diagnosis. A test-only timing adjustment changes test-only values; if runtime code changes, identify affected claim stale age, polling and heartbeat lifecycle configuration, schema and profile sources before editing, then complete the row-by-row audit.

## Steps

5. Ten separate loaded runs of all three changed tests passed (30 test executions); busy PID 12180 was stopped by the driver. Ruff check printed `All checks passed!`; format check printed `563 files already formatted`.
   The complete storage suite passed: 578 passed, 4 skipped in 199.66 s; the import sweep found all scratch-importing test modules and helpers inside `tests/storage`.

4. Experiment: 20 independent original-test runs under two slots plus a busy loop passed; a single forced 1.2 s scratch-copy heartbeat pause reproduced `['fill', 'fill']`, with `scratch.claims_taken_over=1` and `scratch.claims_lost=1` and all children reading 2048 bytes. This demonstrates a possible takeover mechanism, not the actual CI scheduling gap; shared 2-vCPU CI VM is an assumption. The prior local maximum normal gap was 0.282 s.
   Changed the three progressing-fill cases to 3 s stale and 10/10/15 s fills, preserving greater-than-three/five-age durations and assertions; fixed-test load runs are in progress. Added roughly 27.5 s per race-module run from these fills.

### Class sweep

- Threaded F3: 0.6 s stale, 2 s progressing fill; widened to 3 s / 10 s.
- Three-process slow fill: 0.8 s stale, 2.5 s fill; widened to 3 s / 10 s.
- Slow owner and waiter: 0.6 s stale, 3 s fill; widened to 3 s / 15 s.
- Stalled owner: 0.3 s stale, no progress until takeover; unchanged because expiry is the behavior under test, with the existing bounded wait.
- Other scratch-child use: 5 s stale default and 0.4 s fill; no tight fill-to-stale ratio. Other race settings use 5 s or synthetic clocks; stage helper uses 30 s.

### Research evidence

| Question | Source | Finding | Class |
|---|---|---|---|
| Can a delayed heartbeat cause the exact failure? | Scratch-copy injected-delay experiment, `.tmp/t-scratchrace/mechanism-result-0.txt` and `mechanism.txt` | Two fills, one takeover and one lost claim | experiment |
| How is takeover handled? | `src/curation/storage/scratch.py`, worktree baseline | Stale age and token are rechecked; a lost owner cannot publish | source-verified |

3. Continuing under the approved finish brief: separate pytest subprocesses now run under two slots and one recorded busy-loop PID; the first 12 repetitions passed. Source inspection confirms stale claims are rechecked after rename and lost claims cannot publish.
   Next: finish 20 repetitions, inject a deterministic heartbeat pause in the scratch copy, then choose the fix from evidence.

1. Inspected heartbeat and storage race age settings; progressing-fill tests use 0.6 s, 0.8 s and 0.6 s, while the stalled-owner test deliberately uses 0.3 s. Other listed race cases use 5 s or a synthetic clock; full class assessment remains open.
   The uninstrumented race module passed 22 tests in 11.74 s; its initial invocation did not set task-local TEMP/TMP or basetemp, contrary to the brief.
2. A scratch-copy probe ran two pairs of concurrent single-test jobs with a busy process; all four passed, maximum measured heartbeat refresh gap 0.282 s, with one fill and two hits per run and no takeover/lost/undo counters.
   Both attempts to collect ten repetitions per job collected only one despite duplicate node arguments, including with `--keep-duplicates`; stopped after the same step failed twice as required. The CI root cause is unconfirmed.

### Configuration audit

Runtime configuration is unchanged. The only changed values are test-only stale ages and fill durations; profile override and refusal tests are not applicable.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Race-test stale ages and progressing fill durations | Test fixture arguments | Test assertions | Not applicable | Not applicable: test-only timing | test-only |

## Completion report

- **Work completed:** Widened timing in `tests/storage/test_storage_scratch_races.py` for three progressing-fill cases without changing assertions; documented evidence here.
- **Result and evidence:** CPU experiment `python -B .tmp/t-scratchrace/driver.py probe 20`: 20 passed under two slots and a busy loop. Injected-pause experiment `driver.py mechanism 1`: expected assertion failure, two fills, one takeover, one claim lost; evidence `.tmp/t-scratchrace/mechanism-result-0.txt` and `mechanism.txt`. CPU tests `driver.py fixed 10`: 10 passing runs of all three cases. CPU tests `python -B tools/agent-workflow/test_slot.py -- <venv python> -m pytest -q tests/storage --basetemp <task scratch>/storage-base`: 578 passed, 4 skipped. `python -m ruff check src tests tools`: `All checks passed!`; `python -m ruff format --check src tests`: `563 files already formatted`.
- **Important changes and reasons:** Test-only stale age increased to 3 seconds; duration ratios retained. The reproduction shows a possible cause, not direct observation of CI. Added approximately 27.5 seconds to the race module.
- **Problems, risks and remaining work:** The second independently observed suite failure was not reproduced or identified. CI itself was not rerun. Mutants, configuration sweep, digest pins and config-key-effect tests: `not_run`, test-only change. Cleanup removed scratch copies and most test bases; `purge_tmp.py` refused `storage-base` because it contains a protected tree. The refusal was not bypassed. Small diagnostic reports and scripts remain under `.tmp/t-scratchrace/`.
- **Lessons learned:** Repeated identical pytest node arguments collect once; use separate subprocess invocations for repetition.

## Handoff

- **Current status:** REVIEWING; implementation and requested local verification complete, CI cause demonstrated as a mechanism but not directly observed.
- **What was already done:** Class sweep, deterministic reproduction, test-only fix, loaded repetitions, storage suite and Ruff checks.
- **What the next agent must do:** Review the change and address the refused storage-base cleanup through the authorized project process.
- **What must not be repeated:** Do not use repeated identical pytest node arguments to request repetitions or claim direct CI heartbeat evidence.

## Worker completion

- [x] Changes: Three progressing-fill timing margins widened; no product code changed.
- [x] Checks: 20 original runs, deterministic reproduction, 10 loaded fixed runs, storage suite and both Ruff checks completed as reported above.
- [x] Cleanup: All started jobs and busy processes exited; scratch copies and most bases removed. `storage-base` was refused by the cleanup tool; small reports and scripts remain.
- [x] Remaining: Review; resolve refused cleanup through the authorized project process. CI has not been rerun.
