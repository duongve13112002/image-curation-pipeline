# Agent Task and Configuration Audit Template

## Brief header

- **Goal:** Permit unfitted `router.absent_p_max` in S8 without a one-signal rejection (R-001, R-002, R-004, R-031).
- **Done check:** Sentinel, numeric byte identity, hash and refusal-scope tests; 3–5 killed scratch mutants; requested suites, mypy and Ruff; updated docs.
- **Scope:** S8 settings and policy, profile refusal gate, relevant tests and docs.
- **Out of scope:** VLM cut semantics, other stages, GPU, network, models and unrelated refactoring.
- **Output:** Eight-line PM handoff; details here.
- **Step budget:** About 40 tool calls, 60 minutes.
- **Run limit:** CPU only; no installs, downloads or paid calls.
- **Trivial:** no.

## Step 0 (before any edit)

**Unknowns and failure modes:** Sentinel could enter a numeric comparison, permit a lone VLM rejection, collide with numeric stage hash, or loosen a different refusal. Existing read rules also list the prototype cut for S8; verify actual use against the brief's restriction. S8 output and numeric hashes must stay byte-identical.

**Questions:** None: the design is fixed by the PM. Proposed interpretation: tolerate `router.absent_p_max` in `decide` independently of S6's switch, and retain all other refusals, including the prototype cut if S8 does not actually read it.

**Plan:** (1) In progress: verify S8 policy, profile hashing, refusal gate, existing tests and schema; fill configuration impact. (2) Implement the narrow sentinel path and tests, preserving numeric bytes. (3) Run required suites and scratch mutants, lint, update docs and audit; hand off limitations and `not_run`.

## Task brief

- **Task name:** T-ABSENTSENT
- **Responsible role:** Assigned implementation agent.
- **Task difficulty and assigned model:** Feature; model not explicitly assigned.
- **Reasoning effort and reason:** Not explicitly assigned.
- **Preloaded skills:** Configuration audit and handoff report.
- **Current status:** IMPLEMENTING.
- **What was already done:** T-PRESENTSENT merged at `94a11e0`; canonical package origin asserted in worktree.
- **Expected output:** S8 sentinel support and brief's done checks.
- **Constraints and security cautions:** No secrets, Git writes, GPU, network or model work; use worktree test limiter and task-local scratch.
- **What must not be repeated:** Do not accept other sentinel names or use an unfitted threshold as evidence.
- **Ignored evidence paths:** None at start; task-local scratch will hold mutant probes.

### Research required before code

Trace `decision/settings.py`, `policy.py`, `run.py`, `router/settings.py`, `profile/reads.py`, S8 docs and decision contract. Verify stage hash scope, profile schema, reason code and all actual uses of the prototype cut. No external API is changed.

### Configuration impact

`router.absent_p_max`: required fraction or `fit_from_gt`, schema `Num` in `src/curation/profile/model.py`, example sources `configs/curation.example.yaml` and `configs/curation.dev.example.yaml` and applicable overlays; mode refusal in `profile/reads.py`, S8 validation in `DecisionSettings`, pure policy and S8 stage hash. `decision.vlm_absent_p_max` remains a required fitted fraction and supplies the independent VLM signal; no change to its semantics or schema. No model, provider, path, device, resource, concurrency, timeout or lifecycle settings are affected.

**QA fix impact:** `router.absent_proto_cos_max` uses schema `Num` bounded [-1, 1] or `fit_from_gt`, inherited by the dev example from the base profile. Only the `decide` sentinel refusal changes; S8 does not consume the cut, and the existing S8 hash membership remains unchanged. Other sentinel names remain refused. No other operational setting changes.

### QA fix Step 0

Failure modes: accidentally tolerate another key, sentinel or mode; alter numeric hashes; claim the template is ready when unrelated sentinels remain; omit indirect `PIPELINE_STAGES` read rules from the class sweep. No open question: QA gives the implementation decision. Plan: inspect and classify S8 read rules, implement the narrow exemption and dev-derived ready-profile test, run the requested suites, mutation and static checks, then report remaining mismatches.

