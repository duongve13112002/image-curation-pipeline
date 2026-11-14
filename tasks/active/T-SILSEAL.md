# T-SILSEAL: seal silver agent judgments (decision 192)

R-IDs: R-007, R-034, R-031. Owner: Codex dev worker. Worktree `tsilseal` from main `ed1aeb5`.

Goal: silver agent judgments (`silver-judge` / `silver-import`, T-022c) get the same sealing as T-022d keyword judgments for every new run, and the existing run `t022a-silver-dev-20261113-1` is sealed once by a one-time step after its verdict files are shown unchanged (no re-judging).

Copy `.agents/policy/AGENT_TASK_TEMPLATE.md` below and fill Step 0 first.

## Step 0

**Unknowns and failure modes.** This worktree has no `data/`, `runs/`, or project `.venv`; the historical verdict files and import record are unavailable here. `silver_agent_labels.py:215-224,288-304` hashes verdict bytes and keys into an aggregate input digest together with expected and review-item keys; a matching independently preserved prior import record could establish equality to import-time inputs, but its existence and provenance for this run are unverified. It cannot establish original sheet bytes, raw agent answer or historical family. A seal is an unkeyed integrity check, not a signature. Legacy sheet bytes, prompt, family and post-judgment changes may be unavailable or unverifiable. Resume and fit must not accept stale or substituted evidence.

**Questions (ranked).**
1. If the PM cannot independently establish a prior digest and its inputs, permit only an explicitly `after-the-fact` seal recording the evidence actually available, with no claim of unchanged verdicts or original answer? Recommendation: yes, subject to the PM's verification and explicit provenance; otherwise refuse the migration. This qualifies decision 192's verification condition and needs PM direction.
2. If original sheet bytes, raw answer or judge family cannot be established, should the legacy import refuse any claim of original binding and disclose each missing item? Recommendation: yes; never reconstruct and present these as original evidence.

**Plan (R-007, R-034, R-031).**
1. In progress: inspect historical run record, dispatch records, original import digest and file hashes where available to the PM; determine exactly which bytes and identities are provable. Locate installed APIs and callers before code.
2. After approval and explicit implementation command, reuse `judgment_seal.py` for new silver verdicts, binding exported sheet bytes, questions, identity including stored family, prompt hash, raw answer and rows; validate on import and resume, and enforce family independence at fit.
3. Design a one-time, explicitly retrospective path with fail-closed evidence checks and PM-verifiable dry-run; provide its actual command and actual dry-run output, without executing it on the real run. Never re-judge.
4. Finish when synthetic tests prove tampering and missing evidence are refused, legacy provenance is accurately disclosed, resume and silver fit join work, required suites/importers and targeted mutation checks pass, audit is complete, and docs and handoff report match behavior.

**Pre-mortem.** (1) Same path, changed sheet bytes passes: test replacing bytes at the same path on both import and resume. (2) Edited rows, answer, question, prompt or judge identity passes: independently mutate each bound field and remove the sidecar; require refusal before resume. (3) A current family mapping or retrospective seal falsely certifies historical identity/answer: test missing or changed stored family and unavailable historical proof; refuse or label retrospective evidence explicitly, including on the fit join.

### Research required before code

Read the shared seal and keyword implementation and round 1/2 findings; trace silver export, dispatch records, import state, resume, fit joins and configuration. Inspect actual historical run artifacts only if present in the authorized worktree. Verify any external APIs against installed source; record evidence and classification. No external API behavior is assumed.

### Configuration impact

Expected: no new deployment choice or profile key. Reuse `ground_truth.silver.families` (profile model/loader; example profiles) for judge family, and existing configured storage/data root and run ID for evidence paths; validate actual schema, profile sources and override/refusal tests before runtime edits. Sheet/sidecar paths, stored identity, format and retrospective provenance are evidence/protocol behavior requiring audit rows and literal classification. No model, provider, device, concurrency, inference, timeout or lifecycle setting is intentionally changed. If implementation needs a user-controlled option, inventory its schema, every profile, override/refusal tests and digest effects before code.

