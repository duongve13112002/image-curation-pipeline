# Agent Task and Configuration Audit Template

## Fix round 2

## Worker completion

- [x] **Changes:** Implemented atomic claim and phase publication, owner-bound recovery, pre-read rollback, full S7 selection verification, and cross-host diagnostic identifiers; added regression tests.
- [x] **Checks:** Targeted batch 595 passed and 2 skipped; focused probes 48 passed; 3/3 scratch mutants killed; both mypy platforms and Ruff check and format passed.
- [x] **Cleanup:** All started commands exited; test basetemps under `.tmp/pmb/af19f2*` remain for safe PM cleanup, and the small mutant script is retained as cited evidence. No commit was made.
- [x] **Remaining:** Independent review, PM's 238-file selection and configuration sweep; live cross-host and object-store checks were not authorized.

- **Step 0 (approved):** R-011, R-013, R-030, R-031, R-032; decisions 672, 675, 685, 686. R2, R3, R5–R8 are must-fix: incomplete publication strands unread work, unbound ownership permits unsafe recovery, premature phase changes burn claims, and incremental verification exposes answers before the full selection is checked. Cross-host recovery remains an accepted fail-closed limit until T-035; diagnostics must identify the record.
- **Unknowns and failure modes:** filesystem atomicity and crash points; concurrent claim replacement; changed S7 state or content between projection and decode; object-store conditional writes. Questions: none pending. Plan: inspect all paths and record the sweep; implement atomic authenticated ownership and cohort verification; run review probes, boundary tests, scratch mutants and static checks; complete the audit and handoff. Finish only when the brief's checks pass.
- **Configuration impact:** Existing validated `fit.vlm_runs`, storage backend/root and freeze `marker_dir` remain the sole operational inputs; no new model, provider, device, resources, timeout, output or deployment value. Claim names, record fields, phases and checksum checks are protocol/safety-bound. Existing examples and override/refusal tests apply; audit each behavior after changes.
- **Research required:** delta review and probes, local/object atomic create and rename, claim lifecycle and S7 selection. Findings below are source-verified unless marked experiment; live object storage and cross-host operation are not authorized.

| Path | Current verdict before fix | Required invariant |
|---|---|---|
| Owner marker creation and cohort publication | Owner file is written in place then linked; interrupted file remains private | Publish complete owner manifest before cohort marker; validate ownership |
| Claim create, conflict read and recovery | Exclusive local open exposes partial bytes; owner/phase and key are not bound | Atomic complete exclusive create; bind claim key to owner manifest; lock and recheck before recovery |
| Claim release on refusal | Deletes acquired keys while pre-read lock held; phase becomes read too early | Release only this attempt's verified pre-read claims |
| Phase write and recovery read | Empty/partial `answer-read` still counts; identity is not verified | Atomic owner-bound phase publication immediately before decode; refuse malformed records |
| S7 projection, selection and decode | Each collection is checked immediately before its own read; checksum failure occurs after phase transition | Verify all selected chunk states and checksums before any answer decode, then decode verified bytes |
| Cross-host owner recovery | Refuses safely but message lacks identifiers | Preserve claim and report key, owner and phase path |

- **Progress:** Research and sweep recorded; next implement the publication and selection changes.
- **Progress:** Implemented synced temporary publication, owner-manifest claim membership and phase validation, pre-read rollback checks, and cohort-wide checksum buffering. First slotted batch: 162 passed, 3 failed; two reviewer mutant scripts match obsolete source text, and one existing test used the old selection representation. Updated the existing test; next add persistent regressions and rerun. The reviewer's interrupted-open probe passed because the interrupted file is now a temporary name, not the public claim.
- **Progress:** Restored the existing guard interfaces so the reviewer's mutation probes apply; added persistent forgery, interrupted-publication and cross-host diagnostics tests. The 27-path batch and three scratch mutants are running through the limiter. Both platform mypy runs passed before the last diagnostic-only edit; repeat them on final bytes.
- **Progress:** Added malformed owner-manifest refusal and the persistent later-collection regression. The final-byte full targeted batch is queued, as are the mutant and focused review batches; the earlier broad batch is still progressing. Final Ruff: `All checks passed!`; `5 files already formatted`. Final Windows mypy: `Success: no issues found in 751 source files`; Linux rerun in progress.
- **Progress:** Earlier broad batch: 577 passed, 2 skipped, 17 failed in 817.16s; 16 failures were Windows path-length rejection from reserving a suffix for an already-long claim key, and one exposed escaped Windows paths in the diagnostic. Changed the temporary name to a short independent basename and print operator paths literally. Earlier focused batch similarly had six failures from those two causes (42 passed). Scratch mutants: 3/3 killed with scratch import origin asserted; broad and focused reruns remain in progress/queued.
- **Progress:** On the revised bytes, Ruff reports `All checks passed!` and `5 files already formatted`; both `python -m mypy` and `python -m mypy --platform linux` report `Success: no issues found in 751 source files`. The broad rerun is progressing; the focused review rerun remains queued behind the shared limiter.

### Configuration audit (fix round 2; test results pending)

| Behavior | Validated configuration and example | Override and refusal / invariant evidence | Class |
|---|---|---|---|
| Collection root, backend, S7 chunk set | Existing `fit.vlm_runs` and storage validators; example profiles unchanged | Existing root alias/distinct-root, object endpoint/bucket/prefix and unsupported-backend tests; multi-collection recommit probe | Configurable |
| Freeze owner path | Existing validated freeze `marker_dir`; existing freeze fixtures | Distinct marker and occupied-marker probes, local recovery and cross-host refusal | Configurable |
| Claim identity, owner manifest and phases | Internal protocol; no profile field | Forged owner/phase probes, crash before/during/after publication and after answer-read; mutation checks pending | Protocol-bound identities; safety-bound refusal |
| S7 snapshot and checksums | Artifact states and file checksums from configured collections | Checksum refusal/retry and later-collection recommit probes; snapshot regression | Artifact-bound checksum; safety-bound refusal |
| Cross-host recovery | Accepted fail-closed limit pending T-035; no new setting | Simulated other-host refusal identifies claim, owner and phase; live cross-host not_run | Safety-bound |

No new user-selected value, material default, timeout, device, provider, model or resource budget is introduced. Local exclusive publication relies on synced temporary bytes and a same-filesystem hard link (`posix.py`, source-verified); object publication uses the existing conditional PUT (`object_store.py`, source-verified; mock contract only). Windows directory fsync is explicitly unavailable in the existing storage layer. Pending results cannot establish acceptance.

### Class sweep after implementation (verification pending)

| Operation | Writer / reader and proof | Interruption / refusal verdict |
|---|---|---|
| Owner manifest | Attempt holding its owner lock writes a synced private temporary file and links it to `marker.json` | Before link no manifest is visible; after link it contains the complete owner, phase, run and claim-key set |
| Cohort marker | Attempt links its completed manifest; recovery takes the recorded owner lock and compares the manifest | Dead pre-read owner may be released; live, read, malformed and cross-host records refuse |
| Request claim | Attempt creates complete bytes by exclusive backend publication; recovery compares the claim with the owner manifest and its canonical key membership under the owner lock | Interrupted local temporary write leaves no partial public claim; existing keys are never overwritten |
| Refusal cleanup | Only the current lock-holding attempt checks claim fields against its owner manifest and deletes matches | Changed or unverifiable claim is preserved; pre-read matching claims are released |
| Answer-read phase | Lock holder verifies the owner manifest and publishes an owner-bound complete phase file before decode | Before phase publication recovery can reclaim; after publication it refuses; malformed phase refuses |
| Projection and S7 decode | Projection reads only request columns; guarded reader compares every frozen state, checksum-reads all listed tables, rechecks all states and decodes retained verified bytes | Any pre-decode selection or checksum refusal rolls back owned unread claims; later data changes cannot alter retained bytes |
| Request identity | Confirmation loader checks request identities against all frozen collections before the first decode | A changed or mismatched state refuses; normal non-confirmation loading retains its existing path |
| Cross-host check | Recovery does not trust an unverifiable remote lock | Preserves the claim and names claim key, owner and phase path; live multi-host recovery deferred to T-035 |

