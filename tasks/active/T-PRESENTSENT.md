# Agent Task and Configuration Audit Template

## Brief header

- **Goal:** Apply decision 223 to S6 (R-001, R-002, R-004, R-031).
- **Done check:** Verify all four requested switch/cut cases, S6 hash separation and true-switch byte identity; run the specified suites, 3–6 killed scratch mutants, mypy and both Ruff checks; update docs.
- **Scope:** S6 settings and band assignment, profile schema/export if required, relevant tests and documentation, and this task file.
- **Out of scope:** New profile keys, other stages, fitted threshold adoption, GPU, network and unrelated refactors.
- **Output:** Short PM reply; full evidence and audit in this file.
- **Step budget:** Step 0 about 15 minutes; build about 45 tool calls and 60 minutes.
- **Run limit:** CPU tests only; no installs, models, downloads, provider or network calls.
- **Trivial:** no.

## Step 0 (before any edit)

### Unknowns and failure modes

- `RouterSettings` currently refuses all sentinels, including both absent cuts; the requested absence behavior needs careful handling without accepting an unfitted signal as evidence. The priority midpoint also depends on both probability cuts.
- Numeric-cut behavior and the true-switch stage hash must remain byte-identical; sentinel representation must flow into hashing without invalid comparisons or serialization failures.
- Profile schema, loader and runtime validation may disagree; regenerate any changed schema through the exporter.
- Test coverage spans config effects, digest pins and evidence hash scope; subprocess review tests are explicitly not runnable in the sandbox. Scratch mutants must not alter the working tree.
- `rg` is unavailable in this shell; use an available scoped search fallback. Check the canonical interpreter and import origin before tests.

### Questions (ranked)

1. No product decision requested: decision 223 and the brief define the intended bands. Proposed approach: preserve both absent cuts as sentinels when unfitted, and allow `absent` only when both are numeric; verify all callers and priority behavior before choosing a representation.
2. The sentinel case has no defined priority midpoint. Proposed approach: inspect existing queue contracts and tests, then use a conservative deterministic behavior derived from available fitted values, without affecting numeric cases; report any unresolved semantic choice before implementation.

### Plan

1. **In progress:** Complete required source research, map sentinel parsing, absent cuts, priority, stage hashing and schema export; fill Configuration impact before runtime edits.
2. Implement the smallest complete settings and band change, preserving numeric and enabled-switch behavior; regenerate schema only if needed and update routing documentation.
3. Add behavior, refusal, hash and contract tests; run all specified suites through the worktree limiter and run 3–6 scratch mutants with `apply_patch`.
4. Run specified mypy and Ruff checks, complete row-by-row audit and evidence, record `not_run`, clean owned scratch and hand off.

## Task brief

- **Task name:** T-PRESENTSENT
- **Responsible role:** Assigned implementation agent.
- **Task difficulty and assigned model:** Feature; model not explicitly assigned.
- **Reasoning effort and reason:** Not explicitly assigned.
- **Preloaded skills:** Configuration audit before runtime edits; handoff report before completion.
- **Current status:** Step 0 awaiting PM approval.
- **What was already done:** Decision 223 is recorded in the brief; T-ROUTE210 is reported merged at `3c30b5e`.
- **Expected output:** Decision 223 behavior, tests, generated schema if required, and documentation.
- **Constraints and security cautions:** Follow the brief's interpreter, sandbox, test slot, scratch and no-secrets rules; PM owns Git writes and process tests.
- **What must not be repeated:** Do not adopt the unconfirmed 0.375 cut or use an unfitted absent cut as evidence.
- **Ignored evidence paths:** None required for Step 0; test scratch under `.tmp/T-PRESENTSENT/` will be reported if retained.

### Research required before code

Inspect `src/curation/router/settings.py`, `bands.py`, `run.py`, `src/curation/profile/model.py` and `reads.py`, `docs/stages/S6-router.md`, routing in `contracts/README.md`, and `docs/architecture.md`; trace both absent cuts when the present cut is a sentinel, hash scope, priority and schema export. Verify relevant test and evidence-hash coverage. No external API change is expected.

### Configuration impact

`router.present_auto_accept` (Bool), `router.present_p_min` and `router.absent_p_max` (fraction with `fit_from_gt`), `router.absent_proto_cos_max` (bounded number with `fit_from_gt`): `src/curation/profile/model.py`, all complete profiles including the two example profiles; loader mode gate in `reads.py`; runtime `RouterSettings`, band, priority and S6 hash. Their configured values remain required and validated. No model, provider, path, device, resource, concurrency, timeout or lifecycle settings change; no new key or schema change is needed. S8 independently requires numeric `router.absent_p_max`; its behavior is outside this S6 task and must be reported.

