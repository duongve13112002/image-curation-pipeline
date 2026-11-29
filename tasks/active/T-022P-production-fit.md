# T-022P Production-origin fit — Step 0 design

## Turn 8: merge check

### Step 0

- **Unknowns:** Whether the merged production VLM path always reaches the routing-bound extent and chunk checks, and whether merged fixtures remain compatible.
- **Questions:** None blocking; decisions 619, 621, 622 and 625 define the authorized behavior.
- **Plan:** (1) In progress: inspect the merge and call paths. (2) Run the requested fit, ground-truth and VLM regression batch through the shared slot. (3) Record static checks and merge evidence; fix only a demonstrated composition defect.
- **Finish line:** Routing identity is enforced for production VLM collection runs, the requested batch has a recorded result and remaining limits are stated.

### Configuration impact

No runtime or configuration change is planned; this is a merge verification. A demonstrated runtime defect would require updating this impact and the audit before editing.

- **Progress 1:** `git diff bc456d3c f99715d4 -- src/curation/fit/cal_inputs.py` shows routing-bound extent and chunk checks in `_vlm_calls`; both local and external collection roots call `_vlm_calls` before `vlm_rows`, independent of production, and absent extents are refused. No runtime change is indicated by inspection. The merge changed `tests/fit/test_fit_vlm_runs.py`; no profile or digest-pin file appeared in the scoped diff.
- **Progress 2:** The requested single pytest batch is queued through `test_slot.py`; final static checks on `cal_inputs.py`: Ruff `All checks passed!`, format `1 file already formatted`, mypy `Success: no issues found in 1 source file`. No source edit was made.
- **Progress 3:** The requested merge batch completed `2346 passed, 4 skipped in 637.35s`; no runtime fix was needed. Synthetic tests are not live-model evidence. The config sweep, profile importers and digest pins were not rerun in this merge check; previous results are recorded in turns 5–7, and the scoped merge diff changed no profile or digest-pin file.

### Configuration audit

No runtime or configuration values changed in this verification. The existing production fit and routing-identity settings and refusal behavior remain covered by the earlier audits and the requested merge batch. No model, provider, device, resource or threshold default was introduced.

## Turn 7

### Step 0

- **Unknowns:** Whether the two corrected test fixtures reach their intended assertions and genuinely verify provenance, report evidence and resume behavior.
- **Questions:** None blocking; decisions 619, 621 and 625 authorize the scope.
- **Plan:** (1) In progress: run the two changed test files once through the shared slot. (2) Inspect failures and fix only the failing test if needed. (3) Verify assertions and record the final configuration audit and handoff.
- **Finish line:** Both tests pass for the stated behavior, the changed test files pass, and audit evidence and any limits are recorded.

### Configuration impact

No runtime changes or new configuration are planned; this turn verifies the existing production provenance and calibration audit rows.

- **Progress 1:** Both changed test files passed through `test_slot.py`: `13 passed in 8.62s`. The earlier failures were a synthetic calibration setting left as `design_required` and comparing a `Sentinel` to a string.
- **Progress 2:** The integration test's original resume assertion could pass with an empty router pool, so the test now also requires both manifest-labelled items in the router-pair evidence. The strengthened test passed: `1 passed in 5.00s`. S0/S3 scores, calibration settings and baseline inputs are labelled doubles; manifest validation, scenario publication, calibration, evidence, loader and resume use real code.
- **Checks:** Ruff `All checks passed!`; `ruff format --check`: `2 files already formatted`; mypy `Success: no issues found in 2 source files`. No GPU, paid call, user data or live model used. The secret-path and GPU/model cases were excluded under the brief; the turn-6 config/profile batch otherwise had `2745 passed, 2 skipped` and the source is unchanged.

### Configuration audit — final

| Operational value or behavior | Validation and example | Non-default override and refusal evidence | Literal class |
|---|---|---|---|
| Provenance and explicit-label selection | Existing manifest validator, source/split binding and `contracts/production-provenance.md`; decision 625 | `test_manifest_to_calibration_overlay_resumes_after_interruption` passes; its ingestion portion rejects a wrong digest and changed bytes; turn-5 explicit-label tests cover no-match, unknown and unlabelled concepts | protocol-bound |
| Fit calibration, sentinel and evidence | Existing profiles and calibrated per-class rules, `fit_from_gt` until evidence meets them | `test_one_sided_vlm_pool_keeps_sentinel_and_reports_reason` passes; turn-5 calibration tests exercise alternate settings and insufficient inputs | configurable; fixture settings test-only |
| Profile and operating-point settings | Existing profile validation and examples | `test_config_key_effect` and profile importer/config sweep cases passed in turn 6; `test_every_value_the_settings_read_changes_the_hashed_view` and production refusal tests passed in turn 5 | configurable |
| External verdicts, exclusions, silver and benchmarks | Existing settings; production manifest-only restriction | Turn-5 override/hash tests and `test_production_calibration_refuses_external_verdict_files` / `test_production_refuses_nonproduction_label_sources` passed | configurable and safety-bound |

No runtime setting, default or source literal changed in turns 6–7. Configuration audit is complete for the tested paths; high-risk independent review remains. Limits: the integration uses synthetic labelled doubles, and the secret-path and GPU/model tests are `not_run` as instructed.

## Turn 6

### Step 0

- **Unknowns:** Whether the existing synthetic ingestion and scoring fixtures can drive a real calibration fit and simulate interruption at overlay publication without replacing the provenance checks; whether the existing evidence writer records the one-sided reason and retains the sentinel.
- **Questions:** None blocking; decision 625 settles explicit-label semantics.
- **Plan:** (1) In progress: trace synthetic ingestion, calibration and storage fixtures. (2) Add integration and one-sided report tests, preserving real provenance and declaring any test doubles. (3) Run the requested single slot batch and static checks; finish the configuration audit and hand off for review.
- **Finish line:** Synthetic manifest-to-calibration overlay and interruption/resume evidence, one-sided sentinel/report assertion, configuration sweep and importer results are recorded; no user data or live inference.

### Configuration impact

Tests and decision wording only unless a test exposes a must-fix runtime defect; no new operational value, default or literal is planned. Existing turn-5 configuration rows require the two new assertions and the requested configuration sweep.

- **Progress 1:** Extended the real synthetic manifest ingestion test through production provenance validation, real router calibration, an injected overlay-write interruption, resumed shards, evidence-record loading and byte comparison. S0/S3 scores and the baseline technical input are explicitly labelled test doubles. Added a real one-sided VLM fit/report/overlay sentinel assertion. Both are unrun; they may pass immediately because the behavior already exists.
- **Progress 2:** Decision 625 is recorded in implementation notes. The configuration search found ten test files outside the already-passed fit/ground-truth/profile batch; one is the secret-path test and is excluded by the brief, and GPU/real-model cases are deselected. The requested one-slot batch will include the rest and the profile importer suite.
- **Progress 3:** The single batch has been issued through `test_slot.py` and is waiting for the shared slot; Ruff `All checks passed!`, Ruff format `2 files already formatted`, and mypy `Success: no issues found in 2 source files`. The test exercises existing behavior, so no pre-implementation red run is claimed. Scratch is retained for the PM.
- **Progress 4:** The combined slot batch is running and has reported two early failures; detailed tracebacks and the total are pending. No source was changed during the run.
- **Progress 5:** The sole requested slot batch completed `2 failed, 2745 passed, 2 skipped in 1339.49s`. The integration fixture supplied `design_required` where calibration needs a concrete synthetic setting; the one-sided test compared a `Sentinel` object to a string. Both test fixtures were corrected after the run; their corrected behavior is `not_run` because this turn was limited to one slot command. The source remains unchanged, so turn-5 source digest/importer coverage is still applicable. The secret-path config test and GPU/model tests were excluded under the brief.

### Turn 6 configuration audit — final result: incomplete

| Affected value or behavior | Validation and example | Override/refusal evidence | Result and literal class |
|---|---|---|---|
| Manifest pair eligibility and production provenance | Existing validator and `contracts/production-provenance.md`; decision 625 | Turn-5 explicit-label and invalid-provenance tests passed; new manifest-to-calibration test failed on its synthetic setting and was corrected | Incomplete until corrected integration test runs; protocol-bound |
| Calibration thresholds, model/mode and one-sided evidence | Existing validated fit profile, `fit_from_gt` example and per-class checks | Turn-5 calibration and one-sided result tests passed; new sentinel/report test failed on its assertion and was corrected | Incomplete until corrected report test runs; configurable and test-only synthetic settings |
| Profile keys and overrides | Existing config profiles and validators | Current config/profile batch's 2,745 passing tests include the profile importers and `test_config_key_effect`; excluded secret-path and GPU/model files are `not_run` under the brief | Partial; configurable |

