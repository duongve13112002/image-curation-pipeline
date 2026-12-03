# T-AF-10: S8 verdict validity and identity

## Brief header
- **Goal:** R-001, R-002, R-030, R-031; decisions 671, 672, 675, 678, 685, 686. Fix F-066, F-074, PF-018 and production S8 salt; pin F-063 judgement.
- **Done check:** four reproductions, serial equality, changed-branch regressions, 3–8 killed mutants, both mypy platforms, ruff and selected fast tests; audit and handoff.
- **Scope:** decision, profile reads, S8 hash readers, related tests, changed digest pins, this file. No commit or network, GPU, downloads, paid calls, or apply execute.
- **Output:** report under eight lines. **Step budget:** about 80 calls. **Run limit:** about two hours. **Trivial:** no.

## Step 0
- **Unknowns and failure modes:** stage view has many shared readers; removing too much breaks resume correctness; full profile remains recorded in output; free-style empty keeps must remain valid; tag truncation must preserve verdict order and generated-tag provenance.
- **Questions:** none pending: decision 675 resolves dissent and operational hash scope. Recommendation for stale empty keep: retain an already tagged decision; an empty keep remains valid for genuinely untagged decisions.
- **Plan:** (1) classify all S8 key groups and readers; (2) copy and adapt four reproductions, fix validity and hash identity; (3) run regressions, mutations, typing/lint and record audit and handoff. Finish when the brief's checks pass.
- **F-063 rebuttal:** decision 675 explicitly retains a dissenting panel in the queue; the audit expectation of an applied keep is incorrect. A kept-in-doubt item remains uncertain with `UNCONFIRMED_REJECT` and `second_judge`; an already queued review stays review.
- **Must-fix:** all four requested findings and the production salt are within the goal; no discretionary P3 work is included.

### S8 key and hash sweep (pre-fix)

| Keys / source | Class | Current hash and intended hash |
|---|---|---|
| `input.sources[].id`, `input.sources[].mode`, `input.folder_mode.keyword_compare.**` | result | S8 view and stage hash |
| `integrity.min_side_px`, `concepts.max_tags`, `concepts.add_parent_tag`, `dedup.possible_dup_action` | result | S8 view and stage hash |
| `filters.*.enabled`, `actions.**`, `signals`, `nsfw.uncertain`, `nsfw.reject_requires_two_models`, fitted threshold groups in `reads._FILTER_THRESHOLDS` | result | S8 view and stage hash |
| `router.keyword_auto_accept`, `absent_p_max`, `absent_proto_cos_max`, `candidate_p_min`, `candidate_strong_p_min`, `keyword_present_p_min` | result | S8 view and stage hash |
| `vlm.max_calls_per_cluster`, `stage.chunk_set`, `stage.calibration_use`, `stage.calibration_sha256`, `roles.scorer.prompt_id`, `roles.keyword_scorer.prompt_id` | result | S8 view and stage hash |
| `review.verdict_schema`, `decision.recall_target`, `review_budget_fraction`, VLM cuts, `reject_min_judges`, `user_reject_final`, `uncertain_action.**`, `probe.**` | result | S8 view and stage hash; fitted probe also has policy salt |
| `decision.run.workers` | operational | currently S8 view; exclude from S8 view, retain whole-profile provenance hash |
| `purpose` | result / execution authority | production marker in S8 stage salt; full profile hash in row provenance |
| `runtime.parallel_stages`, `runtime.resume`, `runtime.retry_limit`, `storage.data_root`, `storage.backend`, `storage.capabilities`, `storage.object.**`, `storage.posix.**`, `storage.write.commit`, `storage.write.parallel_writes`, `storage.write.orphan_min_age_s` | result by conservative T-AF-06 classification | S8 view and stage hash; do not infer unproven operational equivalence |
| other keys not classified operational | result | existing owner-stage view; production full-profile salt currently binds all, replace with S8 result view |

Readers: `DecisionSettings.from_config` calls `stage_hash_input("S8")`; `Config.stage_hash_inputs` constructs the same views for all stages. `DecisionSettings.from_values` owns production salt, consumed by `decision.run` resume/writer and decision rows; other callers may supply stage input directly. `config_hash` is full-profile provenance, not S8 identity after this change. The production marker remains as a result-bound purpose distinction, without the full-profile digest.

