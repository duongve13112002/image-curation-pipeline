# Agent Task and Configuration Audit Template

## Fix round 2

- Step 0 (approved): R-030/R-031; N1/N2/N3 and F-B are must-fix documentation or test findings under decision 672. No protocol change or user question. Risks: overclaiming cross-version coverage, a vacuous listing assertion, and importing the wrong mutant module.
- Plan: inspect citations and changed assertions; repair evidence and listing content; run scratch mutants and storage tests through the slot; report the audit and limits. Configuration impact: none; only tests and documentation change.
- Step 1: delta review found scratch-only mixed-version citations and an empty object fixture. Replaced the citations with precise repository-test coverage and documented copied identity; added a non-empty object listing assertion. Next: sweep audit rows and changed assertions.
- Step 2: audited the six configuration rows and added the boundary and evidence limits below. Storage tests are running through the shared slot; two scratch-only listing mutants are prepared.
- Step 3: `tests/storage` passed 777, skipped 4 in 374.44 s through `test_slot.py` with `.tmp/f2/b` basetemp; first mutant is waiting for the shared slot. Ruff: `All checks passed!`; `1 file already formatted`.
- Step 4: two scratch `ReadOnlyView.list_pages` mutants killed, each with origin test passed: always empty and wrong prefix; each result 1 failed (exact `a/x.jpg` assertion), 1 passed (origin). Both used `-o pythonpath=` and the test slot sequentially.

### Fix round 2 handoff

- **Work completed:** implementation note and six audit rows corrected; sweep table above; non-empty object fixture and exact listing assertion. No runtime edit or configuration change.
- **Evidence (unit / moto double):** `<project .venv>/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- <project .venv>/Scripts/python.exe -m pytest -p no:cacheprovider -q --basetemp .tmp/f2/b tests/storage`: 777 passed, 4 skipped. Mutants: same limiter/interpreter with `-m pytest -p no:cacheprovider -o pythonpath= -q --basetemp .tmp/f2/{e,w} .tmp/f2/{empty,wrong}/test_origin.py tests/storage/test_storage_input_keys.py::test_the_object_view_refuses_escaping_keys_in_every_call[a/]`; each 1 failed, 1 passed, failure at the expected exact-key assertion. Overlay set before `src` in `PYTHONPATH`; origin test asserts the imported scratch `layer.py`. Second invocation also used `--tb=short --show-capture=no`.
- **Configuration audit:** no operational values, settings or runtime literals changed in this round; the six existing rows were reviewed and corrected above. The mixed-version and copied-identity limitations are recorded above; no claim of test coverage for interoperability is made.
- **not_run:** cross-version interoperability in this round; real object store, GPU, paid calls, network, Linux, configs sweep, digest-pin suites and unaffected profile-key tests (outside scope); prior five sandbox process-stop failures remain unresolved. No commit.
- **Current status:** REVIEWING.
- **What was already done:** Documentation and audit citations corrected; exact nonempty listing tested; two mutants killed; storage suite passed with four skips.
- **What the next agent must do:** Review the diff and accept or address the documented interoperability and process-test limits; integrate the uncommitted task changes.
- **What must not be repeated:** Do not count reviewer scratch probes as repository coverage, equate the token with authentication, rerun prior broad suites without a new reason, or claim the prior five process tests passed.