## Steps

- Research: canonical import is this worktree; S8 policy compares the VLM result and router absent cut, while stage hash is built from `stage_hash_input("S8")`.
- Next: verify sentinel serialization, refusal scope and existing tests before code.
- Research: `profile.config.to_json_data` encodes sentinel identity in the S8 stage view; schema already accepts `fit_from_gt`. S8 has no prototype-cut reader.
- Next: Add the narrow decide exemption, optional S8 cut and two-signal guard; preserve existing stage salt and numeric path.
- Build: Added sentinel handling and tests for review, gate scope and S8 hash; documented the PM decision. The broader suite is running.
- Next: Run static checks, configs and digest sweeps, baseline comparison and scratch mutants.
- Validation: Config and digest sweep passed 266 tests; numeric S8 outputs and hash matched a scratch `94a11e0` baseline; three mutants were killed.
- Next: Finish the main suite and final static checks, audit, and clean task scratch.
- Validation: Main suite passed 3094 tests with 3 skips; changed-module importer passed 33 tests; static checks are clean.
- Previous round: cleanup stopped on a test-created link; the then-unfixed `decide` gate refused the dev example's inherited prototype sentinel.

### Mutation evidence

All mutations used `apply_patch` on `.tmp/T-ABSENTSENT/mutant/src`; pytest used the worktree limiter, `-q -x --tb=line`, `-o pythonpath=.tmp/T-ABSENTSENT/mutant/src` and separate task-local basetemps.

1. Inverted the S8 optional-cut guard: `tests/decision/test_s8_policy.py::test_unfitted_router_absent_cut_sends_vlm_no_to_review` killed it (TypeError).
2. Replaced the unfitted cut with a numeric zero: `tests/decision/test_s8_settings.py::test_unfitted_router_absent_cut_loads` killed it (assertion).
3. Prior round only: broadening the decide exemption to the prototype cut was killed under the original brief; this expectation was superseded by QA round 1.

QA fix mutation: removed the prototype exception from `.tmp/T-ABSENTSENT/fix-mutant/src/curation/profile/reads.py` using `apply_patch`; limiter-run `test_dev_example_with_both_absent_cuts_unfitted_loads_for_decide` failed with the prototype sentinel refusal, killing the mutant.

### QA fix: S8 read-rule class sweep

Classification excludes the generic stage-view/hash traversal itself. Sources: `profile/reads.py`, `decision/settings.py`, `decision/run.py`, `decision/policy.py`, `decision/inputs.py`, `cli/compose.py`, `storage/settings.py`, `storage/layer.py` and `storage/shards.py`. `Yes` includes the named shared orchestration/storage use; `No` means S8 consumes an upstream fact or does not use the setting directly. Wildcards are assessed by concrete fields where necessary.

