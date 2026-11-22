# T-S5S4 — S4 freshness in eager S5

## Task brief

- **Task name:** T-S5S4 (R-002, R-005, R-031; decisions 424, 435 and 436).
- **Responsible role:** Implementation worker.
- **Current status:** REVIEWING the fix based on `b263be8955d72057a455f6c60d12e61dbb6de32a`.
- **What was already done:** The previous worker reproduced the defect and left a partial patch. Decision 436 authorizes implementation.
- **Expected output:** Reproduce a threshold-only change, then either record non-reproduction or fix the demonstrated reader class and verify both schedules.
- **Constraints and security cautions:** CPU fixture tests through test slot; no GPU, model downloads, paid calls or Git writes; about 40 tool calls.
- **What must not be repeated:** Keep `_pooled` out of this change (T-030PP).
- **Ignored evidence paths:** `.tmp/s5s4/` (test and mutation scratch).

## Step 0

1. **Unknowns and failure modes:** Unmeasured whether eager S5 resumes after only an S4 threshold changes. Measure against real committed fixture shards, compare lazy L2, and inspect production composition and downstream readers. Keep valid eager resume and absent-S4 behavior under test.
2. **Questions:** None pending for Step 0. The assignment explicitly approves continuing this scope.
3. **Plan:** Reproduce with one profile override; trace reader boundaries and reuse the producer's currency check if needed; run requested regression, mutation and static checks and record the results.

### Research required before code

Trace `flags/inputs.py`, `flags/run.py`, `dedup/tables.py`, the Part 3 L0–L5 chain, and `docs/execution.md`. Identify the effective S4 settings passed by production callers. The change uses project-owned reader APIs.

### Configuration impact

Eager S5 will reuse `DedupSettings` from its caller and the existing S4 check (`dedup/run.py:158,313`). This binds the descriptor identity, pHash width, pair search/envelope and crop inputs, and cluster cuts already selected by `dedup/stagehash.py:59–122`. Existing S2, model, worker, resource and path settings retain their existing validation and ownership. No profile fields, defaults, model work or hash recipes are added. Profiles include `configs/curation.example.yaml:423–425` and fitted overlays `configs/curation.dev.fitted.yaml:60` and `configs/curation.server.fitted.yaml:27`.

## Steps

1. Baseline reproduced: changing only SSCD cosine 0.90 → 0.95 on commit `b263be8` returned `['resumed', 'resumed']` in eager S5, against S4 attempt `9a28094c83ae47a7aaff4bf354dfb949`.
   Slot command suffix `tests/flags/test_s5_s4_freshness.py tests/flags/test_t030p3_chain.py -k 'refuses_stale_clusters or l2'` gave 1 failed, 1 passed in 9.44s (lazy L2 refused the threshold change and an unfitted threshold).
2. Bind eager stored inputs to the same S4 check as lazy L2.
   Preserve the missing-clusters path and refuse any committed attempt without a check or replaced during the read.
3. Reviewed the 12 inherited tracked changes and 2 untracked files. Corrected the fixture path that executes `4abaf2a`, whose `run_s5` has no `s4` argument, and extended the eager regression with an unfitted-cut refusal and a positive read-only check.
   First post-restart flags and dedup stage pass: 294 passed in 239.81 s. Final importer, Part 3 and validator coverage, mypy and four scratch mutants in progress.
4. The importer and Part 3 set returned 747 passed, 3 skipped and 1 failure in 880.24 s. The only failure was the added test supplying a raw string to `DedupSettings.from_values`, which expects a parsed `Sentinel`.
   The corrected eager test passed in 18.04 s. Crop settings and producer tests passed 26 in 14.00 s. Both whole configured mypy targets returned `Success: no issues found in 637 source files` after the fixture correction.
5. All 4 scratch mutations reached their intended assertions after rerunning the replacement-state mutation on the corrected fixture. The 2 experiment importer files passed 37 tests in 57.79 s.
   The shared slot lock for T-GATEADAPT was acquired at 22:59:34 on 2026-11-22 and was still held at 23:24:36. All launched test and mutation commands exited. The shell write guard refused scratch cleanup.

## Completion report