| Sweep area | Evidence checked and result |
|---|---|
| Data and scratch roots | `tests/storage/test_storage_config.py` has actual data-root and scratch-path override/refusal parameters; `test_scratch_and_data_root_must_not_contain_one_another` checks isolation. Replaced vague and untracked citations. |
| Input root | `test_an_absolute_root_is_used_exactly_as_before` checks the resolved root and bytes; `test_a_missing_root_is_refused_naming_the_profile_key` checks the error; listing test checks returned content. |
| Custody | `tests/storage/test_writer_authority.py` checks field counts, legacy gate, binding, child identity and death; `test_live_fence_lookup_uses_issuer_scratch_on_both_backends` is an admission check only, supported by the separate explicit refusal tests. Cross-version reader interoperability is not asserted by those tests. |
| Listing | `test_returned_prefixes_round_trip_for_store_and_input_view` checks exact prefix and key and invalid inputs. The empty-fixture `a/` assertion was strengthened to the exact nonempty key. |
| Read-only | The tracked storage read-only tests check refusal and no run record; they do not assert all plan callers. Removed citations to untracked tests from the audit, without claiming their scenario coverage is replaced. |
| Other new assertions | Examined tracked test diffs and new T-AF-01 tests: decoded records, gate health, error paths, process PID/status, exact prefix/key, read-only root snapshots, and close calls check their intended values. Pipe non-None checks are prerequisites; empty snapshots check mutation absence, not listing content. No other type-only or length-only added assertions found. |

- Limits: old/new v3 readers and other-scratch legacy gates fail closed; `test_claim_decode_rejects_wrong_field_count` and `test_legacy_writer_gate_is_read_in_its_original_directory` cover record shape and legacy gate, not cross-version interoperability. `test_v3_forged_gate_and_changed_identity_are_refused` checks mismatch, and `test_parent_gate_accepts_real_child_claim` checks parent identity. A canonical absolute self-reported `writer-fences` root can reference any live matching gate on the node; a claimant copying its holder PID and token is admitted. This token detects mismatches, not forgery by someone who can write both records; the data root is the trust boundary.

## Fix round 1

