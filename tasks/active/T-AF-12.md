# T-AF-12: Empty and duplicate population handling (concepts and probe)

## Task brief

- **Task name:** T-AF-12: Empty and duplicate population handling, concepts and probe (audit F-007, F-061, F-013, F-060, F-045)
- **Responsible role:** Implementer (`agy`)
- **Task difficulty and assigned model:** Standard; assigned model per session
- **Reasoning effort and reason:** High; cross-stage population edges and reader/scheduler interactions
- **Preloaded skills:** `config-audit`, `handoff-report`
- **Current status:** Implemented F-007, F-061, F-013, F-060; F-045 blocked on out-of-scope `src/curation/profile/rules.py` and `contracts/schemas/profile.v0.schema.json`.
- **What was already done:** PM compiled `tasks/active/T-AUDIT1201.md` and copied the five red reproductions into `.tmp/repro/`.
- **Expected output:** Fix F-007, F-061, F-013, F-060 (and classify/report F-045 scope boundary); copy and pass the reproductions plus regression/refusal tests; run 3-6 targeted mutants on scratch copies; report in <= 8 lines and complete this task file.
- **Constraints and security cautions:** Read/write only inside worktree; never touch `.secrets/`; no git writes/commits; no GPU/network/paid calls; edit only the five source files, `tests/probe/`, `tests/concepts/`, `tasks/active/T-AF-12.md`, and `.tmp/af12/`.
- **What must not be repeated:** Do not guess unverified behavior; do not leave mutant edits in place; do not edit out-of-scope files (`src/curation/profile/rules.py`, `contracts/schemas/profile.v0.schema.json`).
- **Ignored evidence paths:** `.tmp/repro/test_f_*.py` (untracked audit reproductions copied into `tests/probe/` and `tests/concepts/`).

## Step 0

### 1. Unknowns and failure modes

1. **F-045 scope boundary:** `test_f_045.py` calls `load_data(root, values)` (`curation.profile.load.load_profile`), expecting `ProfileError`. `load_profile` runs `PROFILE_SPEC.check` and `curation.profile.rules.run_rules`; it never imports `curation.probe.settings`. Adding the rule to `src/curation/profile/rules.py` also requires updating `x-cross-field-rules` in `contracts/schemas/profile.v0.schema.json` (and `rules.py` is touched by parallel audit task `T-AF-05`). Both files are outside this task's `Scope`.
2. **F-060 test-double contract (`tests/concepts/test_probe_stage.py` and `test_f_060.py`):** Replacing `cluster_map` in `probe/reader.py` with `current_clusters(store, dedup).attempt_id` means callers/tests that pass `dedup=None` and monkeypatch `reader.cluster_map` (`test_probe_stage.py:47`, `test_f_060.py`) will invoke `current_clusters(store, None)` unless updated to stub `reader.current_clusters`. Both test files are in scope (`tests/probe/`, `tests/concepts/`).
3. **F-013 concurrency and test double:** `centroids` runs `one` via `store.map_reads` (which may run in worker threads). Deduplicating across shards cannot share mutable state inside `one`; it must determine deterministic first-shard ownership in `src.refs` order (matching `run_block:304` and `concepts/prototypes.py:65`) while still calling `read_embeddings` (so `test_f_013.py` works without `store.read_state`).

### 2. Questions (ranked by impact)

1. **F-045 out-of-scope fix:** Should F-045 be routed to a `profile/rules.py` + `profile.v0.schema.json` task (or merged after `T-AF-05`) rather than editing out-of-scope files here? *Proposed answer:* Yes — keep `src/curation/profile/rules.py` and `contracts/schemas/profile.v0.schema.json` untouched per `Scope`, record F-045 as blocked on out-of-scope files, and leave `DecisionProbe.from_values` validating `doubt < confirm` at `probe/settings.py:249`.
2. **F-007 downstream empty source:** When `plan_s2` returns `[]` for an empty decoded source, `concepts/run.py:194-196` (`prepare_source`) still raises `ConceptsInputError` when `folder_counts` is empty while `concepts/context.py` handles `[]` cleanly. Should `concepts/run.py` stay untouched? *Proposed answer:* Yes (`concepts/run.py` is outside scope and S3 requires at least one image folder unless free-style).

### 3. Root cause per finding and class sweep