No runtime configuration, default or production source literal changed this turn. Final Ruff: `All checks passed!`; `ruff format --check`: `2 files already formatted`; mypy: `Success: no issues found in 2 source files`. No model, GPU, paid call or user data was used.

## Turn 5

### Step 0

- **Unknowns:** The existing router and VLM pool joins, the exact label-to-concept identity, and existing insufficient-evidence reporting must be verified before choosing a production-only selector. Dev fit identity and bytes must remain unchanged.
- **Questions:** None blocking: the brief supplies the explicit-label-only PM decision pending user review and requires conservative exclusion of unknown labels.
- **Plan:** (1) In progress: trace pair selection, ingestion labels and existing family tests. (2) Add synthetic red-first selection and refusal tests, implement the production path, and retain current fit rules. (3) Update docs and the configuration audit; run a bounded final-bytes test batch, static checks and targeted mutants.
- **Finish line:** Explicit production positives and negatives reach router and VLM calibration without inferred negatives; insufficient pools retain sentinels with reasons, dev digest stays pinned, and final-byte evidence and audit are recorded.

### Configuration impact

No new user-configurable value is planned. Existing fit inputs, scenario identities, model bindings, split settings and calibration rules remain validated by their existing profiles and evidence checks; production pair eligibility is derived from manifest-bound labels. The configuration audit must identify tests for the affected existing settings and classify all added literals.

- **Progress 1:** `pairs.py` supplies both router and VLM labels from `ImageTruth`; production must preserve the manifest outcome and own-folder identity through `truth_of`, leaving the default dev selector unchanged. Added synthetic router and VLM selection tests; the red-first router test is waiting for the shared slot.
- **Progress 2:** The shared slot remained occupied, so the queued red test was bound to a scratch copy of the exact pre-change selector; implementation proceeded while it waits. Added production-only own-concept selection, source-table folder binding for VLM calls, explicit nonproduction label-source refusals, and refusal of external verdict/exclusion files. Red/green execution remains pending; do not treat this as tested.
- **Progress 3:** The report path also carried unconditional dev-construction notes; production reports now replace those notes with the explicit-label rule, without changing dev notes. Ruff and mypy passed on an earlier intermediate version; final-byte checks remain pending. Four isolated selector mutants are queued through the shared slot.
- **Progress 4:** A forbidden `keep` can describe rejection for reasons other than concept absence, so it is not a negative concept label. `no_match` is the explicit negative; supported tags and forbidden `no_match` can support a positive. This conservative mapping is reversible and remains pending test execution.
- **Progress 5:** Pre-change snapshot red: `3 failed, 92 deselected` with the expected missing production argument; it was executed after implementation began because the shared slot was occupied. Four scratch selector mutants were detected (`4 failed`, each an assertion on changed behavior). Final-byte batch is queued; final Ruff `All checks passed!`, Ruff format `5 files already formatted`, mypy `Success: no issues found in 5 source files`. Host guard denied deletion of the task's scratch copies; they remain for PM cleanup.
- **Progress 6:** Final-byte slot batch: `4934 passed, 6 skipped in 2080.32s`; it covered `tests/fit tests/ground_truth tests/profile` and direct importers of changed modules outside those directories. The separate configuration-reference sweep outside those directories was not run, to avoid repeating the complete prior wide sweep. The synthetic selector tests use label rows rather than exercising a manifest-to-fit integration; no live evidence was collected.

## Worker completion

- [x] Changes: Verified merged production VLM collection path shares routing-identity and extent checks; no runtime source change was needed.
- [x] Checks: Merge batch `2346 passed, 4 skipped`; Ruff `All checks passed!`; format `1 file already formatted`; mypy `Success: no issues found in 1 source file`.
- [x] Cleanup: No processes or slot waiters remain, and no commit was made. Scratch remains for PM cleanup as previously instructed.
- [x] Remaining: Two independent high-risk reviews; secret-path and GPU/model work were not run. Config/profile/pin suites were not repeated because no related merge files changed.

- **Current status:** REVIEWING; merged calibration path and requested test batch pass.
- **What was already done:** Production VLM and routing identity composition inspected; merge regression and static checks passed.
- **What the next agent must do:** Obtain two independent high-risk reviews of provenance binding, fit selection, resume and audit.
- **What must not be repeated:** Do not rerun unchanged passing suites without a new reason; do not infer negative labels from absence.

### Turn 5 configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal test | Literal class |
|---|---|---|---|---|---|
| Production pair selection | Manifest fields `expected_outcome`, `forbidden_outcomes`, tags and split; scenario source provenance | Manifest validator and exact own-concept join; null and unknown excluded | `contracts/production-provenance.md` | `test_production_router_pairs_use_only_explicit_own_concept`, `test_production_vlm_rows_exclude_unlabelled_concepts`, `test_production_router_excludes_unknown_keyword` passed; manifest-to-fit integration outstanding | protocol-bound |
| Router and VLM family selection | Existing `--router`, `--vlm-calls` and validated model/mode profiles | Existing calibration and per-class rules; no new default | `docs/run-guide.md` (g), existing profile examples | `tests/fit` calibration suites and one-sided VLM test passed; production evidence-report assertion outstanding | configurable |
| Silver and benchmark sources | Existing `--silver-run`, `--benchmark-source` and fit source settings | Production refuses AI-labelled silver and public benchmark evidence | Existing profiles | `test_production_refuses_nonproduction_label_sources` passed | safety-bound |
| External verdicts and exclusions | Existing `fit.user_verdicts.file`, `fit.vlm_label_exclusions.file` | Non-null files refused for production calibration to enforce manifest-only labels | Existing example profile declares null | `test_every_value_the_settings_read_changes_the_hashed_view`, `test_production_calibration_refuses_external_verdict_files` passed | configurable |

No model, device, threshold, path or resource default is added. Outcome and tag names are protocol-bound; the production-only report wording is artifact-bound evidence text; fixture constants are test-only. Audit coverage remains incomplete where the table identifies outstanding integration assertions and the separate configuration-reference sweep.

## Turn 4

### Step 0

- **Unknowns:** Validator compatibility and actual split and occurrence binding need verification. The source snapshot, attestation, labels and committed scenario must remain bound across failures, fits and resumes; the current loader still refuses production.
- **Questions:** None blocking: decisions 619–621 and the assignment settle the authorized build and PM decisions A/B.
- **Plan:** (1) In progress: inspect validator and existing storage/fit paths and start the focused tests through the shared slot. (2) Implement ingestion and fail-closed evidence binding, then the production fit and digest-sensitive resume. (3) Complete synthetic tests, documentation, configuration audit and required checks; finish only when the production round trip and dev digest are verified.
- **Finish line:** production data ingest and fit round-trip with provenance checked; dev/forged/mixed inputs refuse; dev byte and digest pins remain unchanged; requested test and audit evidence recorded.

- **Progress 1:** Merged validator dataclasses and public signatures match the agreed interface. Through `test_slot.py`, `tests/ground_truth/test_production_ingestion.py tests/ground_truth/test_production_provenance.py -q` produced `71 passed, 2 skipped in 3.01s` (synthetic; no GPU). Next implement committed scenario binding without misrepresenting manifest-provided splits as a builder-assigned strategy.

- **Progress 2:** Added a red-first `_production_use` rejection (first run failed, subsequent batch `27 passed, 1 skipped`) and a production baseline ingestion path that checks manifest splits against the existing builder. The split and folder-layout restriction is material and must be tested and documented; fit and loader still refuse production.

- **Progress 3:** Added source-byte/label revalidation, production-only shard digest binding and report SHA-256 checking; the existing loader refusal remains. Focused batch: `44 passed, 1 failed`; the failure was the old smoke-overlay refusal text and its code path has been restored, pending rerun. Report-hash test was red before its guard was implemented.

- **Progress 4:** Production origin is now admitted only with per-record report hashes, digests and adopting statuses; production-use still refuses a relabelled dev overlay. The import writes an atomic baseline shard after repeated manifest/source/split validation. The baseline currently requires the builder's one-level layout and exact split, and disallows production router/VLM/silver/benchmark fitting; this is a functional limit, not completion of all requested fit families. Synthetic regression batch is running through the shared slot.

- **Progress 5:** The focused regression command completed `652 passed, 1 skipped` on the code collected at its start; later changes include source revalidation and new synthetic tests, so a current-bytes run is still needed. A new focused batch is queued; it includes actual validator/CLI ingestion and production fit round-trip tests.

- **Progress 6:** The current wide sweep reported two failures while running; inspection found two legacy tests explicitly expecting the removed unconditional production refusal. Updated those assertions to require per-record production evidence while retaining the dev-record mismatch refusal. Added source/write-root isolation and a guard against overwriting dev evidence. Rerun of the updated tests remains required.