- **Work completed:** `flags/inputs.py` checks and pins the S4 state before the eager digest, representative attempt lookup or cluster/edge read. `flags/run.py` threads the check through the two phase runners and the read-only reader. `cli/compose.py`, `experiments/e2elarge/run_score.py` and `tools/bench/compare_runs.py` pass the active profile's producer check. `flags/chain.py` shares the callable type with eager. `docs/execution.md` documents the requirement. The five changed test/fixture files cover the production wiring, synthetic state inputs, real stored S4 shards, and the old eager comparison fixture.
- **Important changes and reasons:** One S4 producer verification is cached per eager input reader, with equality against the committed state at each use. This keeps both S5 phases on one snapshot and refuses replacement or removal. The current S4 attempt still occupies the existing digest field. There are zero hash recipe, schema, profile, pin or JSON reader changes. A missing clusters commit still allows flags and leaves representative election `not_run`. Committed clusters with omitted `s4` produce an explicit input error.
- **Problems, risks and remaining work:** S4 verification adds metadata reads and reads the centering row. Latency is unmeasured. Measure eager S5 resume with the same current fixture before and after when benchmarking is authorized. The pre-schedule identity comparison has no `T030_BASELINE_SRC` for this run. The unrestricted initial Git status hit the workspace denial on the protected entry. Scoped status excludes it and no protected content was read.
- **Result and evidence commands:** Windows CPU unit and mock-contract tests use the canonical `.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- <venv python> -m pytest -q -p no:cacheprovider -o pythonpath=src -n 2 --basetemp <path>`. The main set uses `.tmp/s5s4` with all `tests/flags`, `tests/dedup/test_stage.py`, `tests/dedup/test_dedup_settings.py`, every `test_t030p3_*.py`, and the test files importing flags, CLI composition or the Part 3 fixture (discovered with scoped `git grep -l`). Supplementary sets use separate worktree basetemps for `experiments/e2elarge/test_fixround1.py`, `experiments/e2elarge/test_integration.py`, `tests/dedup/test_crop_copies.py`, and the corrected eager regression. Mutation commands use the same limiter and `.tmp/s5s4m/pytest`; only the changed `inputs.py` or `run.py` is overlaid per invocation via a scratch import hook.
- **Static commands:** `python -B -m ruff check --no-cache <changed Python files>` → `All checks passed!`; `python -B -m ruff format --no-cache --check <changed Python files>` → `12 files already formatted`. Scoped `git diff --check -- docs src tests tools experiments` exits 0. Whole configured mypy target uses `python -B -m mypy --platform win32 --cache-dir .tmp/s5s4mypy/win` then `--platform linux --cache-dir .tmp/s5s4mypy/linux`.
- **Baseline-dependent skips:** Two eager identity comparisons in `test_t030p3_eager_identity.py:86` and one timing comparison in `test_t030p3_timing.py:95` require `T030_BASELINE_SRC`. The Part 3 lazy L2 override test passed in the importer set.
- **Mutations with verified effects:** `skip_producer_check`: stale S4 attempt `88d85c60a08045aaaac6ef8a497e2128` produced `['resumed', 'resumed']`, 1 failed in 13.79 s. `permit_missing_check`: the expected `FlagsInputError` was absent, 1 failed in 16.25 s. `drop_read_only_wiring`: the expected `dedup_clusters.*run S4` refusal became `committed S4 clusters require the S4 currency check`, 1 failed in 14.18 s. `accept_replaced_pin`: the corrected fixture failed because replacing the committed state no longer raised `FlagsInputError`, 1 failed in 19.20 s. Evidence in `.tmp/s5s4m/<mutant>.log`.
- **Cleanup and Git:** The shell guard denied cleanup before deletion. Zero bytes reclaimed. Scratch under `.tmp/s5s4`, `.tmp/s5s4m`, `.tmp/s5s4mypy`, `.tmp/s5s4c`, `.tmp/s5s4v` and `.tmp/s5s4x` is retained. Scoped Git status on `s5s4` shows 12 tracked edits and 2 new files. The 12 tracked edits total +111/-42. No Git write occurred.
- **Conditional checks:** Standalone config sweep, key-effect, digest-pin and evidence-hash-scope sets are `not_run` under the brief's condition because no stage hash or digest recipe changed. Some digest assertions are included in the importer/validator tests. There is no changed JSON reader, so the JSON depth check is `not_run`. GPU, live, paid, Linux runtime and the whole repository pytest suite are outside the brief.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What does eager S5 bind? | `flags/inputs.py:136–165,309–317`, `flags/run.py:181–193,268–317,451–483` at `b263be8` | Raw | The digest encoded 1 S4 attempt ID and 0 expected S4 hashes. Both eager phases resumed after the single override (Step 1). | Source-verified, experiment |
| What check does the producer provide? | `dedup/tables.py:16,22–23`, `dedup/run.py:158–164,313–342`, `dedup/stagehash.py:59–122`, `flags/chain.py:179–205`, `tasks/active/T-030.p3build.md:32–40`, `docs/execution.md:49–51` at `b263be8` | Raw | The producer checks 3 phases (center, pair blocks, clusters), each with the same hash and input digest as its writer. Lazy L2 calls it before consuming clusters. | Source-verified, documented |
| What identifies the pinned state? | `storage/state.py:48–63`, `flags/inputs.py:140–187,331–342` | Raw | The frozen state includes its attempt, hash, input digest and listed files. The equality guard compares all of those fields before using a pinned state. | Source-verified |
| Can the older eager fixture supply a check? | `git show 4abaf2a:src/curation/flags/run.py`, `git show 4abaf2a:src/curation/dedup/__init__.py` | Raw | The baseline exports neither the check nor an `s4` keyword. Its comparison fixture uses the older API under `--baseline`. | Source-verified |