## Task brief

- **Task name:** T-SILSEAL
- **Responsible role:** Codex dev worker
- **Task difficulty and assigned model:** feature; host/model not explicitly specified
- **Reasoning effort and reason:** not explicitly specified
- **Preloaded skills:** config-audit
- **Current status:** Step 0; awaiting plan review and explicit implementation command.
- **What was already done:** source and historical task notes inspected; no runtime changes.
- **Expected output:** new-run silver sealing and honest, independently verifiable one-time migration as described above.
- **Constraints and security cautions:** no live agent, GPU, paid or network call; PM alone executes real migration; scratch only `.tmp/T-SILSEAL/`.
- **What must not be repeated:** re-judging, attributing a retrospective seal to the original call, binding only a path, or recomputing historical family as fact.
- **Ignored evidence paths:** historical run data and records are absent from this worktree; PM must identify their authorized location and provenance.

## Completion report

- **Work completed:** Step 0 only.
- **Result and evidence:** aggregate import digest source identified; historical record and verdict bytes unavailable here.
- **Important changes and reasons:** task planning only; no runtime changes.
- **Problems, risks and remaining work:** historical evidence and installed environment unverified; implementation and testing await authorization.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Historical verdict binding | `src/curation/ground_truth/silver_agent_labels.py`, worktree | Raw | Aggregate import digest includes verdict key and byte hash plus expected and review-item keys. | source-verified |
| Seal strength | `src/curation/ground_truth/judgment_seal.py`, worktree | Raw | Unkeyed seal is not a signature. | source-verified |

### Configuration audit

Step 0 placeholder removed after review (Claude P3): the filled audit rows are in the build handoff below.

## Handoff

- **Current status:** Step 0 complete; awaiting PM review and explicit implementation command.
- **What was already done:** identified aggregate digest and missing local historical artifacts; no runtime edit or real-run action.
- **What the next agent must do:** verify historical record provenance and contents, resolve retrospective evidence policy, then implement and test only after authorization.
- **What must not be repeated:** no re-judging; do not claim unchanged bytes, original sheet, answer or family without evidence.

**not_run:** tests, lint, mutation, recall build/search and dry-run; project `.venv` and historical data are absent. Dry-run command does not yet exist. Git status before this edit: untracked task file and pre-existing deleted `.secrets/README.md` (not inspected or changed).

## Worker completion

- [x] **Changes:** new-run silver sealing, stored-family guard, contracts/docs, fresh-run and non-default-family tests.
- [x] **Checks:** PM reports pre-final-test four-suite rerun 3171 passed, 6 skipped; added family test passed; 3/3 targeted mutants killed. Changed test lint and format checks passed.
- [x] **Cleanup:** all mutation subprocesses exited, scratch source restored; `.tmp/T-SILSEAL/{bt,fmt,mut-src,mutate.py,mutation_guard.py}` remain for PM removal after the earlier cleanup verification was hook-denied.
- [x] **Remaining:** independent review and PM acceptance; PM rerun predates the newly added test. No historical-run migration or live judging was performed.

## Build handoff, 2026-11-15

**Continued build, configuration impact:** PM created the limiter directory and permits its lock files there. `ground_truth.silver.families` (`profile/model.py`, `configs/curation.example.yaml`, inherited dev profile) must be read by silver judging/import and compared at fit; `profile/reads.py` currently lists `ground_truth.**` only for G/FIT, so add the specific SJ read and cover stage digest/config tests. `storage.data_root` and existing review provider identity, prompt and resources remain governed by their existing schemas and profile values. Seal/binding/schema identifiers and sidecar naming are protocol-bound; exported sheet hash and captured family are evidence, not user choices. No new config key or default is planned. Configuration audit rows and override/refusal checks remain mandatory before acceptance.