- **Progress 7:** Production scenario resume now binds the complete source fingerprint, and the fit revalidates manifest, source labels, builder split and current S0 content. The real synthetic ingestion and record/overlay batch returned `22 passed`; further current-byte tests and eight scratch-only mutants are queued behind the wide sweep. Production router/VLM fitting remains refused because existing router pair code treats unlabelled concepts as construction negatives, while the manifest contract does not imply absence.

- **Progress 8:** Current changed Python files pass Ruff (`All checks passed!`), Ruff format (`12 files already formatted`) and mypy (`Success: no issues found in 12 source files`). The broad test sweep and queued follow-up tests remain running; production support is incomplete for router, VLM, silver and benchmark inputs.

- **Progress 9:** Wide sweep: `2 failed, 5041 passed, 6 skipped, 5 deselected in 2446.41s`; both failures were old unconditional-production-refusal assertions, updated after collection. Current-byte focused reruns: `27 passed` and `29 passed`, including both corrected assertions. Eight scratch mutations were detected: seven removed a required refusal; the eighth changed the required `GroundTruthError` to `IndexError`. The targeted mutants are test doubles, not live evidence.

### Turn 4 worker completion

- [x] Changes: Added attested scenario ingestion, production baseline fit/evidence and loader checks, production-only resume bindings, synthetic tests, run guide, stage documentation and example overlay. No commit. R-001, R-004, R-007, R-031, R-040.
- [x] Checks: Wide and focused results are in Progress 9; dev overlay SHA-256 remains `1b74e25198989c328486f9abde6a1e88f48994636cfbb4556882501134a491e5`. Ruff: `All checks passed!`; `ruff format --check`: `12 files already formatted`; mypy: `Success: no issues found in 12 source files`. Mutants: 8/8 detected as described above. No live model, paid call, GPU or user data used.
- [x] Cleanup: All test-slot waiters and subprocesses started for checks have completed. Scratch `.tmp/t022p4` is retained for PM cleanup: the available recursive cleanup would inspect nested protected-name fixtures, and link-safe deletion under the task constraints was not established. No Git write.
- [x] Remaining: This is an incomplete checkpoint, not a green full build. Production router, VLM, silver and benchmark inputs are refused; source layout/split restrictions are documented. Finish those paths and all requested red-first cases and importer coverage, rerun the complete sweep on final bytes, complete the configuration audit and obtain two independent high-risk reviews. Process inspection was denied by the environment; it was not retried. Hashes detect mismatch, not forgery.

- **Current status:** Partial production baseline; full requested build and final audit remain open.
- **What was already done:** Validated manifest ingestion, baseline production fit and record-bound loader checks, synthetic round trip, selective resume digest binding and documented limits.
- **What the next agent must do:** Resolve production label semantics and implement the remaining fit families, then execute the outstanding coverage and review.
- **What must not be repeated:** Do not relax the review-digest or user-label gate, infer negative labels from absence, relabel dev evidence as production, or rerun the completed unchanged checks without a reason.

### Turn 4 configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Manifest file list | `production-import --manifest` (repeatable) | Required; validator checks local resolved containment, canonical JSON and source bytes; entire set validated before writable storage opens | `docs/run-guide.md` (g) | `test_real_validator_binds_reviewed_manifest_and_user_label`; validator multi-manifest/escape tests; current-byte rerun pending | configurable |
| Reviewed digest list | `production-import --reviewed-digest` (repeatable) | Required, unique, exact set from validated manifests | `docs/run-guide.md` (g) | `test_missing_wrong_or_duplicate_review_digest_refused`, CLI wrong-digest no-write test; current-byte rerun pending | configurable |
| Source / snapshot identity | `--source-id`, `--snapshot-id`; source root from `input.sources[]` | Source component and configured id, snapshot equality; local source bytes and user labels verified | `docs/run-guide.md` (g) | Source override/refusal and real CLI ingestion tests; current-byte rerun pending | configurable |
| Storage and source isolation | Existing `storage.{data_root,scratch.*}` and `input.sources[].root` | Local data root; resolved source never overlaps writable storage-owned paths or scratch | Existing profiles and run guide | `test_writable_storage_never_overlaps_the_source`; current-byte rerun pending | configurable |
| Production overlay and evidence roots | Existing `--overlay`, `fit.{evidence_root,report_root}` | Project containment, no source overlap, do not replace dev evidence | `configs/curation.production.fitted.example.yaml` | `test_production_fit_rejects_overlay_outside_project`, `test_production_cannot_overwrite_dev_fit_evidence`, writer round-trip; current-byte rerun pending | configurable |
| Manifest origin, evidence hash and record ownership | Derived `production_provenance_digests`, `report_sha256`, `fitted.{origin,records}` | Per-record origin, adopting status, valid digest set, report hash, duplicate-key/depth bound | Synthetic record and profile tests | Production writer/loader round-trip, relabel/hash/status/parser refusals; current-byte rerun pending | protocol-bound |
| Resume identity | `ground_truth` and `fit` stage/shard/input hashes | Includes source fingerprint and relevant production digests; legacy dev path unchanged | Synthetic fixture | `test_publication_round_trips_and_resumes`, `test_production_digest_invalidates_fit_shards`; current-byte rerun pending | artifact-bound |
| Other model/provider, device, resources, thresholds and operating points | Existing validated profile keys | No new choices; production router/VLM/silver/benchmark inputs refused | Existing profiles | Existing config sweep and importers running; no new override claimed | configurable |

New or changed retained literals: `production_scenario.v1` is artifact-bound; `gold_baseline`, `production`, `user`, JSON field names and SHA-256 prefix/shape are protocol-bound; record depth 64 is a bounded protocol parser limit. Test fixture values are test-only. No model, provider, device, concurrency, timeout, retry, threshold or lifecycle defaults were added. This audit is provisional until the queued tests and high-risk review finish.

## Turn 3: build

### Step 0

- **Unknowns and failure modes:** The validator is not yet available in this worktree; production scenarios must bind actual attested source bytes and labels to every fit input without confusing gold/dev, and loader and resume checks must not permit stale or mixed provenance. Publication and evidence hash changes must preserve legacy dev bytes and rollback.
- **Questions:** None blocking: decision 619 authorizes implementation; the assignment supplies PM decisions A and B pending user review.
- **Plan:** (1) In progress: trace scenario storage, fit, CLI, overlay and profile checks; record configuration impact and decisions A/B. (2) Add red-first synthetic ingestion and provenance tests, then build against the specified validator interface. (3) Add production fit/loader/resume only with complete evidence binding; document and audit. (4) Run scoped tests and required checks, reporting missing validator dependencies and all failures honestly.
- **Finish line:** An attested production sample can enter the existing fit and produce a validated production overlay, gold-only/dev/mixed inputs cannot, dev bytes and digest pins remain unchanged, and required tests, config audit and reviews have evidence.

### Configuration impact before runtime edits

| Value | Schema/source and validation | Example | Planned override and refusal test | Literal classification |
|---|---|---|---|---|
| Reviewed manifest digest(s) | Required repeated ingestion CLI argument; each exact `sha256:` manifest digest must match the validator's full set, no default | Ingestion guide command | Two manifests/digests and changed value; missing, duplicate or mismatch refused before writes | configurable |
| Manifest locations and source root | Ingestion CLI paths; resolved project/local data-root containment and configured source identity, validator contract | Ingestion guide command | Alternate valid paths; missing, escaped, incompatible URI refused | configurable |
| Source and snapshot identity | Ingestion CLI plus existing source config; must exactly match validated manifest and configured source | Ingestion guide command | Alternate matching ids; missing or mismatch refused | configurable |
| Fit output and evidence paths | Existing `--overlay`, `fit.evidence_root`, `fit.report_root`; profile schema and project containment | Production overlay example | Existing non-default paths and invalid/escape refusal | configurable |
| Production provenance and report hashes | Derived committed input/evidence records, never an origin flag; immutable SHA-256 comparisons | Synthetic fixtures | Changed manifest/report hash or source refuses; existing dev digest pin unchanged | protocol-bound |
| Other resources and models | Existing schemas and profiles; no new device, provider, concurrency, lifecycle or thresholds | Existing profiles | Existing config sweep and refusal tests | configurable |

- **Progress 1:** `Storage.open` precedes `run_fit` provenance reads; scenario rows contain only the gold fingerprint. Production must remain refused until a committed binding and pre-write validation exist. Next build the validator-backed ingestion preflight and red-first synthetic tests; the parallel validator has not been merged.

- **Progress 2:** Added an isolated, read-only ingestion preflight and synthetic validator-double tests for reviewed digest equality, configured source selection and user annotators. It is not connected to a command or fit; the existing production refusal remains. Two limiter attempts waited for the sole shared slot and were interrupted before pytest started.