## Task brief
- **Task name:** T-AF-10. **Responsible role:** implementer. **Assigned model/effort:** inherited, not explicitly set.
- **Current status:** in progress. **What was already done:** audit and user judgement supplied. **Expected output:** see done check. **Constraints:** see brief header. **What must not be repeated:** no real services, credentials, or other workers' state.
- **Ignored evidence paths:** four audit reproductions under `.tmp/auditv/` in the parent project; copied scenarios serve as test evidence.

### Research required before code
Audit rows and four reproductions, decision policy, profile reads and T-AF-06 classification, decision 291, S8 stage documentation, digest pin suites. No external API changes.

### Configuration impact
`curation.profile` validates all profile values; `configs/curation.example.yaml` supplies examples. `decision.run.workers` remains a required positive integer and controls concurrency, but leaves S8 identity; `concepts.max_tags` remains nullable or positive and limits reviewed tags. All other settings keep existing schema and ownership; no provider, device, model, resource, endpoint, lifecycle or path setting is added. Whole-profile `config_hash` remains recorded. Result keys are listed in the sweep; unclassified keys remain result-bound. An S8 policy version bump is needed because verdict behavior changes.

## Steps
- Step 0: research and classification recorded before runtime edits. Next: reproduce and implement.
- Step 1: four scenario regressions pass (7 tests); verdict limit and stale guard added, worker excluded from S8 views, production salt removed, policy version bumped. Next: digest pins, broad checks, mutation and audit.
- Step 2: remeasured four S8 input pins (worker excluded), v9/v12 stage pins (input and policy version), synthetic stage pin (policy version), and aggregate stage-input pin (S8 input). Linux mypy passed; two tag-cap mutants killed; remaining slot runs in progress.
- Step 3: 3/3 policy mutants killed, each loading and asserting its scratch module origin. Both mypy platforms pass; ruff check and format check pass on changed Python files. Final slot selections are running.
- Step 4: production keeps a constant purpose marker, preserving smoke/production separation without salting operational values. The previous export identity test asserted the old full-profile salt and was updated; final slot selections rerun after that change.
- Step 5: final decision/profile selection 383 passed; final dependent selection 335 passed. Scratch cleanup of `.tmp/pmb` was denied by the command policy; it was not retried.
- **Noticed, not done:** production S9 export checks each stored row's complete `config_hash` (`src/curation/export/run.py:131`), so a reused S8 shard from another worker count can still be refused by export. Changing S9 provenance validation is outside this task's scope and needs a separately tested design.

### PM test selection
Final slot selections: `tests/decision/`; `tests/profile/test_f074_s8_workers.py`, `test_pf018_s8_identity.py`, `test_t032_fix1_identity.py`, `test_examples_and_modes.py`; `tests/fit/test_probe_confirm_pins.py`, `test_production_loader_guard.py`; `tests/flags/test_s5_filters.py`; `tests/gpu_pass/test_gpustart_fix1.py`; `tests/router/test_member_via.py`, `test_refitfix_sentinel.py`; `tests/stages/test_settings.py`; `tests/vlm/test_vlmcal_binding.py`; `tests/export/test_devprov_export.py`. Earlier selection also ran `tests/profile/test_config_key_effect.py`. PM additionally runs the configs sweep, digest-pin suites and all tests importing changed modules.

Mutants: remove stale-empty guard; remove tag limit; permit one extra tag. Each killed by `test_f066_verdict_validity.py`, with scratch `curation.decision.policy` origin asserted in the pytest plugin. Limiter commands used `.tmp/pmb/m0/test_verdict.py`, `m1/test_verdict.py`, `m2/test_verdict.py`, respectively.

