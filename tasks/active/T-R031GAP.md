# T-R031GAP: resume freshness investigation

## Brief header

- **Goal:** Prove or refute G1 and G2; classify under decision 613; stop before fixes. R-031, R-002, R-001; decisions 594 and 613.
- **Done check:** Trace each guard or stale-consumption sequence, with red tests for real gaps where authorized.
- **Scope:** This task file and tests; no source changes or commit.
- **Out of scope:** Fixes, broad test suites, GPU and network.
- **Output:** Brief report with evidence, tests and minimal fix designs.
- **Step budget:** About 35 calls. **Run limit:** 29 November 18:00. **Trivial:** no.

## Step 0 (before any edit)

1. **Unknowns and failure modes:** Stage hashes, eager ordering or digest checks may already rule out the reported gaps; fixtures may fail for unrelated reasons. The implementation command gate expressly covers test edits.
2. **Questions:** (1) Are the proposed stale sequences reachable through CLI? Proposed answer: trace rather than assume. (2) Is test code authorized? Proposed answer: the literal task-specific implementation command is required by AGENTS.md; perform read-only investigation pending it.
3. **Plan:** Read required sources and trace freshness checks; classify each from evidence; write and run targeted red tests only if the implementation gate is satisfied; record exact evidence and stop before fixes.

## Task brief

- **Task name:** T-R031GAP. **Responsible role:** investigator.
- **Task difficulty and assigned model:** not specified. **Reasoning effort and reason:** not specified.
- **Preloaded skills:** handoff-report. **Current status:** investigating.
- **What was already done:** Reported gaps are unverified leads.
- **Expected output:** Evidence and classifications; red tests if authorized.
- **Constraints and security cautions:** No source edit, commit, network, GPU, or secret access.
- **What must not be repeated:** Do not treat scout claims as evidence.
- **Ignored evidence paths:** None; investigation uses tracked source.

### Research required before code

Read decision inputs, CLI composition, flags writer and hash, S7 extent writer and reader, fit inputs, and the execution resume contract.

### Configuration impact

None: investigation and potential tests only; no runtime change.

## Steps

- Step 0: Established scope and identified the test-code authorization gate.
- Investigation: Read S8 input reader, queue binding, S7 extent helper, fit reader, CLI search results and resume contract; source evidence below.
- Limitation: write-guard rejected several detailed read commands; per brief they were not retried. Project `.venv/Scripts/python.exe` was unavailable, so recall and pytest could not run.

## Completion report

- **Work completed:** Read-only investigation; this task file. No test or source edits.
- **Result and evidence:** G1: `decision/inputs.py:250-262` does not validate eager flags; `flags/run.py:192-194` checks stage hash and digest when S5 runs, not when S8 reads. `cli/compose.py:912-930` supplies the freshness hook only for lazy. A candidate sequence is score with profile A, change a flags setting, then invoke decide with profile B without score; check that the representative hash remains equal and that decide reaches S8 before treating it as proven. Classification pending this reproduction.
- **G2:** `vlm/chunk_sets.py:71-73` extent digest contains only count; `vlm/stage.py:917-918` uses it for resume; `fit/cal_inputs.py:185-192,237-250` checks extent and chunk stage hashes but no routing identity. An interrupted S7 rerun with a different routing, unchanged stage hash and equal chunk count could leave a mixture of chunks: reproduction and fit impact remain unverified. S8 `decision/bind.py:69-80` rebuilds the current queue and checks call ID and content ID, a relevant guard whose full implications need a test. Classification pending reproduction; no measured impact.
- **Important changes and reasons:** No fix design is asserted without a verified stale-consumption path. Candidate designs: use eager S5's current flags predicate in the S8 reader; bind the extent and each chunk to routing identity, updating both S8 and fit and affected digest pins. Sizes unknown until design is traced.
- **Problems, risks and remaining work:** Red tests, precise CLI reachability, classification, sizes and digest-pin inventory are not done. Repository non-negotiable gate requires `BẮT ĐẦU IMPLEMENTATION T-R031GAP` before code, including tests (see lessons learned 2026-11-22). Explicit brief asks to continue investigation without waiting and stop before fixes, so read-only work proceeded. The specified project interpreter is missing; no alternate interpreter was used. Recall build/search, pytest, lint, formatting and mutants: `not_run`. No process started. Git status before this file: pre-existing deletion `.secrets/README.md`; this file is untracked. No commit.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Eager flags freshness | `src/curation/decision/inputs.py:250-262`, `src/curation/cli/compose.py:912-930`, `src/curation/flags/run.py:192-194`, commit 9462c8b5 | Raw / search | Eager reader skips lazy check; writer runs a resume predicate. Reachability not proven. | source-verified |
| Extent and binding | `src/curation/vlm/chunk_sets.py:71-73`, `src/curation/vlm/stage.py:917-918`, `src/curation/fit/cal_inputs.py:185-192,237-250`, `src/curation/decision/bind.py:69-80`, commit 9462c8b5 | Raw / search | Extent count omits routing; fit checks hashes; S8 binds rows to current queue and content. Impact not proven. | source-verified |
| Resume contract | `docs/execution.md:38,50-54`, commit 9462c8b5 | Raw / search | Resume requires matching stage hash and input digest; lazy readers check freshness chain. | documented |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| See Configuration audit (turn 3); runtime changes now exist | See turn 3 | See turn 3 | See turn 3 | Incomplete; see turn 3 | See turn 3 |

