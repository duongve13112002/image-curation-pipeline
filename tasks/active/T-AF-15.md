# Agent Task and Configuration Audit Template

## Fix round 1

### QA continuation Step 0 (approved)

Must-fix: exact identity groups across blocks, medoid and ANN candidate ordering; preserve HEAD matmul for singleton descriptors and unchanged artifact pins. Research: `git show HEAD:src/curation/dedup/search.py` and `clusters.py` confirms both score with blocked matrix products; prior round notes identify the owner and tests. Risk: canonical member may occur after another group member, so canonical scores must be available before top-k truncation; ANN can order only its returned candidates. Plan: (1) implement byte-key groups and canonical scores without changing singleton products; (2) verify wave and identity regressions in a slot; (3) run scratch mutants, lint and audit. No new configuration settings; earlier configuration-impact inventory remains applicable. R-005, R-030, R-031.

Progress: restored HEAD's block matrix products, drafted centred-descriptor byte groups with lowest-path canonical scores for exact, medoid and returned ANN candidates, and added 12-seed tests plus singleton score-byte comparison. Mixed-wave cutoff calculation now includes the difference between the longest admitted return window and each participant's own window. No final-byte tests have run yet; current evidence is provisional.

Progress: the main final-byte CPU batch is running without a reported failure through 75%; four scratch-copy mutants, including the two reviewer survivors, are queued. A HEAD stage-hash comparison probe is prepared. Source diff shows the earlier worktree patch already added separate hash-tie, exact-tie and medoid-rule identifiers relative to HEAD; this continuation has not changed `stagehash.py`.

Progress: main slot batch completed `286 passed in 392.41s`; the scratch-copy mutation batch completed `4 passed in 2.15s`, killing both reviewer survivors and the canonical-rank and top-k-rank mutants with production and scratch import origins asserted. The second importer/HEAD-hash batch remains queued or running. Final-byte Ruff: `All checks passed!`; format: `8 files already formatted`.

### QA continuation completion report

Work: exact NumPy and Torch preserve HEAD block matmul and group byte-identical centred vectors before top-k, using the smallest occurrence path's original block score. Medoid uses the same group score rule; zero-centroid selects the smallest path. FAISS orders identical returned candidates by their canonical returned member's score and path; it remains approximate and does not enumerate candidates omitted by the index. S3-only, S4-only, mixed windows, cutoff observation, missing reservation, equal-budget admission, exception hand-off, and the profile cross rule have CPU-double or unit regressions. Mixed stop cutoff includes the difference between the largest admitted window and the participant's window.

Final-byte CPU results: changed paths and first importer selection `286 passed in 392.41s`; second importer selection and HEAD comparison `328 passed, 2 skipped in 475.93s`; configuration-settings audit `328 passed in 10.55s`. All used the project interpreter through `tools/agent-workflow/test_slot.py`, `-q --tb=line -p no:cacheprovider -o pythonpath=`, and `.tmp/pmb/af15j`, `.tmp/pmb/af15j2`, `.tmp/pmb/af15jc`, respectively. The user-specified configuration sweep, digest-pin suites, and PM 156-file rerun were not run here. Scores for a nonduplicate fixture are byte-equal to the HEAD block-matmul expression on both backends. Tests cover 12 seeds on exact NumPy/Torch, medoid and zero-centroid, and returned ANN candidates, plus the supplied reviewer reproduction.

Scratch mutation command used the same limiter and options on `.tmp/af15j_mutants/test_mutants.py`, `--basetemp=.tmp/pmb/af15jm`: `4 passed in 2.15s` means 4/4 mutants killed. Mutants: admission `<=` to `<`; remove exception-path `owner.release()`; select the largest path as descriptor canonical; reverse exact top-k path rank. Each executes a scratch copy of only its mutated module and asserts both scratch and production origins.

HEAD comparison used fixed library identities and is recorded in `.tmp/af15j_mutants/head_hashes.txt`: center is unchanged (`6a7869a75b4d633be9d712c50bfa31b70eea3b6ad2e5c313119029176409cb1d`). Four previously changed pins differ from HEAD, not from this continuation: exact pairs `5ad5b4e40c03bf78a1da4f16ed176185acd2995892b6a923b93f7dcd1eed4d02` -> `bc05142696559143ff55ed45dbbc5cf7bc048847ffd1a696183a940fef3d8968` due to prior hash and exact path-tie rule identifiers; ANN pairs `f9e84c36936a02e03d86b0b15fbe266e7f7b24daac37d7d73802ec040d6d83b9` -> `f2d7a381ca7ba69007fd98b654e39c78be4f9509ebb60fd69f3bc4f8eff2888a` due to the prior hash-tie identifier; recall `6c3bf1dd3c03d5f17a7775b681487d00e00d3da3729a93d28e1a1ba562b40007` -> `550c286a9c58c2a7cd75ce7dd40fe1a21169389e91adfdaf705f1037ef59af88` due to the changed ANN pair identity and prior exact-tie identifier; clusters `125a9b6dfdacddbd5b7be93ad983840a98c52eb8f96052ec38f15b3703116b47` -> `67f89fcf8fb1c669fa905ec4e02bc66f3246e0b749d05099c0a67c57c70c6527` due to the prior medoid-tie rule identifier. `stagehash.py` was not changed in this continuation.

Ruff over `src/curation/dedup/search.py src/curation/dedup/clusters.py src/curation/cli/compose.py src/curation/gpu_pass/wave_vram.py src/curation/concepts/schedule.py tests/dedup/test_medoid_order_repro.py tests/cli/test_s3_s4_reservations.py tests/profile/test_s4_reservation_cross.py`: `ruff check` output `All checks passed!`; `ruff format --check` output `8 files already formatted`. `git diff --check` on tracked changed runtime files passed with no output. No commit.

Limits: descriptor identity grouping keeps byte keys in memory proportional to the descriptors scanned; its peak memory and throughput were not benchmarked. The existing `max_resident_gb` check covers loaded descriptor matrices, not this new auxiliary dictionary. FAISS remains approximate and cannot rank descriptors it did not return. CPU doubles are not allocation evidence. Real GPU allocation and smoke are **not_run**, decision 682. Two tests skipped in the second batch; their reasons were not printed by the requested quiet command. Test basetemps `.tmp/pmb/af15h`, `af15h2`, `af15j`, `af15j2`, `af15jc`, and `af15jm` remain for the PM: the prior removal attempt was rejected by execution policy and this brief says leave basetemps that cannot be deleted. Scratch mutant and hash evidence remain under `.tmp/af15j_mutants/`. All submitted commands exited.