### Turn 3 configuration audit and checkpoint

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| Manifest paths / reviewed digests | `validate_production_input` arguments; CLI not implemented | Nonempty paths, nonempty unique exact digest set; delegated validator must read and validate files | Command example not yet written | Synthetic tests planned for digest mismatch, duplicates and empty list; not run | configurable |
| Source ID and root | Existing `input.sources[].{id,root}` | Exactly one configured source and local root; delegated validator binds expected ID and snapshot | Existing source profile | Synthetic source and root forwarding/refusal tests; not run | configurable |
| Snapshot identity and data root | Explicit function arguments; CLI not implemented | Passed to validator for equality and containment | No command example yet | Forwarding test planned; not run; validation awaits validator | configurable |
| User labels | Manifest `items[].labels.annotator` | Every returned item must say `user`; empty set refused | Synthetic fixtures | Non-user refusal test; not run | safety-bound |
| Other fit/profile/model settings | Existing schemas; fit/loader not changed | Existing production refusal remains | Existing examples | Build suites not run | configurable |

The audit is incomplete and blocks acceptance. Decisions A and B are recorded in `docs/implementation-notes.md` as PM decisions pending user review. No guide or stage documentation was changed because no ingestion command exists yet. `configs/curation.dev.fitted.yaml` SHA-256 remains `1B74E25198989C328486F9ABDE6A1E88F48994636CFBB4556882501134A491E5` (`Get-FileHash`).

**Checks actually performed:** `ruff check --no-cache` on the two new Python files: `All checks passed!`; `ruff format --check` on them: `2 files already formatted`. The first format check found one unformatted function signature, which was fixed. `mypy --no-incremental --cache-dir .tmp/codex-run/pfit1-8d2d69f652/tmp/mypy` on the two files: `src\\curation\\ground_truth\\production_ingestion.py:12: error: Skipping analyzing "curation.ground_truth.production_provenance": module is installed, but missing library stubs or py.typed marker  [import-untyped]`; `Found 1 error in 1 file (checked 2 source files)`. The validator file is absent, as expected until the parallel branch is merged. Import-origin check resolved to this worktree's `src/curation/__init__.py`.

**Tests and mutations:** `not_run`: two `test_slot.py` invocations waited for the single occupied slot and were interrupted; pytest never started, so no red-first or green result exists. Required configs sweep, profile importers, digest pins, full importing suites, evidence/hash probes and eight mutants are also `not_run`. GPU, paid calls and live data are `not_run` by scope. The initial test command did not explicitly set `TEMP`/`TMP`; no pytest process started. The second used project-local temporary paths.

**Cleanup:** Stopped both waiting test sessions and removed the empty `.tmp/b` directory. A mypy cache directory exists under `.tmp/codex-run/pfit1-8d2d69f652/tmp/mypy` and was not recursively inspected or removed because this task forbids recursive `.tmp` scans; PM may clean the owned scratch. No Git write. Scoped `git status --short`: modified `docs/implementation-notes.md`, this task file; untracked `src/curation/ground_truth/production_ingestion.py`, `tests/ground_truth/test_production_ingestion.py`.

**Remaining and risks:** Must connect an ingestion command, commit and revalidate source/label-to-scenario provenance, implement production fit/evidence/overlay/loader/resume and example profile, write all remaining tests and docs, complete the audit, obtain high-risk reviews and run the required checks. In particular, the existing builder records `split_strategy` from its own settings whereas the manifest supplies splits: the integration must establish their true correspondence without falsely labelling a manifest split as builder-generated. The user-provided digest is only an attestation aid, not identity authentication. The unfinished helper must not be treated as a working production feature.

### Turn 3 worker completion

- [x] **Changes:** Added a validator-backed preflight helper and synthetic tests; recorded the two pending PM decisions in implementation notes.
- [x] **Checks:** Ruff check and format pass; mypy fails on the absent parallel validator; pytest and mutation checks did not start because the test slot was occupied.
- [x] **Cleanup:** Stopped waiting test processes and removed the empty test directory; mypy scratch remains as noted above.
- [x] **Remaining:** Merge the validator, finish ingestion and production provenance binding end to end, then run tests, docs, configuration audit and high-risk reviews. Production fit remains refused.

## Turn 2: manifest contract

### Step 0

- **Unknowns and failure modes:** Existing label vocabulary, occurrence identity, split semantics, JSON bounds and data-root rules must be verified; mismatched bytes, ambiguous labels, duplicate keys, path escape, stale snapshots or mixed origins must fail closed. Provenance hashes cannot prove attestation truthfulness.
- **Questions:** None currently blocking: decision 621 supplies the provenance and attestation product meaning. If source evidence exposes a material ambiguity, report it rather than inventing semantics.
- **Plan:** (1) In progress: inspect current schemas, builders, readers, parser helpers and decisions. (2) Define an exact versioned manifest and validation interface, mapping fields to existing columns. (3) Add the contract index, synthetic red-first tests and configuration impact; verify the scoped files and stop for PM review.

- **Progress:** Existing scenario rows bind `(scenario_id, relative_path)` to `source_occurrence_id`; `gold_fingerprint` alone does not certify real-crawl origin. `storage/state.py:82-124` demonstrates canonical JSON, duplicate-key refusal and bounded parsing; next specify an independent versioned manifest and consumer boundary.

### Validator interface — implementation contract for both builders

The only public module is `curation.ground_truth.production_provenance`. These signatures are normative for the build; `Path` is `pathlib.Path`. Error class is the existing `curation.ground_truth.errors.GroundTruthError`; all parse, I/O and validation failures are translated into it with field/path context and no writes. Frozen classes use tuples rather than mutable collections, no default values, and all string values retain input code points. Type aliases: `Sha256 = str` (`sha256:` and 64 lowercase hex); `Outcome = Literal["keep", "reject", "no_match"]`; `Split = Literal["dev", "test"]`; `Certainty = Literal["gold_exact", "gold_partial"]`.

```python
@dataclass(frozen=True, slots=True)
class Labels:
    task: Literal["concept"]
    expected_outcome: Outcome | None
    forbidden_outcomes: tuple[Outcome, ...]
    expected_tags: tuple[str, ...]
    known_present_tags: tuple[str, ...]
    unknown_tags: tuple[str, ...]
    label_certainty: Certainty
    annotator: str

@dataclass(frozen=True, slots=True)
class Item:
    relative_path: str
    content_sha256: Sha256
    labeller: str
    split: Split
    split_group: str
    labels: Labels

@dataclass(frozen=True, slots=True)
class ProductionManifest:
    schema_version: Literal[1]
    source_id: str
    snapshot_id: str
    sampling_method: str
    population_count: int | None
    sample_count: int
    attestation_who: str
    attestation_when: str
    attestation_statement: str
    attestation_confirmed: Literal[True]
    items: tuple[Item, ...]
    canonical_bytes: bytes
    production_provenance_digest: Sha256

@dataclass(frozen=True, slots=True)
class ValidatedProductionInputs:
    source_id: str
    snapshot_id: str
    source_root: Path  # resolved absolute local directory
    manifests: tuple[ProductionManifest, ...]  # sorted by digest
    items: tuple[Item, ...]  # sorted by relative_path, Unicode code-point order
    provenance_digests: tuple[Sha256, ...]  # sorted, unique

def parse_manifest(data: bytes) -> ProductionManifest: ...

def validate_manifests(
    manifest_paths: tuple[Path, ...], *, project_root: Path, data_root: Path,
    source_root: Path, expected_source_id: str, expected_snapshot_id: str,
) -> ValidatedProductionInputs: ...
```

`parse_manifest` is pure: bounded strict UTF-8 JSON, field and within-document cross-field validation, canonical bytes and digest, but **does not** verify files, root containment, labeller independence or actual user identity; its return is not authority for production fitting. `validate_manifests` requires a nonempty set of unique local manifest paths; resolves project/data/source roots and all manifest and item paths, requires manifest and source roots inside project or configured local data root and items inside source root, compares every source byte hash, verifies expected source/snapshot, and validates duplicates, path collisions, group/content split consistency across the complete batch. It returns no mutable mappings and performs no writes. It opens files read-only, refuses URI roots, regular-file failures, malformed data, race-induced read errors or digest mismatches. Source byte changes during reading are detected by hashing the opened content and by the caller's mandatory revalidation at commit; the validator does not promise an atomic snapshot. Relative path arguments resolve against `project_root`, not the shell working directory; `data_root` and `source_root` must be explicit, never inferred from manifest strings. `source_root` must be associated with `expected_source_id`/snapshot by the caller's trusted configuration; the validator only compares the manifest's text. `source_root` and `data_root` may be the same directory. No class or digest is proof of attestor identity or gold quality.