## Handoff

- **Current status:** BLOCKED: test implementation command and project interpreter unavailable; detailed reads blocked by write-guard.
- **What was already done:** Step 0 and partial source trace; G1 and G2 remain leads, not proven defects.
- **What the next agent must do:** Obtain the required task-specific implementation command and working project interpreter, then trace the interrupted-run paths and write only warranted red tests through the limiter; classify and size fixes after evidence.
- **What must not be repeated:** Do not claim the routing digest omission alone proves stale manifest decisions; S8 binds to the current queue and content. Do not retry write-guard denied commands.

## Worker completion

- [x] Changes: Candidate fix and documentation remain; corrected the apply composition assertion to check the eager callback and routing switch. No commit.
- [x] Checks: Sweep 2711 passed, 1 failed, 1 skipped; expected contract failure fixed, then 1031 tests passed including the failed test and digest pins. Ruff and mypy passed. Five mutants not run because the slot remained unavailable.
- [x] Cleanup: No mutant scratch copies were created; `.tmp/b` remains for the PM as instructed. The mutation waiter tool session exited after interruption; its process ID was not recorded, so independent confirmation of descendant status is unavailable.
- [x] Remaining: PM should verify the waiter is gone, run the five prepared mutations, assess any survivors, and arrange fresh review before acceptance.

## Turn 2

- **New unknowns:** Whether eager `decide` itself forces S5 current; whether fit or S8 can consume mixed S7 chunks after routing changes. Root project interpreter is supplied by the brief.
- **Plan:** 1. Trace CLI and writer guards (in progress). 2. Reproduce reachable gaps with tiny scratch stores. 3. Classify, record evidence and clean stores.
- **Progress:** `_decide` schedules S8/S9 only; eager `score` schedules S5 separately. S7 chunks bind routing but the extent does not. Next: exercise real writers/readers with labelled in-memory inputs.
- **Probe blocked:** `test_slot.py` reported `waiting for one of 1 test slots`; slot 0 was held by another PID. The execution tool returned a running session but its session identifier was inadvertently omitted from the recorded output. The queued process could not be reattached or safely stopped by recorded PID. It may run later: `repro_g1.py` and `g1.log` must remain until its owner can retire it. No assertion output was observed. `repro_g2.py` was not started.
- **Evidence and limits:** `flags/run.py:122-151` shows an eager filter change affects `flags_hash` but not `rep_hash`; `compose.py:957-1011` schedules S8 and S9, not score. `vlm/stage.py:917-940` commits/resumes an extent based on count while chunk digests bind routing; `fit/cal_inputs.py:179-192,237-250` does not compare routing. These support the reported leads but do not establish their full impact by experiment. Classifications, fix sizes and digest-pin inventory remain unverified.
- **Checks:** Recall build `indexed=234 unchanged=0 removed=0 refused=0 chunks=2028 skipped_chunks=0`; search returned no output. `test_slot.py --help` returned usage and exit 1. No completed reproduction, pytest, lint, format or mutants. Root interpreter was found. Scope: task file and two labelled-double scripts; no tracked source or tests changed.
- **Cleanup:** No scratch store was observed as created at the time of the last log read. The queued G1 process may still be alive and can create one later; its PID and session ID were not recorded. Do not delete its script or scratch directory while it may be running. This is an unresolved lifecycle issue, not a completed cleanup.
- **Current status:** BLOCKED on the shared test slot and the lost execution session. **Next:** safely identify and retire the queued process through the execution supervisor, then run both scripts with recorded session IDs, environment settings and slot; verify fit and S8 outcomes and classify. **Do not repeat:** treating source inspection as experimental proof or starting another queued probe before the first is retired.

### Worker completion (turn 2)

- **Changes:** Added turn-2 evidence and two scratch reproduction scripts; no runtime or tracked test edits.
- **Checks:** Source trace and recall completed; scratch probes did not complete, so no verdict is claimed.
- **Cleanup:** Incomplete: queued G1 process may still be running; its session ID and PID were not retained.
- **Remaining:** Retire the queued process safely; run both probes, clean their stores, classify each gap and size any fixes.

