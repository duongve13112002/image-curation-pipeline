# T-AF-20: Concepts S3 audit fixes

## Task brief

- **Goal:** Fix F-020, F-021, F-057, AUD1-02 and AUD1-03; preserve R-011, R-013, R-030 and R-031.
- **Scope:** `src/curation/concepts/` except `schedule.py` and `worker.py`, related tests, this file, S3 documentation and search enum/schema/example/tests as widened by decision 702. No commits, GPU, network or paid calls.
- **Done check:** Five copied reproductions and branch regressions pass; 3–8 scratch mutants killed; lint and both mypy targets pass; one limited concepts/importer test run; configuration audit complete. Object-store acceptance is not_run.
- **Responsible role:** assigned implementation worker. **Trivial:** no. **Step budget:** approximately 100 calls.
- **Ignored evidence:** `.tmp/repro/` contains the supplied reproductions.

### Research required before code

Audit finding rows and reproductions; S3 stage documentation; named source functions, callers, settings and storage state. Examine installed FAISS behavior before relying on it.

## Step 0

Approved in assignment; implementation command explicitly given.

**Unknowns and failure modes:** cache authority after repartition and interruption; stale or unowned mirror keys; FAISS availability and training on small sets; configuration and resume identity when changing search engines; encoding and lossless serialization.

**Questions:** None requiring user input. Recommended choices: fail closed for incompatible cached text; use configured ANN instead of exhaustive candidate search; preserve ownership boundaries for cleanup.

**Plan:** (1) Finish class sweep and record configuration impact; (2) add reproductions and fix the classes; (3) run limited regression suite, scratch mutations, lint and platform mypy; (4) complete audit and handoff.

**Pre-mortem:** A successful answer might still be shadowed after partial repartition; deletion might escape the exact source prefix or follow links; an index might fail on tiny populations; changed routing could reuse old stage identity; cached strings could no longer round-trip under the new encoding or separator. Test these boundaries and refuse unsafe cases.

| Finding | Root cause / class sweep | Action |
|---|---|---|
| F-020 | `committed_rows` overwrites rows in historical block-index order; reused by generation and reading. | Must fix; inspect commit authority and retries. |
| F-021 | `generated_texts` encodes cached text without revalidating configured codec; `_classify` separately encodes fresh text. | Must fix; check separator and serialization siblings. |
| F-057 | `_sweep_mirror` filters by current file name; cleanup also calls `_remove_stale_mirror`. | Must fix; check source prefix and links. |
| AUD1-02 | `find_neighbors` routes small populations to exhaustive `exact_neighbors`; identity is selected by `engine_name`. | Must fix routing and identity. |
| AUD1-03 | `ReferenceSearch.nearest` chooses exhaustive `_exact` using reference count only; `ReferenceAnnSettings.engine_name` enters input digest. | Must fix routing and identity; inspect reference-row indexing. |

Sweep details: `committed_rows` has two callers (`generated_texts`, `_run_source`); `_classify` already handles an unencodable fresh answer; `export_concept_context` also removes superseded current-name files through the same link-checked deletion helper. `tree/plan.py` and `run.py`/`refstage.py` use the engine identity for resume. `ReferenceSet.build` sorts vectors and IDs using the same permutation before scoring. `refnear.py` separately scores reference vectors against every centroid for the documented reference-nearest stage; this is a same-class all-pairs candidate for PM review and is not changed here.

### Configuration impact

Existing settings: `input.folder_mode.concept_text_file` encoding/names/separator, `input.folder_mode.create_context` export directory and generation controls; `concepts.tree.search` method, block rows, index factory, nprobe, train rows and exact cutoff; `concepts.references.ann` neighbors, index factory, nprobe, train rows and exact cutoff. Parsed by `curation.concepts.settings`, `curation.concepts.tree.settings` and profile validation (`curation.profile.approval`); declared in example profiles. The independent F-021 fix changes only handling of a cached value that the configured encoding cannot represent; it adds no settings or literals. Routing changes must not silently ignore a configured cutoff. No model/provider/device/timeouts/lifecycle changes planned.