- Continuation: decisions 674 and 675 authorize carrying out T-AF-01; decision 672 requires every finding fixed. The scope extension explicitly includes the parent worker gate lifecycle. All review findings are must-fix for this task (R-030, R-031).
- Configuration impact before runtime edit: no deployment setting changes; `StorageSettings` retains existing data and scratch paths. Fence holder PID and random per-gate identity are internal protocol-bound fields, not configurable settings; parent fence byte, claim lifetime and cleanup remain unchanged.
- Binding design: extend v3 records with the gate holder PID and per-gate random token; every new gate stores the same identity after its fence byte. A child copies its inherited gate identity into its own claim; admission checks both, plus holder liveness. Earlier 11-field v3 records fail closed rather than being accepted without identity; v1/v2 retain their existing 5-byte gate behavior. The token binds accidental or tampered root substitution; it is not an authentication secret against an actor able to rewrite both the claim and the gate identity.
- Plan completed: implement and test gate creation, inheritance, admission and cleanup; run directory chunks and scratch-copy mutations via the shared slot; audit and report. Five review process tests remain failed in the sandbox.
- Lifecycle class sweep (source locations at start of continuation): `gpu_pass/custody.py:104-115` creates a parent-owned gate and hands its path to the worker; now writes the bound identity. `gpu_pass/worker.py:82` and `concepts/worker.py:260` forward that path; `storage/layer.py:225-235` constructs the child's authority and registers it. `storage/authority.py:247-260,277-322` creates local gates, inherits parent gates, snapshots identity and copies it into worker and operation claims; all use the same identity format. `cancel.py:598-599` sets the original fence byte, and `cancel.py:457-466` closes and removes the same gate; unchanged. `authority.py:193-235` decodes, reclaims dead issuers, and checks admission; `authority.py:164-189` is the only consumer of `fence_root` and now checks the identity and holder liveness. `authority.py:262-275` closes and unlinks owned gates only; unchanged. Recovery still keys reclamation on the claiming PID; dead holder with live child is unhealthy and fails closed.
- First focused run: 24 passed, 1 failed. The child test compared the Windows venv launcher PID with the interpreter PID; its assertion failed and the temporary mapped gate could not be removed until the owned child exited. The recorded child PID 12104 was subsequently verified absent. The test now reads the child's own PID and closes its stdin before waiting. Full storage chunk in progress.
- Storage chunk result: `tests/storage` 777 passed, 4 skipped in 382.97 s through the test slot; includes the real parent/child claim, foreign gate, modified token, holder death and legacy tests. Scratch-copy mutants started; each run includes an assertion of the imported module's exact path.
- Mutants, unit (scratch authority module; imported origin asserted in every run): 5/5 killed: field count -> `test_claim_decode_rejects_wrong_field_count` (all v1/v2/v3 cases), canonical path -> `test_noncanonical_v3_root_is_unhealthy`, holder and token equality -> `test_v3_forged_gate_and_changed_identity_are_refused`, holder liveness -> `test_v3_gate_holder_death_is_unhealthy`. First five attempts were invalid because pytest imported the worktree module; the explicit origin tests detected that, so none was counted. Valid reruns put the overlay first in both pytest's pythonpath and the child environment; logs are in `.tmp/af01fix/mutants/*/result.txt`.
- Test chunks started sequentially via the shared slot for ground_truth, embedding_eval, fit, gpu_pass, concepts, cli, review, vlm and the profile key-effect file. Lint: `All checks passed!`; format: `3 files already formatted` for authority, custody and authority tests. `git diff --check` on those files and implementation notes: no output.
- Ground-truth chunk: 812 passed, 3 skipped, 4 failed due to Windows 259-character path limits in the long pytest base directory; the four affected tests require a shorter project-local base. Embedding-evaluation chunk: 193 passed, 1 skipped. Remaining chunks continue sequentially.
- Fit chunk: 1563 passed, 1 skipped in 473.88 s; GPU-pass CPU tests are next. No GPU or model run was authorized or started.
- GPU-pass CPU chunk: 1013 passed, 19 skipped, 7 warnings in 724.66 s; warnings include PyTorch JIT deprecations. Real-model and GPU-smoke tests remain opt-in and were not run.
- Concepts chunk: 597 passed, 5 failed in 2556.97 s; all five failures report the Windows 259-character path limit under the long test base. Retry those five with a shorter base; the queue continues with CLI, review, VLM and profile.
- CLI chunk: 267 passed, 1 skipped, 1 warning. Review chunk: 620 passed, 8 skipped, 5 failed in 390.78 s; failures are process-stop and recovery tests reporting a stop timeout or child still running, consistent with the sandbox `taskkill` denial documented in the brief. Full trace: `.tmp/af01fix/chunks/review.log`. No product workaround or denial retry.
- VLM chunk: 983 passed, 1 skipped in 614.79 s. The two child PIDs explicitly named by the review failure trace (86044, 54516) were later confirmed absent; no process was stopped by hand. Profile key-effect test remains queued.
- Profile key-effect test: 27 passed in 138.80 s. Ground-truth short-base retry requested through the slot; concepts and strengthened holder-death retries follow.
- Ground-truth path-limit retry: all 4 previously failed cases passed with `.tmp/af01fix/g2` as base temp. Concepts short-base retry is queued.
- Concepts path-limit retry: all 5 previously failed cases passed with `.tmp/af01fix/c2` as base temp in 89.53 s. Strengthened `test_v3_gate_holder_death_is_unhealthy`: 1 passed. Final Ruff output: `All checks passed!`; `9 files already formatted`. Final scoped `git diff --check`: no output.
- The holder-death test writes a child-PID claim and checks admission refusal, with process death represented by a labelled `_gone` double; the strengthened test passed in the focused rerun.
- Plan-only sweep: keyword-export, keyword-judge, silver, silver-judge, pair-export and pair-judge now complete on a real read-only store; `test_read_only_plans.py` passed 12 tests, including pair-export with a labelled row-validation double. Calibration, export-arm and AIGC read-only paths have no plan-only branch. Other pre/post mutant outcomes for the plan and legacy gate branches were not run.
- Cleanup removed 1,216,872,733 bytes of owned scratch; links were removed as entries without traversal, and no protected entry was removed. Small cited logs remain. No commit was made.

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

Existing storage.data_root and storage.scratch.path are validated by StorageSettings and sourced from the existing profiles via curation.profile.approval. No new profile key or deployment default is intended. The storage open mode and internal custody record format change; their effects and retained literals will be audited below.