## Turn 3

- **New unknowns:** Whether the reproductions establish CLI impact; extent consumers and pinned digests requiring migration; availability of the shared test slot.
- **Plan:** 1. Reproduce and classify (in progress). 2. Red-first tests and fix each must-fix. 3. Checks, configuration audit and cleanup.
- **Configuration impact:** Existing filter settings and S7 routing affect freshness; no schema, profile value, provider, path, resource or lifecycle setting is added or changed. State fields and digest domains are artifact-bound.
- **Prior cleanup correction:** PM reports the queued turn-2 probe was gone at 15:08.
- **Evidence and classification:** G1 **must-fix**: `g1.log` PID 7352, labelled synthetic S5 input and real storage/stages: profile B accepts A's `reject` flag, while rerunning S5 under B yields no flag. Eager CLI `decide` runs S8/S9 directly (`compose.py:957-1011`). G2 **must-fix for fit**: `g2.log` PID 37284, labelled routing and stored-answer doubles: interrupted reroute B accepts A's `sha256:c01` in fit while B routes `c02`; S8 binding answers 1 of 2 and ignores the stale answer. A changed calibration pool can affect a fitted threshold (R-031). Prior fixture failures are retained in logs; neither probe made a live model request.
- **Progress:** Reproductions complete; add refusal tests before changing runtime, then implement freshness checks. Earlier probe processes 66644 and 34980 exited with fixture errors; PIDs 7352 and 37284 exited normally.
- **Red tests:** limiter command selecting `test_eager_s8_refuses_flags_from_an_older_profile` and `test_interrupted_reroute_rejects_old_chunks_in_fit_and_s8` produced `3 failed in 6.11s`, all `DID NOT RAISE` at `tests/flags/test_s5_stage.py:148` and `tests/vlm/test_vlmfitext.py:52,55`. The G1 test injects the planned expected hash because the old reader has no such constructor input; CLI wiring still requires a separate integration check.
- **Implementation in progress:** Eager S8 calls S5's existing `eager_s5_current` predicate through CLI composition. S7 writes the routing identity to extent and chunk state parts; fit and S8 compare them. The same three selected tests then reported `3 passed in 3.92s`. The broader four-module test command is waiting in slot session 83446; its results and compatibility implications are not yet known.
- **Checks:** Four changed modules: `47 passed in 41.03s`; S8/CLI/S7 resume and chunk-set modules: `80 passed in 42.47s`. The first broader attempt showed 3 legacy no-extent expectation failures, resolved by updating the refusal expectations. A later combined run showed six failures in `tests/fit/test_fit_vlm_runs.py`; it was interrupted after no output for over a minute, without a final summary. That labelled store double was updated to model the new extent and all 9 of its tests passed. Lint on the first eight changed files: `All checks passed!`; format: `8 files already formatted`; mypy: `Success: no issues found in 8 source files`. The fit double separately passed lint and mypy; its format correction was applied afterward. `tests/profile/test_config_key_effect.py` is queued under session 60804.
- **Config key check:** `tests/profile/test_config_key_effect.py`: `27 passed in 171.57s (0:02:51)`. Earlier interruption was during its computationally expensive per-profile-leaf test, not evidence of a hang. Some module tests use local loopback doubles; no live provider or paid call was made.
- **Research gate deviation:** `docs/rules/VLM_VERIFIER_RULES.md` was read after, rather than before, the S7 edit; its binding requirement was missed. Read in full afterward: this change concerns state identity and leaves request, scoring, calibration and budgets unchanged. This sequencing violation remains a handoff issue.

### Configuration audit (turn 3)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Eager S5 freshness | Existing `filters.*`, `dedup.*` and input settings, `FlagsSettings`/`DedupSettings` | Existing settings validation; S5 current predicate checks stage and inputs | Existing curation profiles | Watermark threshold change/refusal: `test_eager_s8_refuses_flags_from_an_older_profile`; settings refusals are existing tests | configurable |
| S7 routing binding | Existing routing and `vlm.stage.chunk_set`; no new user value | Extent and chunk state routing parts must match; S8 compares current routing | Existing curation profiles | Different routing and refusal: `test_interrupted_reroute_rejects_old_chunks_in_fit_and_s8`, `test_s8_refuses_extent_for_an_older_current_routing`; absent extent: `test_a_set_with_no_extent_requires_rerun` | artifact-bound (`routing` state part) |