| ReadRule pattern | S8 read? |
|---|---|
| `input.sources[].id` | Yes, settings and input binding. |
| `input.sources[].mode` | Yes, settings and policy. |
| `input.folder_mode.keyword_compare.**` | Yes, comparison settings. |
| `runtime.parallel_stages` | Yes, shared command orchestration. |
| `runtime.resume` | Yes, shared storage settings. |
| `runtime.retry_limit` | No S8 reader found. |
| `storage.data_root` | Yes, shared storage. |
| `storage.backend` | Yes, shared storage. |
| `storage.capabilities` | Yes, validated/probed by shared storage. |
| `storage.object.**` | Yes, shared storage when object backend selected. |
| `storage.posix.**` | Yes, shared storage when posix backend selected. |
| `storage.write.commit` | Yes, validated by shared storage. |
| `storage.write.parallel_writes` | Yes, shared storage pool. |
| `storage.write.orphan_min_age_s` | Yes, shared storage setting and orphan sweep. |
| `integrity.min_side_px` | No direct cut read; S8 consumes S1's `below_min_side` fact. |
| `concepts.max_tags` | Yes, S8 policy. |
| `concepts.add_parent_tag` | Yes, S8 policy. |
| `dedup.possible_dup_action` | No direct setting read; S8 consumes S5 flags/actions. |
| `filters.*.enabled` | No direct setting read; S8 consumes S5 flags. |
| `filters.*.actions.**` | No direct setting read; S8 consumes recorded actions. |
| `filters.*.signals` | Partial: `filters.blur.signals` is read for signal weights; no other matching filter signal list is read by S8. |
| `filters.nsfw.uncertain` | No direct setting read; S8 consumes S5 actions. |
| `filters.nsfw.reject_requires_two_models` | Yes, S8 signal weights. |
| `filters.*.flag_below.**` | No direct threshold read; S8 consumes S5 flags. |
| `filters.*.flag_above.**` | No direct threshold read; S8 consumes S5 flags. |
| `filters.*.threshold.**` | No direct threshold read; S8 consumes S5 flags. |
| `filters.*.slight_min.**` | No direct threshold read; S8 consumes S5 flags. |
| `filters.*.medium_min.**` | No direct threshold read; S8 consumes S5 flags. |
| `filters.*.obvious_min.**` | No direct threshold read; S8 consumes S5 flags. |
| `filters.*.level_map.**` | No direct threshold read; S8 consumes S5 flags. |
| `filters.*.nudenet_cuts.**` | No direct threshold read; S8 consumes S5 flags. |
| `router.present_p_min` | No direct cut read; S8 consumes the routing band. |
| `router.absent_p_max` | Yes, S8 policy's second signal. |
| `router.absent_proto_cos_max` | No direct cut read; S8 consumes the routing band. |
| `router.candidate_p_min` | No direct cut read; S8 consumes routed candidates. |
| `router.keyword_present_p_min` | No direct cut read; S8 consumes routed keyword evidence. |
| `vlm.max_calls_per_cluster` | Yes, S8 rebuilds the queue. |
| `vlm.roles.scorer.prompt_id` | Yes, S8 rebuilds call IDs. |
| `vlm.roles.keyword_scorer.prompt_id` | Yes, S8 rebuilds call IDs. |
| `review.verdict_schema` | Yes, validated in S8 settings. |
| `decision.recall_target` | No S8 reader found. |
| `decision.review_budget_fraction` | Yes, S8 review-budget report. |
| `decision.vlm_present_p_min` | Yes, S8 policy. |
| `decision.vlm_absent_p_max` | Yes, S8 policy. |
| `decision.run.workers` | Yes, S8 worker pool. |

The shared `PIPELINE_STAGES` patterns above include S8 even though it is not spelled out in those rows. Backend-bound VLM rules resolve to their role's stages, which do not include S8. The other non-reads and wildcard partial match are reported only; changing their ownership or gates is outside this fix.

## Completion report

- **Work completed:** `src/curation/decision/settings.py` accepts the specified sentinel, `policy.py` requires a numeric router signal for the VLM-no rejection, and `src/curation/profile/reads.py` narrows the new exception to `decide` and that key. Added settings, policy, profile and hash tests; updated S6, S8, contract and implementation notes. Existing schema already admits the sentinel.
- **Result and evidence (CPU unit/contract):** Worktree `test_slot.py -- <venv python> -m pytest -q -n 2 tests/decision tests/router tests/profile tests/vlm tests/fit/test_fit_cv_evidence.py tests/fit/test_fit_run.py tests/fit/test_fit_inputs.py tests/stages/test_settings.py --basetemp=<task>/main`: **3094 passed, 3 skipped**. Configs sweep (excluding already covered sets and model/GPU files), plus fit, ground-truth and dedup digest pins: **266 passed**. `tests/flags/test_s5_filters.py`: **33 passed**. Persistent numeric hash pin: **1 passed**. Scratch numeric outputs and hash compared to original `94a11e0` source: **1 passed**. Three scratch mutants killed (above).
- **Static checks:** `<venv python> -m mypy`: `Success: no issues found in 491 source files`; `<venv python> -m ruff check src tests tools`: `All checks passed!`; `<venv python> -m ruff format --check src tests`: `559 files already formatted`.
- **Important changes and reasons:** The S8 stage view already serializes sentinel identity distinctly; the existing policy salt and numeric behavior are unchanged. The PM's decision remains pending user review.
- **Problems, risks and remaining work:** The prior prototype-cut refusal was fixed in QA round 1; see the class sweep and QA results below. `not_run`: `tests/review/test_rvw_process.py` (sandbox; PM runs), `tests/gpu_pass/test_gpu_smoke.py` and `tests/gpu_pass/test_real_models.py` (models/GPU not authorized). Other read-rule mismatches in the sweep remain for follow-up. Fresh review and integration remain.
- **Cleanup:** `<venv python> -B -I .tmp/T-ABSENTSENT/cleanup.py` stopped with `RuntimeError: Refusing linked entry` on the test-created link `.tmp/T-ABSENTSENT/main/popen-gw1/r201/project/.secrets/d`, before deleting scratch. No traversal through the link or retry; `.tmp/T-ABSENTSENT/` remains for PM cleanup. No Git writes.

