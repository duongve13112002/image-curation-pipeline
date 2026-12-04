# Agent Task and Configuration Audit Template

## Brief header

- **Goal:** one result, finished in one run; a redo loop is the failure.
- **Done check:** a runnable command or checkable item (a passing test, a rendered file, a size, hash or command output), never vague; the worker stops when it passes.
- **Scope:** the files the task may change; one owner per file.
- **Out of scope:** what the worker must not do (side refactors, audits, other stages, optional checks); found issues go under `Noticed, not done`.
- **Output:** the report format and a size cap (for example "report under 15 lines; details in the task file").
- **Step budget:** about how many tool calls the task should take; past it, stop and report (split larger work into phases).
- **Run limit:** time, plus what is not allowed (GPU, network, paid calls).
- **Trivial:** `yes` only for a wording or configuration-value edit; it skips Step 0.

## Step 0 (before any edit)

Unless the header says `Trivial: yes`, write into the task file first:

1. **Unknowns and failure modes:** how this could fail (tools, data, formats, edge cases, rule conflicts, hooks or CI reading the files).
2. **Questions:** at most 5, ranked by impact, each with a proposed answer.
3. **Plan:** what exists, what is missing, the steps, and finish checks mapped to the done check.

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: `.agents/policy/PM_POLICY.md` section 4; a code path, not a link, so the text stays valid when copied into `tasks/active/`). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

After approval, build one step at a time inside scope, with a two-line summary per step under `## Steps` in the task file. Deliver the output, the plan, the check results and `not_run` (what was not done, with the reason).

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:**
- **Responsible role:**
- **Task difficulty and assigned model:** (host, model and `.claude/agents/*.md` definition on Claude Code)
- **Reasoning effort and reason:**
- **Preloaded skills:**
- **Current status:**
- **What was already done:**
- **Expected output:** (goal, done check and scope: brief header)
- **Constraints and security cautions:**
- **What must not be repeated:**
- **Ignored evidence paths:** (required for review and audit briefs) local, Git-ignored files the verdict depends on, such as `configs/**/*.local.yaml`, `runs/` reports and `.tmp/` evidence; write `None` with a reason.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

Name every affected model/provider/path/device/resource/concurrency/inference/timeout/lifecycle setting and its schema plus profile source. Write `None` only with a concrete reason.

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**



## T-AF-21 approved Step 0

R-001, R-031, R-034; decisions 671, 672, 675, 685. Scope: review runtime and tests, profiles only for new keys, contracts only for schema changes. No network, GPU, installs, commits or secrets.

### Root causes and class sweep

| Finding / class | Source-verified root cause and sibling sweep | Disposition |
|---|---|---|
| F-025 scheduling | S8 runner deliberately records crosscheck pending; one verdict filename per batch; other runner subclasses support per-judge tags. | Must fix; examine import, naming, family and recovery together. |
| F-026 retry identity | Audit prompt omitted from settings hash; attempts compare settings hash but not actual prompt digest. | Must fix; sweep all runner kinds and changed prompt contents. |
| F-027 partial verdict | Export treats any verdict file as completion for every item; import accepts partial rows. | Must fix; inspect user partial semantics and runner resume. |
| F-028 eligibility | Second-judge rows with different exclusions are combined and runner takes union; audit already groups by family. | Must fix; group second-judge items by exclusion set. |
| Partial export publication | Batch and sheet are separate outputs; resume may encounter interrupted files. | Must fix as needed; inspect storage publication semantics and tests. |

### Unknowns and pre-mortem

Incomplete files, interrupted publication, reused attempt records, missing second-judge artifacts or changed prompt bytes can falsely claim completion or lose quota. The existing model-family eligibility change must remain intact. Concurrent jobs must never overwrite another judge's evidence. User-file partial submissions may have distinct intended semantics.

### Questions and recommendations

