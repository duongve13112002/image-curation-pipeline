# T-AF-22: Aesthetic vector identity and experiment scripts

## QA continuation: approved Step 0
- Must-fix R-031: converter discovers committed shards without proving they belong to the active profile or the current decode index and inputs. A changed decode generation, different model/preprocessing, or superseded shard must not be merged.
- Unknowns: the active profile and storage reader must refer to the same data root; stale-config adoption can intentionally permit an old stage hash, so the stronger vector identity must still be bound independently. Concurrent changes during a read must be refused.
- Plan: use the active profile and storage's current decode index plus GPU-pass freshness contract; validate model identity and snapshot stability, test matching/profile mismatch/decode change; sweep other readers, run 2–4 scratch mutants and one slot selection, then audit and handoff. No blocking questions.
- Pre-mortem: checking only stage hash or only model reference misses input changes; reading all registry states merges superseded shards; testing with uncommitted fixtures cannot prove freshness.
- Configuration impact: existing `GpuPassSettings`/`DecodeSettings`, profile model and decode configuration and storage backend determine identity; no new user-configurable values, models, paths, resource limits or thresholds. Reject missing active configuration and stale stage/input identity. Existing profile examples remain authoritative.
- Research: `gpu_pass/reader.py:_committed` checks stage and input digests; `gpu_pass/plan.py:plan_jobs` follows current decode index and computes thumbnail projection; `aesthetic/head.py:embedding_states` implements the same S2 check and preserves T-AF-07 adoption behavior. Source-verified; no external APIs added.
- Progress: converter now requires active profile and matching local storage, checks exact active decode/S2 stage identities and per-shard input digest, restricts reads to planned shards and rechecks after conversion. Tests use committed synthetic tables and labelled planning doubles; broader selection queued.
- Verification progress: `ruff check`: `All checks passed!`; `ruff format --check`: `5 files already formatted`; Windows and Linux mypy: each `Success: no issues found in 5 source files`. Initial full-suite command was malformed (`--basetemp`); pytest ran no tests, corrected command queued. Profile-stage mutant killed from scratch; input-digest mutant queued.
- Follow-up: both profile and input-digest scratch mutants killed, with scratch import origins printed. First broad suite: `1 failed, 1016 passed, 6 skipped, 1 warning in 395.30s (0:06:35)`; failure was Windows 259-character path limit in the new real-decode test fixture before conversion. Switched to the existing short-root fixture; focused diagnostic queued.
- Final verification queued through `test_slot.py` with short absolute basetemps. Final static checks on six Python files: Ruff `All checks passed!`; format `6 files already formatted`; Windows and Linux mypy each `Success: no issues found in 6 source files`.
- Short-root diagnostic: `1 passed in 2.23s`. Final selection: `1017 passed, 6 skipped, 1 warning in 323.76s (0:05:23)`.

### Continuation class sweep
| Reader | Result |
|---|---|
| `experiments/aesthetic/pipeline_vectors.py:convert` | Fixed: validates active decode/S2 identities and current projection, limits selection to current indexed shards and rechecks the snapshot after reading. |
| `src/curation/aesthetic/column.py` and `head.py` | Uses `embedding_states`, which checks current decode attempt, projection digest, and S2 stage with explicit adoption; head binding separately checks active vector settings. |
| `experiments/aesthetic/head_binding.py` / `embed_cli.py` | Experiment-owned vector shards bind their own inputs, config, artifacts and output digest; no pipeline committed-vector state reader found. |

### Continuation configuration audit
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal evidence | Class |
|---|---|---|---|---|---|
| Main embedding model and preprocessing identity | `models.*`, `gpu_pass.*`; `GpuPassSettings` | Existing profile validation and S2 stage hash | Existing curation example profiles | `test_converter_checks_profile_and_decode_input` changes the stage identity and checks refusal; `test_qwen_pixel_budget_is_part_of_head_binding` checks preprocessing override | configurable / artifact-bound |
| Decode settings and input | `paths.*`, decode `input.*` and integrity settings; `DecodeSettings` | Decode stage hash, current pass index, projected input digest | Existing curation example profiles | `test_converter_checks_profile_and_decode_input` changes input digest; `test_real_decode_generation_invalidates_converter` exercises a real changed decode generation | configurable / artifact-bound |
| Storage/data root | Existing `storage.data_root`, backend; `StorageSettings` | Matching local backend root and committed state checks | Existing curation example profiles | `test_converter_requires_active_profile`, `test_converter_checks_profile_and_decode_input` root mismatch | configurable / safety-bound |
| Stage names and slot key | Storage and GPU-pass wire contract | Existing strict state parser and slot schema | Existing profiles | Existing converter and stage tests | protocol-bound |