### Committed shard reader audit

Scope is direct consumption of the S4 clusters/edges commit. Other links are listed with their binding and the reason they remain outside this fix.

| Producer → reader | Binding and disposition |
|---|---|
| S4 → eager S5 flags, representative and read-only check | `flags/inputs.py:140–187,331–342`; `flags/run.py:181–198,272–323,463–497`. All three formerly trusted the S4 attempt alone. All now validate its expected stage hash and digest through `current_clusters`; resume still serializes the attempt ID. |
| S4 → lazy S5 election and flags | `flags/chain.py:181–204,282–293`. L2 already checks the expected hash and input digest, and consumers use the returned state. |
| S4 → experiment export and benchmark | `experiments/e2elarge/run_score.py:435–439` supplies the new check to the same reader. `tools/bench/compare_runs.py:254–257,373–376,591–602` already validates direct cluster reads, and now supplies that check to eager S5 provenance too. |
| Decode/index → S2, S3, S4, S5, S6 and S8 | `decode/index.py:152–181`, `gpu_pass/plan.py:74–82,107–113,155–161`, `concepts/inputs.py:102–129`, `dedup/corpus.py:94–117`, `flags/inputs.py:190–202`, `router/inputs.py:254–260`, `decision/inputs.py:338–349`. Readers follow the committed decode listing and its attempt IDs, sometimes also hashing the committed stage hash. No expected decode hash is checked by the listing reader. The decode publication contract is a separate link. |
| S2 → S3, S4 and S5 | `gpu_pass/reader.py:24–35,67–78`, `concepts/inputs.py:95–119,132–143`, `dedup/corpus.py:94–123`, `flags/inputs.py:168–185,207–225`. The S2 producer check compares expected hash and job input digest, including the configured adoption exception. S4 and S5 also bind the committed S2 hash and attempt in their digest. |
| S3 → S6 and S8 | `concepts/reader.py:38–43`, `router/inputs.py` (`_chain`), `decision/inputs.py:295–302`. The source chain recomputes producer hashes and input digests. |
| S4 center/pairs → S4 clusters and fitting reads | `dedup/run.py:281–342,470–477` derives producer hashes/digests and includes center/pair attempts. `dedup/audit.py:48–72` checks pair hash and binds the committed center attempt; the center group reader checks corpus IDs/count in `dedup/groups.py:36–49`. Fit and audit reads consume center/pairs while cluster thresholds may still be unfitted, so the cluster predicate would reject valid fitting inputs. |
| S5 → S6 and S8; S6 → S7/S8, review and apply | `router/inputs.py:171–199`, `decision/inputs.py:229–270,315–333`, `router/run.py:462–518`, `cli/compose.py:75–111`. Lazy checks L3–L5 and expected routing identity. Eager S6 and S8 check representative hash and pin its attempt, without rebuilding the upstream S5 digest; eager S8 flags bind an attempt only. Eager routing indexes bind shard hashes and attempts within their own listing. Extending end-to-end freshness to downstream-only eager commands is separate from direct S4 consumers. |
| S7/review evidence → S8; S8 → S9/apply | `decision/inputs.py:305–333` binds VLM chunk and review attempts; `apply/currency.py:95–135` checks export hash and the expected digest built from S8 references. Selected evidence and publication readers have distinct contracts. Timing/row inspection and raw experiment artifacts are out of scope as they report committed evidence rather than drive S5. |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| S4 near-duplicate cosine freshness | `dedup.near_dup.sscd_cosine_min` in `DedupSettings` | Fitted cosine and search envelope; cannot verify committed clusters with an unfitted cut | `configs/curation.example.yaml:423`; fitted overlays in Configuration impact | `test_eager_refuses_stale_clusters_then_recovers` (0.90 → 0.95, stale and unfitted refusal, recovery); `test_l2_another_s4_cut_or_an_unfitted_s4_with_an_old_cluster_commit_is_refused` | configurable; numeric overrides are test-only |
| Remaining S4 cluster cuts | `dedup.near_dup.phash_hamming_max`, `dedup.max_cluster_size`, `dedup.medoid_cosine_min` in `DedupSettings` | Fitted integer/cosine and width/envelope checks; `clusters_hash` compares the commit | `configs/curation.example.yaml:423,427–428` | `test_each_hash_moves_with_the_keys_its_phase_reads_and_with_no_others`, `test_a_bad_value_is_refused_naming_the_key`, `test_a_missing_key_is_refused_never_defaulted` | configurable |
| S4 center and pair inputs | `features.phash_bits`, `embedding.copy_descriptor.model`, `dedup.near_dup.start`, `dedup.candidate_search` in `DedupSettings` | Descriptor slot identity, width, envelope and search-plan validation; producer verifies both phase hashes and digests | `configs/curation.example.yaml:84,336,410–423` | `test_each_hash_moves_with_the_keys_its_phase_reads_and_with_no_others`, `test_a_non_default_value_reaches_the_settings`, `test_a_bad_value_is_refused_naming_the_key`, `test_the_descriptor_model_must_be_a_descriptor_slot` | configurable; resolved model identity is artifact-bound |
| Optional crop inputs | `dedup.crop_copies.{enabled,band}` and selected `embedding.main_model.chosen` in `DedupSettings` | Enabled mode binds semantic identity on pairs and both fitted cuts on clusters; S4 refuses an unfitted band for a current clusters commit | `configs/curation.example.yaml:424` | `test_the_band_moves_only_the_clusters_hash_and_the_semantic_model_only_the_pairs_hashes`, `test_a_bad_crop_value_is_refused_with_its_key` in `test_crop_copies.py` | configurable; resolved model identity is artifact-bound |
| Schedule and absent clusters | `gpu_pass.schedule.mode` in `GpuPassSettings`; state lookup via `CLUSTERS_STAGE`, `ALL_SHARD` | Existing schedule validation; absent S4 state retains flags-only execution. Committed state requires proof | `configs/curation.example.yaml` schedule; `docs/execution.md:49` | `test_eager_refuses_stale_clusters_then_recovers`, `test_s5_without_s4_flags_commits_and_the_representative_stage_is_not_run`, `test_t030p3_schedule_profile.py` | configurable schedule; protocol-bound state identifiers |
| Check, pin and operator diagnostics | Existing storage reader plus `s4` callable; no new profile setting | Refuse missing check, producer errors and changed pinned state; optional callable is valid for absent clusters and injected providers | `docs/execution.md:49` | `test_eager_refuses_stale_clusters_then_recovers` | safety-bound pin/refusal; protocol-bound error text and step names |