- **Audit limitation:** Existing per-key refusal tests for `filters.*`, `dedup.*` and source settings have not been individually mapped and run; audit is incomplete. Error text is protocol-bound. No deployment values or profile defaults were added.
- **Sweep and stopping:** The 82-module selected sweep (`run_sweep.py`, `sweep.log`, PID 1648, slot PID 44096) reached 2%, showing one `F` without failure details; it was interrupted at the approximate step budget. Process-parent inspection via `Get-CimInstance` returned `Access denied`; per policy it was not retried. Both recorded PIDs were subsequently absent, but descendant status is unverified. GPU and secret-specific modules were excluded; remaining configs sweep, importers and digest pins are not complete. The five prepared mutants were not run. The updated G1 success-after-rerun assertion has not been run. No digest pin was changed; the S7 stage hash is unchanged while state parts now contain the routing identity.
- **Final lint and types before the last test-only assertion:** `All checks passed!`; `9 files already formatted`; `Success: no issues found in 9 source files`. The last G1 assertion was added afterward; final-byte checks remain open. Scratch reproduction stores were deleted without traversing links; scripts and logs remain. `.tmp/b` test base remains.
- **Current status:** IMPLEMENTING, not ready for acceptance. **Already done:** reproductions, classifications, candidate fix, targeted red/green tests and partial checks. **Next:** investigate the unexplained sweep failure, finish final-byte tests, all required sweep/importer/pin suites and five mutants; complete audit and fresh review. **Do not repeat:** claiming the interrupted sweep passed or treating S8's queue guard as proof fit was safe.

## Turn 4

- **New unknowns:** Which early sweep test failed, whether its result reflects the changed state contract, and whether the scratch mutation harness runs valid tests; test-slot availability and cleanup restrictions also need verification.
- **Plan:** 1. Identify and fix the first sweep failure (in progress). 2. Complete the scoped sweep and five mutants. 3. Finish audit, documentation, final checks and scratch cleanup.
- **Progress:** Import origin asserted under worktree `src`. First three sweep modules queued with `-x` via session 13879; the shared slot is held by another worktree. Identified `test_s5_a_non_default_value_reaches_the_settings`, `test_s5_an_out_of_range_value_is_refused_with_its_key` and `test_s5_an_absent_key_is_refused_never_defaulted` as configuration-audit evidence; execution pending. Added migration rationale to `docs/implementation-notes.md`.
- **Lead, unverified:** `tests/apply/test_apply_currency_d.py:280` asserts the old exact S8 constructor keywords; the new eager and routing arguments may explain the early failure. The `-x` run must confirm it before any test change.
- **Literal inventory:** `ROUTING_PART = "routing"` is artifact-bound; tuple indices 0/1 identify the existing eager S5 state pair (protocol-bound); refusal messages and stage names are protocol-bound. The optional constructor switches are internal test seams, not profile values: the only non-test `StorageDecisionInputs` construction is `cli/compose.py`, which supplies the eager predicate and `check_routing=True`. Audit verification remains pending.
- **Result:** The shared slot was held by another worktree's live PID 47884 for the requested wait window. The `-x` command in session 13879 never started; Ctrl-C ended the tool session with exit 1. No test result, failure classification, source fix, sweep or mutant result is claimed. `tests/apply/test_apply_currency_d.py:280` remains an unverified lead.
- **Cleanup and blockers:** No mutant-copy directory exists. `.tmp/b` exists and remains: `purge_tmp.py --help` says it recursively scans targets and may count entries in nested `.secrets`, contrary to this task's no-recursive-scan and no-secret-access instructions. No cleanup attempt was made. The waiter session ended, but no process identifier was recorded for the waiter; prior process-parent inspection returned access denied and was not retried, so descendant status is unverified.
- **Audit and not_run:** No new user profile key; literal classifications above are source-verified, but the named override/refusal tests, full configuration audit, digest-pin suites, 82-module sweep and five mutants are `not_run` this turn because the shared slot was unavailable. No GPU or paid call. Current status remains IMPLEMENTING, not ready for acceptance.

## Turn 5