### Configuration audit — QA continuation

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal test | Class |
|---|---|---|---|---|---|
| S3 text reservation and compute | `models.<text>.vram_gb`, `concepts.run.compute` | positive finite model value; GPU budget cross check | base/dev profiles | `test_a_non_default_value_is_accepted_and_reaches_the_settings`, `test_the_text_tower_that_does_not_fit_the_vram_budget_is_refused_only_for_gpu` in `test_s3_settings.py` | configurable |
| S4 reservation and device budget | `dedup.candidate_search.vram_reservation_gb`, `runtime.vram_budget_gb`, `runtime.gpus` | positive finite, reservation no larger than per-device capacity, paired step fields | base/dev profiles | `test_reservation_override`, `test_bad_reservation_refused`, `test_missing_reservation_refused`, `test_s4_reservation_at_and_above_budget`, `test_incomplete_gpu_admission_is_refused`, `test_reservations_equal_budget_share_wave` | configurable |
| Return windows and stop settlement | `concepts.run.worker_exit_timeout_s`, `gpu_pass.worker_exit_timeout_s`, `runtime.teardown_timeout_s` | worker-bound measured values, existing positive bounds | base/dev profiles | `test_wave_uses_admitted_return_windows`, composed S3 reviewer control, `test_an_unmeasured_worker_key_loads_and_is_refused_where_s3_builds_its_workers`, `test_a_sentinel_in_a_worker_key_loads_and_is_refused_by_the_s2_worker_bounds`, GPU settings override/refusal tests | configurable |
| Baseline, tolerance, poll and query | `runtime.vram_check.before`, `.after_must_match_baseline`, `.tolerance_mb`, `.wait_timeout_s`, `.poll_s`, `.query_timeout_s` | existing strict types, bounds and before/after cross rule | base/dev profiles | GPU `test_a_non_default_value_is_accepted_and_reaches_the_settings`, `test_an_invalid_value_is_refused_naming_the_key`, `test_vram_check_after_needs_before`; `test_unsettled_wave_reports_cutoff_return_check` | configurable |
| Descriptor identity, score, path ranks, 0/1 counts and padding | byte key and relative-path ordering; S4 artifact rule identifiers | byte comparison; no typed tolerance | algorithm/artifact contract | 12-seed exact, medoid, zero and ANN tests, singleton score bytes and 4 mutations | protocol-bound; artifact-bound; test-only |
| Descriptor matrix storage limit | `dedup.candidate_search.max_resident_gb` | positive config and existing matrix-byte refusal | base/dev profiles | existing `test_s4_reservation` does not cover dictionary peak; no memory measurement | configurable; auxiliary memory limit remains an open risk |

### Handoff — QA continuation

**Current status:** REVIEWING; CPU checks passed, with auxiliary grouping memory unmeasured and the PM's requested suite still pending.

**What was already done:** Restored HEAD nonduplicate scoring, implemented identity grouping, wave timing and cutoff tests, 942 CPU passes with 2 skips, and four killed mutants; four pre-existing S4 hashes differ from HEAD for the recorded reasons.

**What the next agent must do:** Review auxiliary grouping memory and cutoff/ANN lifecycle, run the PM's specified 156-file/configuration/digest selection, and perform decision-682 GPU allocation measurement only when authorized.

**What must not be repeated:** Do not infer real GPU allocation from CPU doubles, claim the four S4 hashes match HEAD, run the PM selection as a worker, or retry the previously denied scratch cleanup under this assignment.

## Worker completion — QA continuation

- [x] **Changes:** Implemented byte-identity canonical ranking, restored singleton block scores, and covered stage-specific wave windows and cutoff behavior.
- [x] **Checks:** Two importer batches produced 286 and 328 passes with 2 skips; configuration settings produced 328 passes; 4/4 scratch mutants killed; Ruff and format checks passed.
- [x] **Cleanup:** All submitted commands exited; named pytest basetemps remain after the prior execution-policy cleanup rejection, and small cited scratch reports are retained.
- [x] **Remaining:** PM review of auxiliary grouping memory, the PM's broader selection, and authorized future GPU measurement; HEAD hash differences are recorded above.

## Worker completion

- [x] **Changes:** Implemented byte-identity canonical ranking, restored nonduplicate block-matmul scores, and updated wave timing and cutoff handling with regression tests.
- [x] **Checks:** CPU batches passed 942 tests with 2 skipped; 4 of 4 scratch mutants were killed; Ruff check and format check passed.
- [x] **Cleanup:** All submitted commands exited; pytest basetemps and the cited scratch reports remain as recorded after the earlier cleanup rejection.
- [x] **Remaining:** PM review of grouping memory and the broader test selection; live GPU allocation remains deferred under decision 682.

### Step 0 (approved in brief)

R-005, R-030, R-031; decisions 670, 672, 675, 681, 682, 685, 686. Must-fix: both P2 findings and all explicitly requested P3 regressions. Risks: backend-dependent floating point reductions, tie groups crossing top-k blocks, lifecycle cutoff races, stale artifact identities, and shared test-slot waits. Questions: none; mixed-wave timing must be derived from its admitted participants. Plan: (1) record the ranking and setting sweep; (2) fix identity ties and wave lifecycle/admission; (3) run targeted CPU tests, 3-8 scratch mutants and lint; (4) complete the audit and handoff. Finish requires all brief checks; real GPU is deferred by decision 682.

### Configuration impact

Existing profile schema `curation.profile.model` and runtime `GpuPassSettings`, `ConceptsSettings`, and `DedupSettings`: `runtime.gpus`, `runtime.vram_budget_gb`, `runtime.vram_check.*`, `runtime.teardown_timeout_s`, `concepts.run.worker_exit_timeout_s`, `gpu_pass.worker_exit_timeout_s`, `models.<text>.vram_gb`, and `dedup.candidate_search.vram_reservation_gb`; examples are `configs/curation.example.yaml` and `configs/curation.dev.example.yaml`. No new user setting, model, provider, endpoint, path, dtype or inference choice is intended. Exact identity and path ordering are protocol-bound; artifact identity changes require assessment.

### Pre-fix sweep

| Path | Verdict before fix |
|---|---|
| Exact NumPy/Torch top-k | Raw scores precede path rank; identical descriptors can differ across blocks, must fix. |
| Medoid score and cross-block comparison | Raw floating comparison before path key; identical descriptors can split, must fix. |
| Zero-centroid fallback | Explicit smallest path/content ID, independent of scores; retain. |
| ANN candidates | FAISS proposes candidates approximately and returns raw scores; inspect downstream exact scoring and tie implications before deciding. |
| Wave participant reservation/budget | Uses admitted group but `None` is treated as zero; refuse mismatched settings. |
| Wave baseline/return settings | First baseline supplies GPU settings and hardwires GPU-pass exit timeout; derive timing from admitted participants, preserve shared baseline. |
| Wave teardown cutoff | Last participant eventually checks return but reporting can precede it; report and check within the cutoff as feasible. |