Fix round 1 configuration impact: the existing `input.folder_mode.create_context.failed_reasks` controls when paid failures settle; row precedence preserves its recorded retry and attempt counts without changing configuration, profiles, model, resources, paths or lifecycle. Status values and counters are context-table protocol fields. Mirror cleanup retains the existing configured export directory. Error and docstring changes add no settings.

### Fix round 1 class sweep (R-030, R-031, R-032)

| Merge | Evidence and classification |
|---|---|
| `context.committed_rows` | Historical partitions can overlap for one folder key; rank by settled status and paid progress. Both `_run_source` and `generated_texts` consume it. Must fix. |
| `refnear.read_nearest` | Multiple S2 shards can contain the same content; first shard deliberately matches the parent's first vector, and rows contain no retry status or progress. |
| `refstage.load_scales`, `loader.load_stats` | Current planned disjoint concept blocks, validated against current digest/attempt; rows are complete statistics, not partial retry progress. |
| `tree.reader` / `tree.merge` | Current planned relation blocks concatenated; human verdicts intentionally rank by source and table order, not processing progress. |
| `reader` and `inputs` | Read current validated shards and concatenate/yield disjoint planned results; no historical partial-attempt row selection. |

Status meanings checked against `settled`, `waits`, and `_block_rows`: OK and no-image are settled; paid failures preserve reasks/attempts; client-side and not-asked are retriable. Equal ranks retain the first row; distinct equally progressed answers have no documented chronological authority.

## Steps

- Merge preparation (R-030, R-031, R-032): read fix-round handoff and adoption test; locked its shared call count and captured the ordinal before hashing. Repeated-file and merged selection checks are queued through the slot limiter; next record results and classify failures.
- Merge preparation: `ruff check` returned `All checks passed!`; `ruff format --check` returned `1 file already formatted`. The first repeated-file attempt was interrupted after `--keep-duplicates` multiplied collections beyond 20; its partial passes do not establish 20/20. Corrected launcher could not start: `CreateProcessWithLogonW failed: 5` (environment denial; not retried). Merged suite is running.
- Merge preparation result (unit/mock-contract): single-process slot-limited `pytest -p no:cacheprovider -q tests/concepts tests/profile` plus direct `curation.concepts` importers, AST tests and pin/digest suites, with basetemp `.tmp/af20-final-prep/merged`: `5 failed, 3760 passed, 4 skipped in 4325.09s (1:12:05)`. All five are environment/test setup: `test_refscore.py::test_b3`, `test_s3_overlap.py::test_equal[1]`, `test_equal[2]`, `test_fault[die]`, `test_fault[hang]` hit the explicit Windows 259-character path limit (actual 260–261) under this worker's long basetemp. This is not evidence of an AF-20 regression; rerun using a shorter worktree-local basetemp. Skip reasons not captured.

## Merge preparation handoff

- **Work completed:** Protected the test double's `calls.append` and ordinal read with a `threading.Lock`; the second ordinal alone gets the foreign identity. No runtime code or configuration was changed by this worker. Research: `tests/concepts/test_s3_adopt_pass.py` and fix-round-1 handoff above, source-verified.
- **Configuration audit:** No changed operational value, profile, or deployment literal; ordinal `2` and foreign digest are test-only. Existing row-by-row runtime audit above remains applicable; its existing tests are named there. This worker's merged run is not green because of the basetemp issue described above.
- **Evidence and limits:** Ruff check `All checks passed!`; ruff format `1 file already formatted`. Repetition 20/20 is not established: interrupted duplicate expansion, then corrected slot launcher blocked by `CreateProcessWithLogonW failed: 5`; no retry after denial. Object-store acceptance `not_run` per decision 706; GPU, paid calls, network and `apply --execute` not run, out of scope. Scratch `.tmp/af20-final-prep` includes pytest basetemps and cannot be cleaned by the denied process launcher; the temporary launcher script was removed. No commit or push. Inherited changes and the pre-existing missing `.secrets/README.md` status were not modified by this worker.
- **Current status:** BLOCKED; final acceptance checks incomplete.
- **What was already done:** Race fix, lint, merged selection and classification above; all five failures report Windows path-length limits.
- **What the next agent must do:** Run the test file exactly 20 times in one slot using a short worktree-local basetemp, rerun the merged selection with a short basetemp, record summaries and clean this worker's scratch after process creation is available; arrange object-store acceptance under decision 706.
- **What must not be repeated:** Do not use `--keep-duplicates` on repeated file arguments: pytest multiplies collections; do not use the long `.tmp/af20-final-prep/merged` basetemp or count the interrupted run as 20/20.