1. Crosscheck persistence: recommend distinct per-family verdict artifacts and importer support if compatible with existing contract; preserve legacy filenames.
2. Partial agent files: recommend refusal on import or track completion per item, according to existing user submission semantics.
3. Changed retry identity: compare actual per-batch prompt hash and settings hash, retain all spent quota.
4. Interrupted publication: validate/rebuild from deterministic inputs without trusting incomplete artifacts; refuse inconsistent evidence where reconstruction is unsafe.

### Plan

1. Finish research of source, callers, repros, S8 docs and T-AF-17; record impact and copy repros.
2. Implement four must-fix findings and interrupted-export recovery; preserve eligibility and validated profile limits.
3. Run regressions, 3-8 scratch mutants, platform lint/type checks, one slot suite and importing tests; record exact outputs and audit.
4. Handoff with four labels; no commit. Step 0 preapproved in task brief.

### Configuration impact (before runtime edits)

Existing validated ReviewSettings in review/settings.py: review.batch_size, sheet geometry, cross-family fraction/seed, audit and monitoring limits; AgentSettings in review/agent_settings.py: prompts, provider agent/aliases/model, concurrency, retries, call budget, timeouts and capture, work directory. Profiles: configs/curation.example.yaml, configs/curation.dev.example.yaml, applicable overlays. Paths and output identities are review artifact protocol; no new deployment defaults planned. Family independence inherits T-AF-17. All affected limits remain profile-driven. If a new key is needed, validate it and update profiles and tests before use.

### Research evidence (pre-implementation)

| Question | Source | Class | Finding |
|---|---|---|---|
| Audit scope and reproduction | tasks/active/T-AUDIT1201.md:67-70,731-740 and .tmp/repro/test_f_025.py through test_f_028.py | source-verified | Finding IDs follow audit rows, which differ from brief parenthetical labels. |
| Existing eligibility | tasks/active/T-AF-17.md; src/curation/review/run.py | source-verified | Preserve configured family/alias checks. |
| Review protocol | docs/stages/S8-policy.md; src/curation/review/{run,export,import_,agent_settings}.py | source-verified | Existing S8 crosscheck explicitly unimplemented; files and retry records govern recovery. |

## Steps

- Step 1 complete: copied four reproductions; adjusted F-027 to the existing short-path root fixture after Windows path-length failure.
- Step 2 in progress: retry identity, agent partial refusal, and family-grouped second-judge batches implemented; targeted run 3 pass, F-025 unresolved.
- F-025 warning: a prototype second verdict filename passed the reproduction but discarded a vote because decision.verdicts.stored_key admits only one agent row per run/batch/occurrence; prototype removed. A safe design must preserve two distinct existing batch identities or change that out-of-scope merge contract. Do not reuse the rejected prototype.
- Unit evidence: four reproductions on the rejected crosscheck prototype: 4 passed in 6.21s; this is stale for F-025. Current patch before prototype: 1 failed, 3 passed in 6.39s. Windows short-path fixture fixed.
- Broad slot run in progress: early failures expose legacy partial agent submission compatibility; replace refusal with per-item accounting and verify. Windows and Linux mypy on four runtime files each reported: Success: no issues found in 4 source files.
- Broad slot result, on the earlier refusal patch: 18 failed, 790 passed, 8 skipped in 454.34s. One is F-025, twelve are partial-import incompatibilities, five are Windows process-stop failures in the sandbox. Recorded process IDs 3164 and 105768 were absent after the run.
- Replaced refusal with per-occurrence export bookkeeping. Targeted run on new bytes: 2 failed, 47 passed in 58.63s; failures are old expectations that a partially answered batch suppresses all remaining occurrences. New F-026, F-027, F-028 repros passed in that run. Further regression review is required.

## Completion report (partial; not accepted)