S4 settings and their examples are reused. The patch introduces no provider, endpoint, model, device, topology, dtype, memory budget, worker, retry, timeout, path, seed or lifecycle choice. Test and fixture literals are test-only.

## Handoff

- **Current status:** REVIEWING.
- **What was already done:** Baseline reproduced, direct committed S4 cluster readers fixed and audited, both schedules checked. In total, 811 test cases passed across the importer set, corrected regression and supplemental suites, 3 baseline-dependent cases skipped, and 4 mutants were killed. Patch and evidence are in the worktree.
- **What the next agent must do:** Review the producer wiring and reader audit. The PM owns Git delivery and scratch cleanup. There is no open product decision for this fix.
- **What must not be repeated:** Leave `_pooled` to T-030PP. The baseline reproduction is recorded in Step 1.

## Worker completion

- [x] Changes: Eager S5 and its stored-input readers use the S4 producer's freshness check. The regression covers stale refusal, recovery and valid resume. The patch is uncommitted on `s5s4`.
- [x] Checks: 811 tests passed across the scoped runs and the corrected regression rerun, 3 baseline-dependent tests skipped, and 4 of 4 mutants were killed. Ruff and whole-repository mypy for win32 and linux passed.
- [x] Cleanup: All test and mutation commands exited. The shell write guard blocked deletion, so the scratch paths listed above remain for the PM.
- [x] Remaining: PM review, Git delivery and scratch cleanup. There is no open product decision.