### Fix round 2 completion report and handoff

- **Work completed:** `vlm_confirm.py` binds every claim to a durable owner manifest and validates phase/ownership under the owner lock, releases only matching unread claims, reports cross-host identifiers, and verifies and retains every selected S7 table before decode. `cal_inputs.py` consumes those bytes and checks request identity across the selection; `storage/posix.py` publishes exclusive claims with a synced short temporary name and hard link. Added or updated regressions in `tests/fit/test_af19_confirmation_reservation.py` and `tests/storage/test_af19_create_if_absent.py`.
- **Results (unit / local filesystem):** The 27-path targeted direct-import batch, including `.tmp/af19r/test_delta_review.py`, `.tmp/af19r/test_reservations.py`, the changed-file tests and direct imports of the three changed modules, ran through `test_slot.py` with `-q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af19f2-last`: **595 passed, 2 skipped in 879.27s**. Final focused command: `python tools/agent-workflow/test_slot.py -- python -m pytest tests/fit/test_af19_confirmation_reservation.py tests/storage/test_af19_create_if_absent.py .tmp/af19r/test_delta_review.py .tmp/af19r/test_reservations.py -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af19f2b`: **48 passed in 42.57s**. Both commands used the project interpreter named in the brief. Counts overlap.
- **Finding evidence:** R2/R6 before-claim, interrupted temporary write, complete-claim and after-read child-exit probes passed; `test_interrupted_publication_leaves_no_partial_claim` verifies the final key is absent before link. R5 forged phase and owner passed; R3/R8 recommit and later-collection-before-decode passed; R7 checksum refusal, restoration and retry passed. Cross-host simulated refusal and `test_cross_host_refusal_identifies_claim_owner_and_phase` passed. R6's original probe interrupts opening the temporary name and does not itself distinguish it from the final name; the added test checks that distinction.
- **Mutations:** `.tmp/pmb/test_af19f2_mutants.py` through the limiter with `-o pythonpath=`: **3 passed / 3 killed**, using scratch copies and asserting the scratch module origin; the review probes also exercise their own two ownership/selection mutants. The scratch mutation run preceded the final short-temp-name and diagnostic edits; those edits did not change the mutated conditions. Worktree import origin was asserted as `src/curation/__init__.py`.
- **Static:** Project-interpreter `python -m mypy` and `python -m mypy --platform linux`: each `Success: no issues found in 751 source files`. `python -m ruff check` on the five changed Python files: `All checks passed!`; `python -m ruff format --check` on them: `5 files already formatted`. Scoped `git diff --check` passed. These checks ran after the final runtime changes.
- **Audit:** The rows above are exercised by the named targeted tests and probes; existing profile override and invalid/missing-value suites remain assigned to the PM's 238-file rerun. No new operational configuration value was added. Protocol fields, claim keys, phase names and file names are protocol-bound; checksums are artifact-bound; owner verification, atomic publication and refusal are safety-bound. The finite error/status strings are protocol-bound; test data and injected failures are test-only.
- **Limits / not_run:** Live cross-host and live object-store operations, GPU, network, downloads, paid calls and apply execution were not authorized; cross-host ownership remains fail-closed until T-035. PM's 238-file selection and profile/configuration sweep are not_run per brief. Buffering the verified S7 selection uses memory proportional to its compressed table bytes. No commit or push. The owned `.tmp/pmb/af19f2*` pytest basetemps remain for PM cleanup: the cleanup tool requires protected-tree checks and these fixture trees were not verified link-free; the small cited mutant script is retained as evidence. No started command remains running.
- **Git status (scoped):** modified `src/curation/fit/cal_inputs.py`, `src/curation/fit/vlm_confirm.py`, `src/curation/storage/posix.py`; untracked `tests/fit/test_af19_confirmation_reservation.py`, `tests/storage/test_af19_create_if_absent.py`, and this task file. Other pre-existing patch files remain outside this round's edits.
- **Current status:** REVIEWING; final scoped tests pass, pending independent review and the PM's broader rerun.
- **What was already done:** R2, R3 and R5–R8 addressed; final 595/2 and focused 48 tests, 3/3 scratch mutants and both platform type checks completed.
- **What the next agent must do:** review the entire lifecycle and class sweep, run the specified PM selection and configuration suites, and safely clean the cited test basetemps.
- **What must not be repeated:** do not treat simulated host or object doubles as live evidence, reclaim a remote owner, rerun the obsolete long-path batch as proof, or treat the earlier 17-failure run as the final result.

## Type check

- Step 0 (approved): R-030, R-031; decisions 672, 685, 686. Unknowns: platform-specific mypy diagnostics and callable signatures; risk: an apparent typing fix changes runtime behavior. Questions: none pending; inspect source before choosing types.
- Plan: (1) inspect both mypy outputs and signatures; (2) fix all named files with behavior-preserving types; (3) run both mypy platforms, changed-file tests in one slot, and Ruff. Finish when all pass and report any non-annotation change.
- Configuration impact: none; this task changes typing only and introduces no operational values, profiles, or literals. Configuration audit: no affected rows; override and refusal tests are not applicable.
- Research required: mypy diagnostics and project-owned signatures; no external API behavior is being changed.
- Research evidence: initial mypy diagnostics identify four test modules and untyped fixtures, helper returns, and a method assignment. The test source uses `Path` fixtures, `pytest.MonkeyPatch`, dictionaries containing heterogeneous values, and boolean reservation results (source-verified).
- Step 1: inspected the named tests and classified all diagnostics as must-fix for the merge gate. Step 2: added types and replaced direct assignment of the test double with `monkeypatch.setattr`, which installs the same callable and restores it after the test.
- Step 3 in progress: Linux mypy reports `Success: no issues found in 751 source files`; Ruff check: `All checks passed!`; Ruff format: `4 files already formatted`. The Windows mypy run is executing and the single specified test-slot command is queued. Import origin verified as this worktree's `src/curation/__init__.py`.
- Step 3 completed: both `.venv\Scripts\python.exe -m mypy` and the same command with `--platform linux` report `Success: no issues found in 751 source files`. No type ignores were added.
- Unit: `.venv\Scripts\python.exe tools/agent-workflow/test_slot.py -- .venv\Scripts\python.exe -m pytest tests/storage/test_af19_create_if_absent.py tests/profile/test_af19_f_038.py tests/ground_truth/test_gt_scenarios.py tests/ground_truth/test_af19_keyword_filter.py -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af19m -o pythonpath=`: `21 passed in 18.83s`.
- Ruff: `python -m ruff check` on the four named test files: `All checks passed!`; `python -m ruff format --check` on the same four: `4 files already formatted` (project interpreter). No runtime files or operational settings changed; configuration audit has no applicable rows, override and refusal tests are not applicable.
- Non-annotation change: the storage test uses `monkeypatch.setattr` for the same test-double callable; restoration occurs after the local backend's test and does not change its assertions or runtime code.
- **Current status:** done; no process started by this turn remains running. **What was already done:** 22 initial mypy errors fixed, both platform checks, Ruff and 21 unit tests passed. **What the next agent must do:** run the PM's broader rerun and remove `.tmp/pmb/af19m` after checking for links. **What must not be repeated:** do not rerun the same checks on unchanged bytes.
- **not_run:** broader PM test suites and mutation testing, outside the assigned annotation-only test scope; GPU, network and paid calls prohibited. Test basetemp left for PM cleanup; no commit made.