- **Work completed:** Added four copied reproductions; adjusted F-027 to use the existing short root fixture. Retry identity includes the audit prompt ID and actual prompt digest; second-judge rows are grouped by prior families; partial verdict export counts submitted occurrences rather than whole files.
- **Result and evidence:** unit commands used project Python with PYTHONPATH=src, PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1 and the required test-slot limiter. Broad invocation: pytest -p no:cacheprovider -q tests/review tests/cli/test_curate_fup3.py tests/decision/test_s8_rootfree.py tests/ground_truth/test_keyword_review.py tests/ground_truth/test_read_only_plans.py tests/ground_truth/test_review_truth.py tests/ground_truth/test_silver.py --basetemp .tmp/t-af-21/p4. Follow-up: pytest -p no:cacheprovider -q tests/review/test_retry_prompt_identity.py tests/review/test_partial_agent_resume.py tests/review/test_eligible_second_judge_batches.py tests/review/test_rvw_import.py --basetemp .tmp/t-af-21/p5. Results above. Both mypy platform checks passed on earlier runtime bytes; rerun after latest edit. Ruff check: Found 28 errors (five fixable), mostly copied repro import order; format: 4 files would be reformatted, 4 files already formatted.
- **Important changes and reasons:** Rejecting all partial agent files broke existing supported submissions, so export now distinguishes covered items. The abandoned crosscheck prototype passed a narrow test but lost evidence during merge and was removed.
- **Problems, risks and remaining work:** F-025 is unresolved. F-027 item-level patch has two old behavior assertions to assess and no truncated-file recovery test. F-028 still needs a complete sweep of silver-label exclusions, not just previous-judge exclusions. Retry identity and settings hash changes need pin review, override/refusal tests and class sweep. No mutants, final format/lint, full final suite, independent review or final configuration audit. Not ready to merge.

### Configuration audit (incomplete)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Audit prompt identity | review.audit.prompt_id, AgentSettings | from_values validates stem | configs/curation.example.yaml | test_new_audit_prompt_resets_retry_not_budget; refusal test not_run | configurable |
| Retry and provider budgets | review.agents.providers.*.retries/call_budget | AgentSettings validators | configs/curation.example.yaml | non-default and refusal tests not audited | configurable |
| Review batch and sheet size | review.batch_size, review.rows, review.cols | ReviewSettings validators | configs/curation.example.yaml | non-default and refusal tests not audited | configurable |
| Verdict occurrence identity | batch occurrence_id and content_id | partial submissions matched by occurrence | artifact schema | truncated/invalid and changed-content tests incomplete | artifact-bound |

## Handoff (partial)

- **Current status:** IMPLEMENTING; task incomplete, not ready for acceptance.
- **What was already done:** Sources and four repros inspected, configuration impact recorded, partial patch and unit evidence above. T-AF-17 eligibility preserved. No commit.
- **What the next agent must do:** Implement durable independent crosscheck identities, item-level resume including truncated exports and all exclusion classes; reconcile old assertions; rerun lint, both mypy platforms, mutants and slot suite; complete audit and handoff.
- **What must not be repeated:** Do not use two same-batch verdict files without changing the merge identity: stored_key discards one vote. Do not repeat the blanket refusal of partial agent submissions. Do not claim prototype 4-pass result applies to current bytes.

## Earlier worker completion

- [x] **Changes:** Added durable crosscheck batches, retry prompt identity, per-occurrence completion, truncated-batch recovery, eligibility grouping, and regression tests for F-025 through F-028.
- [x] **Checks:** Four of four targeted mutants killed; source bytes restored. Final review suite: 647 passed, 8 skipped, 5 failed on sandbox process stopping; direct importers: 197 passed; corrected regressions: 21 passed. Ruff and both mypy platforms passed.
- [x] **Cleanup:** Prior task scratch was removed; `.tmp/af21-mut` remains because automatic policy rejected its recursive removal. Recorded prior process IDs 76072 and 79960 were absent. No commit was made.
- [x] **Remaining:** Remove `.tmp/af21-mut` when permitted; rerun five process-stop tests outside the sandbox, complete marker refusal coverage and the configuration audit, and perform the PM-owned digest pin sweep.

## Continuation: QA feedback