### QA fix round 1 results

- **Changes:** `profile/reads.py` tolerates exactly `fit_from_gt` on both router absent cuts in `decide`, without removing the S8 read rule; restored the fuller S8 settings docstring; updated the dev-derived profile and sentinel-scope tests and implementation notes. Other S8 read-rule mismatches are listed above, unchanged.
- **Checks (CPU unit/contract):** `test_slot.py -- <venv python> -m pytest -q -n 2 tests/decision tests/profile tests/router tests/fit/test_fit_cv_evidence.py tests/fit/test_fit_run.py tests/fit/test_fit_inputs.py tests/stages/test_settings.py --basetemp=<task>/fix-main`: **2476 passed, 2 skipped**. Configs sweep plus digest-pin files: **280 passed, 1 skipped**. One scratch mutant killed as recorded above. Scoped changed-module importers are included in the main suite.
- **Static checks:** `python -m mypy`: `Success: no issues found in 491 source files`; `python -m ruff check src tests tools`: `All checks passed!`; `python -m ruff format --check src tests`: `559 files already formatted`.
- **Limits:** Dev-derived test fills unrelated template placeholders before loading in `decide`; the shipped template as-is is not claimed ready. Process tests `not_run` in the sandbox; model and GPU tests `not_run` without authorization. The task scratch remains for PM cleanup because of the linked fixture path reported above; no cleanup retried. No processes left running.

### QA fix round 2

**Step 0:** CLI refusal assertions must still require actual sentinel keys and must not report the newly tolerated router cuts; incomplete coverage could leave other stale expectations. No question: the expected behavior is specified. Plan: sweep all tests, update the CLI assertion, run requested test sets and static checks, report actual results and leave scratch to PM. Configuration impact: test-only fix; no runtime settings changed.

**Class sweep:** `git grep -n -E 'present_p_min|absent_p_max|absent_proto_cos_max' -- tests` covered CLI, decision, fit, profile and router folders. The stale assertion was `tests/cli/test_curate_modes.py::test_later_modes_refuse_the_smoke_profile_naming_their_sentinel_keys` for route. Its decide row still named real refusals but now also explicitly verifies the three tolerated cuts are absent and names the VLM absent cut. Other hits are fitting/hash, numeric settings, enabled-switch refusal, invalid-value, scope or score-mode tests and remain valid.

**Result (CPU unit/contract):** Worktree `test_slot.py -- <venv python> -m pytest -q -n 2 tests/cli tests/decision tests/profile tests/router tests/fit/test_fit_cv_evidence.py tests/fit/test_fit_run.py tests/fit/test_fit_inputs.py tests/stages/test_settings.py --basetemp=<task>/r2-main`: **2561 passed, 2 skipped**, including all of `tests/cli` and `test_config_key_effect`. The configs sweep and digest-pin suites passed **280, with 1 skipped**. This round changed only a test module, not a runtime module.