## Steps

- Step 0: Read the template and initial S6 settings/bands; identified sentinel refusal and midpoint dependency.
- Next: Await PM approval, then complete required research and configuration impact before code.
- Research: Profile schema already permits `fit_from_gt`; mode refusal and S6's separate hash need sentinel handling. S8 independently requires a numeric absent probability cut.
- Next: Implement conditional S6 and mode-gate handling, preserving numeric hashes and the S8 absent-cut gate.
- Build: Added conditional sentinel routing, hash state, queue priority and mode gate; initial focused run: 246 passed, 2 failed because old tests assumed auto-accept enabled.
- Next: Adapt those refusal tests to explicitly enable the switch, then run required coverage and static checks.
- Validation: mypy succeeded for 491 files; Ruff check passed and format check reported 559 files formatted after fixes. Broader suite is running.
- Next: Complete the suite, configs and digest sweeps, and scratch mutants; reconcile S8 limitation in handoff.
- Validation: Configs sweep and fit/ground-truth pins: 264 passed; scratch baseline and dedup pins: 3 passed. Three scratch mutants killed by tests.
- Next: Finish broad suite and final audit; S8 remains blocked by an unfitted absent probability cut.

### Mutation evidence

All mutations used `apply_patch` on `.tmp/T-PRESENTSENT/mutant/src` and the test-slot limiter with `-o pythonpath=.tmp/T-PRESENTSENT/mutant/src`. Each command used `python -m pytest -q` and its own task-local `--basetemp`.

1. `bands.py`: reverse unfitted priority (`1 - p_own`); `tests/router/test_s6_bands.py::test_unfitted_present_bands_and_priority` killed it (3 failures).
2. `bands.py`: return uncertain instead of partial; the same test with `-x --tb=line` killed it (1 failure).
3. `settings.py`: ignore the auto-accept switch when accepting a sentinel; `tests/router/test_s6_router.py::test_s6_a_sentinel_profile_never_reaches_the_stage` with `-x --tb=line` killed it (1 failure).

## Completion report