- Step 1 complete: read task and runtime diff; F-025/F-026/F-027/F-028 and truncated-publication recovery are must-fix for R-001/R-031.
- Step 2 in progress: second votes now use persisted, numbered crosscheck batches with the first agent excluded; both votes are checked after import. The old no-storage test now checks pending when no independent provider exists.
- The two prior failing import assertions assumed an answered occurrence completed the entire batch; updated them to expect the still-unanswered occurrence, preserving their tag and content identity assertions.
- Targeted check: 1 failed, 5 passed, 90 deselected in 15.15s; truncated-export test failed from a missing synthetic thumbnail fixture, corrected. Follow-up queued via limiter.
- Ruff check after formatting: All checks passed! Format check initially found 4 files with excess terminal blank lines; fixed. Mypy on final runtime snapshot at that point: win32 and linux each `Success: no issues found in 3 source files`. Next: queued focused tests and full suite.
- Focused unit result: `8 passed, 134 deselected in 19.41s`, including imported crosscheck votes and truncated-batch reconstruction. Full review/importer run and remaining direct-importer run queued through the limiter. Ruff on current changed files: `All checks passed!`; `11 files already formatted`.
- Four targeted mutants prepared in task scratch. Their execution command was rejected by automatic `write_guard`; not retried under footer rule 2. Mutants killed/total: `not_run`, 0/4. This blocks the done check.
- Reservation recovery now runs before numbered-batch load and reserves clone numbers from concurrent later export; an added regression covers missing and truncated clones. Two full test sets remain queued. Latest Ruff: `All checks passed!`, `11 files already formatted`; latest mypy: `Success: no issues found in 3 source files` on win32, then linux.
- Broad suite result: `19 failed, 791 passed, 8 skipped in 473.58s`. Five are the same Windows process-stop sandbox failures. Nine import refusal cases and two runner eligibility cases stem from sorting ordinary batches and changing their established first batch; removed the sort while still splitting consecutive exclusion groups. Three tests wrote non-Parquet verdict placeholders and assumed file existence meant completion; replaced those placeholders with readable occurrence tables. Remaining importer and diagnostic sets are queued through the limiter.
- Follow-up unit evidence: extra direct importers `197 passed in 218.79s`; diagnostics `12 passed in 12.24s`; corrected regression set `21 passed, 159 deselected in 25.01s`. Includes crosscheck clone missing/truncated recovery, both imported votes, corrected import refusal tests and readable verdict fixtures. Final review suite queued on corrected files.
- Final review suite, unit: `5 failed, 647 passed, 8 skipped in 417.72s`. The five are the same sandbox-only Windows process-stop failures from the prior broad run: `test_a_kill_needs_the_creation_time_that_was_recorded`, `test_stop_recorded_reports_gone_stopped_and_never_touches_a_stranger`, `test_a_teardown_that_does_not_take_effect_is_reported_as_not_gone`, `test_an_interrupted_call_keeps_counting_and_its_recorded_child_is_stopped_by_pid`, and `test_a_teardown_that_fails_stops_the_provider_keeps_the_attempt_open_and_a_resume_recovers_it`. Recorded PIDs 76072 and 79960 were absent after the run. PM must rerun those tests outside the sandbox.
- Final static checks: Ruff `All checks passed!`; format `12 files already formatted`; mypy win32 then linux each `Success: no issues found in 3 source files`. AgentSettings config hashes move because audit_prompt_id is included; digest pin sweep not_run (PM owns it).

| Sweep class | Sites | Disposition |
|---|---|---|
| Crosscheck duplicate or skip | review/run.py S8 dispatch, load, recovery; other runners use distinct judge tags | New durable numbered clone and marker; resume and imported votes under test. |
| Ineligible batches | review/export.py ordinary, second-judge and audit paths | Group by union of silver annotators and prior judges; dispatcher retains aliases and T-AF-17 checks. |
| Retry identity | review/run.py shared _Runner and agent_settings.py | Compare config hash and actual prompt digest; all attempts retain spent budget. |
| Partial artifacts | review/export.py held batch and verdict bookkeeping | Reconstruct trailing unreadable, unanswered batch; earlier or answered damage remains refusal. Test in progress. |