**Ingestion boundary:** An ingestion caller independently verifies user attestation and gold-label eligibility, then calls `validate_manifests` on the entire input set and records the exact digests, source mapping and labels transactionally. It must re-read/revalidate at commit or use an immutable verified snapshot. A caller cannot authorize production merely from `parse_manifest`, a hand-constructed dataclass, the presence of a `confirmed` field, an `origin` profile value, or matching text in an evidence record. A production fit must validate committed scenario-to-source lineage and all inputs before writes, not assume a prior `ValidatedProductionInputs` remains fresh. Different production sources must be validated per source and jointly checked for content/split leakage; dev/unknown sources are never mixed. The parser cannot establish user identity or whether labels meet the existing gold standard; until ingestion can establish both, reject and leave affected fit keys unfitted.

### Consumers and configuration impact

| Consumer | Interface item and obligation |
|---|---|
| Ground-truth ingestion / `build.py`, `tables.py` | `validate_manifests`, `ValidatedProductionInputs.items` and each `Labels`: bind source occurrence, exact label, digest and scenario derivation; preserve actual annotator and construction-only transforms. |
| `fit/inputs.py`, `fit/run.py` (b, e) | Consume committed bindings and `provenance_digests`; reject missing, stale, dev/mixed or unsupported provenance per result before writes; hash affected production shard inputs without changing dev hashes. |
| `fit/evidence.py`, `fit/overlay.py`, `profile/rules.py` (c, d) | Bind each production record to its sorted digests and evidence hash; preserve per-record value, origin, model and artifact checks and decision-355 dev path. Record verification must not assert manifest digest proves a truthful crawl or gold. |
| CLI/profile and importers | Carry a source selected by existing configuration; no origin selector. Confirm attestation through the ingestion flow and refuse before writes when not established. |

| Value | Proposed schema / validation | Example | Override and refusal tests |
|---|---|---|---|
| Manifest location | No new profile key specified in this contract; an ingestion input path is passed to the validator by the caller, resolved inside project/local data root. Exact CLI or key and its existing source-profile mapping are deferred to the ingestion design, not guessed here. | Synthetic project-local manifest fixture; future example profile only if a profile key is introduced. | Ingestion builder must test a non-default path with a changed digest and reject missing, escape, bad link, inaccessible and unsupported URI paths. |
| Source root / id and snapshot | Existing configured source selection must bind explicit source id and root; snapshot id and manifest content are user evidence. Source root is confined to project or local data root in v1. | Synthetic source fixture. | Override id/root/snapshot and observe actual validated item; refuse mismatch, missing and escapes. |
| Parser constants | `schema_version=1`, maximum 16 MiB per manifest, depth 8: bounded protocol/parser values, not configurable deployment choices. Multiple documents allow larger sets. | Contract v1. | Boundary, over-limit and multi-document tests below. |
| Fit settings, output paths, resources | No new choices specified; retain existing validated schemas and profiles. | Existing examples. | Existing config sweep, key-effect and refusal tests; none run in this turn. |

No new configurable profile key is introduced in this turn. If build requires one, its exact schema, requiredness, example profile, override and missing/invalid refusal tests must be added to configuration impact before runtime code. No network, GPU or model configuration is affected by this contract.

### Red-first validator tests (synthetic only)

1. Valid manifest produces the exact immutable structures and independently computed canonical SHA-256; alternate JSON whitespace/key order has the same digest, changed ordered list/item/attestation changes it.
2. Missing/extra/duplicate fields at every level, malformed UTF-8/JSON, BOM, trailing input, unpaired surrogates, nonfinite and floating values, invalid timestamps, schema versions, hashes and types all raise `GroundTruthError`.
3. Exact per-document 16 MiB and depth 8 boundaries, over-limit and deeply nested parser inputs fail safely; use duplicate-key / nonfinite strategy analogous to `storage/state.py:82-124` and `review/answer.py:40-79`.
4. Hypothesis, derandomized `ci` profile: arbitrary bounded bytes and nested JSON either yield a valid round-tripping canonical result or `GroundTruthError`, never an unexpected exception or write.
5. Missing/unconfirmed attestation, empty identifiers, invalid counts, unknown outcomes/certainty, duplicate tags, forbidden expected outcome and contradictory known/unknown tags refuse; multilingual labels round-trip verbatim.
6. Hash changes, missing/unreadable/nonregular images, paths containing traversal/absolute/drive/UNC/backslash and links escaping root refuse; inside-root links resolve according to contract.
7. Duplicate manifest paths/digests, duplicate occurrences including case collisions and unequal counts refuse; two distinct manifest documents for one snapshot validate as a batch.
8. Same bytes or same split group across dev/test, including across manifests, refuse; duplicate bytes on the same side with different occurrences remain valid.
9. Different expected source id/snapshot, manifest/source outside approved roots, and object URI refuse; independent non-default roots and source identities work.
10. `parse_manifest` performs no file I/O and cannot itself authorize production; `validate_manifests` never writes and detects a changed source on revalidation.
11. Gold-only, dev-plus-production, an unverified user attestation or uncertified label set and T-025 review-truth are refused by the integration caller before any output; fitting rows cannot silently change `annotator` to `user`.

### Turn 2 handoff

- **Current status:** REVIEWING. Contract and interface written; no runtime code or tests run. Build test sets from turn 1 remain required.
- **What was already done:** Compared `ground_truth/tables.py`, `build.py`, `fit/inputs.py`, `hooks.py`, `storage/state.py`, `review/answer.py` and `contracts/README.md`; documented parser and lineage boundaries. Decisions 620 and 621 are supplied in the assignment but were not found in the current `DECISIONS_INDEX.md`; treat the assignment as the source for 621.
- **What the next agent must do:** PM reads contract; validator builder implements the exact interface and red-first tests, and fit builder implements ingestion/lineage, binding and resume against it. Resolve concrete gold eligibility and user attestation verification in ingestion before enabling production, and add any necessary source path key to the audit before code.
- **What must not be repeated:** Treat a parser result, digest, self-asserted snapshot or `confirmed` boolean as verified identity or proof of production origin; mix development data or fit review-truth; overwrite the dev byte path.
- **Checks / cleanup:** Contract and task-file inspection only; tests, lint, `ruff format --check`, mutations, recall build/search are `not_run` (documentation-only turn; recall build writes outside scope). No scratch or processes created. No Git write. No test results claimed.
- **Noticed, not done:** No single shared bounded JSON helper was found; `storage.state.parse_state` and `review.answer` are existing patterns, not a reusable general-purpose manifest validator. `git grep -n test_json_depth -- tests tools/agent-workflow` found only brief-lint references, not a test definition; locate its actual owner before the build suite.

### Turn 2 worker completion

- **Changes:** Added `contracts/production-provenance.md`, one index line in `contracts/README.md`, and this interface and handoff.
- **Checks:** Read the cited schemas and parsers; counted 28 manifest field rows and checked the task section headings. Tests and lint are `not_run` for this contract-only turn.
- **Cleanup:** No scratch files or background processes created; no Git write.
- **Remaining:** PM review, validator implementation and tests, and an ingestion workflow that establishes user attestation and gold eligibility before a production fit.

## Step 0

**Unknowns and failure modes.** Existing ground-truth scenario provenance identifies a gold build, not whether its images originated in a real crawl. There is no existing fit-readable field that proves production origin. A label, configured path, fingerprint or `purpose: production` alone cannot establish this. Unverified or mixed sources, stale content/labels, improperly inherited dev records, a non-atomic publication or a stale resume could falsely release thresholds. Authenticating an externally supplied provenance assertion is a trust limitation, not something a hash can solve. Review-truth is evaluation-only (decision 402).

**Ranked product question (recommended default):** What evidence should establish that a labelled sample is from the real production crawl? Recommend a user-supplied, content-bound crawl-sampling and labelling manifest, linked to the actual source snapshot and labelled rows, with sample selection and labeler recorded; require explicit user attestation of its source at ingestion, never a fit origin switch. Do not assume the existing gold folder satisfies it. PM review is required before implementation of this unresolved contract.

**Plan (2–5 items).**
1. Done: trace fit, loader, input schemas and current evidence limits; map R-001, R-004, R-006, R-007, R-031 and R-040.
2. In progress: PM reviews the design and resolves the provenance contract and input construction feasibility.
3. Build turn only: create/import the agreed evidence-bound production inputs through the existing ground-truth and fit flow, implement strict production bindings and retain dev behavior.
4. Red-first synthetic tests, required config/digest/import suites, two independent high-risk reviews, delta fixes; finish when a production fit round-trips and all refusal, resume, audit and dev digest checks pass.

## Findings and proposed design