## Completion report

- **Work completed:** Added holder PID and per-gate token to the v3 custody protocol and parent worker gate; retained parent-controlled fencing. Completed the requested plan, validator, compatibility, CLI and listing changes.
- **Result and evidence (unit):** storage 777 passed/4 skipped; ground truth 812 passed/3 skipped plus 4 path-limit failures, all 4 passed on short-base retry; embedding evaluation 193/1; fit 1563/1; GPU-pass CPU 1013/19; concepts 597 passed plus 5 path-limit failures, all 5 passed on short-base retry; CLI 267/1; review 620 passed/8 skipped/5 failed; VLM 983/1; profile key-effect 27 passed. Strengthened holder-death test: 1 passed. Five scratch mutants killed, with the imported module's origin asserted. Commands use `test_slot.py -- <venv python> -m pytest -p no:cacheprovider -q -o faulthandler_timeout=600 --basetemp <task scratch> <directory or named cases>`; full directory logs are in `.tmp/af01fix/chunks/`, mutant logs in `.tmp/af01fix/mutants/`.
- **Important changes and reasons:** Extended v3 claims and gates record the gate holder and token, allowing a child claimant to use the parent's fence without equating their PIDs. Older v3 readers and records refuse each other; v1/v2 retain previous fail-closed behavior. The token is not an authentication secret against an actor who can rewrite both records.
- **Problems, risks and remaining work:** Five review process tests failed with stop timeout or still-running children under the sandbox; the brief identifies the `taskkill` denial and disallows a product workaround. Two named child PIDs were later absent. Delta review and an authorized outside-sandbox rerun of these five tests remain. Original long-base failures are retained above and were resolved by targeted shorter-base retries.
- **not_run:** Real object store, Linux, GPU, real models, paid calls and network; configs sweep and digest-pin suites were not triggered because no profile key or hashed record changed. Some individual pre/post class-sweep mutants were not run. Ruff: `All checks passed!`; `9 files already formatted`; scoped `git diff --check`: no output. Owned scratch cleanup reclaimed 1,216,872,733 bytes; small cited logs remain.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Custody and prefix implementation | src/curation/storage/authority.py, layer.py, keys.py, posix.py and object_store.py at the worktree revision | raw | Claims are backend records; v1/v2 lack issuer location. Both adapters return slash-terminated prefixes and expect untrailed input. | source-verified |
| Object listing request shape | installed boto3 1.44.0 / botocore 1.44.0; src/curation/storage/object_store.py | raw | Adapter sends ListObjectsV2 with Prefix and optional Delimiter and passes CommonPrefixes through. | source-verified |
| JSON fence path field | installed Python 3.12.10 stdlib json/encoder.py:21-26; docs/note/N105-canonical-json-for-hashing.md | raw | The encoder escapes line breaks; the v3 round-trip regression checks the decoder on this field. | source-verified |
| Gate token generation | installed CPython 3.12.10 stdlib uuid.py:723-725; src/curation/storage/authority.py | raw | `uuid4()` uses 16 bytes from `os.urandom` and applies version bits; the token is stored in gate and claim. | source-verified |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Data root | storage.data_root / StorageSettings | Nonempty, supported backend and path isolation; read-only open requires existing local root | configs/curation.example.yaml | tests/storage/test_storage_config.py: test_a_non_default_value_reaches_the_settings; test_a_wrong_or_unfitted_value_is_refused_with_its_key_path; test_a_relative_data_root_stays_inside_the_project_and_an_absolute_one_may_leave_it | configurable |
| Scratch root | storage.scratch.path / StorageSettings | required, resolved and isolated from data root | configs/curation.example.yaml | tests/storage/test_storage_config.py: test_a_non_default_value_reaches_the_settings; test_a_wrong_or_unfitted_value_is_refused_with_its_key_path; test_scratch_and_data_root_must_not_contain_one_another; test_live_fence_lookup_uses_issuer_scratch_on_both_backends | configurable |
| Input source root | input.sources[].root / profile model and Storage.input_view | selected backend and containment; local root must exist | configs/curation.example.yaml | test_an_absolute_root_is_used_exactly_as_before; test_a_missing_root_is_refused_naming_the_profile_key; test_returned_prefixes_round_trip_for_store_and_input_view | configurable |
| Claim format v3, versions 1 and 2 | none; internal durable record | field count, gate ID, issuer path, holder PID and token validated | not applicable | test_live_fence_lookup_uses_issuer_scratch_on_both_backends; test_claim_rejects_invalid_v3_fence_location; test_legacy_writer_gate_is_read_in_its_original_directory; test_claim_decode_rejects_wrong_field_count; test_v3_forged_gate_and_changed_identity_are_refused; test_parent_gate_accepts_real_child_claim; test_v3_gate_holder_death_is_unhealthy (tests/storage/test_writer_authority.py) | protocol-bound (record fields, byte lengths and version); token is artifact-bound identity |
| Trailing slash in listing | none; backend page prefix format | exactly one terminal slash normalized, other invalid components refused | not applicable | test_returned_prefixes_round_trip_for_store_and_input_view; test_the_object_view_refuses_escaping_keys_in_every_call | protocol-bound |
| Read-only mode and run IDs | existing storage settings; run ID is a command argument | validate_component retained; mutating backend operations refused | existing profiles | test_p3r1_2_a_read_only_layer_refuses_every_mutation_before_it_touches_the_root; test_p3r1_2_close_with_a_run_id_stores_no_run_record_on_a_read_only_layer; test_an_input_view_refuses_with_the_input_rule_not_the_data_root_rule (these do not cover all plan callers) | safety-bound |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:** REVIEWING; implementation and requested mutants complete, with five review test failures under sandbox process-stop restrictions.
- **What was already done:** Gate binding, compatibility notes, read-only plan tests, configuration audit, 5/5 valid mutants and directory chunks; nine path-limit failures passed on short-base retry.
- **What the next agent must do:** Delta-review the binding and the documented trust limit; run the five named review process tests where their owned processes may be stopped, and assess real object-store verification when authorized.
- **What must not be repeated:** Do not equate child and parent PIDs, count the shadowed initial mutants, bypass the shared slot, or claim the sandbox review failures passed. Do not treat the token as authentication against a writer of both records.