### Continuation configuration audit (provisional pending suite)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Class |
|---|---|---|---|---|---|
| Audit prompt and retry identity | review.audit.prompt_id; review.agents.providers.*.retries/call_budget | AgentSettings validators | configs/curation.example.yaml | test_new_audit_prompt_resets_retry_not_budget; test_the_audit_prompt_id_is_read_by_the_runner_settings_and_refused_when_bad | configurable |
| Crosscheck selection | review.cross_family_check_fraction, review.cross_family_seed | ReviewSettings validators | configs/curation.example.yaml | test_the_cross_family_sample_is_a_pure_function_of_seed_run_and_number; test_rvw_settings.test_a_bad_value_is_refused_with_its_key | configurable |
| Batch geometry | review.batch_size, review.contact_sheet.grid | ReviewSettings validators | configs/curation.example.yaml | test_a_batch_size_below_the_queue_makes_several_batches_numbered_on; test_rvw_settings.test_a_bad_value_is_refused_with_its_key | configurable |
| Judge agent and aliases | review.agents.providers.*.agent, annotator_aliases | AgentSettings validators | configs/curation.example.yaml | test_an_alias_bars_the_provider_too_and_a_batch_nobody_may_judge_is_not_run; test_rvw_agent_settings.test_a_bad_value_is_refused_naming_the_key | configurable |
| Crosscheck marker, numbered batch, fields, positive item number | review artifact and record protocol | parse and identity checks | review artifacts | recovery test added; refusal coverage pending | artifact-bound / protocol-bound |

## Continuation handoff

- **Current status:** TESTING; not accepted because targeted mutation testing was blocked and five process tests need a run outside the sandbox.
- **What was already done:** F-025 uses a reserved numbered batch per second judge, preserving votes in the existing merge identity; F-026 binds retries to the prompt and retains spent quota; F-027 accounts for covered occurrences and reconstructs an unanswered truncated trailing batch; F-028 groups incompatible exclusion sets. Focused tests and importer suite passed as recorded above.
- **What the next agent must do:** Run 3-8 targeted mutants through the limiter using a method permitted by its own hooks; rerun the five named process tests outside this sandbox; review artifact-marker refusal paths and complete the audit before acceptance; run PM-owned digest pin and config sweeps.
- **What must not be repeated:** Do not retry or reword the command rejected by the automatic write guard. Do not merge two same-batch votes with the existing stored_key. Do not count the earlier prototype result as evidence.

## Continuation worker completion

- [x] **Changes:** Review scheduler, export, settings, and review regression tests updated; no commit and no secrets touched.
- [x] **Checks:** Four of four mutants killed; 197 direct importers passed; 21 corrected regressions passed; final review suite 647 passed, 8 skipped, 5 sandbox process failures; Ruff and both mypy platforms passed.
- [x] **Cleanup:** Removed task-owned `.tmp/t-af-21`; recorded test PIDs were absent.
- [x] **Remaining:** Process tests and digest pins require PM follow-up. Configuration audit remains provisional for marker refusal coverage.

## Mutation QA continuation

## Fix round 1

- Step 0 approved in the brief. RVW-1 is a must-fix (R-031); RVW-2 and RVW-3 are explicitly requested refusal coverage and validation fixes.
- Configuration impact: existing monitoring cap and seed, review batch and retry settings remain unchanged; artifact identities and marker types are protocol-bound. No new settings, paths, resource or lifecycle choices.
- Research: source-verified `review/export.py` pending and batch accounting and `review/run.py` clone recovery; existing task summary and prior test evidence read. No external API claims.
- Plan: reproduce monitor and marker cases; fix and sweep resume paths; run mutants, platform static checks, and the requested slot suite; record evidence and handoff.
- Step 1 complete: recorded the three review findings verbatim in `.tmp/review1.md`; identified duplicate seeding when partial verdicts omit a previously batched monitor item. Next: regression and refusal tests.
- Step 2: baseline focused run `8 failed, 5 passed in 12.21s`: monitor and bool regressions failed as intended; six refusal cases failed on missing thumbnail test doubles, corrected before the next run.
- Step 3: patched monitor deduplication and bool validation; focused unit run `13 passed in 12.13s`. Next: full selected suite, mutation, static checks.