- **Unknowns:** The interrupted sweep's failure identities and causes; whether the mutation harness runs valid tests; availability of the shared test slot.
- **Plan:** 1. Run the 82-module sweep (in progress). 2. Classify and fix failures, then rerun failures and digest pins. 3. Run five mutants, finish the audit and clean scratch copies.
- **Progress:** 82-module `-q -rf` sweep launched through the shared limiter in session 55732, wrapper PID 34380, log `.tmp/T-R031GAP/sweep-turn5.log`. Worktree import origin asserted. The sweep began and showed one failure marker; failure identity and final counts await completion.
- **Sweep progress:** The batch acquired the slot and passed 7%; one early failure and a skip appeared. The log continues to advance; no result or classification is assumed before pytest's final report.
- **Sweep result:** `1 failed, 2711 passed, 1 skipped in 2119.63s (0:35:19)`. The only failure was `tests/apply/test_apply_currency_d.py:306`: its exact constructor-argument assertion omitted the new eager callback and `check_routing=True`. Classified as an expected test-contract change; updated the assertion to require both production arguments. Runtime source did not change.
- **Follow-up:** Failed apply test, new G1 acceptance test, S5 settings validation, profile validation and digest-pin suites: `1031 passed in 475.51s (0:07:55)`. The S7 stage hash did not change; the exact state-parts assertion now includes the artifact-bound routing part. `ruff check`: `All checks passed!`; `ruff format --check`: `10 files already formatted`; mypy with `src` and `tests/apply` in `MYPYPATH`: `Success: no issues found in 10 source files`. The first mypy command omitted the helper path and failed with two import-not-found errors and an unused-ignore error; corrected invocation passed. Mutation batch is queued in session 29213.
- **Mutation progress:** Prepared five isolated source-copy mutants under one outer `test_slot.py` invocation. Session 29213 remains queued behind another worker; no mutants have executed yet.
- **Status:** The follow-up and lint/type checks are complete; the single mutation waiter remains attached, with no mutation result yet. No scratch copies have been created while it waits.

### Configuration audit (turn 5)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Eager flags and representative freshness | Existing `filters.*`, `dedup.*`, source and schedule settings; `FlagsSettings` and `DedupSettings` | Existing profile and stage settings validation; S5's predicate verifies stage and input digests | Existing `configs/curation.example.yaml` and dev/overlay profiles | `test_eager_s8_refuses_flags_from_an_older_profile`; `test_s5_a_non_default_value_reaches_the_settings`, `test_s5_an_out_of_range_value_is_refused_with_its_key`, `test_s5_an_absent_key_is_refused_never_defaulted` (follow-up passed) | configurable |
| S7 extent and chunk routing identity | Existing source/routing settings and `vlm.stage.chunk_set`; no new key | State routing parts must match; the current CLI routing must match the extent; missing legacy binding is refused | Existing curation profiles | `test_interrupted_reroute_rejects_old_chunks_in_fit_and_s8`, `test_s8_refuses_extent_for_an_older_current_routing`, `test_a_set_with_no_extent_requires_rerun` (turn-3 47-test run passed) | artifact-bound routing state field |
| Routing-check switch and eager callback | No profile key; internal reader test seam only | Only non-test reader construction is `cli/compose.py`, which supplies the eager callback under eager and `check_routing=True` under both schedules | All CLI profiles through shared composition | `test_the_shared_composition_hands_the_reader_what_decide_hands_it` requires a callable eager check and `True`; follow-up passed | test-only default; production enforcement safety-bound |

No profile schema, example/default, model, provider, path, resource, concurrency, timeout or lifecycle value was added. `routing` is an artifact-bound state-part name; tuple indices and stage/message names are protocol-bound; test fixtures are test-only. The existing profile key-effect suite passed in turn 3 on the unchanged runtime bytes.

## Build

- **Result:** G1 and G2 remain must-fix findings with candidate guards and targeted tests. The sweep's only failure was the old exact constructor-argument test, updated to verify both production guards; the targeted rerun passed. No runtime code changed in turn 5. The S7 stage hash and digest pins remain unchanged; the S7 state-parts expectation now includes the routing identity.
- **Checks:** Unit/mock-contract sweep `2711 passed, 1 failed, 1 skipped in 2119.63s`; follow-up `1031 passed in 475.51s`; prior profile key-effect suite `27 passed`. Ruff `All checks passed!`; format `10 files already formatted`; mypy `Success: no issues found in 10 source files`. GPU, live provider, paid calls and the GPU/secret-specific modules excluded by the sweep are `not_run` by task constraints. No commit.
- **Mutations:** `not_run` (0/5 executed): the outer slot invocation in session 29213 waited approximately 60 minutes, then was interrupted and the tool session exited with code 1. No mutant runner PID was printed and no `mutants` directory exists. The waiter PID was not recorded, so its descendant status is not independently verified; the PM must check. The slot or other workers were not touched.
- **Current status:** TESTING, not ready for acceptance until mutations and independent review. **What was already done:** source fix, red-first tests, contract-test correction, sweep, targeted follow-up and configuration audit. **What the next agent must do:** confirm no waiter remains, run the five mutations, address survivors, and obtain the required fresh review. **What must not be repeated:** the passing 2711-test sweep and 1031-test follow-up on unchanged bytes; the old exact-kwargs assertion.

## Fix round 1