## Worker completion

- [x] **Changes:** Typed four test modules; the storage test installs its existing callable using `monkeypatch.setattr`.
- [x] **Checks:** Both mypy platform runs passed, Ruff check and format passed, and 21 tests passed in one slot.
- [x] **Cleanup:** No owned process remains; `.tmp/pmb/af19m` remains for PM cleanup after link inspection. No commit made.
- [x] **Remaining:** PM's broader test rerun and basetemp cleanup; mutation tests not run, outside this task's scope.

## Turn 4

- Step 0 approved; decisions 675 and 678 authorize implementation. R-011, R-013, R-030, R-031, R-032. All listed failures and the reservation defect are must-fix for the assigned goal.
- Plan: regenerate schemas and measure identity changes; resolve reservation identity and isolate the two regressions; run the specified single-slot batch, scratch mutants and Ruff; record the audit and handoff. In progress: source research.
- Configuration impact: existing storage backend and configured data-root identity bind reservation ownership; no new user-configurable value is intended. Existing folder format, separator and judge minimum remain as inventoried below.
- Research: `profile/export.py` generates three schemas; `profile/config.py` hashes canonical values and stage views. `storage/layer.py` resolves local roots and object bucket/prefix; `vlm/stage.py:ask_key_of` does not include the data root. Reservation identities are therefore explicitly scoped by resolved root, or object endpoint/bucket/prefix, in addition to the request key; identical requests may occur in different roots.
- Schema generator: `python -B -m curation.profile.export --dir ../contracts/schemas --write` from `src`; only profile.v0 changed. Identity experiment removed only `input.folder_mode.folder_name_format` from each loaded profile; base and server also need the example `ground_truth.silver.families` restored to `{}` to reproduce their old pins. Old -> new full config hashes:
  - example: `64b34ad6f0e32b4b926910af50af5daf463fa2dadb8edd57865331440ef93203` -> `e4188312facd8fdc49735d544e33743b4f09824f5323025bd3e74e56ff75493b`; removing format alone gives `997ceadc95c12532a3a46cb9d30028e9ffb3470e30392462a4c079bcd8e893d0`.
  - dev: `f7cf4b066c36df426697604ff9a01a70ecf745db642706a29b418ae20c5f75e5` -> `acdbefd9da63cbb1f041ac0aa64ba3b682c719e7b98cabf4fd5fabb07d6ee029`.
  - server: `7146a752dcdccdd0577922942017e7e7427aa32a5f0f1a7aaf75a7c2c794f294` -> `66d8d3f2d3c30623904b6161d629f339f48b377e5153a0132428d69a3cfe41b2`; removing format alone gives `361f7ec4a66e86c30359796236fa616e7090604d01a6b06109de51dcfb1f0286`.
  - e2e: `ec5e6b029af05a1430f207960effe61751e0758e8f02ad28c80a5beb225fd21f` -> `2af263af31568fad334379599c83bf63da15217073cfc5492c7c462a64e8a1d0`.
  - probe-on config: `272a3a6b47438a1f9f61dfdd105323af7478218f277d6deb540b7aac7babea91` -> `f07f7284499784539133b374d2f651443d4ae92bb975bdfedfba8be74ed8203b`; aggregate stage views: `44bc019e558ef2ceb8394e06b9eb6e63c31e3b49874d63756897bd0206219595` -> `c448a9c613a52ab835468f26846192530e9738490df0ab92c41e6b06bf291a0b`. Removing the format key alone reproduces both old values.
- HEAD comparison: the requested `git worktree add` would write the shared Git metadata outside this worker's writable roots, and the worker footer prohibits Git commands that write `.git`; therefore it was not run. Read-only `git show` establishes that HEAD has the same missing-label-table exception text and the same `test_direct_confirmation_refuses_unverified_build` assertion; this is source evidence only, not a HEAD test verdict. GPU timing HEAD comparison likewise not_run.
- Progress: 33 changed Python files pass `ruff check` and `ruff format --check` (`All checks passed!`; `33 files already formatted`). The requested seven-file single-slot batch is running; next inspect its results.
- Unit batch via `test_slot.py -- python -B -m pytest` on the six named files plus `tests/fit/test_af19_confirmation_reservation.py`, `-q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af19d -o pythonpath=`: **764 passed, 1 failed in 489.00s**. GPU timing test passed; the confirmation test failed because its expected `build|provenance` did not match `held-out label table ... is missing`. The same message and assertion are present at HEAD by source inspection only. The error now says `held-out build label table`, preserving refusal and making its subject explicit. Final-byte rerun and individual patch tests pending.
- Individual patch tests through the slot: confirmation **1 passed in 0.17s**; pool timing **1 passed in 2.51s**. HEAD executions not_run for the writable-root restriction above. Final seven-file batch queued.
- Scratch mutation rerun through the slot: `.tmp/af19/test_mutants_af19.py -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af19mut -o pythonpath=`: **3 passed in 1.23s**, all three folder-fallback mutants killed; each asserts scratch import origin. No model or GPU inference was run.
- Final-byte lint: `ruff check` over all 33 changed Python files: `All checks passed!`; `ruff format --check` on the same files: `33 files already formatted`. Individual patch tests passed; the seven-file final batch is awaiting the shared test slot.
- Final-byte unit batch: `python -B tools/agent-workflow/test_slot.py -- python -B -m pytest tests/profile/test_schema_export.py tests/profile/test_t030p3_schedule_profile.py tests/profile/test_t032_fix1_identity.py tests/fit/test_probe_confirm_pins.py tests/fit/test_kwhold_confirm.py tests/gpu_pass/test_gpustart_fix1.py tests/fit/test_af19_confirmation_reservation.py -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af19final -o pythonpath=`: **766 passed in 445.50s**. This includes the two formerly failing tests and root identity tests. The full 109-file selection is reserved for the PM and was not run here.
- Scratch: the owned pin-probe script was removed; pytest basetemps under `.tmp/pmb/` remain for PM cleanup because fixture contents and link safety have not been verified. No owned process remains running. Scoped `git status --short -- configs contracts docs src tests tasks/active/T-AF-19.md` shows the patch and task file uncommitted.

## Turn 3

- Step 0 remains approved. Plan: run the prepared final-byte test batch, finish the configuration audit and handoff, and fix only failures within scope. R-011, R-013, R-030, R-031, R-032.
- Import origin: `.tmp\worktrees\af19\src\curation\__init__.py`. The prepared 109-file batch is waiting under the shared two-slot limiter.
- Per the assignment, the empty `tests/audit_repro/` directories and superseded R-013 wording are left to the PM.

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