**Build plan:** (1) In progress: bind exported sheet bytes, prompt questions, run and stored judge family using the shared seal. (2) Enforce seal and family at import/resume and fit; update contracts/docs. (3) Test required suites and importers, then targeted mutations and audit.

**Progress:** exported sheet hashes, prompt binding, seal-before-verdict, importer checks and stored-family guard drafted; schema and test double updated. Next: run focused tests, correct failures, then complete adversarial tests and documentation.

**Finish continuation:** fixed the expected stored-family fixture; added a fresh export → labelled double → seal → import → fit-join test, tamper/resume tests and sheet-identity property test. Focused silver suite: `40 passed in 16.56s`. Next: broad suites, config audit, lint and mutations.

**Progress:** four requested broad suites are running with `-n 2`; initial lint found six import-order errors and format check identified three files, with proposed fixes prepared under task scratch. Updated stage, prompt and contract documentation. Searches found no `test_evidence_hash_scopes` or `test_json_depth` definitions; direct importers are in the requested suites.

**Finish attempt result: incomplete.** Origin check: `curation` imported from this worktree. Focused `tests/review/test_rvw_silver_judge.py`: `40 passed in 16.56s`, including fresh export, labelled agent double, seal, import and fit join; double is not live evidence. `tests/ground_truth`: `324 passed, 1 skipped in 98.97s`. `tests/review -q -x`: `1 failed, 229 passed, 1 skipped in 62.35s`; `tests/review/test_rvw_process.py::test_a_kill_needs_the_creation_time_that_was_recorded` timed out after 10 s waiting on its owned sleeper after `kill_tree`; its `finally` kills and waits for that recorded child. Do not retry the hang away. The prior combined `tests/ground_truth tests/review tests/fit tests/profile -n 2` showed failures and setup errors, reached 97%, then stopped producing progress for over a minute; it was interrupted, so no final result or failure index is available. All pytest commands used this worktree's `test_slot.py`, project interpreter, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree `PYTHONPATH` and `.tmp/T-SILSEAL/bt`. No live agent, GPU, paid or network call.

**Lint (changed Python files only):** `ruff check ... --no-cache`: `All checks passed!`; `ruff format --check ...`: `7 files already formatted`. Formatting was prepared in task scratch and applied through the patch tool. Tests after the formatting-only edit: ground truth passed and review stopped on the process timeout above. `tests/fit`, `tests/profile`, the remainder of `tests/review`, targeted mutants (0 of requested 3–10), full importer verification and complete self-review: `not_run` / incomplete; combined run is not evidence of a pass. Named tests `test_evidence_hash_scopes` and `test_json_depth` were not found by source search.

**Configuration audit (incomplete; not an acceptance audit):**

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal test | Class |
|---|---|---|---|---|---|
| Judge family | `ground_truth.silver.families`, `profile/model.py` | Existing `MapOf(value=text())`; silver checks recorded family against profile | `configs/curation.example.yaml` | Missing family is refused in `test_missing_seal_and_missing_stored_family_are_refused`; non-default override and invalid profile refusal `not_run` | configurable |
| Sheet/sidecar storage | Existing `storage.data_root` | Existing storage containment; sheet hash checked before judge and import | `configs/curation.example.yaml` | Existing storage tests not isolated here; override/refusal `not_run` | configurable |
| Answer binding, seal and schema IDs | Shared `judgment_seal.py` and silver schemas | Echo and seal checks | Contract schemas and prompt | Tampered verdict and sheet refusal tested; complete seal cases and mutations `not_run` | protocol-bound |
| Stored family | `family` judgment and label field | Missing or mismatching values refused | Silver contracts | Missing family test passed; differing profile and scorer-family end-to-end checks pending | protocol-bound |