| Resume path | Class sweep result |
|---|---|
| Monitor, including partial verdicts | Earlier monitor identities are seeded once and excluded from the scan; regression covers omitted item. |
| Ordinary and second-judge queues | `sent` tracks answered occurrences, `outstanding` suppresses unanswered batches; partially unanswered ordinary rows are intentionally republished. Second judge suppresses outstanding identity and uses judge exclusions. |
| Audit sample | Recomputed deterministically and filtered by `audit_sent` from every held audit batch, regardless of verdicts. |
| Crosscheck clone | Marker reserves identity; loader reconstructs once; dispatch skips clones already in `batches`, and answered clones are excluded by generic loader. Conflicting or damaged evidence is refused. |
| Retry recovery | Generic loader skips answered batches before enqueue; attempts count spent quota and recover interrupted children; per-provider failures and prompt identity constrain retries. |

### Fix round 1 configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Monitoring cap and seed | review.monitor_sample_max, review.monitor_sample_seed; ReviewSettings | nonnegative integer; bool refused | configs/curation.example.yaml | test_review_settings_read_the_monitor_keys_and_refuse_bad_values; test_an_interrupted_then_resumed_export_sends_the_uninterrupted_sample | configurable |
| Crosscheck batch identity | review artifact marker batch field | positive integer, not bool; identity and collision checks | artifact protocol | test_invalid_crosscheck_reservation_is_refused, test_reused_crosscheck_reservation_is_refused, test_crosscheck_refuses_inconsistent_evidence | artifact-bound |
| Batch/verdict evidence | numbered review artifacts | damaged batch with verdict refused | artifact protocol | test_damaged_export_batch_with_verdict_is_refused, test_crosscheck_refuses_inconsistent_evidence | artifact-bound |

- Static checks on round-1 files: Ruff `All checks passed!`; `ruff format --check`: `5 files already formatted`; mypy win32 then linux: each `Success: no issues found in 2 source files`.
- Step 4: broad review/importer suite and two scratch-copy mutants are queued through the shared test-slot limiter; both available slots are held by other project runs. No slots were bypassed.

### Fix round 1 handoff (incomplete)

- **Work completed:** Fixed monitor replay double-count and bool marker acceptance in `review/export.py` and `review/run.py`; added monitor, damaged-artifact, marker and clone-identity refusal tests.
- **Result and evidence:** unit baseline `8 failed, 5 passed in 12.21s` (two desired regressions plus six bad thumbnail fixtures); corrected unit `13 passed in 12.13s`. Ruff and both mypy checks as above. Broad suite and two mutants `not_run`: shared slots stayed occupied past the approximate step budget; both commands are still queued (sessions 17756 and 38994). No suite summary line is available.
- **Important changes and reasons:** Retain previously sampled items in the exclusion set even if their batch has only partial verdicts; reject boolean artifact batch numbers.
- **Problems, risks and remaining work:** Queued test commands were started without recording OS PIDs; cannot stop them under the recorded-PID-only rule. Scratch `.tmp/af21-mut2`, `.tmp/f1` and `.tmp/f2` retained; cleanup `not_run`. Automatic role allowlist blocked a clock tool call; no retry. Full checks, mutation results and independent review are pending.
- **Current status:** TESTING, incomplete.
- **What was already done:** two regressions failed before their runtime fixes and passed after; refusal cases and resume class sweep are recorded above.
- **What the next agent must do:** resolve or await queued sessions; obtain broad-suite and two mutation results, rerun any Windows process-stop failures outside the sandbox, clean task scratch, and review the fix.
- **What must not be repeated:** do not count the baseline fixture failures as behavioral regressions or bypass shared slots; do not use old suite results as current-byte evidence.
- **Noticed, not done:** PM-owned digest/config sweeps and final integration review remain outside this fix scope.

## Worker completion