- **Task name:** T-AF-19.
- **Responsible role:** Assigned implementation worker.
- **Task difficulty and assigned model:** Host and model not explicitly assigned.
- **Reasoning effort and reason:** Not explicitly assigned.
- **Preloaded skills:** config-audit and handoff-report.
- **Current status:** BLOCKED (HEAD comparison only; patch tests pass).
- **What was already done:** Five draft fixes, scoped tests and three scratch mutants.
- **Expected output:** Decision 675 behavior and the specified final-byte tests and audit.
- **Constraints and security cautions:** No GPU, network, secrets, commit, external calls or other workers' state.
- **What must not be repeated:** Do not weaken a check or retry the previous unbounded hung batch as an unexplained pass.
- **Ignored evidence paths:** Scratch test-selection and mutant scripts under `.tmp/af19/`; no private profiles or credentials used.

### Research required before code

Folder-mode precedence and separator; configured family mappings; storage atomic-create operations; decision-190 filtering and the recorded judge minimum. Sources and findings are in the Research evidence table.

### Configuration impact

The full pre-edit inventory appears in the approved Step 0 below. Affected fields: `input.folder_mode.folder_name_format`, `input.folder_mode.keyword_separator`, `ground_truth.silver.families`, `review.keyword_judge.min_judges`, storage backend and data root, and confirmation marker path. No model, provider, device, resource limit, timeout or inference setting changed.

## Completion report

- **Work completed:** Five decision-675 paths, regenerated profile schema, measured identity pins, data-root-scoped reservation key, explicit missing-build message and tests; full file list in scoped Git status.
- **Result and evidence:** Unit: final seven-file batch 766 passed; two patch tests individually passed; 3/3 scratch mutants killed with import-origin assertion. Ruff: `All checks passed!`; `33 files already formatted`. Generator drift check passed. Exact commands and prior 764/1 result are in Turn 4.
- **Important changes and reasons:** Reservation request identity includes the resolved data root (object endpoint, bucket and prefix), so identical request IDs in distinct roots have distinct identities; aliases of a local root share identity. Example family mappings also explain two profile pin changes. Old excluded records without provenance are refused.
- **Problems, risks and remaining work:** HEAD executions are not_run: `git worktree add` would write shared Git metadata outside the writable roots. PM must execute the two single tests on clean HEAD and rerun the full selection. Live object store, GPU jobs, paid and network work are not_run. Empty audit directories and R-013 wording remain PM-owned. Pytest basetemps remain for PM cleanup.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Folder fallback | discover.py, config.py, decision 675 | raw source | Three branches use leaf name; text and CSV paths precede fallback | source-verified |
| Reservation primitive | storage/base.py, posix.py, object_store.py | raw source | Interface exposes atomic replacement, no create-if-absent method | source-verified |
| Judge minimum | keyword_agent_labels.py | raw source | filtering currently re-resolves at one and excluded rows lack label provenance | source-verified |
| Local exclusive creation | src/curation/storage/posix.py | raw source and CPU concurrency test | `open("xb")` admits one creator on the tested local filesystem | source-verified / experiment |
| Conditional object PUT | src/curation/storage/object_store.py and test_af19_create_if_absent.py | raw source and labelled client double | The implementation sends `IfNoneMatch="*"` and maps HTTP 412 to an existing reservation; installed SDK support and live store behavior remain unverified | source-verified / experiment (mock contract) |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Folder format | input.folder_mode.folder_name_format | enum spaces/verbatim, missing refused by loader | curation.example.yaml | test_folder_fallback_format_and_precedence, test_folder_format_refuses_missing_or_unknown; loader override/refusal in test_validation.py; final batch pending | configurable |
| Keyword separator | input.folder_mode.keyword_separator | existing nonempty string | curation.example.yaml | test_fallback_folder_separator and test_gt_folder_mode_separator_override; final batch pending | configurable |
| Family mapping | ground_truth.silver.families | validated mapping; unmapped IDs warn | example and dev example | test_example_claude_aliases_share_family and existing profile family tests; final batch pending | configurable |
| Judge minimum | review.keyword_judge.min_judges and committed run record | positive integer; missing record refused | example profile | test_minimum_applies_after_family_filter, test_two_surviving_families_meet_original_minimum and test_missing_recorded_minimum_refused; final batch pending | configurable |
| Confirmation reservation | storage.backend, storage.data_root, storage.object.endpoint_url and freeze marker_dir | validated store location; request identity scoped by resolved local root or object endpoint/bucket/prefix; unsupported backend refused; exclusive create | existing profiles | test_request_reservations_are_scoped_to_resolved_data_root, test_object_reservation_identity_includes_endpoint_bucket_and_prefix, test_request_reservation_has_one_winner_across_kinds and test_local_refusal_does_not_reserve_request passed in final batch; live object store not_run | configurable |
| S4 cutoff | dedup.candidate_search.exact_below_occurrences | existing validated bound | curation.example.yaml | test_bounded_s4_exact_search_is_authorized; final batch pending | configurable |
| Format option names and underscore / space characters | folder fallback | fixed algorithm characters and validated option | profile enum | test_folder_fallback_format_and_precedence; final batch pending | protocol-bound |
| Excluded-label format version | keyword_agent_labels.v3 and excluded schema v1 | stage hash and schema contract | contracts/schemas/keyword_agent_excluded.v1.schema.json | test_the_table_schemas_are_the_contracts passed in 41-test batch; final batch pending | artifact-bound |
| Conditional PUT and request registry key | storage backend wire operation and registry key | If-None-Match and HTTP 412 | existing storage profiles | test_object_conditional_put_contract passed in 41-test batch; live object-store not_run | protocol-bound |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:** BLOCKED only on the requested clean-HEAD comparisons; final scoped patch batch passed.
- **What was already done:** Schema regenerated, pins measured, reservation scoped to root, 766 tests passed, 3/3 mutants killed and Ruff clean.
- **What the next agent must do:** Run the two single tests in a clean HEAD worktree, report their actual output, then rerun the PM's full 109-file selection; assess live object-store behavior when authorized and clean pytest basetemps safely.
- **What must not be repeated:** Do not call source inspection a HEAD test or the earlier 764/1 batch a final pass; do not weaken the post-filter minimum or split reservations by request kind.

## Worker completion

- [x] **Changes:** Five decision-675 changes, generated schema, measured pins, root-scoped reservation and tests; see the completion report for limitations.
- [x] **Checks:** Final seven-file batch 766 passed; 3/3 scratch mutants killed; Ruff `All checks passed!`, `33 files already formatted`.
- [x] **Cleanup:** Turn 2's interrupted child-process cleanup was not verified; this turn's own commands have finished. Pytest basetemps remain for PM cleanup; empty audit directories are PM-owned.
- [x] **Remaining:** Clean-HEAD comparisons and PM full selection; live object-store testing is not_run.

## Step 0 — approved

- Unknowns/failure modes: changed fallback affects stage fingerprints and existing fixtures; request IDs may overlap between cohorts; exclusive publication must survive races and local refusal; family filtering must retain valid schema provenance and enforce the configured minimum.
- Questions: none; decision 675 resolves the product choices. Object-store integration is not available in this CPU-only assignment.
- Plan: inspect paths and sibling classes; implement decision 675 with focused regressions; run required scoped suites, lint and scratch-copy mutants; document audit and handoff. R-011, R-013, R-030, R-031, R-032.
- AUD1-04 root: discover.py 581, 591, 595 all use one unsplit leaf; gold.py 193 separately scans gold using a distinct rule and needs scope/compatibility review. Text and CSV paths are separate.
- AUD1-05 root: example comment says never all pairs although search.py selects bounded exact; decision 632 permits it.
- F-038 root: base example's empty family map treats configured related Claude IDs as independent; fallback warning is required by decision 235.
- F-042 root: reserve_cohort exclusively creates a marker per build, not per request; its second exclusive creation can refuse after leaving the first marker behind. Storage reservation siblings to audit before implementation.
- F-083 root: keyword_labels_of_families accepts retained rows without recounting and resolves excluded rows with literal 1 after filtering; excluded schema does not carry label provenance. Audit related counts before implementation.