Retained literal scan, exhaustive settings rows and any required example/override/refusal checks remain pending. Changed modules and profiles must be reviewed for completeness before acceptance.

**Current status:** partial build, not ready to merge; process timeout and incomplete verification remain.
**What was already done:** new-run seal path and family persistence drafted, documentation and schema updated, focused end-to-end double test and property/tamper tests passed; ground truth suite and changed-file lint/format passed.
**What the next agent must do:** investigate the Windows process timeout using recorded evidence without retrying a hang away; complete review/fit/profile and importer tests, additional seal/family negative tests and 3–10 scratch-copy mutants, finish configuration audit and request fresh review. Confirm all processes and test-slot ownership before resuming.
**What must not be repeated:** do not re-judge the deleted historical run in this task, do not treat the double as live evidence, do not present an interrupted suite as passed, and do not retry the hook-denied scratch cleanup command. Decision 200 schedules a fresh sealed run after merge, not during this task.

## Mutants and configuration audit handoff

**Evidence:** PM reports the existing tree passed `tests/review tests/fit tests/profile tests/ground_truth`: 3171 passed, 6 skipped, 0 failed, outside this sandbox. This is PM-reported, not independently rerun here; the later addition is one test only. Origin check confirmed this worktree's `curation`. No test suite was repeated. The new `test_silver_judge_stores_profile_family_and_refuses_changed_mapping` passed (`1 passed in 1.46s`). `ruff check tests/review/test_rvw_silver_judge.py --no-cache`: `All checks passed!`; `ruff format --check tests/review/test_rvw_silver_judge.py`: `1 file already formatted`.

**Targeted mutation results:** each changed one line only in `.tmp/T-SILSEAL/mut-src`; the pytest session plugin asserted `silver_agent_labels.__file__` is in that scratch tree. Each named test ran from the worktree root through `tools/agent-workflow/test_slot.py` with `-o pythonpath=<scratch>/mut-src`, `-p mutation_guard`, basetemp `.tmp/T-SILSEAL/bt`, project interpreter and environment from the brief; each exited 1 with the named test in the FAILED summary. Scratch file was restored in `finally`.

| Mutant | Killing test |
|---|---|
| Disable imported sheet byte-hash comparison | `test_changed_sheet_and_verdict_are_refused_even_on_resume` |
| Replace expected sealed prompt hash with another value | `test_fresh_export_judge_seal_import_and_fit_join` |
| Disable missing stored-family refusal | `test_missing_seal_and_missing_stored_family_are_refused` |

**Configuration audit (changed operational behavior):**

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Judge family capture, import consistency, fit independence; SJ stage digest | `ground_truth.silver.families` (`profile/model.py`, `profile/reads.py`) | `MapOf(value=text())`; `keyword_families` refuses missing/non-string/empty names; importer and fit compare stored family; scorer clash refused | `configs/curation.example.yaml`, inherited dev overlay | `test_silver_judge_stores_profile_family_and_refuses_changed_mapping` (non-default and mismatch); `test_a_judge_of_a_scorers_family_is_refused_and_another_family_passes`; profile `test_an_invalid_value_is_refused_naming_the_key`, `test_every_required_key_is_refused_when_missing`; `test_changing_a_key_changes_its_owner_stage_input_and_no_other_stage` | configurable |
| Sheet and seal storage location | Existing `storage.data_root`, `storage.backend`; run ID passed to existing CLI/storage | Existing profile location/backend checks and storage API; sheets checked against exported byte hash; missing sheet refused | `configs/curation.example.yaml`, dev overlay | `test_data_path_allows_absolute_anywhere_and_contains_relative`, `test_writable_locations_inside_a_read_only_input_root_are_refused`; `test_changed_sheet_and_verdict_are_refused_even_on_resume`; profile invalid/missing tests above | configurable |
| Judge model, agent, effort, prompt and resources | Existing `review.agents.providers.*` and `review.silver_judge.prompt_id` | Existing AgentSettings/profile validation; identity and prompt hash stored and bound to seal | `configs/curation.example.yaml` | `test_each_sheet_is_judged_and_every_row_carries_its_provenance`, `test_a_provider_with_no_executable_is_refused_before_any_call`, `test_the_call_budget_bounds_the_run_and_the_rest_is_reported`; `test_t022c_profile.py` prompt override/refusal | configurable |
| Sheet identity, question list, echoed binding and seal-before-verdict; resume checks | Existing wire contracts and shared `judgment_seal.py`; no user setting | Sheet bytes and questions bound to run, batch, judge, prompt, answer and rows; import checks before resume | `silver_review_answer.v0`, `silver_judgment.v0`, `silver_agent_label.v0`; prompt example | Fresh-run fit join; tamper/resume, invalid seal and Hypothesis sheet-identity tests named above; no config override applies | protocol-bound |
| Stored family and versioned imported shard | Existing family map plus `family` schema field; `silver_agent_labels.v2` | Family recorded and checked at import/fit; version participates in stage hash | Silver judgment and label contracts | Non-default and mismatch test above; missing-family refusal test above | configurable / protocol-bound |