- Fix round 1: red tests reproduced row precedence and missing-FAISS diagnostics (`6 failed, 7 passed in 0.42s`). Implemented progress ranking, clarified indexed-route text and removed the unused mirror argument. Focused CPU unit/mock-contract and interrupted/repartitioned stage tests: `14 passed in 8.79s`.
- Fix round 1: ruff `All checks passed!`; format `6 files already formatted`. Broad slot-limited concepts/importer suite and four scratch-copy mutations are running or queued; win32 mypy passed and linux mypy is running. Next: record results and cleanup.
- Fix round 1: all seven fix-round Python files pass ruff (`All checks passed!`), format (`7 files already formatted`), and mypy (`Success: no issues found in 7 source files`) on win32 then linux. A search identified a stale `_sweep_mirror` test caller while the broad run was in progress, now updated; delta verification is queued. Environment deviation: `TEMP`/`TMP` were set to the worktree `.tmp` root, rather than a task-specific child; pytest basetemps and mutation paths are task-specific.
- Decision 702 continuation: scope includes the S3 stage document and, if warranted, the search enum/schema/profile/tests. Plan: verify route availability and reference-nearest scaling, update documentation/audit, then run platform mypy and slot-limited suites.
- Mypy was run sequentially on all 14 changed Python files: win32 and linux each report `Found 19 errors in 2 files (checked 14 source files)`, all in `tests/concepts/test_refscore.py` and its imported `tests/concepts/test_refsel.py`; the earlier HEAD-copy comparison reproduced the same errors. Decision 702 says not to fix unrelated baseline errors.
- After aligning the `tree/settings.py`, `settings.py` and `refscores.py` docstrings, repeated mypy sequentially on the 15 changed Python files: both platforms report `Found 19 errors in 2 files (checked 15 source files)`, in those same baseline files. Ruff reports `All checks passed!` and `15 files already formatted`.
- The reference-search singleton docstring was then clarified; mypy was repeated in win32 then linux order with the identical 19-error baseline. This continuation added no runtime branch, so decision-702 branch mutants are not applicable.
- Source evidence: `tree/neighbors.py::find_neighbors` dispatches only to FAISS; `dedup/search.py` offers FAISS and exhaustive NumPy/Torch engines, while `dedup/mih.py` indexes binary Hamming codes, not tree float vectors. No second eligible tree route exists.
- Profile comments in `configs/curation.example.yaml` were aligned with the S3 routes; values are unchanged. Noticed, not done: `src/curation/probe/stage.py::nearest_concepts` still invokes `exact_neighbors` below the tree cutoff, a separate out-of-scope R-032 all-pairs route for PM follow-up.
- Noticed, not done: `refscores._import_faiss` still mentions the former exact cutoff in its missing-package error; the stage preflight in `run.py` is accurate. This message-only issue is separate from the accepted runtime change.
- `refnear.run_near_task` builds rows from S2 reference embeddings; `references.nearest_others` multiplies unique reference-content blocks by `CentroidSet` concept centroids. The product is R × C × d, not image × image; R and C can each grow with input size, so this is not a fixed numerical bound. Per decision 702 leave it unchanged.
- CPU unit operation-count probe through `test_slot.py`: six reference contents × two centroids yielded 12 products; the same references × four centroids yielded 24 products; `1 passed in 1.60s`. The tiny fixture measures matrix shape, not runtime or performance.
- The concepts/profile/importer suite and a small matrix-dimension probe are queued through `test_slot.py`; neither has bypassed the shared limit. No runtime branch was added in this continuation, so new-branch mutation testing is not applicable.
- Decision-702 final suite: `3296 passed, 2 skipped in 4215.31s (1:10:15)` through `test_slot.py` over `tests/concepts`, `tests/profile`, `tests/cli/test_curate_modes.py`, `tests/cli/test_curate_units.py`, `tests/cli/test_decision_chain_wiring.py`, `tests/cli/test_gpustart_outcome.py`, `tests/probe/test_probe_fix2.py`, and `tests/probe/test_probe_t032x.py`; worktree source, project interpreter, `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, no pytest cache, worktree basetemp.
- Cleanup: `purge_tmp.py purge-children <worktree>/.tmp af20` removed approximately 1.09 GB; `purge-children <worktree>/.tmp af20-mut` removed the earlier mutation driver and remaining owned mutation scratch.
- Continuation: PM confirmed search route identity must include route-selecting values; preserve R-030 and R-031. All five audit findings remain must-fix.
- Plan: complete cache and mirror fixes; resolve index routing and identities; run regressions, mutations, static checks and audit.
- Research: audit rows, S3 specification, named callers and search settings inspected.
- F-021: added a controlled input refusal and focused reproduction; next complete the remaining findings and acceptance checks.
- Continuation: five supplied scenarios pass (`5 passed in 0.86s`); F-057 reproduction's helper path fixed from project `stages` to `tests/stages`.
- Search cutoffs now select cutoff-bounded versus configured-batch FAISS and are included in route identities; this changes prior exact-search semantics to satisfy R-030 and forces a new identity under R-031. Configured IVF may refuse a population too small to train.
- Added a route/hash regression for each cutoff and copied the remaining four reproductions. The full concepts/importer run is in progress; early failures are under investigation and the mutation driver waits for a slot.
- Added singleton-reference handling and removed-source mirror cleanup, with focused regressions; the first broad run started before these edits and must be repeated on final bytes.
- On the current changed files, mypy win32 and linux each report `Success: no issues found in 11 source files`; final lint and tests still pending.
- Updated existing S3 tree/reference tests that asserted the retired exact-route behavior. `docs/stages/S3-concept-scores.md` still describes that behavior; documentation is outside this brief's permitted scope and requires PM follow-up.
- Initial broad run on changing bytes: `8 failed, 738 passed in 2891.93s (0:48:11)`; seven old exact-route assertions were updated and the one-reference route was added. Final-byte rerun is in progress with `OMP_NUM_THREADS=1` and `MKL_NUM_THREADS=1`.
- Three scratch mutants killed: cache precedence, codec refusal, old-name mirror cleanup. The first mirror mutant attempt used a stale scratch copy and failed collection; it was not counted, and a corrected copy killed that mutant.
- Mypy on all 14 explicitly changed files exposed 19 errors in existing `test_refscore.py` and its imported `test_refsel.py`; the unchanged lines need a baseline comparison before attributing them to this patch.
- Baseline comparison: an untouched `git show HEAD:tests/concepts/test_refscore.py` scratch copy reports the same 19 mypy errors on win32; the changed-file invocation also reports those same 19 on linux. The optional clock tool was denied by its exact-role allowlist and was not retried.
- Final static checks so far: ruff `All checks passed!`; format `14 files already formatted`; mypy for the five runtime files and six new tests reports `Success: no issues found in 11 source files` on win32 and linux. Including all changed files reports the 19 verified baseline errors on both.
- Supplemental final configuration and route probes: `10 passed in 0.36s`, slot-limited. Broad final run remains in progress.

## Completion report

- **Work completed:** F-020 cache preserves successful retry over stale failed rows; F-021 refuses an unencodable cached text; F-057 removes stale filenames and removed-source mirrors while preserving active sources; AUD1-02/03 use configured FAISS for candidate searches and bind route inputs to resume identity. `refscores` handles the singleton-reference case without search and excludes own content. Five reproduction scenarios and route/configuration regressions added; F-057 reproduction helper path corrected to `tests/stages`.
- **Result and evidence:** Decision-702 CPU unit/mock-contract suite `3296 passed, 2 skipped in 4215.31s (1:10:15)`; reference-centroid dimension probe `1 passed in 1.60s`. Earlier accepted suite `750 passed`, supplemental `10 passed`; three of three prior mutants killed. New branch mutants `not_run`: this continuation introduced no new runtime branch. Ruff `All checks passed!`; format `15 files already formatted`, followed by `1 file already formatted` after a docstring clarification. Win32 and linux mypy each: `Found 19 errors in 2 files (checked 15 source files)`; an unmodified HEAD copy reproduced the same 19 errors.
- **Important changes and reasons:** Former exact cutoffs select cutoff-bounded versus configured-batch ANN routing; cutoff and route enter concept-pair stage hash and reference-score input digest, invalidating pre-change state. No stored digest pin was changed; the S3 score pin names a different digest. Configured IVF indexes can refuse too-small training populations; a single reference needs no search. Decision 702 classifies the only implemented tree method, FAISS, as protocol-bound; no unimplemented method was added. Updated S3 docs, source docstrings and example-profile comments without changing configuration values.
- **Problems, risks and remaining work:** Existing wider mypy baseline has 19 errors in `tests/concepts/test_refscore.py` and `tests/concepts/test_refsel.py`, not fixed under decision 702. `refnear.py` is R × C × d (reference contents × concept centroids × width), and both R and C can grow, so worst-case work can still grow quadratically when both scale with the input; decision 702 directs leaving this reference-to-centroid path unchanged. Separate `probe/stage.py::nearest_concepts` can execute exhaustive search below cutoff and needs PM follow-up. Real object-store acceptance, GPU and network: `not_run` (not authorized/profile absent). No commit.

**Commands and cleanup:** With the project interpreter, worktree `PYTHONPATH`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, and temp under `.tmp/af20`, ran `python -B tools/agent-workflow/test_slot.py -- python -m pytest -p no:cacheprovider -q tests/concepts tests/profile tests/cli/test_curate_modes.py tests/cli/test_curate_units.py tests/cli/test_decision_chain_wiring.py tests/cli/test_gpustart_outcome.py tests/probe/test_probe_fix2.py tests/probe/test_probe_t032x.py --basetemp=<worktree>/.tmp/af20/bt --tb=short`. The dimension probe ran through the same limiter from `.tmp/af20/test_refnear_scale.py`. Ruff and both mypy targets ran on changed Python files. Owned `.tmp/af20` and `.tmp/af20-mut` removed (approximately 1.09 GB in this continuation).

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Finding scope | `tasks/active/T-AUDIT1201.md` findings and T-AF-20 plan | raw | Five failures and object-store acceptance limitation | documented |
| S3 contract | `docs/stages/S3-concept-scores.md` | raw | Decision 702 updates the former exact-cutoff wording to the implemented indexed routes and resumable identities | documented |
| Cache, search and mirror behavior | `src/curation/concepts/context.py`, `tree/neighbors.py`, `refscores.py`, their settings and `refstage.py` | raw | The five routing/serialization/cleanup defects are present in source | source-verified |
| FAISS search contract | Project `.venv/Lib/site-packages/faiss/class_wrappers.py`, installed environment; `docs/note/N135-faiss-and-numpy-facts-for-s4.md` | raw | `search(x, k)` takes float32 query rows and returns float32 distances and int64 labels shaped `(n, k)`; insufficient hits carry label `-1` | source-verified |
| Alternate tree search | `src/curation/concepts/tree/neighbors.py`, `src/curation/dedup/search.py`, `src/curation/dedup/mih.py` | raw | Only FAISS is reachable for tree float-vector candidates; dedup alternatives are exhaustive or binary-Hamming | source-verified |
| Reference-nearest scaling | `src/curation/concepts/refnear.py`, `src/curation/concepts/references.py::nearest_others` | raw | Device product uses unique reference-content rows × concept centroids × vector dimensions; both population counts can grow | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Cached text encoding | `input.folder_mode.concept_text_file.encoding` | `ground_truth.config.v_encoding` | `configs/curation.example.yaml` | `test_cached_text_codec_is_revalidated`; `test_text_codec_setting_accepts_override_and_refuses_unknown_codec` (supplemental run: 10 passed) | configurable |
| Mirror location | `input.folder_mode.create_context.export_dir` | `ContextSettings` and storage key validation | `configs/curation.example.yaml` | `test_export_mirrors_the_texts_and_is_idempotent`, `test_bad_create_context_values_are_refused` | configurable |
| Tree cutoff | `concepts.tree.search.exact_below_concepts` | `TreeSettings.from_values` | `configs/curation.example.yaml` | `test_tree_route_changes_stage_identity_and_uses_index`, `test_an_out_of_range_or_mistyped_value_is_refused_naming_the_key` | configurable |
| Tree query batch | `concepts.tree.search.block_rows` | `TreeSettings.from_values` | `configs/curation.example.yaml` | `test_tree_configured_batch_width_reaches_index`, `test_an_out_of_range_or_mistyped_value_is_refused_naming_the_key` | configurable |
| Tree index method | `concepts.tree.search.method` | `TreeSettings.from_values`, `DEDUP_INDEX_METHODS` | `configs/curation.example.yaml` | `test_an_out_of_range_or_mistyped_value_is_refused_naming_the_key`; no non-default route exists: tree dispatches solely to FAISS, dedup alternatives are exhaustive or binary Hamming | protocol-bound (decision 702) |
| Tree index factory | `concepts.tree.search.index.factory` | `TreeSettings.from_values` and FAISS training | `configs/curation.example.yaml` | `test_the_engine_name_carries_every_value_that_changes_the_candidates`, `test_an_index_that_cannot_be_trained_or_has_no_nprobe_is_refused_naming_the_key` | configurable |
| Tree probes | `concepts.tree.search.index.nprobe` | `TreeSettings.from_values` and FAISS parameters | `configs/curation.example.yaml` | `test_the_engine_name_carries_every_value_that_changes_the_candidates`, `test_an_out_of_range_or_mistyped_value_is_refused_naming_the_key` | configurable |
| Tree training rows | `concepts.tree.search.index.train_rows` | `TreeSettings.from_values` and FAISS training | `configs/curation.example.yaml` | `test_the_engine_name_carries_every_value_that_changes_the_candidates`, `test_an_out_of_range_or_mistyped_value_is_refused_naming_the_key` | configurable |
| Reference cutoff | `concepts.references.ann.exact_below_references` | `_references` and `ReferenceAnnSettings` | `configs/curation.example.yaml` | `test_reference_route_changes_identity_and_calls_index`, `test_refusal`, `test_missing` | configurable |
| Reference index factory | `concepts.references.ann.index.factory` | `_references` and FAISS training | `configs/curation.example.yaml` | `test_reference_index_overrides_reach_identity`, `test_refusal`, `test_faiss_refusals` | configurable |
| Reference probes | `concepts.references.ann.index.nprobe` | `_references` and FAISS parameters | `configs/curation.example.yaml` | `test_reference_index_overrides_reach_identity`, `test_refusal` | configurable |
| Reference training rows | `concepts.references.ann.index.train_rows` | `_references` and FAISS training | `configs/curation.example.yaml` | `test_reference_index_overrides_reach_identity`, `test_refusal` | configurable |
| Reference neighbor count | `concepts.references.ann.neighbors` | `_references` | `configs/curation.example.yaml` | `test_reference_neighbor_override_changes_result_count`, `test_refusal` | configurable |
| Source subtree structure and status values | Storage key and context row contracts | Existing validation | Not applicable | `test_changed_primary_filename_is_removed`, `test_old_partition_does_not_override_retry` | protocol-bound |
| Singleton cardinality | One reference is the only possible candidate | Algorithm invariant | Not applicable | `test_single_reference_needs_no_index_and_excludes_own_content` | safety-bound |
| Fix round 1: paid failure retry settlement and preservation | `input.folder_mode.create_context.failed_reasks` | `ContextSettings.from_values`, `settled` | `configs/curation.example.yaml` | `test_a_reask_round_out_of_max_calls_commits_the_paid_answers_and_asks_only_the_rest_later` changes the budget; `test_bad_create_context_values_are_refused`, `test_a_missing_create_context_key_is_refused` | configurable |
| Fix round 1: status precedence and counters | Context table `status`, `reasks`, `attempts` | Context schema and stage state machine | Not applicable | `test_merge_keeps_progress_in_both_block_orders`, `test_interrupted_repartition_matches_uninterrupted` | protocol-bound |
| Fix round 1: FAISS diagnostic | Reference count and import availability | Existing preflight and import error | Not applicable | `test_missing_faiss_message_matches_reference_preflight` | protocol-bound |
| Route names in artifact identity | `bounded` / `batched` identify the executed route | Constructed internally | Not applicable | `test_tree_route_changes_stage_identity_and_uses_index`, `test_reference_route_changes_identity_and_calls_index` | artifact-bound |

## Handoff

- **Current status:** REVIEWING; decision-702 verification complete, with baseline errors and independent follow-ups stated above.
- **What was already done:** Five scenarios pass within the accepted 750-test run; decision-702 combined suite 3296 passed and two skipped; scaling probe passed; three prior mutants killed; lint clean; S3 docs and example comments updated; `refnear` measured and enum classified.
- **What the next agent must do:** Review changes, follow up the 19 pre-existing mypy errors and separate probe-stage all-pairs path, and arrange object-store acceptance when authorized and configured.
- **What must not be repeated:** Do not touch protected paths or the excluded modules; do not treat the initial stale-copy mutation collection error or preliminary broad test failures as final results.

## Worker completion

- [x] Changes: Merge preparation locks the adoption test double's shared call count; fix-round details and configuration audit remain below.
- [x] Checks: Merged selection `5 failed, 3760 passed, 4 skipped in 4325.09s (1:12:05)`; all five failures hit the Windows path limit under the long basetemp. Ruff and format passed. The 20-run check is incomplete after process creation was denied.
- [x] Cleanup: The temporary repeat launcher was removed; `.tmp/af20-final-prep` pytest basetemps remain because process creation was denied. Both slot commands exited.
- [x] Remaining: Run the 20 repetitions and merged selection with shorter basetemps, clean the remaining scratch, and arrange object-store acceptance per decision 706. Changes are uncommitted.

## Fix round 1 completion report

- **Work completed:** AF20-R1 ranks historical folder rows by success, no-image, paid status, reasks and attempts, and tests both partition orders and interrupted/repartitioned stage progress. AF20-R2 corrects and tests the missing-FAISS error. AF20-R3 aligns the indexed-route docstrings. AF20-R4 removes the unused mirror argument and updates both callers. The requested class sweep appears above. Review findings are retained verbatim in `.tmp/review1.md`.
- **Research evidence:** Source-verified `context.py` status definitions, `settled`, `waits`, `_block_rows`, partition merge and mirror caller; `refscores.py` and `run.py` missing-FAISS preflight; multi-shard readers in `inputs.py`, `reader.py`, `loader.py`, `refnear.py`, `refstage.py` and `tree/reader.py`/`merge.py`. These are project-owned implementations; no external API claims introduced.
- **Configuration audit:** Existing table above remains applicable; fix-round rows were added for failed reasks, status/counter protocol, and dependency diagnostic. Status constants and table keys are protocol-bound; the diagnostic text is explanatory. No new deployment value, model, device, route, path, timeout or lifecycle setting was introduced.
- **Unit/mock-contract evidence:** Pre-fix targeted tests: `6 failed, 7 passed in 0.42s`. First focused fix checks: `14 passed in 8.79s`; after updating the mirror caller and intermediate resume assertion: `15 passed in 11.95s`; after adding independent reasks-versus-attempts case, focused context tests plus the adoption-test investigation: `16 passed in 26.13s`.
- **Broad unit/mock-contract suite:** project interpreter `-B tools/agent-workflow/test_slot.py -- <project interpreter> -m pytest -p no:cacheprovider -q tests/concepts tests/probe/test_probe_fix2.py tests/probe/test_probe_t032x.py tests/profile/test_t020b_profile.py tests/cli/test_curate_modes.py tests/cli/test_curate_units.py tests/cli/test_decision_chain_wiring.py tests/cli/test_gpustart_outcome.py --basetemp=<worktree>/.tmp/af20-suite`: `2 failed, 766 passed in 2781.76s (0:46:21)`. `test_changed_primary_filename_is_removed` called the old signature; corrected and passed in the 15-test delta. `test_one_scoring_shard_of_another_identity_refuses_the_stage_and_keeps_nothing` did not raise `AdoptRefused`; it passed in the separate 16-test delta. Its thread-shared counter may make the fixture nondeterministic, but root cause is unproven and it remains an open test reliability concern. No broad final-byte rerun was made.
- **Mutation evidence:** slot-limited project-interpreter `.tmp/af20-mut2/driver.py` imported mutated scratch module paths, never modified source, and killed 4/4 mutations: status precedence, reasks precedence, attempts precedence, and dependency message. Earlier attempt using `False` for paid-status survived because attempts distinguished the fixture; a reasks mutant likewise survived until an independent conflicting-counter fixture was added. These are not counted as kills.
- **Static evidence:** project interpreter `-m ruff check` on the four runtime files and three fix-round test files: `All checks passed!`; `-m ruff format --check` on the same: `7 files already formatted`. `-m mypy --platform win32` then `--platform linux` on those seven files: each `Success: no issues found in 7 source files`. Package origin was the worktree `src/curation/__init__.py`.
- **Limits / not_run:** GPU, cloud, external network, object-store acceptance and performance not run (not authorized). The long suite was run before the final test-only corrections, and its adoption failure is not explained conclusively. No commit or push. `TEMP` and `TMP` were set to worktree `.tmp` rather than a task-specific child for initial checks, as recorded in Steps.
- **Cleanup and Git:** `purge_tmp.py purge-children <worktree>/.tmp af20-red af20-focused af20-suite af20-final af20-delta af20-mypy af20-mut2` removed the owned scratch trees and reported approximately 0.24 GB freed. `.tmp/review1.md` remains. Scoped Git status contains the inherited T-AF-20 changes and this fix-round's source, tests and task file; the new message test is untracked. `git diff --check` on tracked fix-round runtime files and mirror test returned no output. No Git write was made.
- **Current status:** REVIEWING, with the broad-suite adoption failure requiring PM review.
- **What was already done:** Four requested fixes, class sweep, config audit, targeted tests and four scratch mutations; static checks clean on both target platforms.
- **What the next agent must do:** Review the fix and investigate the intermittent adoption-test failure if it recurs; decide whether a merged final-byte suite is required. Preserve `.tmp/review1.md`.
- **What must not be repeated:** Do not count the initial surviving mutants as kills, claim the broad suite passed, rerun GPU/network work, or repeat the already completed long suite without a new reason.
- **Noticed, not done:** The previous handoff's probe-stage exhaustive route and object-store acceptance remain outside this fix-round scope.
- **Lessons learned:** A precedence test must vary the ordered counters independently; correlated reasks and attempts let a broken comparison survive.