## T-AF-01 Step 0 (approved)

- R-030, R-031, R-032; all four defects are must-fix for the requested goal.
- Unknowns: custody format compatibility and safe live-fence identification across scratch roots; prefix validation for read-only backends; callers that write output while reading inputs; object-store behavior and concurrent writers. No user question is needed for the approved scope.
- F-011: Claim v2 stores only the gate basename; CustodyRegistry._healthy resolves it in the observer's scratch. F-068 shares admission machinery but orphan recovery is excluded.
- F-075: Storage.list_pages validates a trailing-slash prefix with validate_key, while both backends emit it; ReadOnlyView also forwards it directly.
- F-041: _open_run_store calls Storage.open, which probes and records under the input data root.
- F-088: export-arm calls Storage.open and closes with a run record although export reads an existing store. The AIGC evaluation driver also opens existing stores writable and needs examination of its downstream writes.
- Bug-class audit in progress: claims are read from backend in CustodyRegistry.claims, but _healthy reads a scratch fence using the observer's location. Source search found no consumers of Page.prefixes other than storage declarations. Writable Storage.open callers and direct file opens need classification before changes.
- Plan: (1) complete caller audit and verify adapter; (2) implement compatible safe fixes; (3) preserve and relocate reproductions, exercise targeted suites and scratch-copy mutations; (4) record audit and handoff.
- Finish: all stated reproductions and targeted checks pass, 3–10 changed-line mutants killed, no orphan-recovery changes; no live object-store call without authorization.

### Configuration impact (pre-edit)