**Literal inventory for changed runtime paths:** `family`, `sheet_sha256`, `binding`, answer/row/identity keys, `ground_truth.silver.families.**`, `SJ`, `silver_agent_labels.v2`, the seal naming/binding handled by `judgment_seal.py`, and emitted refusal diagnostics identify existing schema, stage or protocol semantics: **protocol-bound**. SHA-256 sheet/prompt hashes and judge/run values are evidence derived from configured inputs: **artifact-bound**, never deployment defaults. `None` for a missing sidecar is the missing-evidence sentinel and `isinstance`/empty checks are **protocol-bound** refusals. The `16` binding length in the answer schema matches the shared wire token: **protocol-bound**. Dummy families, synthetic images, agent answers, mutant strings and fixture limits are **test-only**. No new model, provider, device, timeout, worker, budget, retry or path default was added; existing settings above remain configurable. No unclassified changed runtime literal identified. The audit's storage/config tests are from the PM-reported suite, not a new local rerun.

**Research evidence:** shared seal and keyword/silver implementation read raw in this worktree (source-verified); runtime storage/profile behavior from project source, tests and existing contracts (source-verified). No external numerical or API claim introduced. The seal is unkeyed and cannot resist rewriting all evidence and its digest together.

**Current status:** requested mutants and audit recorded; feature awaits fresh independent review and PM acceptance. No assertion of merge readiness before review.
**What was already done:** PM-reported suite pass, fresh-run double-based fit join, family override/refusal test, 3/3 scratch mutants killed, row-by-row configuration audit and literal inventory.
**What the next agent must do:** independently review correctness, failure paths, stored-family security, docs and audit; PM may run the new sealed silver run only after merge under decision 200.
**What must not be repeated:** do not migrate or re-judge the deleted run during this task; do not call the double live evidence; do not rerun the known sandbox process hang; do not retry the denied cleanup command.

**not_run:** live agent/GPU/paid calls; PM suite was not rerun locally per brief; no independent review in this worker session. Cleanup of task scratch remains for PM after the previously denied cleanup safety check. No Git writes. `Noticed, not done`: historical silver evidence was deleted before this task.

**Continued build result (incomplete):** the test-slot blocker was resolved by the PM. The silver test suite was attempted twice through the required limiter with project interpreter, task basetemp and bytecode disabled: `python -B tools/agent-workflow/test_slot.py -- <project venv python> -m pytest tests/review/test_rvw_silver_judge.py -q [-x on first run] --basetemp=.tmp/T-SILSEAL/bt -p no:cacheprovider`. First: `1 failed, 1 passed in 5.01s` (batch fixture omitted new binding); fixed. Second: `1 failed, 35 passed in 12.37s` (provenance fixture omitted new `family`). Per brief stop after the same step fails twice; second failure remains unfixed. All other test sets, property tests, mutants, lint, `ruff format --check`, docs, importers and self-review are `not_run`. No live agent/GPU/paid call.