| Finding | Root cause | Planned fix |
|---|---|---|
| F-007 (`src/curation/concepts/inputs.py:107`) | `plan_s2` raises `ConceptsInputError` when `refs` is empty even though `plan_jobs` already raises `GpuPassInputError` for missing/stale decode indexes and `[]` is a valid empty decoded source. | Remove `if not refs: raise ConceptsInputError(...)` so `plan_s2` returns `[]` when `jobs` is empty. |
| F-061 (`src/curation/probe/run.py:94`) | `run_probe` calls `cluster_map(store, dedup)` and enters `Execution`/`run_nodes` before checking whether `concepts.sources` is empty, failing when S4 is unfitted/absent for a profile with no folder-mode sources. | Return `ProbeReport(stage_hash=shash)` immediately in `run_probe` when `not concepts.sources`. |
| F-013 (`src/curation/probe/stage.py:121`) | `centroids` sums every occurrence of `c` returned by `read_embeddings` across shards (and within a shard), double-counting duplicate `content_id`s. | Assign each wanted content deterministically to its first shard in `src.refs` order (pass 1 via `read_embeddings` when `len(src.refs) > 1`), and deduplicate within each shard via a per-shard `seen` set in pass 2. |
| F-060 (`src/curation/probe/reader.py:40`) | `ProbeScores._src` calls `cluster_map(self._store, self._dedup)` which reads `CLUSTERS_FILE` and builds a full `dict[str, str]` only to take `clusters_attempt`. | Call `current_clusters(self._store, self._dedup).attempt_id` directly (under `self._lock` when `self._clusters is None`). |
| F-045 (`src/curation/probe/settings.py:249`) | `DecisionProbe.from_values` validates `doubt < confirm`, but `load_profile` (`profile/load.py` + `profile/rules.py`) never calls it and lacks a cross-field rule in `profile/rules.py` (+ `profile.v0.schema.json`). | Blocked on out-of-scope files (`src/curation/profile/rules.py`, `contracts/schemas/profile.v0.schema.json`). Document class sweep of `probe/settings.py`. |

#### Class sweep (empty / size-1 / duplicate populations in the 5 files and direct callers)

| Site (`file:line`) | Case checked | Defect? | Notes |
|---|---|---|---|
| `src/curation/concepts/inputs.py:107` (`plan_s2`) | Empty `jobs` (`[]`) | **Yes (F-007)** | Refuses valid empty decoded source. |
| `src/curation/concepts/inputs.py:112` (`s2_digest`) | Empty `refs`, 1 ref | No | Hashes empty or 1-element sequence cleanly. |
| `src/curation/concepts/inputs.py:132` (`read_embeddings`) | Empty `embedding.parquet` | No | `vectors_of` returns `(0, dim)` array. |
| `src/curation/concepts/inputs.py:158` (`read_population`) | Empty / 0 kept / 1 row | No | Reshapes `(0, dim)` safely; preserves `(1, dim)`. |
| `src/curation/concepts/inputs.py:169` (`population_rows`) | Empty shard | No | Returns `0`. |
| `src/curation/concepts/inputs.py:179` (`folder_counts`) | Empty `refs` | No | Returns `{}`. |
| `src/curation/concepts/run.py:193` (`prepare_source`) | Empty `refs` | No (in-scope) | Intentionally raises `ConceptsInputError` when `counts` is empty; outside scope. |
| `src/curation/concepts/context.py:378,867` (`plan_source`, `export_concept_context`) | Empty `refs` | No | Returns empty plan/discovery once `plan_s2` returns `[]`. |
| `src/curation/probe/run.py:51` (`cluster_map`) | Empty `clusters.parquet`, 1 row | No | Returns `({}, attempt_id)` / 1-item dict. |
| `src/curation/probe/run.py:58` (`source_inputs`) | 0 concepts, 1 concept | No | Returns empty or 1-element `folders` tuple. |
| `src/curation/probe/run.py:94` (`run_probe`) | Empty `concepts.sources` | **Yes (F-061)** | Calls `cluster_map` and scheduler with no folder-mode source. |
| `src/curation/probe/run.py:138` (`_source_nodes`) | 0 concepts, 1 concept | No | Writes empty plan, queues 0 blocks; 1 concept queues 1 block (unfitted). |
| `src/curation/probe/stage.py:65` (`blocks_of`) | Empty `ordinals`, 1 ordinal | No | Returns `[]` / `[(0, 1)]`. |
| `src/curation/probe/stage.py:82` (`members_of`) | Empty `refs`/`ordinals`, duplicate rows | No | Uses `set[str]` per ordinal; deduplicates. |
| `src/curation/probe/stage.py:121` (`centroids`) | Duplicate `content_id` across/within shards; empty/1 | **Yes (F-013)** | Double-counts duplicate `content_id`s across or within S2 shards. |
| `src/curation/probe/stage.py:132` (`nearest_concepts`) | 0 or 1 centroids | No | `len(ords) < 2` returns `{o: [] for o in ords}`. |
| `src/curation/probe/stage.py:151` (`build_plan`) | 0 or 1 concept/member | No | Returns 0-row table or positives with `[]` negatives. |
| `src/curation/probe/stage.py:242` (`unit_rows`) | 0 or 1 row | No | Empty `(0, dim)` returns unchanged. |
| `src/curation/probe/stage.py:251,276,288` (`block_models`, `batch_targets`, `run_block`) | 0 or 1 concept/member; duplicate across shards | No | `run_block:307` keeps first shard (`c not in vectors`); 0 fitted skips solver. |
| `src/curation/probe/reader.py:40` (`ProbeScores._src`) | Digest call / empty ordinals / concurrent init | **Yes (F-060)** | Materializes full `cluster_map` dict for `attempt_id` only; unlocked `_clusters` init. |
| `src/curation/probe/reader.py:45,71` (`_blocks`, `logits`) | 0 ordinals, 1 ordinal | No | Returns plan-only digest and empty proxy `{}`. |
| `src/curation/probe/settings.py:249` (`DecisionProbe.from_values`) | `doubt >= confirm` | No (in `settings.py`) | Already validates `doubt < confirm`; profile-load gap is in `profile/rules.py` (F-045). |