- **Step 0 unknowns:** Test-slot availability, importer and digest-pin inventory, and whether the refusal fixture reaches the real eager settings builder. Questions: Does the sentinel reach that builder? Verify by red test; can the reviewer mutants be reproduced? Run isolated copies. No product semantics need a decision.
- **Plan:** 1. Record research and add a red refusal test (in progress). 2. Add the two probes, refusal conversion, recovery messages and docs. 3. Run one batched slot check including mutants, then static checks and audit.
- **Configuration impact:** No new key or profile change. Existing `dedup.candidate_search.k` is validated by `DedupSettings`; apply converts its existing configuration error into a refusal. No model, provider, path, device, resources or lifecycle changes.
- **Classification:** F1 protects R-031; F2 closes a user-visible refusal failure; F3 and F4 are explicitly requested corrections. Accepted limits: the construction test proves wiring but not a real S7-to-S8 run; the repeated eager check has unmeasured cost; eager-before-population changes refusal classification without admitting stale data (review 1).
- **Research:** Review 1 and cited probe files, `decision/inputs.py`, `apply/compose.py`, and `vlm/stage.py` were read at d3e6cef7; these are project-owned APIs, no external API claim.
- **Progress:** Added the two review probes and routing-message assertions; corrected both stage docs and recovery messages. The red-first apply test is waiting on the shared slot (session 69254); no result yet. Next: record its red failure before changing apply composition.
- **Stop:** Approximate step budget exhausted while the slot was occupied; red waiter session 69254 interrupted and exited 1. No red failure observed; F2 runtime change is not made. Baseline batch and both mutants are `not_run`; no claim of a kill. The new and changed tests are unverified. No other worker process or lock was touched.
- **Static checks:** Before the final test-format corrections, `ruff check src/curation/decision/inputs.py tests/apply/test_apply_currency_d.py tests/flags/test_s5_stage.py tests/vlm/test_vlmfitext.py`: `All checks passed!`; `ruff format --check` reported `2 files would be reformatted, 2 files already formatted` (the indicated formatting was then applied; final check not run). Mypy on those four files: `Success: no issues found in 4 source files`. These checks precede final test-only formatting and do not establish final-byte acceptance.
- **Configuration audit:** No key or profile change. Routing recovery text is protocol-bound; the only runtime change is its message, with tests added but not run. The pending apply refusal would handle existing `DedupSettings` validation for `dedup.candidate_search.k`; its non-default/refusal tests and complete audit are pending the requested batch. No new runtime numeric or deployment literal.
- **not_run:** Red test, batch, digest pins, mutants, final Ruff/format/mypy, configs sweep (no profile change), profile importers and key-effect suite (no key), GPU, paid calls and apply execute. `test_evidence_hash_scopes` and `test_json_depth` do not exist. Scratch `.tmp/T-R031GAP-fix` remains (including a mypy cache); no recursive cleanup attempted under the no-recursive-scan constraint. Pre-existing `.secrets/README.md` deletion was untouched.
- **Current status:** BLOCKED on test-slot availability and step budget. **Already done:** F1 tests, F3 messages/tests, F4 docs; none verified by pytest. **Next:** run the red refusal test, add `DedupConfigError` to the apply refusal set, run the requested batch and mutants, final static checks and complete the audit. **Do not repeat:** claim the queued red test failed or the mutants were killed; do not treat preliminary static checks as final-byte evidence.

## Fix round 1 turn 2