## Brief header
- Goal: fix F-010, F-018, F-091, F-089, F-090; R-004, R-008, R-030, R-031.
- Done check: copied reproductions, branch regressions, 3–8 scratch mutants, static checks on both platforms, one slot test selection, configuration audit and handoff; GPU refit not_run.
- Scope: aesthetic experiment and runtime modules, their tests, this task file; no commits or GPU/network.
- Step budget: about 100 calls; turn target two hours. Implementation command and Step 0 approved in brief.

## Step 0
- Unknowns: valid storage states must be read without accepting orphan files or mixed attempts; historical head identities must fail closed. Fixture data must actually represent committed shards. Static tools and full selection may expose existing failures.
- Questions: none blocking; use the existing model result identity and storage contract, with no new profile choices.
- Root causes: F-010 projects only five input fields and omits artifact/adapter identity; F-018 scans arbitrary Parquet files; F-091 assumes mean/std are non-null and permits mixed stage hashes; F-089 reconstructs a letter vector without its confidence completeness; F-090 coerces booleans and fractional codes to integers.
- Plan: (1) fix F-010 and F-018 first, preserving T-AF-07; (2) F-091, F-089, F-090; (3) regression tests, mutation and static checks, one final slot suite; (4) audit and handoff. All five are must-fix under the brief.
- Pre-mortem: a binding written differently by experiment and runtime blocks all heads; a forged or stale state can silently mix embeddings; tests must exercise actual state and both matching and changed identities. Old heads must require refit, never silently match.

### Class sweep
| Site | Finding / disposition |
|---|---|
| `aesthetic/head.py:active_vector_settings`, `pipeline_vectors.py:vector_source` | Same incomplete projection; bind complete model identity on both sides. |
| `pipeline_vectors.py:find_tables`, `convert` | Uncommitted and mixed shard inputs; use committed storage state and reject mixed identities. |
| `embed_cli.py:embedding_stage_config` and shard identity | Experiment identity binds tower, precision, storage, artifacts and image hashes; no omission established. |
| `head_binding.py:tower_binding` | Compares complete recorded source, artifact pins and storage dtype. |
| `vlm_pipeline.py:_flip`, `qjudger.py:reduce_checklist` | Preserve confidence completeness and refuse invalid codes; existing numeric string codes retained. |
| `pipeline_vectors.py:convert` | Continuation validates active profile, current indexed decode, per-shard input digests and post-read snapshot; see continuation sweep. |

## Task brief
- **Task name:** T-AF-22; **responsible role:** assigned implementer; model and effort not explicitly set.
- **Current status:** research and implementation in progress.
- **What was already done:** audit rows, reproductions, named source files and T-AF-07 inspected.
- **Expected output:** audited, tested fixes under the brief's scope.
- **Constraints and security cautions:** no secrets, paid calls, downloads, GPU or commit.
- **What must not be repeated:** preserve T-AF-07 and do not bypass test slot.
- **Ignored evidence paths:** `.tmp/repro/`, supplied reproductions.

### Research required before code
Audit rows and reproductions; model result identity, storage state protocol, experiment and runtime callers; T-AF-07.

### Configuration impact
Existing `models.*` (`GpuPassSettings`/`ModelSpec`) and decode thumbnail settings (`DecodeSettings`) remain profile-controlled; their complete vector-producing identities must be bound. No new model, endpoint, device, resource, timeout, lifecycle, path, or threshold choice. Storage state and checksums are artifact/safety-bound; profile examples remain unchanged.

### Research evidence
| Question | Source | Finding | Class |
|---|---|---|---|
| Finding and acceptance | `tasks/active/T-AUDIT1201.md` F-010/F-018/F-089/F-090/F-091 and lines 742–751; `.tmp/repro/` | Five specific defects; GPU refit requires authorization. | source-verified |
| Head identity | `src/curation/gpu_pass/settings.py:155` and `aesthetic/head.py`; `tasks/active/T-AF-07.md` | Model identity includes input, adapter and artifact details; preserve S2 adoption and digest checks. | source-verified |
| Commit contract | `src/curation/storage/state.py` | Registry state is the commit record and lists sizes and hashes. | source-verified |

## Steps
- Step 0: approved plan and configuration impact recorded before runtime changes.
- Step 1: complete model result identity added to runtime and experiment bindings; legacy heads require refit. S2 conversion now discovers state-listed files and verifies file digest and row hash.
- Step 2: flip preserves completeness, checklist accepts integer codes only; all five reproductions copied. F-091 fixture now uses committed synthetic state; native model double exposes its identity.
- Step 3: focused slot run is queued; initial Ruff reported five import-order errors and mypy two missing annotations; these were edited, verification pending. The converter still needs active-profile/current-input binding review and complete branch coverage.
- Step 4: focused selection 25 passed. First broad selection: 1 failed, 1013 passed, 6 skipped, 1 warning in 328.14s; existing numeric-string score behavior restored and final run queued. Two scratch mutants killed (flip and null normalization); score mutant repeated after the correction.
- Step 5: final suite passed; all three scratch mutants killed with scratch module origins printed. Cleanup of `.tmp/af22` was rejected by the automatic policy guard; scratch remains.