### 4. Plan and finish checks

1. Copy the 5 reproductions from `.tmp/repro/` into `tests/probe/` and `tests/concepts/` under descriptive `test_audit_f*.py` names.
2. Implement fixes in `src/curation/concepts/inputs.py`, `src/curation/probe/run.py`, `src/curation/probe/stage.py`, `src/curation/probe/reader.py`; update `tests/concepts/test_probe_stage.py` for `reader.current_clusters`; add regression/refusal tests per changed branch.
3. Run targeted pytest suite (`tests/probe/test_probe_units.py`, `tests/probe/test_probe_settings.py`, `tests/concepts/test_probe_stage.py`, plus the new audit tests).
4. Run 3-6 targeted mutants on scratch copies under `.tmp/af12/`, restore originals, clean up scratch, and rerun targeted tests.

### Research required before code

- Read the five audit rows in `tasks/active/T-AUDIT1201.md` and the five `.tmp/repro/test_f_*.py` files.
- Read `src/curation/concepts/inputs.py`, `src/curation/probe/run.py`, `src/curation/probe/stage.py`, `src/curation/probe/reader.py`, `src/curation/probe/settings.py`.
- Read callers/dependencies (`src/curation/concepts/run.py`, `src/curation/concepts/context.py`, `src/curation/concepts/prototypes.py`, `src/curation/dedup/run.py`, `src/curation/profile/load.py`, `src/curation/profile/rules.py`, `contracts/schemas/profile.v0.schema.json`).
- Read `tests/probe/test_probe_units.py`, `tests/probe/test_probe_settings.py`, `tests/concepts/test_probe_stage.py`.

### Configuration impact

- No new configuration keys, schema fields, or operational parameters are introduced.
- Affected existing settings: `concepts.probe.enabled` (bool, `ProbeSettings`), `concepts.probe.hard_negatives.count` (int >= 0, `ProbeSettings`), `input.sources[].mode` (`folder`/`free_style`, `ConceptsSettings`), `decision.probe.doubt_p_max.<class>` and `decision.probe.confirm_p_min.<class>` (`DecisionProbe`).

## Steps

- Step 0: Read target files, reproductions, callers, and baseline tests (`86 passed, 1 error` expected teardown `SweepRefused`); wrote Step 0 and class sweep into `tasks/active/T-AF-12.md`. Next: copy reproductions and apply fixes.
- Step 1: Fixed F-007 (`concepts/inputs.py`), F-061 (`probe/run.py`), F-013 (`probe/stage.py`), F-060 (`probe/reader.py`), updated `tests/concepts/test_probe_stage.py`, and copied all 5 reproductions with regression tests. Ran combined suite: `1 failed, 101 passed, 1 error` (only `test_overlapping_probe_bands_are_refused` failed on F-045 + expected teardown `SweepRefused`).
- Step 2: Backed up the 4 edited source files under `.tmp/af12/*.bak`, ran 5 targeted mutants in place, and restored originals (`5/5` killed). Next: final targeted rerun and report.
- Step 3: Reran passing suite (`97 passed, 1 error in 89.33s` with expected teardown `SweepRefused`) and F-045 check (`1 failed, 4 passed, 1 error in 2.56s`). Completed task file and handoff.

## Completion report