**Configuration audit, incomplete:** `ground_truth.silver.families` is now read in SJ and used for stored identity and fit consistency (override/refusal tests `not_run`); existing storage root and review provider settings are unchanged; seal format, binding, sidecar and family fields are protocol/evidence values. The complete row-by-row audit, literal classification, examples and required override/refusal tests are pending. No new key added. This is not an acceptance audit.

**Research evidence:** project-owned keyword seal (`judgment_seal.py`, `keyword_judge.py`, `keyword_agent_labels.py`) and silver export/import source read raw (source-verified). External library/API verification for the final changes is pending. No external benchmark claim.

**Current status:** build stopped incomplete after two focused-suite failures; code is unreviewed and unsafe to accept.
**What was already done:** partial export hash, seal generation and checking, stored family, schema, prompt, profile read and test-double changes; first test fixture fixed.
**What the next agent must do:** fix `test_one_judge_makes_labels_with_provenance_and_the_import_is_idempotent` to expect family; finish validating answer/batch binding and all failure paths; add tamper, resume, family, Hypothesis and fit-join coverage; update docs, run required suites, lint, format and 3–10 mutants, complete configuration audit and fresh review.
**What must not be repeated:** do not re-judge or migrate the missing run; do not claim this incomplete code is verified; do not bypass limiter or repeat the hook-denied cleanup command.

**Cleanup and Git:** `.tmp/T-SILSEAL/bt` remains after a PreToolUse hook rejected the read-only cleanup safety verification command (`[IO.Path]::DirectorySeparatorChar is not a recognised read-only method`); no delete attempted. The focused test subprocess exited. Changed files are the three silver contracts, `prompts/silver_review_v0.md`, `silver_review.py`, `silver_judge.py`, `silver_agent_labels.py`, `silver_judge_cli.py`, `profile/reads.py`, `tests/review/silver_double.py`, `tests/review/test_rvw_silver_judge.py`, and this task file. Pre-existing deleted `.secrets/README.md` was not touched. No Git writes.

- **Scope correction (PM decision pending user review):** the old run's data store was deleted; no verdicts exist to migrate or re-judge. The one-time migration and previous questions 1–2 are dropped. The PM approved the new-run plan and authorized implementation.
- **Progress:** inspected the silver export, judge, importer and fit guard against the keyword seal implementation. Silver currently lacks the exported sheet hash, sealed answer and stored family; `agent_for_scorer` recomputes judge family. The project interpreter at `<project root>/.venv/Scripts/python.exe` exists and imported `curation` from this worktree. Recall build indexed 178 files; search for `silver sealing judgment family` returned no output. The temporary recall database was removed.
- **Blocker:** `tools/agent-workflow/test_slot.py:24,56` hardcodes and creates `.tmp/pm-state/test-slots`; neither it nor `.tmp/pm-state` exists. The brief simultaneously requires this limiter for every test and forbids creating any directory under `.tmp` except the PM-made `.tmp/T-SILSEAL`. PM must create the limiter directory or amend that restriction before tests can run. The async request tool was rejected by its role allowlist. No runtime edits were made while the required verification path is unavailable.
- **Configuration impact refinement:** existing `ground_truth.silver.families` is `MapOf(value=text())` in `src/curation/profile/model.py:972`, declared in `configs/curation.example.yaml:702`; storage `data_root` is defined in the profile model and consumed by `StorageSettings`. No new setting is planned. Actual operational behavior and tests remain to be audited after implementation.
- **Checks:** import-origin check passed; `recall.py build` reported `indexed=178 unchanged=0 removed=0 refused=0 chunks=957 skipped_chunks=0`; recall search returned no output. Tests, lint, format check and mutants: `not_run` (limiter directory conflict; no runtime changes). No live calls, GPU or network.
- **Cleanup:** removed the recall database created under `.tmp/T-SILSEAL`; PM marker retained. No processes started remain running. Pre-existing `.secrets/README.md` deletion left untouched.
- **Configuration audit:** pending implementation; no runtime values changed in this build attempt.
- **Current status:** blocked before implementation by incompatible mandatory test-slot and temp-directory constraints.
- **What was already done:** Step 0 and source/configuration investigation; PM corrected legacy-run scope; no runtime changes.
- **What the next agent must do:** obtain a PM-created `.tmp/pm-state/test-slots` or an explicit exception, then implement new-run sealing, validate resume and stored family, test, audit, and document.
- **What must not be repeated:** do not migrate or re-judge the missing old run; do not create another `.tmp` directory without the PM's correction; do not bypass the test limiter.