- **Step 0 unknowns:** Slot availability and whether scratch execution reproduces the precise `DedupConfigError`; the prior tests and wording remain unverified. Questions: Will the old module reach the sentinel error? Verify in the same slot before the green batch. Will both mutants fail the committed test modules? Verify on isolated source copies.
- **Plan:** 1. Preserve old apply composition and make the scoped refusal fix (in progress). 2. One slot batch: red scratch proof, final tests and two mutants. 3. Static checks, audit and owned scratch cleanup. Finish only with recorded results or explicit blockers.
- **Configuration impact and classification:** F2 converts the existing validated `dedup.candidate_search.k` error to `ApplyRefused`; no new key, profile, default, resource or lifecycle setting. F1 protects R-031; F2-F4 are explicitly requested. Accepted limits remain those recorded in fix round 1.
- **Research:** Read turn-1 notes and `apply/compose.py`, `apply/__main__.py` at d3e6cef7 plus local edits; the command imports `build_s8_check` from that composition module. No external API claim.
- **Progress:** Saved the unchanged apply composition under task scratch and added `DedupConfigError` to the existing refusal tuple. The batch runs the red test against the saved module before the final-byte suite and two isolated mutants; next: acquire the shared slot and record results.
- **Static checks:** `ruff check` on the two runtime and three test files: `All checks passed!`; `ruff format --check` on the same files: `5 files already formatted`; mypy on those files with `MYPYPATH=src;tests/apply;tests/flags;tests/vlm`: `Success: no issues found in 5 source files`. The single slot command is waiting (session 12685).
- **Batch in progress:** Slot acquired; scratch red proof failed as expected at `src/curation/dedup/settings.py:233`, `DedupConfigError: dedup.candidate_search.k still holds the sentinel 'fit_from_bench'; set a real value`. Final-code suite passed 13% without reported failures; batch PID 92796. Mutants follow in the same slot.
- **Batch result:** One slot invocation, `python -B tools/agent-workflow/test_slot.py -- python -B .tmp/T-R031GAP-fix/batch.py`; the runner held the slot for the saved-source red test, final suite (`python -m pytest -p no:cacheprovider <selected modules> -q -rf --basetemp=.tmp/b`) and the two mutants. Red: `1 failed`, the expected `DedupConfigError` at `src/curation/dedup/settings.py:233`; final unit/mock-contract batch: `1637 passed in 1538.98s (0:25:38)`. The selection had 65 path entries including some slash-style duplicates. Extent mutant: `test_completed_reroute_with_same_chunk_count_is_readable` failed with `FitInputError` (killed); representative mutant: `test_eager_s8_refuses_representatives_from_an_older_profile` failed `DID NOT RAISE DecisionNotRun` (killed). Batch and waiter exited 0.

### Configuration audit (fix round 1 turn 2)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Apply readiness refusal for dedup settings | Existing `dedup.candidate_search.k`; `DedupSettings.from_config` | Existing builder rejects invalid values and unfitted sentinel; `DedupConfigError` now maps to `ApplyRefused` | Existing profiles unchanged | `test_check_d_passes_on_the_current_manifest` and `test_unfitted_dedup_settings_are_refused_without_traceback` passed in batch; dedicated existing numeric override `test_a_non_default_value_reaches_the_settings` was not selected this turn | configurable existing value; no new key or default |
| S7 routing recovery wording | No user value; existing routing checks unchanged | Both mismatch paths refuse | Existing profiles unchanged | `test_interrupted_reroute_rejects_old_chunks_in_fit_and_s8` and `test_s8_refuses_extent_for_an_older_current_routing` passed in batch | protocol-bound message text |

- **Cleanup blocker:** The exact owned scratch target was resolved and confirmed to be a normal directory. The requested deletion command was rejected by the `inline_interp` shell guard; per brief, no retry or reword was attempted. `.tmp/T-R031GAP-fix` remains; `.tmp/b` was left for the PM. No waiter remains (slot command exited 0).
- **not_run:** Configs sweep, profile importers and `test_config_key_effect.py` (no profile or key change); dedicated existing dedup settings override test (not in requested importer/pin set); GPU, paid calls and `apply --execute` (prohibited). `test_evidence_hash_scopes` and `test_json_depth` do not exist. No commit.
- **Current status:** TESTING; requested checks passed, but scratch cleanup is blocked by the guard and the dedicated existing override test is unrun this turn. **Already done:** F1-F4, red proof, batch, both mutants, final lint/format/mypy. **Next:** PM remove the owned scratch via an approved cleanup mechanism and decide whether to rerun the existing settings override test. **Do not repeat:** the passing batch or mutate the worktree source in place.

## Worker completion

- [x] **Changes:** Added the apply refusal conversion, preserved F1/F3/F4 changes, and documented the configuration audit.
- [x] **Checks:** Scratch red proof reproduced the specified error; 1637 tests passed, both mutants killed; Ruff, format and mypy passed as recorded above.
- [x] **Cleanup:** The slot command and batch exited 0; `.tmp/b` remains as requested. Scratch deletion was blocked by the shell guard and the directory remains.
- [x] **Remaining:** PM must remove `.tmp/T-R031GAP-fix` using an approved method; the dedicated existing settings override test was not run this turn.

## Worker completion (fix round 1)

- [x] **Changes:** Added the two reviewer probes, routing recovery wording and assertions, and S7/S8 documentation corrections. Added the F2 refusal test; the runtime refusal fix remains pending its red-first result.
- [x] **Checks:** The red test waited for the occupied slot and did not run. Batch, mutants and final-byte static checks are `not_run`; preliminary Ruff and mypy results are recorded above.
- [x] **Cleanup:** The attached waiter session exited after interruption; descendant status was not independently verified. Task scratch remains at `.tmp/T-R031GAP-fix` because recursive cleanup was not attempted.
- [x] **Remaining:** Run the red test, implement F2, execute the required batch and mutants, complete final static checks and the configuration audit, and clean owned scratch safely.

## Review 1 (Claude)