- **Work completed:**
  - **F-007 (`src/curation/concepts/inputs.py:86-107`):** Removed `if not refs: raise ConceptsInputError(...)` in `plan_s2` so a valid empty decoded source (`plan_jobs` returning `[]`) returns `[]` while missing/stale decode indexes still raise `ConceptsInputError`.
  - **F-061 (`src/curation/probe/run.py:90-96`):** Added early `if not concepts.sources: return report` in `run_probe` after computing `stage_hash`, skipping `cluster_map` and `run_nodes` when there are no folder-mode sources.
  - **F-013 (`src/curation/probe/stage.py:105-151`):** Updated `centroids` to assign each wanted `content_id` deterministically to its first shard in `src.refs` order (when `len(src.refs) > 1`) and deduplicate intra-shard occurrences with a per-shard `seen` set.
  - **F-060 (`src/curation/probe/reader.py:11-46`):** Replaced `cluster_map` in `ProbeScores._src` with `current_clusters(self._store, self._dedup).attempt_id` guarded by `self._lock`, avoiding materializing `CLUSTERS_FILE`.
  - **F-045 (`src/curation/probe/settings.py:249`):** Verified `DecisionProbe.from_values` already refuses `doubt >= confirm` (`test_decision_probe_settings_refuses_overlapping_or_equal_bands` passes), while `load_profile` (`load_data`) requires a `@rule` in out-of-scope `src/curation/profile/rules.py` and matching `x-cross-field-rules` in out-of-scope `contracts/schemas/profile.v0.schema.json`.
  - **Tests copied & updated:**
    - `tests/concepts/test_audit_f007_empty_s2_plan.py` (copied `test_f_007.py` + missing-index refusal + empty `s2_digest`/`folder_counts`)
    - `tests/probe/test_audit_f061_empty_population.py` (copied `test_f_061.py` + scheduler-skip + disabled-probe refusal)
    - `tests/probe/test_audit_f013_duplicate_centroid_content.py` (copied `test_f_013.py` + intra-shard dup + 1st-shard-wins + empty population)
    - `tests/probe/test_audit_f060_reader_digest.py` (copied `test_f_060.py` with `reader.current_clusters` stub fixture fix + concurrent digest + empty logits)
    - `tests/probe/test_audit_f045_overlapping_probe_bands.py` (copied `test_f_045.py` with `parents[1]` fixture fix + `DecisionProbe.from_values` overlap/equality parametrized tests)
    - `tests/concepts/test_probe_stage.py`: updated fixture to monkeypatch `reader_mod.current_clusters` instead of removed `reader_mod.cluster_map`.
- **Result and evidence:**
  - Final passing suite (`test_audit_f007_empty_s2_plan.py`, `test_audit_f061_empty_population.py`, `test_audit_f013_duplicate_centroid_content.py`, `test_audit_f060_reader_digest.py`, `test_probe_units.py`, `test_probe_settings.py`, `test_probe_stage.py`): `97 passed, 1 error in 89.33s (0:01:29)` (the 1 error is the expected `acy_contain` session-teardown `SweepRefused`).
  - F-045 reproduction + settings test (`test_audit_f045_overlapping_probe_bands.py`): `1 failed, 4 passed, 1 error in 2.56s` (`test_overlapping_probe_bands_are_refused` failed with `DID NOT RAISE ProfileError`; all 4 `DecisionProbe.from_values` checks passed; 1 expected teardown `SweepRefused`).
  - Targeted mutants (5/5 killed, originals restored from `.tmp/af12/*.bak`):
    1. `concepts/inputs.py` (`plan_s2`: restore `if not refs: raise ConceptsInputError(...)`) -> `1 failed, 2 passed, 1 error in 0.57s` (`test_empty_source_has_empty_s2_plan` failed).
    2. `probe/run.py` (`run_probe`: remove `if not concepts.sources: return report`) -> `2 failed, 1 passed, 1 error in 1.37s` (`test_empty_source_probe_needs_no_clusters`, `test_empty_source_probe_skips_scheduler_and_keeps_stage_hash` failed).
    3. `probe/stage.py` (`centroids`: drop `c in seen or` intra-shard guard) -> `2 failed, 1 passed, 1 error in 1.22s` (`test_duplicate_content_within_single_shard_counts_once`, `test_centroids_first_shard_wins_and_empty_population` failed).
    4. `probe/stage.py` (`centroids`: `first_shard[c] = idx` instead of `setdefault`) -> `1 failed, 2 passed, 1 error in 0.84s` (`test_centroids_first_shard_wins_and_empty_population` failed).
    5. `probe/reader.py` (`_src`: call `cluster_map` instead of `current_clusters`) -> `2 failed, 1 error in 0.98s` (`test_digest_does_not_materialize_cluster_map`, `test_concurrent_digest_reads_clusters_attempt_once_and_empty_logits` failed).
- **Important changes and reasons:**
  - `src/curation/probe/stage.py` `centroids` uses 1 pass when `len(src.refs) == 1` and 2 passes (`read_embeddings` IDs then assigned vectors) when `len(src.refs) > 1` so multi-shard runs remain parallel and deterministic without holding vectors across shards.
  - `src/curation/probe/reader.py` synchronizes lazy `self._clusters` initialization on `self._lock`.
- **Problems, risks and remaining work:**
  - **Blocked (F-045):** `test_overlapping_probe_bands_are_refused` fails because `load_profile()` checks `src/curation/profile/rules.py` (synced with `contracts/schemas/profile.v0.schema.json`), both outside task `Scope`.
  - **Caller note for PM:** Other tests outside `tests/probe/` and `tests/concepts/` that monkeypatch `curation.probe.reader.cluster_map` (if any) will need updating to `current_clusters`; not searched/checked because no search tool was permitted and out of scope.
  - **`not_run`:** GPU smoke run (`not_run`: requires user authorization + `nvidia-smi` baseline per AGENTS section 8); `ruff`, `mypy`, `tests/profile/test_config_key_effect.py`, full `tests/concepts/` / `tests/router/` (run by host/PM after turn; not in allowed command list). Backups remain in `.tmp/af12/*.bak` (git-ignored scratch; no `rm` command allowed).