### Configuration impact (pre-edit inventory)

- New required input.folder_mode.folder_name_format, validated by profile.model and read by FolderRules; declare in configs/curation.example.yaml; overlays inherit. Values select fallback formatting only, interacting with existing keyword_separator and compare settings.
- Existing ground_truth.silver.families example mappings determine judge-family equivalence; preserve decision 235 warning for missing map entries.
- Existing review.keyword_judge.min_judges governs post-filter family counts; read from committed run metadata and refuse absent or invalid provenance rather than silently inventing it.
- Confirmation reservation identity and storage ownership affect existing project_root, marker_dir and storage backend; existing path validation and lifecycle remain in force. No model, provider, device, budget, timeout or inference changes intended.

## Steps

- Research: inspected decision 675 verbatim, five reports and primary paths; next audit storage primitives and family-count consumers.
- Bug-class audit: S3 has three raw-leaf fallbacks; the gold scanner has its own deliberately separate fallback. The confirmation code exclusively creates two local files, keyed by build and then freeze, and may strand the first. StorageBackend has atomic replace but no create-if-absent method on either backend. Keyword resolution counts before family filtering and both retained and recovered rows require re-resolution; recovered rows also lack schema provenance.
- In progress: corrected S4 comment, populated base family map, and introduced S3 fallback format and S3 hash dependency. Next add tests and complete F-042/F-083.

## Turn 2

- Plan: implement atomic reservations and provenance-preserving judge filtering; verify the existing folder/profile draft; run batched scoped tests and mutation checks; complete audit and handoff.
- Configuration impact: unchanged from the pre-edit inventory above. All five findings are must-fix because the approved task's goal depends on them.
- Research: existing storage interface supplies atomic replacement only. Keyword run records persist the original minimum, while excluded rows omit the batch/sheet and prompt identity needed for a valid recovered row. Next: implement both paths and extend the class sweep.
- Unit: first scoped batch passed 7 tests (AUD1-04, AUD1-05, F-038, folder configuration, local backend atomic create); later bytes require rerun.
- Class sweep: gold.py has a second folder fallback; aligned it and ground-truth hash. concept_review.py counts distinct families after judgment checks and has no scorer-family filter in that import. keyword_agent_labels.py had both accepted-row and excluded-row pre-filter counts; draft now checks both after filtering. gpu_pass/fetch.py's claim restore uses exclusive hard link after the existence check; scratch.py uses exclusive creation. Further complete class audit and tests remain.
- F-042 draft: projected S7 ask_key and request_kind before reading answers; only the selected kind's identities are reserved, keyed without kind so shared requests collide. Verify multi-root global identity, old cohort compatibility, atomicity and failure handling before acceptance.
- F-083 draft: excluded rows now retain sheet and prompt provenance; import format v3 forces rebuild; minimum is read from run record. Legacy excluded rows lacking provenance are refused rather than fabricated.
- Sibling sweep: context.py and review/run.py existence checks precede deletion, not reservation. gpu_pass/fetch.py restores claims with an exclusive hard link; storage/scratch.py uses exclusive claim creation. embedding_eval/aigc_materialize.py checks target existence under its process lock before replacing content-addressed output; ground_truth/voc_import.py checks before copying, not a reservation. These are source-inspection verdicts, not executed concurrency evidence.
- Label-count sweep: review_truth.py counts named distinct agent families, then drops the whole row for a scorer-family conflict (no partial recount); silver_agent_labels.py refuses the whole label set on a scorer-family clash; concept_review.py checks its family floor at import with no later scorer-family subset. Relevant existing regression suites are included in the final batch; no executed results yet.
- Reservation sibling: vlm/ledger.py creates a UUID-keyed admission first, then counts and rolls back over-budget attempts; it is a different write-then-count budget protocol, not a check-then-create request reservation. Existing test is `tests/vlm/test_vlm_ledger.py` (not_run in this task).
- Open risk: the reservation registry is under the configured storage data root; whether different confirmation data roots share the same request namespace is unresolved. No claim of cross-root protection is made.
- The gold no-text-file scenario expected-tags path also used the old unsplit folder leaf; aligned it with the configured fallback and corrected the affected docs. Added a metadata-projection test and a mock conditional-PUT contract test; neither has run yet. The label regression command is still queued, so do not start another test command.
- Prepared final scoped test selection in `.tmp/af19/final_tests.ps1` (changed-module imports, configs sweep and digest pins) and three scratch-only folder-format mutants in `.tmp/af19/test_mutants_af19.py`; all not_run until the shared slot is available. R-013's stored unsplit wording is outside the brief's task-file scope and remains a PM documentation follow-up.
- Latest scoped static checks over 24 changed Python files: Ruff `All checks passed!`; formatter `24 files already formatted`. The queued test command emitted only `test_slot: waiting for one of 1 test slots` so its completion remains pending.
- Label regression batch: `137 passed, 1 failed in 99.79s`; the failure was the excluded-label JSON contract lacking the new provenance fields. Preserved the historical v0 contract and added `contracts/schemas/keyword_agent_excluded.v1.schema.json`; its updated contract comparison is included in the 107-file final batch. These results predate that contract fix and later source changes.
- Final 107-file batch began and emitted seven failure markers in its first 1%, then produced no progress for over ten minutes. The owned session was interrupted; pytest printed no failure summary. The specific failures and whether all child processes exited remain unverified because their PIDs were not recorded. Do not report this as a pass or silently rerun the hang. Scratch mutation test command has been submitted to the limiter and is waiting.
- Scratch mutants: `python -m pytest .tmp/af19/test_mutants_af19.py -o pythonpath= -q -p no:cacheprovider --tb=short --basetemp=.tmp/b/af19` through test_slot: `3 passed in 13.21s`; each parametrized case asserts the mutant import came from scratch and that the expected behavior kills it. This is CPU unit evidence, not a final suite pass.
- Inspecting the early failure region revealed the shared `c_helpers.py` and `gt_helpers.py` fixtures omitted the new required key; added the example value. Updated the no-text-file scenario expectation and hash-effect test. A narrower regression batch is queued; the full suite remains not passed.
- Narrow regression through test_slot: `tests/concepts/test_discover.py`, folder-format and moved audit tests, reservation, judge-filter, backend primitive, and the schema-contract test: `41 passed in 34.46s`. This verifies the fixture and schema fixes in that scope; the rest of the 107-file batch and its hang remain unresolved.
- Latest static check after fixture changes: Ruff `All checks passed!`; format `27 files already formatted`. A separate profile/config-effect, ground-truth scenario and confirmation batch is queued through test_slot.
- All five audit-repro files were moved or preserved verbatim and replaced, but the empty `tests/audit_repro/` directories remain. An attempt to remove only those empty directories through the Node file-operation tool was blocked by the PreToolUse exact-role allowlist. Per the brief's no-retry rule the denied tool action was not retried.
- Storage interface sibling: the apply read-only backend now refuses the new create operation; existing apply and local/object read-only tests were extended. Those latest changes await execution.

### Decision 675, verbatim