- **Unknowns (Step 0, read-only):** (1) whether S7's `routing_digest` and S8's `_read_routing()[1]` are the same value in production (read: both come from `RoutingReader` over the same router index; no test drives the real S7 writer into the real S8 reader with `check_routing=True`); (2) cost of repeated eager S5 checks (not measured); (3) whether eager-before-population ordering turns a refusal into `not_run` (read, not run).
- **Verdict: PASS with findings** (no proven P0-P2). Reviewed bytes `d3e6cef7`; nothing under `src/`, `tests/`, `docs/` edited.
- **Mutants:** implementer's 5 prepared: 5/5 killed (P1 eager flags, P2 flags hash, P3 fit routing, P4 S8 chunk routing, P5 current-routing check). Reviewer's 3: R6 survived the committed tests and was killed by my probe; R7 killed (14 failures); R8 survived the committed test and was killed by my probe. Baseline (unmutated plus 2 probes): 6 passed. One batched slot run (`.tmp/r031rv1/run_batch.py`, logs `*.log` there); scratch copies deleted.
- **Findings**
  - **P3 test gap, `src/curation/vlm/stage.py:924-933`:** mutant R6 (never rewrite an extent whose stage hash and count match) passes all of `tests/vlm/test_vlmfitext.py` (10 passed). Repro: run A (routing A, 2 chunks), then a completed run B (routing B, same count); probe `test_rv1_full_reroute_same_count_is_accepted` fails under R6 (fit and S8 would refuse a finished reroute for good). The code is correct; no test pins it. Fix: add that probe (`.tmp/r031rv1/test_rv1_probe.py`) to `test_vlmfitext.py`.
  - **P3 test gap, `src/curation/decision/inputs.py:296`:** the eager check on the representative state is untested (R8 survives `test_eager_s8_refuses_flags_from_an_older_profile`, which reads only flags). Matters for rep-only readers (`review/export.py:441`). Fix: add `.tmp/r031rv1/test_rv1_rep.py` (passes on the committed code).
  - **P3 test gap, `src/curation/cli/compose.py:939-942`:** `tests/apply/test_apply_currency_d.py:306-307` only requires `callable(eager)` and `check_routing is True`; no test runs real S7 into real S8 under `check_routing=True`, so an S7/S8 digest mismatch would show only in production. Source read: both sides use one `RoutingReader` class and the documented-equal probe identity (`probe_identity` vs `probe_identity_of`).
  - **P3 docs, `docs/stages/S7-vlm.md` (fit-runs bullet, "a set written before the extent state existed is read until a chunk is missing"):** now false; fit refuses a set with no routing-bound extent (`fit/cal_inputs.py:274`). Fix: one clause.
  - **P3 behaviour/perf, `decision/inputs.py:259-296`:** the eager check runs before the `rep_stage_hash` population check and on every `flags()`, `clusters()` and `global_digest()` call (about 8 per decide), each rebuilding S5's S4 chain and per-shard digest with no pin. A stale or foreign representative table now gives `DecisionNotRun` with the S5 message, not `DecisionPopulationError` with the per-source diagnosis (`_population_message`), under eager. Not measured; no proven impact. Accepted limit.
  - **Limit (migration):** legacy S7 sets without an extent now need `route` (stored answers reused) before fit; documented in `docs/execution.md` and `docs/implementation-notes.md`.
- **Pre-mortem:** (1) a resume that refuses valid work (extent not rewritten): code correct, test gap R6. (2) stale input still accepted: G1 flags covered (P1, P2); rep-only path untested (R8); interrupted reroute covered for fit and S8 (P3, P4). (3) hash does not move: chunk digests already bind `routing_digest`; the extent now binds it as a part; covered. (4) race with the S7 writer: the extent is rewritten before chunk 0, so a concurrent reader sees a new extent with old chunks and refuses (safe, conservative, no test). (5) Windows/Linux: the routing identity is a digest string, no path or separator enters it; not applicable.
- **Configuration audit:** no new profile key confirmed. `check_routing` and `eager` are constructor arguments; the only non-test construction is `cli/compose.py:939-942`, which passes the eager callback whenever `lazy_hooks` is None and `check_routing=True` always; pinned by `tests/apply/test_apply_currency_d.py:306-307` (weak, third P3). `ROUTING_PART` is artifact-bound.
- **Research gate:** the implementer read `VLM_VERIFIER_RULES.md` after the S7 edit (turn 3); the change touches state identity only (no request, scoring, calibration or budget) and I found no conflict.
- **not_run:** the sweep (per brief); GPU, live and paid calls; end-to-end CLI route-then-decide under eager. No Git write. No process left (batch PID 64700 exited, exit 0).