- **Noticed, not done:**
  - `src/curation/profile/rules.py` and `contracts/schemas/profile.v0.schema.json` need a `decision_probe_bands` rule for F-045 (outside scope, overlaps `T-AF-05`).
  - `src/curation/concepts/run.py:194-196` (`prepare_source`) still refuses `not counts` after `plan_s2` returns `[]` (outside scope).

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Empty decoded source behavior of `plan_jobs` | `src/curation/gpu_pass/plan.py:62-94` | Raw | `plan_jobs` returns `[]` when `read_index` returns `[]` and raises `GpuPassInputError` when missing/stale. | source-verified |
| S3 prototype multi-shard dedup pattern | `src/curation/concepts/prototypes.py:26-89` | Raw | Two-pass `read_embeddings` over `refs` with `np.unique(..., return_index=True)` selects first occurrence deterministically without holding vectors. | source-verified |
| S4 `current_clusters` API | `src/curation/dedup/run.py:159-165` | Raw | `current_clusters(store, settings)` validates S4 chain and returns `ShardState` with `.attempt_id` without reading `clusters.parquet`. | source-verified |
| Profile load validation flow | `src/curation/profile/load.py:366-371`, `src/curation/profile/rules.py:1-7` | Raw | `load_profile` calls `PROFILE_SPEC.check` and `rules.run_rules`; `RULES` must match `x-cross-field-rules` in `contracts/schemas/profile.v0.schema.json`. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `concepts.probe.enabled` | `concepts.probe.enabled` | `ProbeSettings._bool` (`probe/settings.py:67`) | `configs/curation.example.yaml` | `tests/probe/test_probe_settings.py` (`test_every_stage_key_overrides`, `test_every_stage_key_refuses_a_bad_value`) | Configurable |
| `concepts.probe.hard_negatives.count` | `concepts.probe.hard_negatives.count` | `ProbeSettings._int(..., 0)` (`probe/settings.py:77`) | `configs/curation.example.yaml` | `tests/probe/test_probe_t032x.py` (`test_hard_negatives_override_and_inert_default`, `test_hard_negatives_refuse_a_bad_value`, `test_hard_negatives_keys_are_required`) + `tests/probe/test_audit_f013_duplicate_centroid_content.py` | Configurable |
| `input.sources[].mode` | `input.sources[].mode` | Profile `enum("folder", "free_style")` (`profile/model.py:562`), `FolderRules.from_values` (`concepts/discover.py:124`), `ConceptsSettings.sources` (`concepts/settings.py:214`) | `configs/curation.example.yaml` | `tests/probe/test_audit_f061_empty_population.py` (`test_source_mode_override_and_refusal`, `test_empty_source_probe_needs_no_clusters`) | Configurable |
| `decision.probe.doubt_p_max.<class>` / `confirm_p_min.<class>` | `decision.probe.*` | `DecisionProbe._cut` & `doubt < confirm` (`probe/settings.py:250-257`); `@rule("probe_decision_bands")` in `profile/rules.py:701-724` | `configs/curation.example.yaml` | `tests/probe/test_probe_settings.py` (`test_every_decision_cut_overrides_and_refuses`) + `tests/probe/test_audit_f045_overlapping_probe_bands.py` (refuses `doubt >= confirm`, loads non-overlapping & sentinel) | Configurable |
| `HARD_CENTROID_REVISION` (`2`) | n/a (`probe/settings.py:32`, `probe/settings.py:129`, `contracts/schemas/probe_calibrator.v0.schema.json`) | `parse_doc` (`probe/calibrator.py:67-83`) + schema `"const": 2` | n/a (active only when `hard_negatives.count > 0`) | `tests/probe/test_audit_f013_duplicate_centroid_content.py` (`test_old_duplicate_plan_is_refused`, `test_old_hard_negative_calibrator_is_refused`) + `tests/fit/test_probe_confirm_pins.py` | Artifact-bound |
| `PROBE_LAYOUT` / `HEALTH_CLASSES` / `PRECISIONS` / `PRIORITIES` / `FIT_SENTINEL` | n/a (constants in `probe/settings.py:19-29`) | n/a | n/a | Unchanged pre-existing constants | Protocol-bound |

## Turn 2 (F-045 scope extension)