**(a) Provenance.** `ground_truth/tables.py:21-43,46-58` contains `source_occurrence_id`, `tier`, `annotator`, `split_group`, `config_hash` and `gold_fingerprint`, but no production-origin field; `ground_truth/build.py:293-302,409-414` writes a gold source and fingerprint; `fit/inputs.py:216-226,425-463` checks matching gold fingerprints and records them. None proves real-crawl provenance. Today CLI `fit/__main__.py:27-33,123-124` refuses *all* production profiles, including gold-only, and `overlay.py:39` writes dev. Proposed field read by fit: versioned committed scenario metadata `production_provenance_digest`, referencing a validated manifest with source snapshot/content identities, sample selection, label set and attribution, split/group and producer attestation; the builder/importer must derive it from validated source records, not a fit flag. Until a verified real-crawl source and labels are bound, refuse production and mixed/unverifiable inputs before writes. This is a proposed contract, not an existing field; its producer, user attestation and source-root identity require the ranked answer. Hashes prevent accidental mismatch, not deliberate fabrication. Synthetic transformations/benchmarks and silver cannot be promoted just by attachment to a production scenario; each adopted result must depend on qualifying source provenance and the existing family/label checks. Never fit T-025 `review_truth` (G-ground-truth.md:141-149).

**(b) Values.** Existing experiments can conditionally adopt `filters.min_side.flag_below`, `filters.aspect.flag_above`, `filters.file_bytes.flag_below` (technical.py:158-166); `concepts.health.{coherence_rank_fraction,min_coherence}` (health.py:44-46,315); `dedup.near_dup.{phash_hamming_max,sscd_cosine_min}`, `dedup.possible_dup_band`, `dedup.max_cluster_size`, `dedup.medoid_cosine_min`, `dedup.crop_copies.band` (dedup.py:73-81,273,445,620,727,790); router calibrator and cuts `router.{present_p_min,absent_p_max,absent_proto_cos_max,candidate_p_min,keyword_present_p_min}` and applicable reference keys (router.py:430-527,684-792); soft blur/compression/watermark/NSFW only with their own eligible, sufficiently labelled inputs and prevalence where required (soft.py:419-447,525-540,711; G-ground-truth.md:105-113). This is eligibility, not a promise of confirmation: existing dev/test split, confirmation, ownership, operating points and R-001 gates still apply. `router.candidate_strong_p_min` requires separately confirmed external and gold cuts on the same scale (fit/combine.py:1-12,148-187), not the standard fit alone. `integrity.min_side_px` is not produced (run-guide.md:52-54). S7 calibration and VLM cuts require labelled production-backend collection and independent calibration (gaps C/D; run-guide.md:190-196); no transfer from dev. `fit_from_bench` and gap H remain until server benchmarks; `fit_from_pilot` and unconfirmed/inapplicable GT/audit values remain sentinels (proposal.md:63-74). The run itself must not accidentally promote bench, constructed labels, or review-truth to production truth.

**(c) Overlay.** Existing CLI requires `--overlay` (fit/__main__.py:53,123-124). Proposed production chain: a separate generated `configs/curation.production.fitted.yaml` extends `curation.server.proposal.yaml`; a user's local deployment profile extends that overlay. Preserve the existing decision-355 dev-tested `curation.server.fitted.yaml` as a separate path: do not merge dev and production `fitted` blocks or silently inherit the `production_use` source. Require explicit, validated project-contained output file and production purpose, preserve header/marker, atomic writes, rollback and reload (N151:11-12,20-25; fit/run.py:564-618). No default output destination or automatic profile rewrite.

**(d) Loader.** `profile/model.py:1446-1456` already accepts the origin enum; remove only the unconditional production refusal (`rules.py:1049-1056`) after implementing the production checks. For either origin retain key validation, evidence existence, same origin and exact record values, embedding/dedup/VLM bindings, per-key one-to-one records and evidence ordering (`rules.py:835-885,1030-1048,1057-1112,1319-1375`). `_production_use` (`rules.py:1153-1185`) remains exact for dev-origin and must reject its use on production-origin records explicitly. Existing loader verifies evidence *existence*, not report bytes/hash (`rules.py:1319-1335`); do not claim otherwise. Proposed production records additionally bind a SHA-256 of the report bytes and canonical provenance manifest; verify each record, adopted status, manifest and source/label hashes without downgrading legacy dev. Persist compact, project-contained evidence sufficient for loading without access to private data; cross-check production eligibility per record on merge so a dev record cannot be retained under production. Hashes are integrity checks, not signatures; coordinated forgery remains a stated limitation (N151:17-23).

**(e) Resume.** `fit/run.py:132-150` computes each experiment shard's stage hash from format, experiment, rule revision and relevant settings view, and input digest from extracted inputs; `resume_check(STAGE, shard, stage_hash, input_digest)` gates reuse. Include production provenance manifest digest, validated source/label snapshots and any changed eligibility rules in each affected production shard's relevant digest; changing them invalidates only affected shards. Preserve the exact dev digest and serialization path. Test unchanged resume, changed provenance/labels/config recompute, partial-failure recovery, and independent shard reuse. Ground-truth scenario states also bind origin metadata and upstream content; never reuse dev shards as production.

### Planned build files

`src/curation/ground_truth/{tables,build, ...}.py` and appropriate import/CLI modules for the agreed provenance producer and versioned input contract; `src/curation/fit/{inputs,run,evidence,overlay,__main__}.py`; `src/curation/profile/{rules,model}.py` only if schema needs change; focused `tests/ground_truth/`, `tests/fit/`, `tests/profile/`, CLI tests; example production overlay and affected `docs/run-guide.md`, `docs/stages/G-ground-truth.md`, `docs/note/N151-fit-overlay-and-fitted-provenance.md`, contracts as needed. Exact producer/files depend on the answer; feasibility must be verified before editing. Narrow rejected alternative: allow a profile or CLI origin flag and copy a dev record; it cannot establish input origin.

### Research required before code

Read the chosen existing ground-truth import/build, storage state and schema versioning paths in full; determine whether they can consume an independently labelled real-crawl sample without treating gold-only rows as production. Verify sample/source/label joins, every experiment's actual input lineage, all producer-specific scenario and source classes, evidence publication/rollback, hash canonicalization and resolved path checks, dev/production inheritance and `production_use`, held cuts, `combine`, model/artifact provenance and storage resume. Verify installed external APIs only if newly used; no external API assumed in this design. Map every output key to its true input class and leave unsupported experiments at sentinels. Obtain the question's answer before claiming the proposed manifest establishes origin.

### Configuration impact

Existing `purpose`, `--overlay`, `fit.evidence_root`, `fit.report_root`, `storage.data_root`, scenario IDs, fit settings, `fit.operating_points`, source and model/artifact choices remain validated in their existing profile/CLI schemas; their values and effects must be inventoried against `curation.profile.model` and existing settings before code. No new origin flag or default. Proposed new *artifact schema* field `production_provenance_digest` is derived, not user-set configuration; its strict digest and reference validation, canonical serialization and missing/changed refusal need tests. A user-selected manifest/input path may be needed in the existing ground-truth import interface: exact key/CLI form is unresolved; if introduced, require strict project/data-root path validation, a synthetic example profile, a non-default override effect test and missing/invalid/traversal refusal tests. No new model, provider, device, GPU, concurrency, cost, retry, timeout or lifecycle choice is proposed. `fitted.origin` is an existing generated schema key, not user configuration. Do not approve runtime work until all affected configuration rows and literals are inventoried.

### Pre-mortem

| Failure | Consequence | Guard and red-first probe |
|---|---|---|
| Dev scenario relabelled production | False evidence | Recompute lineage and reject changed origin and forged/missing manifest binding |
| Gold-only input | Dev set masquerades as crawl | Reject before overlay/report write |
| Mixed dev and real inputs | Contaminated cut | Per-result lineage and source eligibility, reject unsupported mixes |
| Source or labels change | Stale result resumes | Hash source/labels/manifest into relevant shard state, mutate each |
| Wrong backend/family | Miscalibrated S7 or self-label | Preserve backend and scorer-family checks; missing production calls leave sentinel |
| Production and dev records merged | Origin laundering | Validate every retained record and origin; preserve decision-355 separate chain |
| Interrupted write | Overlay points to stale evidence | Atomic publication/rollback, failure injection |
| Hash treated as authentication | Fabricated origin accepted | Record trust/attestation and limitations; no claim of cryptographic proof |
| Partial experiment confirmation | Unsafe cutoff | Preserve fit ownership, holdouts and status checks; sentinel on unconfirmed |
| Changing dev serialization | Existing fits or pins break | Pin original overlay bytes and shard digest suites |

### Red-first tests (12; synthetic fixtures only)