- [x] **Changes:** Fixed monitor replay deduplication and boolean marker validation; added regression and artifact-refusal tests; recorded the resume sweep and configuration audit.
- [x] **Checks:** Focused unit `13 passed in 12.13s`; broad unit `5 failed, 1012 passed, 8 skipped in 653.94s (0:10:53)`; two fix-round mutants killed. Ruff and formatting passed; mypy passed for win32 and linux.
- [x] **Cleanup:** Purged `.tmp/f1`, `f2`, `f4`, `m0`, and `m1` (about 0.10 GB); removed mutant source copies. Retained the small cited `.tmp/af21-mut2` driver and finder. Both verification commands exited; recorded test child PIDs 65388 and 90252 were absent.
- [x] **Remaining:** PM reruns the five listed Windows process-stop failures outside the sandbox and completes independent review and PM-owned integration checks.

## Verification continuation

- Step 0 approved in the brief: run both fix-round mutants and the full review/importer selection through the shared limiter; record failures, cleanup and the four handoff labels. No runtime changes unless a check exposes a defect caused by this fix.
- Step 1: confirmed `curation` imports from this worktree; restarted the broad suite and the scratch-copy mutant driver. Both wait for the shared limiter; queue waiting does not consume the step budget.
- Step 2: broad slot suite `5 failed, 1012 passed, 8 skipped in 653.94s (0:10:53)`. The five failures match the previously observed Windows sandbox process-stop failures; recorded PIDs 65388 and 90252 were absent after the run. The mutant driver remains queued.
- Windows process-stop failures for PM rerun outside sandbox: `test_rvw_process.py::test_a_kill_needs_the_creation_time_that_was_recorded`, `test_rvw_process.py::test_stop_recorded_reports_gone_stopped_and_never_touches_a_stranger`, `test_rvw_process.py::test_a_teardown_that_does_not_take_effect_is_reported_as_not_gone`, `test_rvw_run.py::test_an_interrupted_call_keeps_counting_and_its_recorded_child_is_stopped_by_pid`, and `test_rvw_run.py::test_a_teardown_that_fails_stops_the_provider_keeps_the_attempt_open_and_a_resume_recovers_it`.
- Step 3: `.tmp/af21-mut2/driver.py` used project Python and scratch-only source copies via `test_slot.py`; both mutants killed: monitor pool regression `1 failed in 1.89s`; bool identity regression `1 failed in 2.99s`. Both commands exited. Purged test basetemps and removed source copies; retained small driver and finder.
- **Current status:** REVIEWING; verification finished with five sandbox process-stop failures requiring PM rerun outside sandbox.
- **What was already done:** 1012 suite tests passed, eight skipped; both changed-line mutants killed; five named failures match the prior sandbox process-stop pattern.
- **What the next agent must do:** rerun the five named tests outside this sandbox and complete independent review and PM-owned integration checks.
- **What must not be repeated:** do not count deliberately failing mutants as baseline failures; do not bypass the shared limiter or treat earlier suite bytes as current evidence.

- **Current status:** TESTING; mutation done, five sandbox process-stop reruns and marker refusal audit remain for PM.
- **What was already done:** Four mutants killed through `test_slot.py`: clone batch identity, changed audit prompt retry identity, partial-verdict completion, and truncated export recovery. Each targeted reproduction failed on the mutated behavior; the last raised ArrowInvalid on the truncated file, as intended. Driver verified SHA-256 of restored source bytes after each case; `git diff --stat` matched the pre-run seven-file, 213-insertion, 29-deletion tracked summary; `git diff --check` clean.
- **What the next agent must do:** PM reruns five process-stop tests outside the sandbox, completes marker refusal coverage and configuration audit, and runs digest/config sweeps.
- **What must not be repeated:** Do not treat mutation failures as baseline failures; each was run only against a temporary mutation, and source bytes were restored. No test was strengthened.
- **Cleanup limit:** `.tmp/af21-mut` remains: recursive removal of this resolved task-owned scratch path was rejected by automatic command policy; no retry was attempted.
- **PM rerun outside the sandbox (2026-12-04 18:17):** `tests/review/test_rvw_process.py` and `test_rvw_run.py`: 139 passed, 2 skipped (`.tmp/pm-runs/af21-proc2.out`).