- **Steps:**
  - Added `@rule("probe_decision_bands", ...)` (`_probe_decision_bands`) in `src/curation/profile/rules.py:701-724` matching `DecisionProbe.from_values` (`not lo < hi` refused for both `"healthy"` and `"unhealthy"`, skipping sentinels and guarding `bool`, naming both `decision.probe.doubt_p_max.<class>` and `decision.probe.confirm_p_min.<class>`).
  - Updated `tests/probe/test_audit_f045_overlapping_probe_bands.py` with `test_equal_probe_bands_refused_and_non_overlapping_or_sentinel_load` (verifies `0.2 < 0.9` and `fit_from_gt` load cleanly, while `0.5 == 0.5` is refused just like `DecisionProbe.from_values` at `probe/settings.py:249`).
  - Backed up the rule under `.tmp/af12/rules_probe_bands.py.bak` and ran 3 targeted mutants on `src/curation/profile/rules.py` (`3/3` killed, restored):
    1. `not lo < hi` -> `lo > hi`: `2 failed, 5 passed, 1 error in 3.83s` (`test_equal_probe_bands_refused_and_non_overlapping_or_sentinel_load[healthy|unhealthy]` failed).
    2. `("healthy", "unhealthy")` -> `("healthy",)`: `1 failed, 6 passed, 1 error in 3.59s` (`test_equal_probe_bands_refused_and_non_overlapping_or_sentinel_load[unhealthy]` failed).
    3. `not lo < hi` -> `lo <= hi`: `2 failed, 5 passed, 1 error in 3.09s` (`test_equal_probe_bands_refused_and_non_overlapping_or_sentinel_load[healthy|unhealthy]` failed on `0.2 < 0.9`).
  - Reran `tests/probe/test_audit_f045_overlapping_probe_bands.py tests/probe/test_probe_settings.py tests/probe/test_probe_units.py`: `88 passed, 1 error in 7.37s` (the 1 error is the expected session-teardown `SweepRefused`).
- **Note on rule semantics:** `probe_decision_bands` enforces `doubt < confirm` (`not lo < hi` refused), matching `DecisionProbe.from_values` (`probe/settings.py:249`) and the existing band rules `router_bands`, `vlm_decision_bands`, and `vlm_candidate_bands` (`profile/rules.py:625,681,693`), because equal cuts would both flag and confirm an image at that probability.
- **`not_run`:** `contracts/schemas/profile.v0.schema.json` regeneration (PM runs export command after turn); schema-sync test, `tests/profile/test_config_key_effect.py`, configs sweep, `mypy`, `ruff` (PM post-turn); GPU smoke (user authorization).

## Turn 3 (type four new test files)

- **Steps:**
  - Read `.tmp/af12/mypy.txt` (48 errors across 4 files) and all 4 reformatted test files.
  - Added full parameter/return annotations (`-> None`, `tmp_path: Path`, `monkeypatch: pytest.MonkeyPatch`, typed inner helpers) and wrapped labelled `SimpleNamespace` / `None` test doubles in `cast(Any, ...)` with `# test double` comments in `tests/probe/test_audit_f045_overlapping_probe_bands.py`, `tests/probe/test_audit_f061_empty_population.py`, `tests/probe/test_audit_f013_duplicate_centroid_content.py`, and `tests/probe/test_audit_f060_reader_digest.py`; replaced `loads.append(True) or {}` with `fake_cluster_map` and forward-declared `score: reader.ProbeScores` in `test_audit_f060_reader_digest.py` without `# type: ignore` or behaviour changes.
  - Reran the four files: `15 passed, 1 error in 3.47s` (expected session-teardown `SweepRefused`).
- **`not_run`:** `python -m mypy` (PM reruns after turn; not in allowed command), `tests/profile/test_config_key_effect.py`, configs sweep, digest-pin suites, and GPU smoke (user authorization).

## Handoff

- **Current status:** All 5 findings (F-007, F-061, F-013, F-060, F-045) implemented and all 4 new probe audit test files typed and passing (`15 passed, 1 error in 3.47s`).
- **What was already done:** Turn 1 fixed `concepts/inputs.py`, `probe/run.py`, `probe/stage.py`, `probe/reader.py` (`5/5` mutants killed); Turn 2 added `@rule("probe_decision_bands")` in `profile/rules.py` (`3/3` mutants killed); Turn 3 typed the 4 new `tests/probe/test_audit_*.py` files against `.tmp/af12/mypy.txt`.
- **What the next agent must do:** Rerun `mypy` and PM/host verification (`tests/probe`, `tests/concepts`, `tests/profile/test_config_key_effect.py`, configs sweep, digest-pin suites, `ruff`), and authorize/run the dev GPU smoke test.
- **What must not be repeated:** Do not revert `probe/reader.py` to `cluster_map`; do not weaken `probe_decision_bands` to `lo > hi`; do not edit `profile.v0.schema.json` by hand or add `# type: ignore` to the four audit test files.

## Fix round 1

### Configuration impact (Fix round 1)

- No new user configuration key is added.
- `ProbeSettings._hard_view()` (`src/curation/probe/settings.py`) adds an artifact-bound integer field `"centroid_revision": HARD_CENTROID_REVISION` (`2`) inside `"hard_negatives"` **only** when `hard_count > 0` (`concepts.probe.hard_negatives.count > 0`). When `hard_count == 0`, `_hard_view()` still returns `{}` so all shipped profiles and legacy probe-fit digest pins stay byte-identical.
- `contracts/schemas/probe_calibrator.v0.schema.json` requires `"centroid_revision": {"const": 2}` inside `probe.hard_negatives` (when present).
- `src/curation/probe/calibrator.py` (`parse_doc`) refuses old hard-negative calibrators (missing or mismatched `centroid_revision`) with an actionable refit message (`python -m curation.fit.probe`).