1. Dev overlay origin relabelled production is refused.
2. Production fit on gold-only inputs is refused before writes.
3. Production fit with valid synthetic representation of eligible lineage writes and loads identical values.
4. Pin and compare the pre-change existing dev overlay byte SHA-256 `1b74e25198989c328486f9abde6a1e88f48994636cfbb4556882501134a491e5` (`configs/curation.dev.fitted.yaml`, measured this turn); additionally exercise a generated dev overlay byte comparison using a stable fixture.
5. Missing, mismatched, mixed, stale or tampered provenance/source/label identities are refused.
6. Changed production record origin, value, report bytes, keys, evidence ordering, missing report or non-adopted result is refused.
7. Multiple production records merge only with compatible per-key lineage; dev `production_use` remains exact.
8. Backend/model/scale/family mismatch and review-truth input never adopt a VLM or other cutoff.
9. Unconfirmed, missing inputs, benchmark and pilot keys remain sentinel, and existing operating points remain respected.
10. Unchanged production stage/shard/config/input resumes; changed lineage, label or relevant config reruns affected shards only.
11. Interrupted report/overlay publication rolls back and no partially bound profile loads.
12. Manifest path non-default override takes effect and missing, invalid, outside-root and traversal paths are refused, if a new configurable path is needed.

Build test sets touched: configs sweep and profile importers (new profile/schema/rules); `test_config_key_effect` (any new configurable source); `test_evidence_hash_scopes` (new production-only lineage and evidence hash scope); `test_json_depth` (new bounded manifest/record parser); digest-pin suites (dev unchanged and production selective invalidation). Run all requested sets, focused suites, linters and required mutation tests through the prescribed test slot in the build turn.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Existing origin input | ground_truth/tables.py:21-58; fit/inputs.py:216-226,425-463 | raw | Gold fingerprint and labels carry no real-crawl origin proof | source-verified |
| Existing binding | profile/rules.py:835-885,1026-1056,1319-1375; N151:11-23 | raw | Same origin, values and per-record keys; report exists, its bytes are not hashed | source-verified |
| Scope and excluded truth | proposal.md:63-74; G-ground-truth.md:105-113,141-149; run-guide.md:184-196 | raw | Production origin, backend calibration and server benchmarks are separate; review truth is evaluation-only | documented |
| Decisions 55, 61, 71 | tasks/archive/DECISIONS_INDEX-2026-11-15.md:61,67,77 | raw | Silver is checked against gold and paid calls require a user budget; dev first and user runs server; thresholds require experiments and committed evidence | documented |
| Existing resumption | fit/run.py:132-150 | raw | Experiment shard hash and extracted input digest control reuse | source-verified |
| Proposed manifest | No existing producer shown | design | Attestation and bound provenance need a product decision and implementation | assumption |

### Configuration audit (design only; build must complete and run tests)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Production provenance source | Proposed manifest path, form pending | Must resolve within permitted root; verify digest, source, labels, attestation | Planned synthetic example | Test 12 planned; not_run | configurable |
| Origin | Existing generated `fitted.origin`, scenario provenance | Enum and per-record lineage, no user origin flag | Planned production overlay | Tests 1–3, 5–7 planned; not_run | protocol-bound |
| Overlay and evidence paths | Existing `--overlay`, `fit.evidence_root`, `fit.report_root` | Existing path/schema rules plus project containment | Planned production overlay | Existing path override/refusal plus test 11; not_run | configurable |
| Fit resource/model/settings | Existing profile and settings | Existing validators and model bindings preserved | Existing profiles | Existing config sweep and override/refusal; not_run | configurable |
| Resume identity | Existing stage and shard hash | Production lineage bound, dev digest unchanged | Synthetic fixture | Tests 4 and 10; not_run | protocol-bound |

## Completion report

- **Work completed:** Step 0 and design in this task file only; no runtime changes.
- **Result and evidence:** read-only source/document inspection; SHA-256 of existing dev overlay via `Get-FileHash configs/curation.dev.fitted.yaml -Algorithm SHA256`. No tests, lint, format, mutants, GPU, network or live data: not_run, design-only scope.
- **Important changes and reasons:** No existing field proves production origin; manifest is an unapproved proposed contract, not a working source.
- **Problems, risks and remaining work:** Product question and PM review pending; `recall.py build/search` not_run because build writes outside the sole authorized task file. Exact full config inventory and experiment-by-experiment origin map remain for build. Git status reported inaccessible `.secrets/` and a deleted README entry; no secret was intentionally opened and no Git write occurred.
- **Noticed, not done:** the current evidence report itself is not hash-verified by the loader; the production proposal addresses this only for new records.

## Handoff

- **Current status:** REVIEWING — Step 0 complete; implementation not started.
- **What was already done:** Source-backed design, 12 planned synthetic tests, 9 pre-mortem rows and baseline overlay digest.
- **What the next agent must do:** PM resolves provenance question, reads Step 0 and approves build; complete research/configuration audit, then implement and obtain high-risk reviews.
- **What must not be repeated:** Never relabel dev/gold inputs as production, use review-truth for fitting, treat a hash as independent proof, or change dev checks/digests.

### Turn 1 worker completion

- **Changes:** Wrote the Step 0 design, provenance question, configuration impact, pre-mortem and planned synthetic tests in this task file only.
- **Checks:** Inspected the cited source and documents and measured the existing dev overlay SHA-256. Tests, lint, format, mutations and recall build/search are `not_run` for this design-only scope.
- **Cleanup:** No scratch files or processes were created; no Git write was performed.
- **Remaining:** PM review and a product decision on production provenance precede implementation; complete the detailed build research and configuration audit, tests and high-risk reviews.

---

## Copied task template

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

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: `../../.agents/policy/PM_POLICY.md` section 4; a code path, not a link, so the text stays valid when copied into `tasks/active/`). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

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

---

## Part V: validator (agy)

### Step 0

- **Unknowns and failure modes:**
  - JSON parser hazards: UTF-8 BOM, trailing data, duplicate keys at nested levels, floats/NaN/Infinity, unpaired surrogates, NUL bytes, depth > 8 causing recursion errors, and >16 MiB inputs causing unbounded memory allocation.
  - Path and filesystem hazards: Windows vs POSIX path handling (`C:`, `\\`, UNC paths, case-insensitive collisions on Windows/macOS vs case-sensitive Linux), URI-like `Path` objects (`s3://...` normalized by `pathlib` to `s3:/...`), relative paths resolved against `cwd` instead of `project_root`, symlinks escaping approved roots, non-regular files (directories/FIFOs/devices), and mid-read byte changes.
  - Contract ambiguities:
    1. `relative_path` case collisions on case-sensitive host filesystems (e.g. Linux): stricter reading always rejects case-folded collisions (`casefold()`) across the snapshot (matching `curation/storage/keys.py:check_case_collisions`), plus resolved host-path collisions.
    2. `data_root` when passed as a relative path: must resolve inside `project_root` (per `AGENTS.md` section 6), whereas an absolute local `data_root` may lie outside `project_root`. `data_root` need not pre-exist if unused, unless it exists as a non-directory.
    3. `expected_tags` uniqueness: checked by exact code-point spelling (matching contract line 40 for `known_present_tags`/`unknown_tags` disjointness and verbatim preservation), rather than folded comparison.
    4. JSON depth 8 bound: root object is depth 1, each nested `{` or `[` adds 1 (ignoring brackets inside JSON strings); valid v1 manifests reach depth 5, and depth 8 is accepted by the depth bound before schema validation while depth 9+ fails the depth check immediately.
- **Questions:** None blocking (decision 619 approves implementation; decision 621 and `contracts/production-provenance.md` define the v1 contract; strict readings chosen above are reversible and documented).
- **Plan:**
  1. Inspect `contracts/production-provenance.md`, `tasks/active/T-022P-production-fit.md` interface, `errors.py`, `tables.py`, `plan.py`, `split.py`, `fspath.py`, `storage/state.py`, `review/answer.py`, and `tests/ground_truth/conftest.py`.
  2. Write `tests/ground_truth/test_production_provenance.py` covering items 1–10 and the validator-enforceable subset of item 11 (including Hypothesis `ci` profile property tests).
  3. Implement `src/curation/ground_truth/production_provenance.py` with the exact normative dataclasses, `parse_manifest`, and `validate_manifests`, reusing `curation.fspath` and the duplicate-key/non-finite patterns.
  4. Document literal classifications, configuration impact/audit, and truthful `not_run` status for commands/mutants in this section; fix any issues reported by backend `pytest`/`ruff`/`mypy`.