Research: reviewed `dedup/search.py`, `dedup/clusters.py`, `gpu_pass/wave_vram.py`, `cli/compose.py`, both supplied reviews, and existing task audit (source-verified; reviewers' numerical observations are experiments). No external API claim added.

Progress: drafted per-row NumPy/Torch exact reductions and medoid reductions, admission-pair refusal, and 12-seed backend permutation plus boundary/refusal tests. A targeted slot is queued; no result yet. ANN's FAISS candidate ordering and cutoff remain unresolved; changed scores also require stage identity review before this patch is safe for resume.

Progress: first targeted slot completed `45 passed in 3.60s` (CPU unit tests); it predates the wave edits. Drafted per-admitted-stage return windows, a cutoff observation and tests, and a profile cross-rule test. Second slot is queued. Static checks over the eight touched Python files: `ruff check` output `All checks passed!`; `ruff format --check` output `8 files already formatted`.

Sweep update: FAISS returns its own ranked approximate candidates and its raw score is used for the initial envelope before `pair_cosine` recomputes selected pairs; identical candidates at the ANN cap are not yet resolved. Exact and medoid currently use consistent row reductions but do not explicitly group byte-identical vectors; this does not satisfy the brief's identity requirement. Changed ranking and medoid arithmetic can invalidate persisted results: stage-hash rule identities and associated pins are not yet updated. Mixed-wave owner currently chooses the maximum admitted return window; the cutoff check can observe memory still held by an unsettled sibling and needs validation of reporting and boundedness.

### Completion report — fix round 1 (incomplete)

Work completed: `search.py` and `clusters.py` draft descriptor-row reductions; `compose.py` refuses incomplete admission pairs, carries stage windows, and records a cutoff check; `wave_vram.py` selects the maximum admitted window; `concepts/schedule.py` registers its measured window. Tests cover 12 seeds on NumPy and Torch, admission boundary and refusal, windows, exception hand-off, cutoff, and the profile cross rule. These changes are a partial patch, not acceptance evidence. ANN byte-identity grouping and exact byte-identity grouping remain open; changing scores without changing artifact hashes is unsafe for resume. The shared mixed-wave stop bound also needs proof that it contains the selected return window. The cutoff observation can race final release and needs lifecycle review. No commit.

CPU-unit evidence, each invoked from the worktree using `D:\Project_github\image-curation-pipeline\.venv\Scripts\python.exe tools/agent-workflow/test_slot.py -- D:\Project_github\image-curation-pipeline\.venv\Scripts\python.exe -m pytest` followed by `-q --tb=line -p no:cacheprovider -o pythonpath=`:

1. `tests/dedup/test_medoid_order_repro.py tests/dedup/test_medoid_path_ties.py tests/cli/test_s3_s4_reservations.py --basetemp=.tmp/pmb/af15h`: `45 passed in 3.60s`, before the wave changes.
2. `tests/dedup/test_medoid_order_repro.py tests/dedup/test_medoid_path_ties.py tests/dedup/test_s4_reservation.py tests/dedup/test_mih.py tests/cli/test_s3_s4_reservations.py tests/profile/test_s4_reservation_cross.py .tmp/af15r-codex/test_extra.py::test_identical_exact_candidates_across_partial_blocks .tmp/af15r-codex/test_extra.py::test_composed_s3_retains_its_standalone_return_behavior --basetemp=.tmp/pmb/af15h2`: `75 passed in 32.28s`; `test_search_import_origin` asserts worktree source. This is not every fast importer. The 156-file PM selection was not run as instructed.

Static checks over `src/curation/dedup/search.py src/curation/dedup/clusters.py src/curation/cli/compose.py src/curation/gpu_pass/wave_vram.py src/curation/concepts/schedule.py tests/dedup/test_medoid_order_repro.py tests/cli/test_s3_s4_reservations.py tests/profile/test_s4_reservation_cross.py`: `python -m ruff check` output `All checks passed!`; `python -m ruff format --check` output `8 files already formatted`.

Mutants: **not_run**, including both reviewer survivors; no kill claimed. Real GPU allocation and smoke: **not_run**, decision 682. Every fast importer, explicit medoid identity regression, final digest pins, and full configuration tests: **not_run**. No network, paid calls, downloads or GPU jobs. Both slot commands exited. Cleanup of the two own pytest basetemps was rejected by execution policy (`Remove-Item ... -Recurse -Force`); `.tmp/pmb/af15h` and `.tmp/pmb/af15h2` remain. Do not retry the denied action under this assignment.

### Configuration audit — incomplete, not accepted

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal evidence | Literal class |
|---|---|---|---|---|---|
| S3/S4 reservation and per-device capacity | `models.<text>.vram_gb`, `dedup.candidate_search.vram_reservation_gb`, `runtime.vram_budget_gb`, `runtime.gpus` | existing settings and profile validation; incomplete step pairs refused | base and dev examples | `test_s4_reservation.py`, `test_incomplete_gpu_admission_is_refused`, `test_reservations_equal_budget_share_wave`, `test_s4_reservation_at_and_above_budget` passed in 75-test batch | configurable |
| S3/S4 return windows | `concepts.run.worker_exit_timeout_s`, `gpu_pass.worker_exit_timeout_s` | existing worker-bound validation; mixed maximum drafted | base and dev examples | `test_wave_uses_admitted_return_windows` and composed S3 control passed; invalid/refusal tests not rerun; mixed stop bound unproved | configurable; open defect |
| VRAM tolerance, poll and query, teardown | `runtime.vram_check.*`, `runtime.teardown_timeout_s` | existing GPU settings | base and dev examples | cutoff CPU double passed; full non-default/refusal suite not run; cutoff concurrency and bounds unproved | configurable; open defect |
| Exact/ANN tie identity and persisted rule identity | path and descriptor byte identity; `dedup/stagehash.py` | byte grouping and changed hashes missing | not applicable | 12-seed and reviewer exact probes passed; ANN and explicit byte grouping remain open, medoid identity regression missing | protocol-bound, artifact-bound; defect |

### Handoff

**Current status:** IMPLEMENTING — partial patch; not safe to merge or resume cached S4 results.

**What was already done:** 75 targeted CPU tests passed after the draft changes; static checks passed. Reservation-pair, equal-budget, profile cross-rule, exception hand-off and cutoff tests were added. Actual GPU allocation was not observed.

**What the next agent must do:** Implement explicit byte-identity ties for exact, medoid and ANN paths, update affected stage identities and pins; verify the mixed-wave settle bound and cutoff lifecycle; run every fast importing test, configuration overrides/refusals, three to eight mutants including both reviewer survivors, and complete all audit rows. Reassess the impact of row-reduction arithmetic and performance.

**What must not be repeated:** Do not treat row-score equality, CPU doubles, 75 targeted tests, or the prior PM selection as proof of the complete task or final resume safety. Do not retry the denied scratch removal in this assignment. Do not run live GPU work under decision 682.

## Worker completion — fix round 1

- [x] **Changes:** Drafted exact and medoid row reductions, wave timing and cutoff handling, reservation validation, and targeted tests; the patch is incomplete and must not be merged.
- [x] **Checks:** The latest targeted CPU batch passed 75 tests; Ruff check and format check passed on the eight touched Python files. Mutants, the complete fast-importer set, and real GPU allocation were not run.
- [x] **Cleanup:** Both test-slot commands exited. Execution policy rejected removal of the two owned pytest basetemps, `.tmp/pmb/af15h` and `.tmp/pmb/af15h2`, which remain.
- [x] **Remaining:** Implement byte-identity grouping and ANN ties, update artifact hashes and pins, verify mixed-wave lifecycle and bounds, run outstanding tests and mutants, and complete the configuration audit.

## Turn 5

QA feedback: the PM supplied a new permitted test command form and approved continuation. The first targeted slot command is waiting for one of two slots. Shared ownership is a must-fix for R-031; the declared reservation is an admission budget, not an allocation cap. Plan: implement a lazy wave owner; verify ownership and tie tests; finish the required final-byte checks and audit.

Progress: drafted a lazy shared wave baseline and return check, connected S3 and S4, and added fitting/queued CPU-double tests; no test result is available while the shared slot is occupied. The drafted lifecycle and failure paths are unverified and must not be used as GPU evidence. A focused Ruff check on the five newly touched Python files reported `All checks passed!` before subsequent changes, if any.

Further progress: registered every admitted GPU stage before launch; the last stage to end owns the return check, including when another stage exceeded the teardown cutoff. This is an untested draft, including start failure and terminal paths. The accepted decision 681 now replaces the stale pending-decision comment in the dev profile. Ruff on all 22 changed Python files reported `All checks passed!`; `ruff format --check` reported `22 files already formatted` on these bytes. The initial targeted test remains queued; neither the ownership tests nor final-byte suites have run.

The targeted slot finished: `36 passed in 66.65s`, including the fitting/queued shared-owner CPU doubles and the permuted exact-neighbour tests. This is CPU-double evidence, not allocation evidence. The final selected set (156 files, selected by changed-module imports, configuration references and digest-pin references; live GPU tests excluded) is submitted to the slot, with `-n 2` and import origin asserted as this worktree's `src/curation/__init__.py`. The requested clean HEAD worktree path `../af15h` is outside the granted writable roots, so its comparison is not_run under the filesystem policy.

Prepared three scratch-copy owner mutants (repeat baseline, premature release, inverted last-participant condition); all are not_run until the final selected command exits. The selected command has so far only reported waiting for a slot; its outcome is unknown.

The selected command subsequently acquired a slot and started two workers. At 25% it had printed four failure markers and two skips; failure names and details are not available until pytest exits. The command is still running and has not established final-byte acceptance.

Later progress: the selected command reached 75% with nine failure markers; pytest has not yet emitted failure names, explanations or final counts. No code was edited while the selection ran.

The 156-file selection finished: `9 failed, 4437 passed, 16 skipped in 5675.66s`. Seven failures were identity pins; S4 exact/ANN pair and recall pins were remeasured because path-ranked exact and Hamming ties change their rule identities, and four full profile hashes plus the probe and E2E hashes were remeasured because the declared S4 reservation is a new profile value. The probe's aggregate stage-input digest changed because S4 reads that reservation; S8's own stage identity stayed unchanged. The two S3 overlap failures exceeded the Windows 259-character path limit by 1 and 2 characters; both passed in the subsequent focused run with `--basetemp=.tmp/b/x`.

Focused slot result: `5 failed, 42 passed in 35.82s`; three failures are the three intended scratch-copy mutants, all killed by their baseline/early-return assertions with mutant and production import origins asserted (`-o pythonpath=`); one intentional probe failure measured `sha256:d35403ef1a8ecf6d5c82a0f903870b9928af4983e48f1eaf70b2488afdadd921`; the remaining failure was that not-yet-updated probe digest pin, now updated. A second full selection is running with the shorter base. A comment-only formatting fix in the schedule-profile test was applied just after submission; runtime bytes did not change.

Final static checks on 25 changed Python files after the pin updates: `ruff check` output `All checks passed!`; `ruff format --check` output `25 files already formatted`. The second full selection has started and passed 14% with no failure marker; it has not exited, so its result remains unknown.

### Turn 5 configuration audit (incomplete)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal evidence | Literal class |
|---|---|---|---|---|---|
| S4 admission reservation | `dedup.candidate_search.vram_reservation_gb` | finite, positive, no more than device budget | example sentinel; dev 7 GiB equals budget | `test_s4_reservation.py` passed in targeted set | configurable |
| S3 reservation and device capacity | `models.<text>.vram_gb`, `runtime.vram_budget_gb`, `runtime.gpus` | existing profile/settings validators | example and dev profiles | fitting, queued and one/two-device doubles passed; final refusal coverage pending | configurable |
| Shared baseline and return lifecycle | `runtime.vram_check.*`, `gpu_pass.worker_exit_timeout_s`, `runtime.teardown_timeout_s` | existing GPU settings | example and dev profiles | fitting and queued owner doubles passed; failure/override/refusal coverage pending | configurable |
| Path tie and hash identities | decision 675 and S4 stage-hash rule identifiers | algorithm and artifact identity | not applicable | permuted exact-neighbour tests passed; digest pins pending | protocol-bound; artifact-bound |

The 0/1 participant arithmetic is protocol-bound counting; test data are test-only. The reservation is not an allocator cap. Missing final tests and pin evidence mean this audit is not accepted.

Source verification of S3's positive reservation: `concepts/settings.py::from_values` requires a text adapter from `profile/enums.py::EMBEDDING_TEXT_PAIRS`; those text adapters are not ONNX. `gpu_pass/settings.py::_model` refuses ONNX options on other adapters and permits zero `vram_gb` only for CPU ONNX, so the S3 text reservation is positive; the same S3 settings code rejects it above the device budget. Final refusal-test evidence remains pending.

Configuration impact for the owner: `GpuPassSettings` supplies `runtime.gpus`, `runtime.vram_budget_gb`, `runtime.vram_check.*`, `gpu_pass.worker_exit_timeout_s`, and `runtime.teardown_timeout_s`; S3 uses `models.<text>.vram_gb`, S4 uses `dedup.candidate_search.vram_reservation_gb`. The example and dev profiles already declare the new S4 setting. No provider, path, model identity or inference setting changes in this step.

Plan: inspect the existing lifecycle and tie patch; run the targeted slot; implement and verify shared ownership, then finish the requested final-byte checks. R-005, R-030, R-031.

Research evidence: source-verified `src/curation/cli/compose.py::run_steps` groups ready steps by summed declared reservations; `src/curation/dedup/vram.py::vram_guard` still independently takes a baseline and checks return. `src/curation/dedup/search.py::_merge_topk` orders scores by path ranks; its final-byte tests remain unverified. The prior turns document S3's separate baseline and checks and the reservation configuration. No external API claim was added.

First targeted slot submission was rejected before execution by the `PreToolUse` hook: `shell command refused by 2 finding(s) of check: write_guard`. The submitted command set project-local test environment variables and attempted `test_slot.py` with `tests/cli/test_s3_s4_reservations.py`, `tests/dedup/test_s4_reservation.py`, `tests/dedup/test_medoid_path_ties.py`, and `tests/dedup/test_mih.py`. No test ran and no exit result exists. The brief forbids retrying or rewording a denied command. `rg` is unavailable; no installation was attempted.

Configuration audit: the Turn 4 rows remain incomplete; shared ownership and final-byte override/refusal evidence are missing. Reservation is an admission budget, not an allocator cap; real allocation is verified only by the decision-682 smoke. No runtime edits were made in Turn 5.

Checks: targeted and final-byte tests, storage HEAD comparison, pin remeasurement, mutants and final-byte ruff are **not_run**. S4 VRAM measurement is **not_run** under decision 682 (after 06/12); dev-GPU smoke is **not_run**. Earlier results are recorded below and do not establish final-byte acceptance. The storage cutoff verdict and changed pin validation remain unknown.

**Current status:** BLOCKED; existing patch is unsafe and not ready for GPU use or acceptance.

**What was already done:** Existing patch and its previous evidence are documented in Turns 3 and 4; Turn 5 confirmed the separate S4 baseline and test hook rejection.

**What the next agent must do:** Resolve the test-command hook denial; implement one lazy wave owner per device and its lifecycle tests; complete storage comparison, pin validation, final-byte suites, mutations, lint and the configuration audit.

**What must not be repeated:** Do not retry or reword the denied command under this brief; do not treat the reservation as an allocation cap, the earlier test results as final-byte evidence, or the independent baselines as shared ownership. Leave empty audit reproduction directories to the PM.

### Worker completion — Turn 5

- [x] **Changes:** Added the Turn 5 investigation and handoff record; no runtime files changed in this turn.
- [x] **Checks:** Targeted test submission was rejected by `write_guard` before execution; final-byte tests, mutants and lint are not_run. Earlier checks are recorded in prior turns and are not final-byte evidence.
- [x] **Cleanup:** The rejected command did not start a test process; no GPU or service was started in this turn. Existing scratch and empty audit reproduction directories were left untouched.
- [x] **Remaining:** Resolve the test hook denial, implement shared device baseline ownership, and complete the lifecycle tests, storage comparison, pins, final-byte checks and configuration audit. S4 measurement and dev-GPU smoke remain not_run under decision 682.

## Turn 4

Step 0 approved; decisions 675 and 681 require validated per-device reservations, summed admission and a single baseline owner per device. The owner, allocation enforcement, storage cutoff, changed pins and final-byte tests are must-fix. S4 GPU measurement is not_run until after 06/12 under decision 682.

Plan: run the targeted schema, pins, storage and reservation checks through the shared slot; inspect and complete ownership and enforcement; fix evidenced regressions and pins; run the final selected tests and audit. No live GPU, downloads, network, paid calls or commits.

Progress: code inspection confirms `concepts/schedule.py::_prepare` and `dedup/vram.py::vram_guard` still independently call `device_baseline` and separately check return. `compose.run_steps` admits a fitting pair, so this remains an unsafe lifecycle race. FAISS's index estimate does not cap scratch allocation. Neither the shared owner nor per-stage allocation enforcement is implemented. `storage/pool.py::map` raises `Unsettled` when the cutoff leaves registered work unresolved; this identifies the mechanism but does not prove the prior failure unrelated. The required HEAD counter-test has no recoverable result.

Targeted slot command submitted with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree `src` on `PYTHONPATH`, and TEMP/TMP under `.tmp/af15_counter/temp`: `<venv-python> -B tools/agent-workflow/test_slot.py -- <venv-python> -m pytest tests/dedup/test_mih.py tests/dedup/test_medoid_path_ties.py tests/dedup/test_s4_reservation.py tests/dedup/test_crop_off_path_pins.py tests/cli/test_s3_s4_reservations.py tests/profile/test_schema_export.py tests/fit/test_probe_confirm_pins.py tests/profile/test_t030p3_schedule_profile.py tests/profile/test_t032_fix1_identity.py tests/concepts/test_s3t_cli_stage.py::test_a_stop_before_the_run_sends_nothing -q -p no:cacheprovider --tb=short --basetemp=.tmp/b/af15 -o pythonpath= -n 2`. Tool output exceeded available context; no completion result, process ID, or session ID is available. Its result and exit status are unknown. No subsequent test command was started, to avoid overlapping an unresolved command.

Final-byte static checks on the 19 changed Python files: `python -m ruff check <changed Python files>` output `All checks passed!`; `python -m ruff format --check <changed Python files>` output `19 files already formatted`. These do not validate GPU lifecycle. Final selected suite, storage HEAD counter-test and refreshed identity pins remain not_run/unverified. Three prior medoid mutants were killed before later changes; final-byte mutation coverage remains unverified. S4 VRAM measurement is not_run under decision 682.

Exact static-check arguments, after `D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -m ruff check` and respectively `-m ruff format --check`: `src/curation/cli/compose.py src/curation/concepts/tree/neighbors.py src/curation/dedup/clusters.py src/curation/dedup/corpus.py src/curation/dedup/mih.py src/curation/dedup/pairs.py src/curation/dedup/run.py src/curation/dedup/search.py src/curation/dedup/settings.py src/curation/dedup/stagehash.py src/curation/profile/model.py src/curation/profile/rules.py tests/cli/test_s3_s4_reservations.py tests/dedup/dd_helpers.py tests/dedup/test_crop_off_path_pins.py tests/dedup/test_medoid_order_repro.py tests/dedup/test_medoid_path_ties.py tests/dedup/test_s4_reservation.py tests/dedup/test_t011b_faiss_gpu.py`.

### Configuration audit — incomplete

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal | Literal class |
|---|---|---|---|---|---|
| S4 per-device reservation | `dedup.candidate_search.vram_reservation_gb` | positive, finite, at most device budget in settings and profile rule | example sentinel; dev 7 GiB | `test_reservation_override`, `test_bad_reservation_refused`, `test_missing_reservation_refused`; final-byte result unknown | configurable |
| S3 model reservation, capacity and GPU IDs | `models.<text>.vram_gb`, `runtime.vram_budget_gb`, `runtime.gpus` | existing settings validation | existing examples | fitting and device-double cases in `test_s3_s4_reservations.py`; final-byte result unknown | configurable |
| Baseline/return policy and deadline | `runtime.vram_check.*`, `gpu_pass.worker_exit_timeout_s` | existing GPU settings | existing examples | shared-owner validation missing | configurable; incomplete |
| Stable path and hash rules | decision 675; stage-hash rule identifiers | implementation and hash version | not applicable | tie tests; final-byte result unknown; pins need refresh | protocol-bound and artifact-bound |

### Turn 4 handoff

- **Current status:** BLOCKED, unsafe partial implementation; not ready for GPU use or review acceptance.
- **What was already done:** Configured admission, S4 reservation validation, tie fixes, tests and prior CPU evidence are recorded above; ruff checks passed on these bytes.
- **What the next agent must do:** Recover or confirm the submitted test's completion before starting another; implement shared baseline ownership and allocation enforcement; investigate storage on HEAD, refresh justified pins, finish the required final-byte tests, configuration audit and mutants.
- **What must not be repeated:** Do not mistake summed declared reservations or a FAISS index lower bound for a hard allocation cap, claim independent stage return checks are a shared owner, or treat the interim broad run as final-byte evidence.

## Turn 3

**PM decision pending user review:** every GPU stage has a validated per-device reservation; refuse missing, non-positive or over-budget values; admit together only when their sum fits `runtime.vram_budget_gb`; one owner per device handles baseline and return. S4 reservation is explicit and never inferred from its lower-bound index estimate. Examples use the device budget for S4 until measured. S3 may use its validated model reservation. This is a must-fix under F-069 and R-031.

Plan: (1) inspect schema, device lifecycle and exact-search call sites; (2) implement reservations and deterministic ties, with CPU doubles; (3) batch tests, lint and mutations; (4) complete audit and handoff. Live GPU measurement and smoke are `not_run`: user authorization required.

Configuration impact: new S4 per-device reservation in the dedup profile schema and example/dev profiles; S3 `models.<text>.vram_gb`, `runtime.vram_budget_gb`, `runtime.gpus`, VRAM checking and worker lifecycle interact. Validation, override and refusal coverage required. No provider, model identity or input paths change.

Progress: added `dedup.candidate_search.vram_reservation_gb` to profile and direct settings, positive/cross-budget validation, example and dev declarations, and reservation tests. Added refusal for multi-occurrence custom providers without minimum paths and path-ranked exact neighbor selection in NumPy and Torch, plus tests and an exact-pairs hash revision. GPU shared-wave owner/admission remains unimplemented; device discovery and both stage return checks are independently owned today. The focused tie suite is queued; no live GPU run.

Further progress: `run_steps` groups ready stages by the configured reservation sum and queues over-budget combinations; `_score` supplies S3's validated text-model reservation and S4's new value. This is incomplete: fitting S3/S4 still independently acquire/check baselines, and an S4 declaration is not an allocation cap. The GPU lifecycle fix, live measurement, fitting-case/two-device tests and differential tests remain outstanding. Formatted the moved F-059 reproduction without changing either assertion. `ruff check` on the changed Python files reported `All checks passed!` before later changes, if any.

Exact-search compatibility: decision 675 requires smallest-path order even when the query ties, so the query may be absent from the first `k + 1` results; callers retain their existing removal and do not discard an extra candidate. Exact-pairs and recall hashes invalidate old outputs; the recall pin now also needs refresh. This requires focused caller tests.

Checks so far: preliminary focused tie suite 37 passed (some files changed while queued); later focused set 17 passed and 1 failed only because the exact-pairs pin changed. Updated that pin to the observed `sha256:446b99a4f32f88ff456bf1d93ecc8a1cd6e876744438452590a1dee19c760312`. A further focused set plus three scratch-copy medoid mutants is queued. `ruff check`: `All checks passed!`; `ruff format --check`: `14 files already formatted` before the latest pin/docs-only edits. Fitting-wave shared lifecycle is still open.

Class sweep extension: `concepts` kernels/references/tree use concept ordinal or natural ordering, verdicts use an explicit total order, and representative selection uses source/path identity. `dedup.mih._nearest` used node numbers assigned in input iteration order; the production caller now supplies path ranks, with a permutation test. Standalone MIH without path data retains its explicit node-rank contract. Pair and recall hashes now also bind the Hamming tie rule. `concepts/tree/neighbors.py`'s stale comment about S4 argpartition was corrected. The full sibling inventory is incomplete.

Shared-owner design constraints for the next step: S3 calls `device_baseline` lazily in `concepts/schedule.py` before its first worker and checks return in teardown; S4 calls it inside `dedup/vram.py` only when search work exists. Preserve no-device-access on fully resumed/no-work stages. One wave-level owner must lazily share discovery and baseline, suppress stage-local return checks, and run exactly one return check after both stages' actual GPU lifetimes end, including failed starts, cancellation and unsettled teardown. S3 settings are passed to spawned workers, so any parent-only coordinator or lock must not be serialized. A configured S4 reservation is a declaration, not an enforcement cap: the FAISS index estimate is only a lower bound and does not constrain scratch or actual runtime peak. These are unresolved; fitting GPU stages still race and this patch is not ready to deploy.

Turn 3 configuration audit, incomplete: `dedup.candidate_search.vram_reservation_gb` is validated positive/finite and no larger than `runtime.vram_budget_gb` by `DedupSettings` and the profile schema/rule; base profile uses `deploy_required`, dev profile 7 GiB (PM decision pending user review). `test_s4_reservation.py` supplies non-default 0.25 and missing/zero/negative/over-budget/NaN refusal cases; those passed in the focused batch. `models.<text>.vram_gb` supplies S3's validated reservation; `runtime.gpus`, `runtime.vram_budget_gb` and `runtime.vram_check.*` remain existing validated settings, but fit/override and shared-owner lifecycle validation is incomplete. Hash rule names are artifact-bound; booleans and zeros are control/protocol values; test constants are test-only. All rows require final-byte tests before acceptance.

Focused set with GPU library doubles: 43 passed, 5 failed in 26.48s; three scratch-copy medoid mutants killed. Four failures were FAISS test fixtures whose 1 GiB reservation was below their synthetic index; the fifth was the expected recall-hash pin (`e2791f1e...1584be08`). Fixtures and the pin were corrected, and the selected combined CPU suites are queued. The hook denied deletion of empty `tests/audit_repro/av05`, `av06`, and parent directories; no retry. The two red files have been removed from that tree, with F-059's assertions preserved in the owning package and F-069's original text preserved above.

Interim combined test invocation (PowerShell, one limiter slot): `$selected = @(Get-ChildItem tests -Filter test*.py -Recurse | Select-String -Pattern 'curation.cli.compose','curation.cli import compose','curation.dedup.clusters','curation.dedup.corpus','curation.dedup.search','curation.dedup.settings','curation.dedup.stagehash','curation.profile.model','curation.profile.rules','configs/','clusters_hash','dedup_clusters' -SimpleMatch -List | Select-Object -ExpandProperty Path | Where-Object { $_ -notmatch 'test_gpu_smoke.py|test_real_models.py' }); $selected += 'tests/profile/test_config_key_effect.py','tests/dedup/test_s4_reservation.py','tests/cli/test_s3_s4_reservations.py','tests/dedup/test_crop_off_path_pins.py'; $selected = @($selected | Select-Object -Unique); <venv-python> -B tools/agent-workflow/test_slot.py -- <venv-python> -m pytest @selected -q -p no:cacheprovider --tb=short --basetemp=.tmp/b/af15 -o pythonpath= -n 2`. Hamming and device-double files changed after launch, so this is not final-byte evidence; `test_mih.py` and tests importing `dedup.mih` also need explicit inclusion later.

Interim combined suite result: 236 failed, 2507 passed, 5 skipped, 2 warnings in 8568.64s. Output was truncated; displayed failures include the generated profile schema rejecting the new key, changed whole-profile identity pins, and a storage-read cutoff failure. Updated `contracts/schemas/profile.v0.schema.json` with the generated shape; a follow-up targeted CPU set covering schema, pins, Hamming and the new device doubles is queued. This run preceded some Hamming/test edits, so none of its results proves final-byte acceptance.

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


## Step 0: approved by brief

- Unknowns: admission capacity and GPU topology; stage lifecycle; tie identities and order; red-test compatibility.
- Questions: F-069 unconditional dependency conflicts with decision 675; prove with a scheduler counter-test before changes.
- Plan: inspect graph and medoid; record configuration impact; fix both classes and cover CPU doubles; run requested tests and mutations. Finish only with the specified audit and handoff.
- R-IDs: R-005, R-030, R-031. No GPU, network, paid calls or commits.

## Steps

- Inspected the F-069 and F-059 reproductions, verifier reports, decision 675, `compose.run_steps`, `_score`, and `_approximate_medoid`.
- F-069 red assertion unconditionally requires a graph dependency. In `run_steps` dependencies produce distinct waves; decision 675 and the brief require sharing a wave when budgets fit. The red fixture supplies no budget or devices. The reported root cause (no admission decision) is plausible, but the unconditional red expectation is wrong.
- F-059: `np.argmax` and strict `>` select the first equal cosine; zero-centroid fallback also picks the first member. Both need the user-selected smallest path. No code changed.
- Counter-test `.tmp/af15_counter/test_admission_counter.py`: labelled 8 GiB device, two 2 GiB reservations; the actual scheduler groups independent steps together but places dependent steps in separate waves. Import origin asserted. Result: 1 passed in 1.18s.
- Command: `D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -m pytest .tmp/af15_counter/test_admission_counter.py -q -p no:cacheprovider --tb=short --basetemp=.tmp/b/af15 -o pythonpath=`. `PYTHONPATH` was the worktree `src`; user site and bytecode disabled; TEMP/TMP under `.tmp/af15_counter/temp`.
- Stop condition met: the brief says stop and report a red test proved wrong. Bug-class sweep, implementation, requested regression sets, lint and mutants remain not_run. No GPU smoke authorized.

## Blocked handoff

- **Current status:** BLOCKED on contradictory F-069 red assertion and approved budget-based concurrency.
- **What was already done:** Source and decision inspected; scheduler counter-test passed; no runtime changes or red-test edits.
- **What the next agent must do:** Obtain a corrected F-069 test/brief, then finish the class audit, both fixes, tests, configuration audit and independent reviews.
- **What must not be repeated:** Do not enforce unconditional ordering or modify the red test without an amended instruction; do not claim this CPU double proves live GPU behavior.

## Worker completion

- [x] **Changes:** Turn 5 added the investigation and handoff record only; no runtime edits in that turn.
- [x] **Checks:** Turn 5 test submission was rejected by `write_guard` before execution; final-byte tests, mutants and lint remain not_run.
- [x] **Cleanup:** No test process, GPU job or service was started in Turn 5; existing scratch and empty audit reproduction directories remain untouched.
- [x] **Remaining:** Resolve the hook denial; implement shared device ownership and complete the storage comparison, pins, tests, mutations, lint and configuration audit. Decision-682 GPU measurement and smoke are not_run.

- [x] **Changes:** Partial reservation admission and profile validation, deterministic dedup tie handling and tests, plus this record; shared GPU owner and allocation enforcement are missing.
- [x] **Checks:** Earlier interim batch 2507 passed, 236 failed, 5 skipped; three earlier scratch mutants killed. Final selected suite and changed pins are unverified. Ruff: `All checks passed!`; format: `19 files already formatted`.
- [x] **Cleanup:** No GPU or service was started. Scratch and empty reproduction directories remain; deletion was denied earlier. The latest submitted test command has no recoverable process/session identifier or completion result; its process state is unknown.
- [x] **Remaining:** Implement and test a shared device baseline owner and allocation enforcement; resolve storage cutoff and changed pins; finish class/configuration audits, final-byte tests and mutations. Do not deploy the partial GPU scheduler.

## QA ruling and pre-fix research

Decision 675 says: “F-069 S3/S4 GPU admission by `vram_budget_gb`”. The user brief specifies share a wave when summed stage budgets fit. The original F-069 assertion of unconditional dependency is superseded by that decision. Original reproduction, verbatim:

```python
"""F-069, GPU discipline: concurrently ready S3 and S4 GPU stages must not overlap."""

from types import SimpleNamespace
from curation.cli import compose
from curation.concepts import ConceptsSettings
from curation.decode import DecodeSettings
from curation.dedup import DedupSettings
from curation.flags import FlagsSettings
from curation.gpu_pass import GpuPassSettings
from curation.probe import ProbeSettings


def test_eager_gpu_stages_have_order(monkeypatch, tmp_path):
    # test double: settings factories avoid loading models; _score builds the real dependency graph.
    gpu = SimpleNamespace(schedule_mode="eager", source_ids=())
    concepts = SimpleNamespace(create_context=None, rules=None, run=SimpleNamespace(compute="gpu"))
    dedup = SimpleNamespace(compute="gpu")
    for cls, value in [(DecodeSettings, object()), (GpuPassSettings, gpu),
                       (ConceptsSettings, concepts), (DedupSettings, dedup),
                       (FlagsSettings, object()), (ProbeSettings, SimpleNamespace(enabled=False))]:
        monkeypatch.setattr(cls, "from_config", lambda config, value=value: value)
    monkeypatch.setattr(compose, "_gpu_settles", lambda *args: (5, 5, 5))
    steps = {s.name: s for s in compose._score(None, tmp_path, "run", compose.default_runners())(None)}
    a, b = steps["S3 concepts"], steps["S4 dedup"]

    def depends(step, target, seen=None):
        seen = set() if seen is None else seen
        if step.name in seen:
            return False
        seen.add(step.name)
        return target in step.needs or any(depends(steps[n], target, seen) for n in step.needs)

    assert depends(a, b.name) or depends(b, a.name), "GPU stages can be scheduled in the same wave"
```

Both findings are must-fix under the brief and R-031. Source-verified: `concepts/settings.py` exposes `text.vram_gb`, S3's workers use all selected devices; `dedup/search.py` checks only an index lower bound and excludes scratch, while `dedup/vram.py` uses the full shared `runtime.vram_budget_gb`; neither stage has a separate S4 reservation. Each independently acquires and verifies a baseline, which makes simultaneous return checks unsafe. S2 precedes both; lazy S2 late waits for S3 and election after S4; probe waits for both. Scope still requires a complete sibling sweep.

Configuration impact update: `runtime.vram_budget_gb` per-device capacity and `runtime.gpus` topology are validated by `GpuPassSettings`; `models.<text>.vram_gb` estimates S3 model only. No existing S4 reservation bounds search and scratch; inventing one would change product semantics. `runtime.vram_check.*` baseline lifecycle applies. Medoid affects no profile key; `dedup.medoid_cosine_min` is not changed.

Pre-fix bug-class inventory: `compose._score` S2 precedes S3/S4; S3 and S4 race; lazy S2 late waits for S3 and S4 election; probe waits for both; context is an HTTP stage. S3 and S4 each baseline and check the same devices independently (`concepts/schedule.py`, `dedup/vram.py`); S2 has its own scheduler. These are not an admission authority. Dedup medoid has both argmax and zero-centroid first-member ties; `search._merge_topk` argpartition and Torch topk can choose equal-scoring neighbours by order, unlike `cluster_ids` (smallest content ID) and MIH (node-id tie). `Corpus` stores only first occurrence path, so it is not necessarily the minimum occurrence path. These are related potential stability defects; search also changes candidate semantics and needs independent tests. `stagehash.CODE_VERSION` says guard changes must invalidate cached S4 results. Research and scope expansion remain needed before a safe complete fix.

Progress: implemented minimum-occurrence path tracking without changing first-occurrence provenance, medoid tie selection including zero centroid, and a cluster-only guard hash version. Moved the F-059 test unchanged and added path/order/zero-centroid CPU tests. Focused suite queued via the test limiter; F-069 remains unimplemented. Static `ruff check` on runtime files and new test: `All checks passed!`; the unchanged audit reproduction has an import-order lint failure and format-check failure, as recorded in tool output. Re-run all required checks on final bytes.

Focused command `D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -m pytest tests/dedup/test_medoid_order_repro.py tests/dedup/test_medoid_path_ties.py tests/dedup/test_guard.py tests/dedup/test_storage_inputs.py -q -p no:cacheprovider --tb=short --basetemp=.tmp/b/af15 -o pythonpath=`: 29 passed in 106.14s. The subsequent combined imports, configs, digest pins and profile test command is running, with a failure reported but its details pending. Process inspection using `Get-CimInstance` was denied (Access denied); no retry. It resumed producing test output afterward.

Combined command finished: 1 failed, 1782 passed, 5 skipped in 5256.92s. The sole failure was `test_crop_off_path_pins.py::test_the_off_path_stage_hashes_are_the_pinned_ones`: cluster hash changed from `125a9b6d...03116b47` to `67f89fcf...c70c6527`, as required to invalidate the changed guard. Updated this historical pin; its targeted retest is queued. A request for user input on the missing S4 reservation was rejected by the role tool allowlist; no retry. Clock tool was also rejected by the allowlist. The default `RawInputs.min_path=None` uses `first_path` for injected providers and does not prove minimum occurrence path for a multi-occurrence custom provider; this remains a defect to resolve before acceptance.

Targeted pin retest via `python -B tools/agent-workflow/test_slot.py -- <venv-python> -m pytest tests/dedup/test_crop_off_path_pins.py::test_the_off_path_stage_hashes_are_the_pinned_ones -q -p no:cacheprovider --tb=short --basetemp=.tmp/b/af15 -o pythonpath=`: 1 passed in 50.85s. Full changed-file `ruff check`: `Found 1 error. [*] 1 fixable with --fix.` (I001 in the unchanged reproduction). Full `ruff format --check`: `1 file would be reformatted, 5 files already formatted` (same reproduction). Mutants and GPU smoke not_run. No commit; test processes exited.

### Interim configuration audit (incomplete; not accepted)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Medoid tie: smallest occurrence path, content ID if paths equal | Algorithm rule, not a user setting | Decision 675 | Not applicable | `test_medoid_tie_uses_smallest_occurrence_path`; custom provider minimum missing remains open | protocol-bound; hash version artifact-bound |
| GPU capacity and stage reservations | `runtime.vram_budget_gb`, `runtime.gpus`; S4 reservation missing | `GpuPassSettings.from_values` validates capacity and topology; S4 lower-bound estimate excludes scratch | `configs/curation.example.yaml` | Required admission override and refusal tests not_run | configurable; incomplete |

## Current worker completion after QA feedback

- **Changes:** Partial medoid path/zero-centroid tie handling, corpus minimum-path collection, cluster hash and pin, tests, and this record; F-069 remains unchanged.
- **Checks:** Focused 29 passed; combined 1782 passed, 5 skipped, 1 expected changed-hash pin failed; pin retest 1 passed. Full lint fails on unchanged reproduction; mutants not_run; live GPU not_run (authorization required).
- **Cleanup:** Test commands exited. Small cited counter-test and pytest scratch remain; no GPU or service started.
- **Remaining:** Resolve how S4's memory reservation and baseline ownership are bounded, implement F-069 and its tests, fix custom-provider path and exact-neighbor tie siblings, finish class audit, mutations, lint and final checks.
- **Current status:** BLOCKED, partial patch, not review-ready.
- **What was already done:** Decision 675 ruling and original red-test text recorded; path tie changes and CPU evidence as above.
- **What the next agent must do:** Obtain the S4 reservation decision; inspect FAISS and exact search allocation and lifecycle; complete all remaining acceptance checks.
- **What must not be repeated:** Do not use the FAISS index lower bound as a VRAM cap, claim GPU evidence from CPU doubles, or rerun the unchanged 1782 passing tests absent a new relevant change.


### Configuration impact (preliminary)

`runtime.vram_budget_gb` and `runtime.gpus` govern device admission; `curation.profile.approval` validates runtime settings and example profiles declare them. Existing S2/S3/S4 lifecycle, concurrency and VRAM checks also apply. No model, provider, path, inference, or timeout setting is deliberately changed. Complete inventory pending investigation.

## Type check

### Step 0 (approved in assignment)

- Unknowns: platform-specific mypy diagnostics and signatures; annotations must preserve runtime behavior and existing patch ownership.
- Questions: none blocking; use existing signatures and preserve behavior.
- Plan: inspect both diagnostics and signatures; fix all named files with types; run both mypy platforms, changed-file tests in one slot, and ruff checks.
- Finish: both mypy runs succeed, targeted tests and lint pass, and non-annotation changes are explained.

### Configuration impact

None: this task changes typing only, with no operational setting or profile change intended (R-030, R-031; decisions 672, 685, 686).

- Progress: both initial platform checks found the same 34 errors in five files; signatures checked against `devices.device_baseline`, `compose.run_steps`, and the project test helpers. Initial fixes applied; next resolve two follow-up typing errors and verify.
- Research evidence (source-verified): `src/curation/gpu_pass/devices.py` and `src/curation/cli/compose.py` in this worktree define the affected callback and baseline signatures; no external API changes.
- Non-annotation changes: `int(part[index])` converts the NumPy integer already converted by `key`, preserving its value; `partial(stage, name)` binds the same per-iteration name as the prior default-argument lambda. `cast(WaveVram, current())` is a typing-only identity at runtime.
- Configuration audit: no operational values or runtime literals changed; schema, profile, override and refusal rows are not applicable to this typing change. Existing broader audit is outside this task.
- Checks on changed files: `ruff check`: `All checks passed!`; `ruff format --check`: `5 files already formatted`. Both `python -m mypy` and `python -m mypy --platform linux`: `Success: no issues found in 751 source files`. Targeted tests not_run: the one-slot command remained queued through the step budget and was interrupted; no test result.
- **Current status:** incomplete, test slot unavailable. **What was already done:** 34 type errors fixed; both mypy checks and Ruff pass. **What the next agent must do:** run the requested single-slot tests. **What must not be repeated:** do not rerun passing static checks on unchanged files or interfere with slot holders.

## Worker completion

- [x] **Changes:** Fixed typing in the five mypy-named files; the integer conversion and bound callback preserve their prior values and behavior.
- [x] **Checks:** Both mypy platforms passed for 751 files; Ruff check passed and all five files were already formatted. Targeted tests not_run: the test slot remained unavailable.
- [x] **Cleanup:** Interrupted the owned queued test command; it exited. No GPU, service, or test subprocess was started.
- [x] **Remaining:** Run the requested targeted test set in one test-slot command and report its result; do not repeat passing static checks on unchanged files.