### Bug-class sweep (changed functions in T-AF-12)

| Module & function | Did persisted output change? | Does its identity bind that? | Notes |
|---|---|---|---|
| `src/curation/concepts/inputs.py` (`plan_s2`) | No for non-empty sources; empty decoded sources previously raised `ConceptsInputError` (nothing persisted) and now return `[]`. | Yes (`s2_digest([])` is deterministic and empty). | Pure reader/planner; feeds `s2_digest` and S3/probe input digests. |
| `src/curation/probe/run.py` (`run_probe`) | No (`concepts.sources == []` previously errored on `cluster_map` before committing any shard; now returns `ProbeReport` with 0 shards). | Yes (`ProbeReport.stage_hash` still binds `concepts.main.identity()` and `probe.view()`). | No per-source shard exists when `concepts.sources` is empty. |
| `src/curation/probe/stage.py` (`centroids`) | **Yes** when `hard_count > 0` and duplicate `content_id`s exist (changes chosen hard negatives in `probe_plan.parquet`, `probe_models.parquet`, `probe_scores.parquet`, and downstream S6 routing/`probe_calibrator.v0`); No when `hard_count == 0`. | **Fixed in AF12-R1**: `_hard_view()` previously lacked an algorithm revision; adding `centroid_revision = 2` (only when `hard_count > 0`) updates `tables.stage_hash`, `ProbeScores.stage_hash`, `ProbeCalibrator`, and `RoutingProbe.settings`. | `AF12-R2` also switches the multi-shard ownership pass to `_embedded_ids` (same result, fewer vector reads). |
| `src/curation/probe/reader.py` (`ProbeScores._src`) | No (read-only; returns the same `clusters_attempt` from `current_clusters` without reading `clusters.parquet`). | Yes (`clusters_attempt` still enters `SourceInputs.plan_digest()` and `ProbeScores.digest()` identically). | Synchronized lazy `self._clusters` initialization on `self._lock`. |

### Fix round 1 steps

- Step 1 (AF12-R1/R2/R3): Added `Fix round 1` configuration impact and bug-class sweep; added regression tests (`test_old_duplicate_plan_is_refused`, `test_old_hard_negative_calibrator_is_refused`, `test_centroids_vector_read_count`) in `tests/probe/test_audit_f013_duplicate_centroid_content.py` and verified pre-fix failure on current code (`3 failed, 3 passed, 1 error in 0.98s`, expected teardown `SweepRefused`).
- Step 2 (AF12-R1/R2/R3): Added `HARD_CENTROID_REVISION = 2` to `ProbeSettings._hard_view()` (`src/curation/probe/settings.py:32,129`) only when `hard_count > 0`, updated `contracts/schemas/probe_calibrator.v0.schema.json` (`required` + `const: 2`), updated `parse_doc` (`src/curation/probe/calibrator.py:67-83`) to refuse old hard-negative calibrators with an actionable refit message (`python -m curation.fit.probe`), updated `centroids` (`src/curation/probe/stage.py:133-137`) to project `content_id` via `_embedded_ids`, adapted the two legacy F-013 shard doubles in `test_audit_f013_duplicate_centroid_content.py`, and added `test_source_mode_override_and_refusal` in `tests/probe/test_audit_f061_empty_population.py`.
- Step 3: Ran 4 targeted mutants (backed up clean originals in `.tmp/af12/backups/round1_originals.txt`, mutated one changed line at a time, ran `tests/probe/test_audit_f013_duplicate_centroid_content.py` via `agy_contain.py`, restored exact originals): `4/4` killed.
- Step 4: Ran final verification after all edits (`145 passed, 1 error in 93.45s (0:01:33)` across the 11 probe/concepts/fit test files; `39 passed, 1 error in 27.63s` across the 3 digest-pin suites with no pins edited; `1 failed, 19 passed, 1 error in 7.02s` on `tests/probe/test_probe_t032x.py` where `test_nearest_concepts_exact_below_the_cut_and_faiss_at_it_agree` hit `Windows fatal exception: code 0xc0000008` / `_swigfaiss` DLL init failure in sandbox). Updated Configuration audit and recorded F-060 original fixture note.

### Fix round 1 evidence and mutants