Existing storage.data_root and storage.scratch.path (StorageSettings from curation.profile.approval profiles) control data and scratch locations; no new profile key or deployment default is intended. Read-only callers retain validated existing settings. Fence identity is an internal custody protocol, not a user setting. Validation and examples stay unchanged. Configuration audit will classify each touched behavior and literal.

## Steps

- Research: traced four reported code paths and located backend listing implementations; finishing sibling audit.
- Next: verify test baseline and record backend and caller evidence before source edits.
- Baseline: the four unchanged audit reproductions failed as reported (4 failed, 2.57 s), under the required test slot.
- Sibling analysis: claims() reads every record from backend; all three _healthy call sites share the same defective fence resolution. No source consumer of Page.prefixes feeds a prefix back; ReadOnlyView has the same exposed round-trip defect. AIGC driver reads an existing store. Calibration's other.close(run_id) must become close(). Ground-truth and fit command constructors normally write results; several plan-only branches also open writable stores and need independent classification. Direct writable file opens found in scratch, output, custody, IPC and download machinery; the repository-wide audit remains incomplete.
- Installed adapter source: object_store.py uses ListObjectsV2 Prefix and Delimiter and returns CommonPrefixes verbatim; botocore 1.44.0, boto3 1.44.0. No live service was contacted.
- Additional siblings: keyword export/judge, silver, silver judge and concept pair plan-only paths open the writable data store despite doing only reads. Normal versions publish outputs to that store. Classification and regression coverage remain to be completed.
- Pre-edit audit completion: custody records are decoded exclusively from backend reads in claims(); its worker filter, admit and claim loop all invoke the same live-fence check. v1 and v2 records lack an issuer scratch location and must retain their prior fail-closed behavior. F-068 reclaim logic is separate and excluded. The only source Page.prefixes consumers are the two public listing interfaces; tests/storage/test_storage_listing.py strips the slash before relisting. Both input-view and data-store interfaces must accept exactly one terminal separator, while preserving key validation.
- Input-view caller inventory: aesthetic/vlm_stage.py, concepts/context.py, concepts/references.py, concepts/run.py, decode/run.py, ground_truth/silver_cli.py and vlm/stage.py use the common view. No listed-prefix value is fed back by source callers; tests/storage/test_storage_listing.py manually removes its trailing slash. Writable local opens in decode/frames.py, gpu_pass/custody.py, storage/authority.py, storage/layer.py, storage/scratch.py and storage/probe.py operate on IPC, fences, scratch or probe output; embedding_eval/aigc_fetch.py, gpu_pass/fetch.py and embedding_eval/aigc_materialize.py write downloaded or generated output; review/process.py writes subprocess output. Input and evidence file handles inspected use read mode.
- Open audit: writable Storage.open sites in cli/compose, cli/main, GPU and concepts workers, fit/collect, fit/probe output, fit/__main__ and ground_truth imports/judges write stage, evidence, review or timing data; the plan-only branches of concept_judge_cli, keyword_judge_cli, silver_cli and silver_judge_cli are read-only siblings. embedding_eval/aigc_driver.py reads S2 and grouping inputs and writes reports elsewhere. fit/cal_inputs.py closes its second store with a run ID. Other direct writable file opens inspected are output, scratch, IPC, fence, downloads or publication; input/evidence file handles use read mode. All named siblings are must-fix.
- Implementation in progress: encode issuer gate location in versioned durable claims with validation and preserve legacy handling; normalize listing prefixes only at public boundaries; use read-only store construction and matching close at all identified read-only sites.
- Implemented v3 issuer fence records, both listing interfaces, read-only calibration and embedding-evaluation callers, and plan-only branches; added targeted custody and listing tests. F-068 reclaim code was not changed.
- The unchanged four-test verification is waiting for the shared test slot; no competing test command has been started.
- Preserved the prior run-id validation in each read-only conversion; added invalid-custody and per-backend prefix checks. Next: finish test coverage and run all checks after the slot is released.
- Added six plan-only constructor tests and updated the existing calibration close double; first ruff check passed and format check reported 13 formatted files before the latest test edits.
- The original four unchanged tests passed together (4 passed in 1.61s); their assertions were moved to owning storage, fit and embedding-evaluation packages. The old directories are empty; the shell write guard blocked Remove-Item, so they remain. Current lint: `All checks passed!`; format: `18 files already formatted`.
- Prepared four changed-line mutants in scratch only; the first mutant is waiting for the shared test slot. Remaining: all mutants and final affected-module/config-effect tests.
- Mutant 1 killed: resolving a v3 fence in the observer's scratch made test_live_claim_with_separate_scratch fail. Three more mutants are queued sequentially through test_slot.py.
- The input-view audit also found its private backend was constructed writable even though the view exposes reads only; both backend constructors now enforce read_only=True, with a refusal assertion.
- All four initial mutants were killed: observer scratch instead of recorded issuer root, no prefix normalization, writable calibration open, and writable export open. Those runs added the scratch import hook to PYTHONPATH; a confirmation run with the mandated src-only PYTHONPATH is queued.
- Self-review: v3 stores the issuer location as JSON text inside the line record, preserving valid paths containing line breaks; an explicit round-trip test covers that case.
- Clean-environment mutant verification: 4 passed in 6.36s, meaning all four scratch-only mutants were killed by their preserved regression. The selected affected suite (152 files, including config-key effect) is running through test_slot.py.
- Final current-source lint: `All checks passed!`; format: `18 files already formatted`. No profile or hashed artifact was changed, so the conditional configs sweep and digest-pin suites are not triggered.
- Affected suite started on 152 selected test files; it is continuing in the same test-slot session, with passing progress through 6% and no final result yet.
- Affected suite completed: 3407 passed, 8 skipped, 4 failed, 1 warning in 3772.86s. Two failures were stale tests for the new read-only and prefix contracts; both tests were updated while retaining their substantive refusal assertions. Two review process recovery tests reported that taskkill could not stop recorded children; their recorded PIDs were absent after test cleanup. A focused diagnostic is queued, including both process failures and both backend custody checks.
- Focused diagnostic: 87 passed, 2 skipped, 2 failed in 88.00s. The same two review process recovery tests failed again with the child reported still running; both new recorded child PIDs were absent after test cleanup. A separate taskkill probe on a child owned by the probe is queued to identify the reason.
- The isolated owned-child probe failed in 0.86s: taskkill exit 1, stderr `ERROR: Access denied`. Its child was reaped. No further taskkill attempts were made. The known task scratch files were removed; the test basetemp remains because recursive inspection is prohibited.