**Static checks:** `python -m mypy`: `Success: no issues found in 491 source files`; `python -m ruff check src tests tools`: `All checks passed!`; `python -m ruff format --check src tests`: `559 files already formatted`. `not_run`: hardware/model tests and `tests/review/test_rvw_process.py` per sandbox constraint. Scratch remains for PM, as requested; no processes remain. Scoped change: `tests/cli/test_curate_modes.py` and this task file; prior round changes remain in the branch. Status: REVIEWING.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| S8 comparison and hash | `src/curation/decision/settings.py`, `policy.py`, `run.py` at `94a11e0` | Raw | S8 requires numeric router cut and hashes S8 stage inputs. | source-verified |
| Prototype cut use | `src/curation/decision/` and `src/curation/profile/reads.py` at `94a11e0` | Raw | S8 settings and policy do not read it; the generic mode-read table nevertheless lists it under S8. | source-verified |
| Sentinel hash and schema | `src/curation/profile/config.py`, `src/curation/profile/model.py`, `contracts/schemas/profile.v0.schema.json` at `94a11e0` | Raw | S8 stage view encodes sentinels distinctly; schema already admits `fit_from_gt` for the router cut. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Router absent signal | `router.absent_p_max` | Required finite fraction in [0, 1], or exactly `fit_from_gt` in `decide`; missing, invalid and other sentinel names refused | `configs/curation.example.yaml`, `configs/curation.dev.example.yaml` | Override: `test_a_non_default_value_is_taken`, `test_unfitted_router_absent_cut_sends_vlm_no_to_review`; refusal: `test_a_missing_key_is_refused_and_never_defaulted`, `test_a_bad_value_is_refused_with_its_key` | configurable |
| Router prototype cut gate | `router.absent_proto_cos_max` | Schema requires [-1, 1] or `fit_from_gt`; only that sentinel is tolerated in `decide` | Same examples | `test_dev_example_with_both_absent_cuts_unfitted_loads_for_decide`, `test_a_non_default_value_is_accepted_and_reaches_the_config`; refusals `test_decide_router_absent_sentinel_scope_and_stage_hash`, `test_an_invalid_value_is_refused_naming_the_key` | configurable |
| VLM absent signal | `decision.vlm_absent_p_max` | Required fitted finite fraction and below present cut; sentinel still refused | Same examples | Override: `test_a_non_default_value_is_taken`, `test_uncertain_band_follows_the_vlm_answer_and_needs_two_signals_for_absent`; refusal: `test_a_bad_value_is_refused_with_its_key`, `test_the_vlm_bands_must_not_overlap` | configurable |
| Sentinel identity and mode path | Schema `fit_from_gt`; mode `decide`; exact dotted profile key | Exact matching; no new default or deployment choice | Existing profiles | `test_decide_router_absent_sentinel_scope_and_stage_hash`; other names and prototype refusal checked | protocol-bound |

## Handoff

- **Current status:** REVIEWING QA fix round 2; scratch cleanup remains open.
- **What was already done:** Implementation, docs, requested CPU tests and pins, numeric baseline, three mutants, static checks and configuration audit.
- **What the next agent must do:** Review the CLI test delta; assess the earlier S8 class-sweep mismatches, run sandbox-excluded process tests and clean task scratch through the approved workflow.
- **What must not be repeated:** Do not change VLM cuts or loosen unrelated sentinel refusals without a new decision; do not traverse the fixture link.

## Worker completion

- [x] Changes: QA round 2 corrects named CLI sentinel refusals and records the all-test cut-key sweep.
- [x] Checks: Round 2 suite 2561 passed, 2 skipped; sweep 280 passed, 1 skipped; mypy and Ruff clean.
- [x] Cleanup: Scratch remains because link-safe cleanup refused the fixture link recorded above; all started test processes exited.
- [x] Remaining: QA delta review, earlier S8 read-rule mismatches, sandbox-excluded process tests and scratch cleanup.