- **Finish line:** `src/curation/ground_truth/production_provenance.py` and `tests/ground_truth/test_production_provenance.py` pass backend `pytest`, `ruff`, and `mypy`, and this section records all literal classifications, ambiguity readings, and results.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Contract & 28 fields | `contracts/production-provenance.md:1-54` | raw | 28 required fields, 16 MiB, depth 8, canonical JSON SHA-256, read-only & containment rules | documented |
| Normative signatures | `tasks/active/T-022P-production-fit.md:13-73` | raw | Exact frozen dataclasses, types, `parse_manifest`, `validate_manifests`, `GroundTruthError` | documented |
| Label vocabularies | `src/curation/ground_truth/tables.py:1-96`; `plan.py:25-33`; `split.py:18` | raw | `tables.py` defines schemas only (no vocab constants); `plan.py` and `split.py` define `TASK_CONCEPT`, `KEEP`, `REJECT_NO_MATCH`, `GOLD_EXACT`, `GOLD_PARTIAL`, `DEV`, `TEST` | source-verified |
| Duplicate-key & non-finite JSON | `src/curation/storage/state.py:82-124`; `src/curation/review/answer.py:40-79` | raw | `object_pairs_hook` raises on duplicate keys, `parse_constant` rejects `NaN`/`Infinity`/`-Infinity`, size checked before decode | source-verified |
| Path resolution & containment | `src/curation/fspath.py:1-58`; `src/curation/ground_truth/build.py:68-80` | raw | `fspath.resolve` strips `\\?\` prefix; `fspath.is_under` checks containment using `normcase` | source-verified |
| Hypothesis profile | `tests/ground_truth/conftest.py:23-37` | raw | Loads derandomized `ci` profile (`max_examples=60`, `deadline=None`, `HealthCheck.function_scoped_fixture` suppressed) | source-verified |

### Configuration impact

None: this validator module introduces no profile key, schema, model, provider, device, resource, concurrency, timeout, or lifecycle setting. Protocol bounds (`schema_version=1`, `16 MiB`, depth `8`, `sha256:`) are fixed by `contracts/production-provenance.md`.

### Steps

- **Step 1 (research & Step 0):** Read contract, normative interface, `errors.py`, `tables.py`, `plan.py`, `split.py`, `fspath.py`, `storage/state.py`, `review/answer.py`, and `tests/ground_truth/conftest.py`; wrote Step 0 and chose stricter readings for case collisions, relative `data_root` containment, exact-spelling tag uniqueness, and depth-8 boundary.
- **Step 2 (red-first tests):** Created `tests/ground_truth/test_production_provenance.py` (1139 lines, 15 test functions covering red-first items 1–10 and validator-enforceable item 11, including 3 Hypothesis `@given` tests on the `ci` profile).
- **Step 3 (implementation):** Created `src/curation/ground_truth/production_provenance.py` (693 lines) implementing `Labels`, `Item`, `ProductionManifest`, `ValidatedProductionInputs`, `parse_manifest`, and `validate_manifests` with strict UTF-8/depth/size/duplicate-key/non-finite parsing, canonical JSON SHA-256, `fspath` containment, and read-only streaming verification.
- **Step 4 (audit & handoff):** Recorded literal classifications, configuration audit, and truthful `not_run` status for commands/mutants below.

### Retained literal classification

| Literal / Symbol | Value | Class | Reason |
|---|---|---|---|
| `SCHEMA_VERSION` | `1` | `protocol-bound` | Contract v1 `schema_version` (`contracts/production-provenance.md`) |
| `MAX_MANIFEST_BYTES` | `16 * 1024 * 1024` | `protocol-bound` | Per-document 16 MiB parser bound (`contracts/production-provenance.md`) |
| `MAX_JSON_DEPTH` | `8` | `protocol-bound` | Per-document nesting depth bound (`contracts/production-provenance.md`) |
| `MAX_INT64` | `9223372036854775807` | `protocol-bound` | Signed 64-bit integer upper bound (`contracts/production-provenance.md`) |
| `SHA256_PREFIX` / `_SHA256_RE` | `"sha256:"`, `\Asha256:[0-9a-f]{64}\Z` | `protocol-bound` | Content hash and digest wire format (`contracts/production-provenance.md`) |
| `_UTF8_BOM`, `_WHEN_RE`, `_URI_PATH_RE` | `b"\xef\xbb\xbf"`, ISO-UTC pattern, scheme regex | `protocol-bound` | UTF-8 no-BOM, Gregorian UTC timestamp, and object-URI refusal rules |
| Field sets (`_ROOT_KEYS`..`_LABEL_KEYS`) & enum literals | 28 field names, `"keep"`, `"reject"`, `"no_match"`, `"dev"`, `"test"`, `"gold_exact"`, `"gold_partial"`, `"concept"` | `protocol-bound` | Exact v1 manifest schema and `labels_gt` vocabularies (reusing `.plan` and `.split` constants where defined) |
| `_HASH_CHUNK_BYTES` | `1 << 20` (1 MiB) | `artifact-bound` | Streaming SHA-256 read buffer size (matches `curation/ground_truth/gold.py:_CHUNK`) |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Parser limits & v1 schema (`schema_version=1`, 16 MiB, depth 8, `sha256:`) | N/A (fixed contract constants; no profile key) | Strict size/depth/BOM/UTF-8/duplicate-key/float/type/schema checks | Synthetic fixtures in `test_production_provenance.py` | Boundary + over-limit/refusal tests written (`not_run` by agent; backend runner executes) | `protocol-bound` |
| Snapshot roots & manifest paths (`project_root`, `data_root`, `source_root`, `manifest_paths`) | Caller-supplied `Path` arguments | URI refusal, link-resolved `fspath.is_under` containment, regular-file & streamed hash checks | Non-default external `data_root` + `source_root == data_root` fixture in test 9 | Non-default root override + outside-root/URI/traversal/hash-mismatch refusal tests written (`not_run` by agent) | `configurable` (caller-passed) |

### Checks and mutations

- **Agent command execution:** `not_run` (forbidden by task constraints; backend executes `pytest`, `ruff`, and `mypy` on the two files after turn completion).
- **Mutation checks (5 targets):** `not_run` (command execution disabled in this runner). The 5 required conditions are explicitly covered by tests in `tests/ground_truth/test_production_provenance.py`:
  1. Depth bound (`MAX_JSON_DEPTH = 8`): `test_size_16mib_and_depth_8_boundaries` (depth 8 passes depth check, depth 9 and 2000 fail with `"depth"`).
  2. Size bound (`MAX_MANIFEST_BYTES = 16 * 1024 * 1024`): `test_size_16mib_and_depth_8_boundaries` (exact 16 MiB passes, 16 MiB + 1 byte fails in both `parse_manifest` and `validate_manifests`).
  3. Cross-split check (`content_sha256` & `split_group`): `test_cross_split_bytes_or_group_refuse_and_same_side_dups_allowed`.
  4. Containment check (`fspath.is_under` on manifests, `source_root`, `data_root`, items): `test_symlinks_inside_and_escaping_roots`, `test_source_snapshot_containment_uris_and_non_default_roots`.
  5. `attestation.confirmed is True` check: `test_attestation_counts_tags_and_multilingual_verbatim`.

### Completion report

- **Work completed:** Implemented `src/curation/ground_truth/production_provenance.py` and `tests/ground_truth/test_production_provenance.py` to the normative contract and interface, and recorded Step 0, research evidence, literal classifications, and configuration audit in this section.
- **Result and evidence:** Files written and reviewed statically against `contracts/production-provenance.md`, `tasks/active/T-022P-production-fit.md`, `curation/fspath.py`, `curation/storage/state.py`, and `curation/review/answer.py`. Runtime `pytest`/`ruff`/`mypy` and the 5 mutation probes are `not_run` by this agent (pending backend runner).
- **Important changes and reasons:** Reused `curation.fspath.{resolve,is_under}` for cross-platform path containment and `.plan`/`.split` constants for label/split vocabularies (`tables.py` defines schemas only). Chose stricter readings for case-folding collisions across all OSes, relative `data_root` containment inside `project_root`, exact code-point uniqueness in `expected_tags`, and depth-8 acceptance before schema checks.
- **Problems, risks and remaining work:** Backend runner must verify `pytest`, `ruff`, and `mypy`; 5 mutation probes and Test 11 ingestion-caller refusals remain for the integrator/ingestion builder.

### Handoff

- **Current status:** IMPLEMENTED (pending backend `pytest`/`ruff`/`mypy` verification and integration).
- **What was already done:** Normative dataclasses, `parse_manifest`, `validate_manifests`, and synthetic red-first tests (1–10 + validator-enforceable 11) written.
- **What the next agent must do:** Run `pytest tests/ground_truth/test_production_provenance.py`, `ruff`, `mypy`, and the 5 mutation probes; wire ingestion caller checks (Test 11: gold-only, dev-plus-production, unverified attestation, uncertified label set, T-025 review-truth refusal).
- **What must not be repeated:** Do not change normative signatures/field order, rewrite `annotator` to `user`, accept `parse_manifest` alone as production authority, or weaken URI/containment/depth/size bounds.