## Review (Claude)

Reviewer: Claude (Sonnet 5.5), read only on tracked files; delta `ed1aeb5..c8b91d8`. Gemini reviews in parallel.

**Verdict: PASS** (no proven P0-P2).

**Checked against the T-022d defect class:**
1. Seal bound to bytes, not a path: `_batches` hashes the stored sheet against the exported `sheet_sha256` on every import and resume. The runner re-checks it before each call (`silver_judge.py` `_sheet_bytes`). The seal and the binding both include `sheet_sha256`.
2. Fit family stored, not recomputed: `agent_for_scorer` clashes on the stored `family`, then refuses a stored family that differs from the profile.
3. Resume digest: `input_digest` holds verdict and seal byte hashes plus the per-batch sheet identities; `stage_hash` holds the family map and `silver_agent_labels.v2`. The seal check runs before `resume_check`, so a committed shard cannot hide a later edit.

**Probes** (`.tmp/T-SILSEAL/review/test_probe_silseal.py`; 3 passed through the limiter, basetemp under `.tmp/T-SILSEAL/review/`):
- P1: after import, replace the sheet bytes and rewrite the batch parquet with the new hash. Refused by the seal binding.
- P2: swap the batch-1 seal for the batch-2 seal. Refused; restore it and the resume is accepted.
- P3: change `ground_truth.silver.families` between judging and fit. A scorer remapped into the judge's stored family gives `SameFamilyError`. A judge remapped to the scorer's family, or unmapped, gives "stored family differs from profile". A re-import under another map is refused.

**Findings index**
- P3 `tasks/active/T-SILSEAL.md:60-64`: the first Configuration audit table still says "Pending implementation"; the filled rows are in the later handoff. Fix: delete or replace the stale table before acceptance.
- P3 `src/curation/ground_truth/silver_agent_labels.py:240-262`: only the family is checked against the profile; `model`, `agent` and `effort` rest on the seal's own copy (same as the keyword side). Accepted: the unkeyed seal cannot do more, and `docs/stages/G-ground-truth.md` discloses it.
- P3 `contracts/schemas/silver_review_answer.v0.schema.json`: `binding` is now required, so a pre-change answer file is invalid. Intended; docs say older batches need a new run (decision 200).
- Scope note: the one-time legacy migration of the original Step 0 is dropped by the PM correction (old store deleted); no code for it, as expected.

**Configuration audit rows (later table):** the five rows match the code (families via `ground_truth.silver.families` plus the new SJ read rule, storage root, providers, wire constants, v2 shard). Docs and contracts (`contracts/README.md`, `docs/stages/G-ground-truth.md`, `prompts/README.md`, the three schemas, `prompts/silver_review_v0.md`) match the code.

**not_run:** full suites (PM ran them), lint, my own mutants (the 3 probes were the budget), live calls. Scratch: only the probe file remains under `.tmp/T-SILSEAL/review/`; the implementer's leftover `.tmp/T-SILSEAL/*` is for the PM.