## Worker completion

- [x] Changes: Fix round 3 adds refusal tests and the branch sweep; prior round changes remain recorded above.
- [x] Checks: Storage suite 787 passed, 4 skipped; M3 and the zero-holder mutant killed with origin asserted; Ruff and format passed.
- [x] Cleanup: Round 3 commands exited and `.tmp/af3` was removed without traversing links. No commit was made.
- [x] Remaining: Review and integrate the uncommitted changes; assess prior process-test failures separately. Live object-store testing was not run.

## Fix round 3

- Step 0 (approved): R-030/R-031; unknowns are refusal coverage and mutant import isolation; no questions. Plan: add refusal tests, sweep changed branches, run two scratch mutants and storage suite, record evidence. Finish: both mutants killed and requested checks pass.
- Configuration impact: tests only; no operational values, profiles or runtime literals changed. Research: project-owned authority implementation and reviewer probe, source-verified; no external API changes.
- Step 1: mapped the authority diff and existing tests; missing worker length/content and decode identity coverage are must-fix under decision 672. Added tests and a short-gate health assertion. Next: verify with isolated mutants and storage suite.
- Step 2: included v3 root resolution failures and wrong-name health checks in the class sweep; storage and two mutants are queued through the shared slot. Next: record results and clean owned scratch.
- Step 3: M3 killed (short and long identities, 2 failed/2 passed); independent zero-holder mutant killed (1 failed/3 passed). Origin assertion passed in both; suite is running. Next: finish suite and cleanup.