## Completion report
- **Work completed:** policy verdict cap and stale-empty handling; S8 worker exclusion and production purpose-only marker; four audit regressions and updated digest pins and dependent tests.
- **Result and evidence:** unit/CPU: four copied scenarios initially 7 passed; config sweep and earlier decision selection 410 passed; final decision/profile selection 383 passed, dependent selection 335 passed. Scratch mutation: 3 killed / 3, module origin asserted. `python -m mypy` and `python -m mypy --platform linux`: `Success: no issues found in 761 source files`. `python -m ruff check` on changed Python files: `All checks passed!`; `python -m ruff format --check` on changed Python files: `12 files already formatted`. `git diff --check`: passed. Slot command shape and selections are those in the brief and PM test selection above; final basetemps `.tmp/pmb/af10c` and `.tmp/pmb/af10d`.
- **Important changes and reasons:** production purpose marker retained to prevent smoke/production shard reuse; full-profile digest no longer alters S8 identity. F-063 rebutted per decision 675; no dissent policy weakened. Hash pins remeasured only after input or salt changed, as annotated next to pins.
- **Problems, risks and remaining work:** production S9 export may refuse reused rows after operational-only config changes, as above. Scratch `.tmp/pmb` remains: recursive removal was blocked by command policy, not retried. Full PM selection, real GPU, network, paid calls, downloads, apply execution and independent review: `not_run` (outside worker scope or prohibited). First dependent selection had one obsolete production-hash assertion; updated and rerun 335 passed. Git: scoped changes and task file uncommitted; a pre-existing restricted-path deletion was not touched. No commits.

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Findings and judgement | `tasks/active/T-AUDIT1201.md`; `tasks/DECISIONS_INDEX.md` 291, 675 | raw | Dissent remains queued; workers are operational | documented |
| Verdict and hash behavior | `src/curation/decision/policy.py`, `settings.py`, `src/curation/profile/reads.py`, `load.py`; `docs/stages/S8-policy.md` | raw | Verdict misses limit and stale guard; S8 view and production salt bind workers | source-verified |
| Audit scenarios | `.tmp/auditv/repro-av03/test_f_063.py`, `.tmp/auditv/repro-av04/test_f_066.py`, `test_f_074.py`, `.tmp/auditv/repro-av14/test_pf_018.py` | raw | Four described scenarios | source-verified |
| Requested document | `docs/stages/S8-decide.md` | raw lookup | absent; actual document is `S8-policy.md` | source-verified |

### Configuration audit
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Worker scheduling and exclusion from S8 identity | `decision.run.workers` | `DecisionSettings._int`, >= 1 | `configs/curation.example.yaml` | `test_worker_count_preserves_s8_hash`, `test_worker_count_does_not_invalidate_s8`, `test_a_non_default_value_is_taken`; `test_a_bad_value_is_refused_with_its_key` (0 / 1.5) in `tests/decision/test_s8_settings.py` | configurable |
| Reviewed keep tag limit | `concepts.max_tags` | `DecisionSettings.from_values`, null or integer >= 1 | `configs/curation.example.yaml` | `test_review_keep_respects_tag_limit`, `test_a_non_default_value_is_taken`; `test_a_bad_value_is_refused_with_its_key` (0), `test_a_missing_key_is_refused_and_never_defaulted` | configurable |
| Existing tags protected from an empty reviewed keep; empty free-style keep allowed | verdict and decision input contract | `_apply_one` stale guard; `verdicts.check_row` validates verdict rows | not profile-configurable | `test_old_unrouted_verdict_does_not_erase_routed_tags`, `test_empty_keep_for_unrouted_item_is_valid` | safety-bound |
| S8 result hash and updated policy salt | S8 result read rules; `POLICY_SALT` | profile validation and canonical stage input; v12 forces recompute | all example profiles | worker and production-salt regression tests; `test_the_stage_hash_follows_the_stage_view_only` | protocol-bound |
| `config_hash` | entire validated profile | profile loader | all example profiles | `test_production_salt_ignores_full_profile_hash` distinguishes provenance from identity | artifact-bound |

## Handoff
- **Current status:** REVIEWING.
- **What was already done:** requested runtime changes, audit scenarios, digest pins, 3/3 mutations, static checks and final 383/335-test selections.
- **What the next agent must do:** PM review and full selection; triage production S9 provenance limitation and remove `.tmp/pmb` under permitted tooling.
- **What must not be repeated:** do not rerun identical checks needlessly or perform prohibited live work; no user data or services used.

## Worker completion

- [x] **Changes:** F-063 dissent regression, F-066 verdict validity, F-074/PF-018 S8 worker identity, production purpose marker and affected digest pins.
- [x] **Checks:** Final selections 383 and 335 passed; 3/3 mutants killed; both mypy platforms and ruff passed.
- [x] **Cleanup:** No processes remain from the completed commands. Removal of `.tmp/pmb` was blocked by command policy; scratch remains for permitted cleanup.
- [x] **Remaining:** PM review and full selection; production S9 can refuse reused rows when the full profile hash changes. No commit was made.