## Completion report
- Work completed: F-010 model identity, F-018 committed-file discovery and checksum, F-091 native normalization and mixed row hashes, F-089 confidence, F-090 invalid score types. The mixed-hash fixture was corrected to commit its files; the native processor double was given a model identity method.
- Final suite: `python -B tools/agent-workflow/test_slot.py -- <project-python> -m pytest -p no:cacheprovider -q --basetemp=.tmp/af22/final tests/aesthetic experiments/aesthetic tests/cli/test_aesgate_gate.py tests/profile/test_aesthetic_reads.py`: **1014 passed, 6 skipped, 1 warning in 374.25s (0:06:14)**. Initial suite had one numeric-string compatibility failure, fixed before the final run.
- Static checks on 10 changed Python files: `python -m ruff check ...`: `All checks passed!`; `python -m ruff format --check ...`: `10 files already formatted`; `python -m mypy --platform win32 ...` then `--platform linux ...`: each `Success: no issues found in 10 source files`.
- Mutation evidence: 3/3 killed: confidence completeness, native mean handling, score type guard. Each slot-run plugin printed the corresponding `.tmp/af22/*.py` import origin. The first score mutant preceded the compatibility correction and was discarded; the counted score mutant used the corrected source.
- Important changes: complete model result identity changes head bindings, so prior pipeline heads require refit. No profile pins edited or known moved; PM-owned pin suites not run.
- Continuation result: converter takes the active profile and matching local storage, validates exact decode and S2 stage hashes and current input digests from `plan_jobs`, selects indexed shards only, and checks the snapshot again after reading. This is deliberately stricter than accepting an adopted stale stage hash. A caller-provided hash was rejected because it cannot establish decode currentness.
- Continuation evidence: slot selection `tests/aesthetic experiments/aesthetic tests/cli/test_aesgate_gate.py tests/profile/test_aesthetic_reads.py`: **1017 passed, 6 skipped, 1 warning in 323.76s (0:05:23)**. Profile and input-digest mutations killed (2/2) with scratch import origins. Unit tests use labelled planning doubles; the decode-generation regression uses real storage and decode with an inline scheduling double.
- Continuation static checks: Ruff `All checks passed!`, format `6 files already formatted`; mypy Windows and Linux each `Success: no issues found in 6 source files`. No profile or digest pin edited; PM-owned pin suites not run.
- Risks and `not_run`: F-010 GPU refit acceptance requires user authorization; PM-owned pin/config/AST suites, live GPU, paid calls and network not run. Snapshot checks cannot exclude a transient same-state file modification between checksum verification and table read.
- Cleanup: `Remove-Item -LiteralPath '<worktree>/.tmp/af22' -Recurse -Force` was rejected by the automatic guard as blocked by policy; no retry. Scratch remains under `.tmp/af22`.

### Configuration audit
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Vector-producing model and decode settings | `models.*`, decode thumbnail settings | Existing profile validators | Existing profiles | `test_qwen_pixel_budget_is_part_of_head_binding`, `test_active_vector_settings_equal_the_experiment_vector_source`, `test_converter_checks_profile_and_decode_input` | configurable / artifact-bound |
| Committed shard identity | Storage state protocol | State parser, checksums and current stage/input identity | Existing storage profile | `test_orphan_tables_are_not_used`, `test_convert_refuses_changed_committed_file`, `test_mixed_s2_stage_hashes_are_refused`, `test_real_decode_generation_invalidates_converter` | artifact-bound / safety-bound |
| Confidence reversal and checklist wire codes | Existing experiment schema and score mappings | Existing `QJudgerSettings` validation | Existing experiment examples | `test_flip_preserves_incomplete_confidence`, `test_invalid_codes_are_not_scored`, `test_parse_and_repair_checklist` | protocol-bound / configurable |

## Handoff
- **Current status:** continuation implemented and CPU-verified; GPU refit acceptance remains not_run.
- **What was already done:** five copied reproductions, currentness checks, class sweep, final CPU suite and static checks, and five killed scratch mutants across both turns.
- **What the next agent must do:** review the change; PM runs reserved profile/digest/AST checks; GPU refit acceptance requires user authorization.
- **What must not be repeated:** do not undo T-AF-07, use orphan fixture as evidence of mixed committed states, count a mutant on old code, or run GPU without authorization.

## Worker completion
- [x] **Changes:** Head model identity; converter active-profile, committed-vector and decode-input checks; confidence and checklist handling; reproductions and regression fixtures.
- [x] **Checks:** Continuation final selection 1017 passed, 6 skipped, 1 warning; Ruff and both mypy platforms passed; 2/2 continuation scratch mutants killed.
- [x] **Cleanup:** No owned processes remain. Automatic policy guard rejected recursive deletion of `.tmp/af22`; scratch remains.
- [x] **Remaining:** PM review and reserved checks; GPU refit acceptance requires user authorization. Scratch remains after the previously refused cleanup.