### Refusal branch sweep

| Added refusal | Repository test in tests/storage/test_writer_authority.py |
|---|---|
| Worker identity shorter or longer than 21 bytes | `test_worker_rejects_invalid_fence_identity` (short, long) |
| Worker holder PID zero | `test_worker_rejects_invalid_fence_identity` (zero_holder) |
| Claim v3 missing or extra fields, including old v3 shape | `test_claim_decode_rejects_wrong_field_count` |
| Claim root wrong type, relative, or NUL | `test_claim_decode_rejects_invalid_v3_roots` |
| Claim holder zero/overflow, token short/invalid | `test_claim_decode_rejects_invalid_v3_identity` |
| Unresolvable v3 root | `test_v3_fence_root_resolution_failure_is_unhealthy` |
| Noncanonical root or wrong root name | `test_noncanonical_v3_root_is_unhealthy` |
| v3 gate wrong length / old five-byte shape | `test_v3_forged_gate_and_changed_identity_are_refused` |
| Gate token mismatch and holder PID mismatch | `test_v3_forged_gate_and_changed_identity_are_refused` |
| Gate holder dead | `test_v3_gate_holder_death_is_unhealthy` |

### Configuration audit for fix round 3

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Test fixture gate identities | None; no configuration or runtime change | Tests assert existing protocol refusals | Not applicable | `test_worker_rejects_invalid_fence_identity`, `test_claim_decode_rejects_invalid_v3_identity` | test-only |

### Fix round 3 completion and handoff

- **Work completed:** `tests/storage/test_writer_authority.py` adds worker fence length/content and claim identity refusal cases, root resolution failures and malformed gate health coverage. The sweep above maps the added branches to repository tests. No source change or commit.
- **Result and evidence (unit):** with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, `TEMP=TMP=<worktree>/.tmp/af3`, `D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider -q --basetemp=.tmp/af3/b tests/storage` returned **787 passed, 4 skipped in 1013.68s**.
- **Mutations (unit):** two copies of authority.py alone under `.tmp/af3` were imported via a scratch `sitecustomize` finder with `-o pythonpath=`; each `test_origin.py::test_import_origin` asserted the exact scratch module path. Through the test slot, pytest ran the origin test and `tests/storage/test_writer_authority.py::test_worker_rejects_invalid_fence_identity`: M3 (`!= 21` to `< 5`) killed, 2 failed/2 passed; zero-holder mutant (`0 <` to `0 <=`) killed, 1 failed/3 passed. Failures were the expected missing CommitError, not origin failures.
- **Static checks:** `python -m ruff check tests/storage/test_writer_authority.py`: `All checks passed!`; `python -m ruff format --check tests/storage/test_writer_authority.py`: `1 file already formatted`; `git diff --check -- tests/storage/test_writer_authority.py`: no output.
- **Important changes and reasons:** test-only protocol coverage; no new settings or deployment choices. Original v3 copied-identity trust limit remains as documented above.
- **Problems, risks and remaining work:** none for this fix round; prior five sandbox process-stop failures remain as reported above. Cleanup removed task scratch, pruning a test-created directory link without traversing it. No process started here remains running.
- **not_run:** full suite, Linux, real object store, GPU, models, network and paid calls (outside scope); config-key, configs sweep and digest-pin suites (no profile key or hashed record changed).
- **Current status:** REVIEWING; fix round 3 tests and checks complete.
- **What was already done:** refusal sweep complete, two mutants killed, storage suite and Ruff clean.
- **What the next agent must do:** review and integrate the uncommitted changes; assess previously reported process-test failures separately.
- **What must not be repeated:** do not rerun the completed checks on unchanged bytes or treat mutant failures as product failures.
- **Lessons learned:** cleanup must prune test-created links before removing test scratch; never traverse them.