| 675 | 2026-12-02 | Audit questions answered "as proposed" (PM list of 02/12 23:2x, items 1-23): deadline 06/12 20:00 for the 18 ungated fix tasks and one day after this answer for the 8 judgement tasks; T-AF-05/06 early start kept; frozen T-QWENPARITY/T-NDCONFIRM/T-A3A16 resume after the wave 1-2 fixes touching their files merge, then new tasks (A5, T-033, T-021P); F-063 dissent stays queued with `uncertain` (red test expectation wrong, rebuttal recorded); F-068 claim carries boot id, host and pid, recovery only on proven owner death or profile lease expiry, monotonic fencing token; F-069 S3/S4 GPU admission by `vram_budget_gb`; F-074/PF-018 operational settings stay out of the S8 hash, guarded by a serial-equality test; F-059 ties broken by smallest `relative_path`; F-083 minimum judge count after decision-190 filtering; F-042 atomic create-if-absent reservation by request id across kinds before loading answers, marker removed on local refusal; F-044 run on Linux CI; PF budgets are operation-count complexity tests plus equality tests, no wall-clock thresholds, GPU/scale timings `not_run` until the server; PF-019 reference jobs follow the S2 document (same models), code aligned, no model change; folder-name concepts get `input.folder_mode.folder_name_format` (default: `_` to space, collapse spaces, trim, case kept, split on the configured separator, no number-prefix or `-` rewriting; `verbatim` option; only the folder-name fallback; text files and CSV stay verbatim); AUD1-05 keep decision 632 and correct the profile comment; F-038 complete example family mappings, keep the documented warning fallback; UQ-01 strict sampled-first-token rule, non-letter goes to the structured-answer path; UQ-02 cancel checked during retry backoff; UQ-04 revalidate right before `write_overlay`; UQ-05/UQ-08 `not_run` until the Gate 3 server; UQ-06 no action, historic numbers stay reported; UQ-07 PM compiles the final A-list acceptance table, user marks cancelled items; UQ-09 load models from a staged directory holding only the hashed files. Items 24-25 (agy) NOT accepted: the user doubts that agy 1.5.22 itself causes the containment gap (the measurement came from the peer PM's setup, not ours); clarification pending | user 02/12 23:3x "Theo đề xuất trừ cái agy nha tui thấy sao phá dc cá này là do bạn ý chứ có phải lỗ do antgravty đâu ta" | applied: pending |

### Original F-042 reproduction, verbatim

```python
"""F-042, R-004: independent request kinds must not collide and refused reservations leave no marker."""
from dataclasses import replace
from pathlib import Path

import pytest

from curation.fit.vlm_confirm import ConfirmRefused, Freeze, reserve_cohort


def freeze(root: Path) -> Freeze:
    return Freeze(root / "artifact", "sha256:" + "a" * 64, "keyword", 0.9, 0.99,
                  "point_estimate", 1, root / "markers", (), "wilson", 0.95,
                  "sha256:" + "b" * 64, root / "labels", "sha256:" + "c" * 64,
                  root, (), (root / "exclusions", (), ""), (), root / "calx", 1,
                  "sha256:" + "d" * 64, "sha256:" + "e" * 64)


def test_request_kinds_have_independent_cohorts(tmp_path):
    first = freeze(tmp_path)
    reserve_cohort(first, "run-1", ["item"])
    reserve_cohort(replace(first, request_kind="own", marker_dir=tmp_path / "own"), "run-2", ["item"])


def test_local_refusal_does_not_burn_global_marker(tmp_path):
    f = freeze(tmp_path)
    f.marker_dir.mkdir()
    (f.marker_dir / "cohort-reservation.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ConfirmRefused):
        reserve_cohort(f, "run", ["item"])
    assert not (tmp_path / ".kwhold-confirm-reservations" / ("b" * 64 + ".json")).exists()
```

### Original F-083 reproduction, verbatim

```python
"""F-083 / R-030: recovered keyword labels must be writable using the label schema."""
import pyarrow as pa
import pyarrow.parquet as pq
from curation.ground_truth.keyword_agent_labels import KEYWORD_LABELS_SCHEMA, KeywordLabels, keyword_labels_of_families


def test_recovered_label_is_writable(tmp_path):
    row = {'source_id': 's', 'relative_path': 'a.png', 'content_id': 'sha256:a',
           'split': 'dev', 'keyword_index': 0, 'keyword': 'cat', 'reason': 'judges_disagree',
           'keyword_run_id': 'run', 'answers': [
               {'agent': 'one', 'model': 'a', 'family': 'a', 'value': 'visible'},
               {'agent': 'two', 'model': 'b', 'family': 'b', 'value': 'not_visible'}]}
    labels = KeywordLabels('run', [], [row], {})
    recovered = keyword_labels_of_families(labels, {'a'}, {})
    assert len(recovered) == 1
    table = pa.Table.from_pylist(recovered, schema=KEYWORD_LABELS_SCHEMA)
    pq.write_table(table, tmp_path / 'labels.parquet')
```

F-042's first assertion permits overlapping request identities across kinds, contrary to decision 675. F-083's synthetic record lacks the recorded minimum and mandatory provenance; the replacement must test valid provenance and the post-filter minimum without fabricating those fields.

## Fix round 1

### Step 0 (approved in assignment)

- Requirements: R-011, R-013, R-030, R-031, R-032. All four P2 findings are must-fix: they block the stated goal or correct resume/provenance.
- Root causes: reservation uses the caller root, lacks recoverable owner and phase, and reselects S7 chunks; folder formatting can erase every keyword.
- Unknowns: safe owner-death detection and atomic claim transitions across local and object storage; state selection and table guards; recording folder fallback in each consumer. Questions: none; the assignment fixes the desired semantics.
- Plan: (1) trace all claims and S7 reads and implement source-root ownership, safe recovery and bound selection; (2) restore nonempty folder fallback and reason; (3) run scoped tests, scratch mutants and lint; (4) report the audit and residual gaps. Finish only with the assignment's checks.

| Sweep | Source-verified starting point | Required handling |
|---|---|---|
| Marker and request claims | `reserve_cohort` writes a local marker and caller-backend claims, without ownership or rollback | Source backend, owner and phase; recover only provably dead pre-read claims; rollback own claims on refusal. |
| S7 selection and answers | `confirmation_request_ids` selects `_run_chunks`; `_vlm_calls` independently selects again | Bind selection and guard answer reads against changed states/files. |
| Keyword paths | `folder_keywords` is shared by discovery, gold and no-text scenario; discovery records problems | Preserve original leaf when formatting/splitting empties it, with a reason in each applicable result. |

### Configuration impact (fix round 1)

Existing storage backend/root and `fit.vlm_runs` select the collection namespace; `Freeze.marker_dir` selects the local cohort marker. Folder formatting and separator are existing validated `input.folder_mode` values in the example profiles. No new model, provider, device, resource, timeout or deployment setting is planned. Ownership/phase and fallback reasons are internal protocol metadata, not user choices. Existing audit rows remain applicable and require update after implementation.

### Research evidence (fix round 1)

| Question | Source | Finding | Class |
|---|---|---|---|
| Four defects and passing probes | `.tmp/af19r/T-AF-19-review.md`, `.tmp/af19r/test_reservations.py` | Four P2 reproductions and local race, root and alias probes. | experiment |
| Claim creation and release | `src/curation/fit/vlm_confirm.py`, `src/curation/storage/{posix,object_store}.py` | Conditional creation exists; ordinary delete has no owner guard. | source-verified |
| S7 selection | `src/curation/fit/cal_inputs.py`, `src/curation/concepts/inputs.py` | Selection is repeated and table reads use the selected state. | source-verified |
| Folder fallback consumers | `src/curation/ground_truth/{keywords,gold,scenarios}.py`, `src/curation/concepts/discover.py` | Shared formatter is used in all three paths. | source-verified |

- Step 1: swept local and object claim operations and both S7 readers. Existing backend deletion is unconditional, so deleting a possibly replaced claim during crash recovery would violate read-once; preserve safety while fixing the independently safe in-process refusal leak.
- Next: exercise refusal and the existing reservation probes; report crash recovery and cross-root/snapshot work separately unless completed.
- Step 2: paired projected request keys with their source backends, kept alternate stores open through reservation, and roll back claims acquired by a refused contender. Added a local refusal regression and updated scoring doubles for source attribution.
- Next: run the slotted confirmation tests and reviewer source-root probe, then document results and the remaining crash and snapshot hazards.

### Configuration audit (fix round 1, incomplete)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal evidence | Class / status |
|---|---|---|---|---|---|
| Collection storage root and backend | `fit.vlm_runs` and existing storage settings | Existing validators; source root identity uses resolved path or endpoint/bucket/prefix | Existing example profiles | Alias/root tests and source-root regression passed | Configurable; crash-safe lifecycle remains incomplete |
| Freeze marker path | Freeze `marker_dir` | Existing freeze validation | Existing freeze fixture | Existing marker refusal tests passed | Configurable; crash recovery remains defective |
| Claim key and unread conflict rollback | Internal registry protocol | Exclusive creation; only claims created by the contender are deleted on a conflict | Not applicable | New contender rollback regression passed | Protocol-bound; owner/phase and crash paths incomplete |
| S7 selection | Existing `fit.vlm_runs` | Existing extent validation | Existing example profiles | Recommit refusal not implemented | Defect AF19-R3 |
| Folder format and separator | `input.folder_mode.folder_name_format`, `input.folder_mode.keyword_separator` | Existing profile validation | Existing example profiles | Empty-formatted fallback not implemented | Configurable; defect AF19-R4 |

No new user configuration key was added. The audit is incomplete and cannot support acceptance while AF19-R2 through R4 remain open.

### Fix round 1 completion report (partial)

- **Work completed:** `src/curation/fit/vlm_confirm.py` pairs projected IDs with the collection backend and keeps alternate stores alive through reservation; a conflict rolls back the contender's acquired unread claims. `tests/fit/test_af19_confirmation_reservation.py` adds source-root and rollback regressions; `tests/fit/test_kwhold_confirm.py` updates its labelled doubles.
- **Result and evidence (unit and local filesystem):** `.venv\Scripts\python.exe -B tools/agent-workflow/test_slot.py -- .venv\Scripts\python.exe -m pytest tests/fit/test_af19_confirmation_reservation.py tests/fit/test_kwhold_confirm.py tests/fit/test_probe_confirm_pins.py .tmp/af19r/test_reservations.py::test_conflict_does_not_burn_earlier_unread_claim .tmp/af19r/test_reservations.py::test_single_request_race .tmp/af19r/test_reservations.py::test_two_roots_and_path_aliases -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af19f -o pythonpath=`: **133 passed in 6.86s**. Import origin was `.tmp\worktrees\af19\src\curation\__init__.py`.
- Reviewer probe: `.venv\Scripts\python.exe -B tools/agent-workflow/test_slot.py -- .venv\Scripts\python.exe -m pytest .tmp/af19r/test_reservations.py::test_confirmation_reserves_at_collection_root -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af19f-review -o pythonpath=`: **1 passed in 2.35s**. Both slotted commands exited.
- **Lint:** `python -m ruff check` on the three changed Python files: `All checks passed!`; `python -m ruff format --check` on the same files: `3 files already formatted`. `git diff --check` for the tracked changed Python files passed.
- **Problems and risks:** AF19-R2 remains open for crash recovery and phase records. AF19-R3 and AF19-R4 are unchanged. Storage's unconditional delete and lack of a cross-host owner-liveness primitive mean a naive crash recovery can release a claim owned by a live or answer-reading contender. The changes are not ready for acceptance.
- **not_run:** scratch mutants (0/0; implementation incomplete), crash and recommit probes on these bytes, R4 tests, PM's 238-file selection, full suite, live object store, GPU, network, paid calls and apply execution. No commit or push.
- **Scratch:** pytest basetemps remain at `.tmp/pmb/af19f` and `.tmp/pmb/af19f-review`; cleanup was not attempted. Git status for the scoped paths: modified `src/curation/fit/vlm_confirm.py` and `tests/fit/test_kwhold_confirm.py`; untracked `tests/fit/test_af19_confirmation_reservation.py` and this task file.

### Fix round 1 handoff

- **Current status:** IMPLEMENTING; merge blocked by AF19-R2, R3 and R4.
- **What was already done:** source-root binding and conflict rollback implemented; 133 scoped tests and the original two-profile probe passed; audit and Step 0 recorded.
- **What the next agent must do:** complete owned durable phase records and safe crash recovery; bind answer reads to the verified immutable S7 selection; implement and record nonempty folder fallback in discovery, gold and no-text scenario; run the remaining assigned tests and scratch mutants.
- **What must not be repeated:** do not treat a pre-read crash as an answer-read claim, delete another owner's claim, or use the earlier PM selection as proof for the changed bytes.

## Worker completion

- [x] **Changes:** Source-root claims, local owner/phase recovery, guarded S7 selection and checksum reads, nonempty folder fallback with reasons, and ground-truth artifact version `gt-2`.
- [x] **Checks:** Broad final batch 871 passed, 1 skipped; delta 252 passed. Three of three scratch mutants killed. Ruff: `All checks passed!`; format: `12 files already formatted`. See QA continuation for the earlier seven failures and their independent-oracle correction.
- [x] **Cleanup:** All started commands exited. Removed `.tmp/pmb/af19f`, `af19f-review`, and `af19h-pre`; retained `af19h`, `af19h-final`, and `af19h-delta` because each contains a test-created link or junction. The small cited mutant and cleanup scripts remain in `.tmp/pmb/`.
- [x] **Remaining:** R2 remains incomplete for automatic recovery on another host or an inaccessible marker filesystem, and an unguarded arbitrary callback is conservatively marked answer-read before invocation. No merge until these limitations are resolved or explicitly accepted; PM's 238-file selection and independent review remain.

### QA feedback continuation

- Approved Step 0 continues: R2, R3 and R4 remain must-fix. In progress: protect the selected S7 states and implement the shared empty-folder fallback; next: ownership and phase recovery, then scoped verification and audit.
- Research: `Storage.open_listed` uses unchecked range reads in direct mode; binding only state objects is insufficient if a table changes. The folder helper feeds discovery, gold and the no-text scenario; all three need the same fallback reason.
- Step 3: added a confirmation-only S7 selection guard and checksum-verified table reads, plus a shared empty-folder fallback with reasons in discovery, gold and the no-text report. Preliminary slotted batch: 138 passed, including the recommit and source-root probes.
- Next: investigate an owner lock and durable read-phase record for crash recovery, then run the final scoped tests and audit.
- Step 4: added per-attempt owner records protected by the existing cross-platform OS lock, atomically published cohort markers, and a durable answer-read record before loading answers. A dead pre-read owner can be reclaimed only after locking and rechecking its record; live and answer-read owners are refused.
- Next: inspect the slotted crash/race/snapshot/folder and mutation results, fix any failure, and complete the configuration audit. Recovery refuses owners that cannot be checked on this host; the existing journal lock documents that the filesystem must honor OS locks.
- Step 5: broad slotted batch returned 856 passed, 1 skipped, 7 failed in 228.89s. All seven failures were the older synthetic oracle expecting `Ca_phê` instead of the approved spaces-format `Ca phê`; updated that independent oracle. The run also exposed generator-lock shutdown warnings; owner locks are now released via `atexit`.
- Next: rerun affected tests on final bytes, including explicit before/after-crash recovery with a second marker, the all-separator `++` case, and scratch mutants. Assess the conservative answer-read boundary and prior committed artifact identity.
- Step 6: the broad rerun passed 871 tests, skipped 1, including three killed scratch keyword mutants, the reviewer probes and the updated oracle. Added a child-process exit after the durable answer-read phase; its delta batch is queued.
- Resume sweep: S3 binds its discovered keyword digest in `concepts/run.py`; the ground-truth builder resumed by raw gold fingerprint plus stage hash, so `FORMAT_VERSION` is now `gt-2` and a regression checks invalidation of `gt-1`.

### Configuration audit (QA continuation)

| Operational value or behavior | Configuration and validation | Example | Override / refusal or invariant test | Class |
|---|---|---|---|---|
| Collection root, backend, chunk set | Existing `fit.vlm_runs` and storage validators | Existing curation examples | Reviewer source-root, distinct-root, alias and missing-provenance probes; unchanged configuration tests | Configurable |
| Owner storage | Existing validated freeze `marker_dir`; owner records live in `.owners` below it | Existing freeze fixture | Conflict, before/after-claim crash, guarded pre-read failure, and after-read tests | Configurable path; owner path name and phase are protocol-bound |
| Recovery ownership | Owner UUID and OS lock; recovery refuses a different host or unverifiable record | Not a user setting | Local child-process crash/recovery and second-marker tests | Safety-bound; cross-host recovery remains an open limitation |
| Snapshot and listed-file checksum | Existing S7 chunk selection and recorded state checksums | Existing collection fixtures | Recommit probe and checksum-before-decode regression | Artifact-bound checksum; safety-bound refusal |
| Folder format and separator | Existing `input.folder_mode.folder_name_format` and `keyword_separator`, enum/nonempty validation | Base and dev example profiles | `test_folder_fallback_format_and_precedence`, `test_folder_format_refuses_missing_or_unknown`, `test_fallback_folder_separator` | Configurable |
| Empty folder fallback and reason | Shared helper, discovery, gold and no-text scenario | Not a user setting | `test_empty_formatted_folder_falls_back_in_discovery_and_gold`, `test_no_text_scenario_records_empty_folder_fallback`; three scratch mutants | Protocol-bound reason and normalization characters |
| Ground-truth builder version | `FORMAT_VERSION` | Not a user setting | `test_folder_fallback_invalidates_previous_ground_truth_build` | Artifact-bound `gt-2`; forces prior ground-truth stages to recompute |

No new user-controlled configuration key, profile default or deployment choice was added. Configuration audit remains incomplete for acceptance because recovery of an owner on an inaccessible or different host is not implemented.

### QA continuation results and handoff

- **Evidence:** Broad local/unit batch used the assigned `test_slot.py` wrapper with the 34 scoped concept, fit, ground-truth, decision, flag and VLM test files, `.tmp/af19r/test_reservations.py` and `.tmp/pmb/test_af19_mutants.py`, `--basetemp=.tmp/pmb/af19h-final -o pythonpath=`: **871 passed, 1 skipped in 244.99s**. The final delta command was `.venv\Scripts\python.exe -B tools/agent-workflow/test_slot.py -- .venv\Scripts\python.exe -m pytest tests/fit/test_af19_confirmation_reservation.py tests/ground_truth/test_gt_config.py tests/ground_truth/test_gt_defects.py tests/ground_truth/test_gt_number_range.py tests/profile/test_t_candext_profile.py .tmp/af19r/test_reservations.py .tmp/pmb/test_af19_mutants.py -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af19h-delta -o pythonpath=`: **252 passed in 123.30s**. Counts overlap; they are not distinct tests.
- Broad command: `.venv\Scripts\python.exe -B tools/agent-workflow/test_slot.py -- .venv\Scripts\python.exe -m pytest tests/concepts/test_af19_aud1_04.py tests/concepts/test_discover.py tests/concepts/test_folder_name_format_af19.py tests/concepts/test_info_tree.py tests/concepts/test_reference_discovery.py tests/concepts/test_refsel.py tests/concepts/test_s3_keyword_sources.py tests/concepts/test_source_roots_runtime.py tests/decision/test_s8_policy.py tests/decision/test_s8_property.py tests/fit/test_af19_confirmation_reservation.py tests/fit/test_fit_calibration_only.py tests/fit/test_fit_cal_fits.py tests/fit/test_fit_cv.py tests/fit/test_fit_keyword_labels.py tests/fit/test_fit_vlm_runs.py tests/fit/test_kwhold_confirm.py tests/fit/test_kwrefit_exclusions.py tests/fit/test_labelfix_verdicts.py tests/fit/test_production_ingestion_cli.py tests/flags/test_s5_filters.py tests/ground_truth/test_gold_labels_sidecar.py tests/ground_truth/test_gold_references.py tests/ground_truth/test_gt_refimg.py tests/ground_truth/test_gt_safety.py tests/ground_truth/test_gt_units.py tests/ground_truth/test_user_verdicts.py tests/ground_truth/test_vlm_label_exclusions.py tests/ground_truth/test_voc_import.py tests/ground_truth/test_gt_scenarios.py tests/vlm/test_t032_d1_bind.py tests/vlm/test_vlmcal_fix1.py tests/vlm/test_vlmcal_fix2.py tests/vlm/test_vlmfitext.py .tmp/af19r/test_reservations.py .tmp/pmb/test_af19_mutants.py -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af19h-final -o pythonpath=`.
- **Mutants:** 3/3 killed on scratch-only copies of `ground_truth/keywords.py`; each mutant module asserts its scratch import origin, and the original module origin is asserted. None of these tests represents a live model or service.
- **Lint:** `ruff check` on the 12 changed Python files: `All checks passed!`; `ruff format --check`: `12 files already formatted`; scoped `git diff --check` exit 0. Import origin: this worktree's `src/curation/__init__.py`.
- **Limits:** A record from another host is deliberately refused: an absent local lock does not prove a remote owner died. Cross-host recovery needs a shared owner-lock authority or a fenced lease protocol; neither is supplied by the current backend API. The public unguarded callable is marked answer-read before invocation, since it can read outside the guarded S7 reader; the production guarded loader releases claims on a pre-read refusal and recovers them on a pre-read process exit. OS locks require a filesystem that honors them, as documented in `src/curation/apply/lock.py`.
- **not_run:** PM's 238-file selection, full suite, live object store, cross-host failover, GPU, network, paid calls and apply execution. No commit or push. No separate review was performed by this worker.
- **Current status:** IMPLEMENTING; R2 is not fully closed across hosts, so merge remains blocked.
- **What was already done:** R1 source-root claims, R3 snapshot selection and checksum protection, R4 folder fallback and reasons; local R2 crash/refusal/after-read recovery tests, 871+252 overlapping passing tests and 3/3 mutants.
- **What the next agent must do:** design and test fenced recovery across hosts and inaccessible owner-marker filesystems; decide the unguarded callable's supported contract without permitting pre-read claims to be falsely reclaimed after an answer was read; complete the audit, review, and PM selection.
- **What must not be repeated:** do not reclaim using an absent or uncheckable remote lock; do not treat a report of local recovery as evidence of cross-host failover; do not rerun the unchanged broad checks unless the delta warrants it.