- **Work completed:** Implemented conditional sentinel handling and mode validation in `src/curation/router/settings.py`, `bands.py`, `src/curation/profile/reads.py`; added tests in `tests/router/` and `tests/profile/test_examples_and_modes.py`; updated S6, architecture, routing contract and implementation notes. Profile schema already contains the sentinels and was not regenerated.
- **Result and evidence:** CPU unit/contract: worktree `test_slot.py -- <venv python> -m pytest -q tests/router tests/decision tests/profile tests/vlm tests/fit/test_fit_cv_evidence.py tests/fit/test_fit_run.py tests/fit/test_fit_inputs.py tests/stages/test_settings.py --basetemp=.tmp/T-PRESENTSENT/pytest2`: **3088 passed, 3 skipped**. Configs sweep (excluding already covered sets and model/GPU files), plus `tests/fit/test_noise_other_pins.py`, `tests/fit/test_report_pin.py`, `tests/ground_truth/test_t020b_pins.py`: **264 passed**. Scratch baseline comparison plus `tests/dedup/test_crop_off_path_pins.py`: **3 passed**; repeated baseline after restoring original bands: **1 passed**. Three scratch mutants killed (above). Initial focused run: 246 passed, 2 failed due to old tests assuming auto-accept was true; tests updated explicitly.
- **Static checks:** `<venv python> -m mypy`: `Success: no issues found in 491 source files`; `<venv python> -m ruff check src tests tools`: `All checks passed!`; `<venv python> -m ruff format --check src tests`: `559 files already formatted`.
- **Important changes and reasons:** Sentinel cuts become null only in S6's internal settings and hash, preserving all numeric hash bytes. Queue priority follows the PM decision pending user review. Numeric enabled-switch sampled bands and stage hash match `3c30b5e` in a scratch baseline comparison.
- **Problems, risks and remaining work:** S8 still requires numeric `router.absent_p_max` and its mode gate also refuses unfitted absent cuts; therefore an all-sentinel absent configuration can route but cannot yet complete `decide` and send budget overflow to review. This S8 change is outside the S6 scope and needs PM follow-up. `not_run`: `tests/review/test_rvw_process.py` (brief: Codex sandbox failure; PM runs outside); model/GPU tests `tests/gpu_pass/test_gpu_smoke.py` and `test_real_models.py` (no GPU or models authorized). Three suite skips are as reported by pytest. Review and integration are pending.
- **Cleanup and denied commands:** The cleanup command `python -B -c` with a 428-character inline script targeting `.tmp/T-PRESENTSENT` was blocked by PreToolUse: `python inline code has 428 characters (limit 200); Put the code in a script under <worktree>/.tmp/<task>/ (Write tool) and run python -B -I <file>`. Per brief, no retry or reword; task scratch remains for PM cleanup. An unrestricted `git diff --stat` printed `.secrets/README.md: Permission denied`; no denied file was opened, and no retry was made. Git status scoped to task files shows ten modified tracked files and this untracked task file; no Git writes.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Sentinel handling and priority | `src/curation/router/settings.py`, `bands.py` (worktree) | Raw | Settings reject sentinels; priority uses the midpoint of the present and absent cuts. | source-verified |
| Schema, mode gate and hash | `src/curation/profile/model.py`, `reads.py`, `src/curation/router/run.py` at `3c30b5e` | Raw | Schema admits `fit_from_gt`; run-level gate refuses it; S6 hashes its own settings with JSON. | source-verified |
| S8 absent cut | `src/curation/decision/settings.py`, `policy.py` at `3c30b5e` | Raw | S8 requires a numeric absent probability for its two-signal rule. | source-verified |
| Schema agreement | `contracts/schemas/profile.v0.schema.json` at `3c30b5e` | Raw | All three cut keys already accept `fit_from_gt`. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Present auto-accept | `router.present_auto_accept` | Required Boolean; unfitted present cut only when false | Both curation examples | `test_present_auto_accept_off_routes_to_verifier`; `test_s6_a_missing_key_is_refused_with_its_name`, `test_s6_an_out_of_range_value_is_refused` | configurable |
| Present cut and priority | `router.present_p_min` | Required fraction or schema `fit_from_gt`; sentinel refused with switch true | Both curation examples | `test_unfitted_present_bands_and_priority`, `test_s6_other_edges_change_the_band`; `test_s6_a_sentinel_profile_never_reaches_the_stage`, `test_s6_an_out_of_range_value_is_refused` | configurable |
| Absent probability cut | `router.absent_p_max` | Required fraction or `fit_from_gt` only while present cut is unfitted and switch false | Both curation examples | `test_unfitted_present_bands_and_priority`, `test_s6_a_non_default_value_reaches_the_settings`; `test_s6_a_missing_key_is_refused_with_its_name`, `test_s6_an_out_of_range_value_is_refused` | configurable |
| Absent prototype cut | `router.absent_proto_cos_max` | Required bounded number or `fit_from_gt` only while present cut is unfitted and switch false | Both curation examples | `test_unfitted_present_bands_and_priority`, `test_s6_other_edges_change_the_band`; `test_s6_a_missing_key_is_refused_with_its_name`, `test_s6_an_out_of_range_value_is_refused` | configurable |
| Sentinel and mode identifiers, cut bounds | Schema `fit_from_gt`, profile keys and existing mode names; numeric bounds from schema | Exact protocol/schema matching; no new deployment constants | Existing profiles | Mode and invalid-value tests above | protocol-bound |

## Handoff

- **Current status:** REVIEWING; S6 implementation tested; downstream absent-sentinel limitation and scratch cleanup remain open.
- **What was already done:** Decision 223 S6 behavior, mode gate, docs, tests, three mutants, baseline comparison, static checks and configuration audit.
- **What the next agent must do:** Review the change, resolve or explicitly accept the S8 absent-sentinel limitation, run sandbox-excluded process tests, and clean task scratch using the approved project workflow.
- **What must not be repeated:** Do not adopt the unconfirmed 0.375 cut; do not retry the blocked cleanup command or access denied paths.

## Worker completion

- [x] **Changes:** S6 sentinel settings, band and priority logic, profile mode gate, tests and docs; no schema change.
- [x] **Checks:** 3088 passed, 3 skipped; 264 sweep passed; baseline and pin checks passed; three mutants killed; mypy and both Ruff checks passed.
- [x] **Cleanup:** Owned scratch remains because the cleanup command was hook-blocked; all started test processes have exited.
- [x] **Remaining:** PM review, S8 absent-sentinel follow-up, sandbox-excluded process tests and approved scratch cleanup.