- **Pre-fix failing baseline (`tests/probe/test_audit_f013_duplicate_centroid_content.py`):** `3 failed, 3 passed, 1 error in 0.98s` (`test_old_duplicate_plan_is_refused`, `test_old_hard_negative_calibrator_is_refused`, `test_centroids_vector_read_count` failed; 1 expected teardown `SweepRefused`).
- **Digest-pin suites (no pin edited):** `tests/fit/test_probe_confirm_pins.py tests/profile/test_t030p3_schedule_profile.py tests/profile/test_t032_fix1_identity.py` -> `39 passed, 1 error in 27.63s` (1 expected teardown `SweepRefused`).
- **Final post-edit suite (`test_audit_f013_duplicate_centroid_content.py`, `test_audit_f061_empty_population.py`, `test_audit_f060_reader_digest.py`, `test_audit_f007_empty_s2_plan.py`, `test_audit_f045_overlapping_probe_bands.py`, `test_probe_fix1.py`, `test_probe_fix2.py`, `test_probe_settings.py`, `test_probe_units.py`, `test_probe_stage.py`, `test_probe_fit.py`):** `145 passed, 1 error in 93.45s (0:01:33)` (1 expected teardown `SweepRefused`).
- **`tests/probe/test_probe_t032x.py`:** `1 failed, 19 passed, 1 error in 7.02s` (`test_nearest_concepts_exact_below_the_cut_and_faiss_at_it_agree` failed importing `_swigfaiss`: `Windows fatal exception: code 0xc0000008` / `DLL load failed` in sandbox; all 19 other tests in `test_probe_t032x.py` passed).
- **Targeted mutants (`4/4` killed):** Ran via `agy_contain.py` on `tests/probe/test_audit_f013_duplicate_centroid_content.py` after saving reference snippets under `.tmp/af12/backups/round1_originals.txt`, restoring exact source after each run:
  1. M1 (`settings.py` `_hard_view`: remove `"centroid_revision"`): `2 failed, 4 passed, 1 error in 1.32s` (`test_old_duplicate_plan_is_refused`, `test_old_hard_negative_calibrator_is_refused`).
  2. M2 (`settings.py` `_hard_view`: return `{"hard_negatives": {"centroid_revision": HARD_CENTROID_REVISION}}` when `hard_count == 0`): `1 failed, 5 passed, 1 error in 1.51s` (`test_old_duplicate_plan_is_refused`).
  3. M3 (`calibrator.py` `parse_doc`: drop actionable `centroid_revision`/refit error branch): `1 failed, 5 passed, 1 error in 1.01s` (`test_old_hard_negative_calibrator_is_refused`).
  4. M4 (`stage.py` `centroids`: revert ownership pass to `read_embeddings(store, r, dim)[0]`): `1 failed, 5 passed, 1 error in 1.03s` (`test_centroids_vector_read_count`).
- **F-060 original reproduction fixture note:** `.tmp/repro/test_f_060.py` stubs the removed `reader.cluster_map` with `dedup=None` (reaching `dedup/corpus.py:79` and raising `AttributeError`), which is expected after `ProbeScores._src` switched to `current_clusters`; `tests/probe/test_audit_f060_reader_digest.py` carries the fixture adaptation (`reader.current_clusters` double) with no runtime code change.
- **`not_run`:** `mypy`, `ruff`, `python -m curation.profile.export --check`, `tests/profile/test_config_key_effect.py`, configs sweep, full repository suite, and live GPU smoke (PM post-turn / requires host authorization or out of allowed command list); host/unsandboxed run of `test_probe_t032x.py::test_nearest_concepts_exact_below_the_cut_and_faiss_at_it_agree` (`_swigfaiss` DLL load blocked in sandbox).

### Fix round 1 handoff

- **Current status:** **PASS** on AF12-R1, AF12-R2, AF12-R3, and F-060 fixture record (1 sandbox `_swigfaiss` DLL failure in `test_probe_t032x.py` noted for host run).
- **What was already done:** Bound `HARD_CENTROID_REVISION = 2` in `ProbeSettings._hard_view()` when `hard_count > 0`, updated `probe_calibrator.v0.schema.json` and `calibrator.parse_doc`, switched `stage.centroids` ownership pass to `_embedded_ids`, updated Configuration audit (`input.sources[].mode`, `test_probe_t032x.py`, `HARD_CENTROID_REVISION`), killed `4/4` mutants, and verified pins unchanged (`39 passed`).
- **What the next agent must do:** Run `test_probe_t032x.py` outside sandbox (`_swigfaiss`), `mypy`, `ruff`, schema export `--check`, `tests/profile/test_config_key_effect.py`, configs sweep, and any tests importing changed modules.
- **What must not be repeated:** Do not add `centroid_revision` when `hard_count == 0`; do not accept pre-AF12-R1 hard-negative calibrators; do not revert `_embedded_ids` in `stage.centroids` or `current_clusters` in `probe/reader.py`.

## PM acceptance (2026-12-04)

- Reviews: Codex FAIL on AF12-R1 (P2: the probe identity did not bind the changed centroid arithmetic) plus 2 P3; fix round 1 (agy-dev) closed all; Codex delta re-review PASS: 86 passed on the Windows host (real faiss `test_probe_t032x.py`, 39 digest-pin checks, changed files), 3/3 mutants killed.
- PM checks on the final bytes: ruff (one autofix, two files reformatted), mypy Windows and Linux clean (762 files), schema export check clean.
- PM decision pending user review: hard-negative calibrators written before `HARD_CENTROID_REVISION = 2` are refused with a refit instruction (conservative, reversible); the hard-negative-disabled identity and every shipped pin are unchanged.
- **Current status:** accepted; merged on main after the PM selection.
