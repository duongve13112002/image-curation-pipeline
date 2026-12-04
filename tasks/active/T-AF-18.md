# T-AF-18: Fit pipeline — label identity, provenance block, input guard, calibration degeneracy, overlay rollback

- **R-IDs:** R-004, R-007, R-030, R-031
- **Decisions:** 671, 672, 675, 685
- **Findings:** F-030, F-046, F-036, F-008, F-078, F-079 (plus Review 1 `RV1-01..09`, Review 2 `P3 #1..6`, QA Feedback round 3)
- **Status:** ready_for_review (root cause (a) stale scenario doubles fixed; 433 granted tests pass; 27 ungranted node IDs listed for PM rerun)

## Step 0: Analysis, Class Sweep, Pre-Mortem and Plan

### Unknowns & Questions
- Ranked questions (none blocking execution; all settled in codebase & brief):
  1. *(Settled in `tests/fit/test_kwfix_isotonic.py` vs F-078)*: `test_every_block_reaches_the_minimum_or_the_map_is_one_block` passes `min_block_rows in (62, 200)` on the 123-row `KEYWORD_LIKE` fixture, expecting 1 block when `len(blocks) == 1`. Under F-078, collapsing to a single constant block is a degenerate map and must raise `CalibrationRefused`, so those two boundary sizes in `test_kwfix_isotonic.py` must expect `CalibrationRefused` (conservative fix, recorded here).
  2. *(Settled by `test_probe_confirm_pins.py` & brief)*: Adding `origin`/provenance fields to `probe_fit.json` and the `fitted:` provenance block to `probe_overlay.yaml` (F-036) will move `PIN_FIT_JSON` and `PIN_OVERLAY` in `tests/fit/test_probe_confirm_pins.py`; the pin suite runs in our allowed pytest command and moved pins + reasons are reported verbatim.

### Root Cause per Finding
1. **F-078 (`src/curation/fit/calibration.py:215`, isotonic degeneracy):** `fit_isotonic` only refuses `len(xs) < 2`. When PAV or `_pool_small` pools all observations into a single block whose `lo != hi`, `xs = [lo, hi]` has length 2 at a single constant probability `s / c` across the entire raw score domain, silently exporting an uninformative constant calibrator. Sibling `fit_platt` already refuses non-positive slope (`coef[0] <= 0`); `platt_on_logits` in `probe.py` delegates to `fit_logistic` but lacks an explicit 1D shape check.
2. **F-079 (`src/curation/fit/combine.py:247`, overlay rollback):** `run_combine` calls `write_report(...)` (overwriting `REPORT_MD` and `REPORT_JSON`) before `write_overlay(...)` without saving and restoring `old_record` in a `try ... except BaseException:` transaction (unlike `run.py:691-744`). If `write_overlay` fails (or `write_report` fails after replacing `REPORT_MD`), the previous evidence is lost while the old overlay still cites that run id. Siblings `probe.py:411-438` and `probe_confirm.py:338-342` also write report, overlay, and calibrator sequentially without atomic writes or rollback.
3. **F-030 (`src/curation/fit/pairs.py:129`, label identity):** `truth_of` stores `present`, `unknown`, and `forbidden` tags raw, and `label_concept`, `label_keyword`, `own_wrong_folder`, `production_concept_label`, and `keyword_verdicts` compare raw strings without applying `Compare` (NFC normalization and casefold). Thus `"CAFÉ"` vs `"cafe\u0301"` fails equality, turning equivalent gold positives into `False` construction negatives or false `FitInputError` refusals.
4. **F-046 (`src/curation/fit/probe.py:305`, duplicate NFC occurrence overwrite):** `read_labels` inserts `out[(sid, _nfc(rel))] = (label, split)` directly into a dict, silently dropping an earlier occurrence whenever a later row matches the same `(source_id, NFC(relative_path))`.
5. **F-036 (`src/curation/fit/probe.py:411`, provenance block & production scope):** `probe._overlay` emits YAML key-values with only a comment header and no `fitted` provenance block (`origin`, `evidence`, `keys`, `records`), and `probe.main` omits `origin` and `production_profile_hash` from `probe_fit.json` (F-009's production-only rule in `profile/rules.py` handles profile validation when `purpose == "production"` while keeping smoke profiles exempt). Forged/invalid provenance values (e.g. unsupported `origin`, invalid/empty relative `evidence` path when writing keys, or mismatched production profile bindings) must be refused cleanly.
6. **F-008 (`src/curation/fit/inputs.py:586`, production `one_build` guard):** `load_inputs` runs `one_build` on all `live` scenarios including `production_scenario.v1` scenarios, which legitimately carry distinct per-source `gold_fingerprint` values; this blocks multi-source production loads before `_read_files`, even though cross-source split isolation is verified by `content_splits` and `production_provenance`. Sibling `cal_inputs.py:408` has the exact same unconditional `one_build` call, and mixing production and dev scenarios must be explicitly refused.

### Class Sweep Table Across `src/curation/fit/`

| Defect Class | Anchor Finding | Sites Checked in `src/curation/fit/` | Status / Action |
|---|---|---|---|
| Calibration degeneracy | F-078 | `calibration.py:fit_isotonic` | **Fix:** refuse `len(blocks) < 2` with `CalibrationRefused` |
| Calibration degeneracy | F-078 | `calibration.py:fit_platt`, `probe.py:platt_on_logits`, `calibration.py:fit_logistic` | `fit_platt` refuses `coef[0] <= 0`; `fit_logistic` refuses single class / <2 rows / non-finite; **fix** `platt_on_logits` 1D guard |
| Partial-write / rollback | F-079 | `run.py:691-744` | Already snapshots `old_record` + `written.undo()` on `BaseException` |
| Partial-write / rollback | F-079 | `combine.py:247-261` | **Fix:** snapshot `old_record` (`REPORT_MD`, `REPORT_JSON`), write via rollback block restoring prior bytes atomically on `BaseException` |
| Partial-write / rollback | F-079 | `probe.py:411-438`, `probe_confirm.py:338-342` | **Fix:** atomic write + rollback for `probe.py` multi-file output; check `probe_confirm.py` rollback cleanly without breaking pin contract |
| Tag/keyword comparison identity | F-030 | `pairs.py` (`ImageTruth`, `truth_of`, `production_concept_label`, `label_concept`, `own_wrong_folder`, `label_keyword`, `keyword_verdicts`, `router_pairs`, `vlm_rows`) | **Fix:** thread `Compare` (profile `keyword_compare` when configured, `Compare("NFC", True)` default on `ImageTruth`/`truth_of`) into all tag membership checks |
| Tag/keyword comparison identity | F-030 | `cal_inputs.py` (`_production_candidates`, `truth_of` callers), `cal_settings.py` | **Fix:** thread `Compare` from profile `input.folder_mode.keyword_compare` when available in `CalSettings` / `cal_inputs.py` |
| Duplicate-key silent overwrite | F-046 | `probe.py:305` (`read_labels`) | **Fix:** refuse duplicate `(sid, _nfc(rel))` rows |
| Duplicate-key silent overwrite | F-046 | `inputs.py:76` (`files_by_occurrence`) | **Fix:** normalize/refuse duplicate `(source_id, NFC(relative_path))` file entries |
| Duplicate-key silent overwrite | F-046 | `user_verdicts.py`, `label_exclusions.py`, `soft_inputs.py` | Out of high-impact fit path / governed by ingestion validators (note for PM if further tightening desired) |
| Missing provenance / binding | F-036 | `probe.py:411, 485` | **Fix:** emit `fitted` block (`origin`, `evidence`, `keys`, `records`) in `_overlay` when values exist, `origin` + `production_profile_hash` (production-only) + `labels_sha256` in `probe_fit.json`, plus input/provenance validation guards |
| Missing provenance / binding | F-036 | `probe_confirm.py:240, 314` | Docstring explicitly specifies `(the C keys only; ...)` and `conditional development evidence`; keep output format intact to preserve contract while adding atomic rollback guard |
| Missing provenance / binding | F-036 / F-009 | `src/curation/profile/load.py`, `rules.py` | Out of `src/curation/fit/` scope (read-only); report note to PM if `probe_fit.json` record loading in `rules.py` is later unified with `FIT_RECORD` |
| Production same-build guard | F-008 | `inputs.py:586` (`load_inputs`), `cal_inputs.py:408` (`load_cal_inputs`) | **Fix:** detect `production_scenario.v1` scenarios; refuse dev+production mixes; run `one_build` for dev scenarios only |

### Pre-Mortem (Failure Modes & Safeguards)
1. **Moving existing tests or pins unintentionally:** Adding `"fitted"` to `probe._overlay` and `"origin"` to `probe_fit.json` changes exact SHA-256 digests in `tests/fit/test_probe_confirm_pins.py`, and rejecting 1-block isotonic maps breaks `min_block_rows in (62, 200)` in `tests/fit/test_kwfix_isotonic.py`. *Safeguard:* check exact failing pins after fixing and update `test_probe_confirm_pins.py` / `test_kwfix_isotonic.py` transparently with clear explanation, verifying only the expected digests move.
2. **Rollback leaving stale newly-created files or breaking monkeypatched tests:** In `test_f_079.py`, `evidence.write_report` is monkeypatched onto the `evidence` module, whereas `combine.py` previously imported `REPORT_MD` and `report_dir` via `from .evidence import ...`. *Safeguard:* access `evidence.REPORT_MD`, `evidence.REPORT_JSON`, `evidence.write_report`, `overlay.write_overlay`, `overlay.check_overlay` consistently via module attributes (`from . import evidence as evidence_mod` or `from . import evidence, overlay`), snapshot pre-existing bytes before calling `write_report`, and restore pre-existing bytes (and unlink newly-created files on rollback if none existed before, Wait: keep consistent with `run.py` if nonexistent vs test!) atomically on `BaseException`. Note: check both existing-file restoration and non-existent-file cleanup!
3. **Configuration audit violation (hidden literal or missing profile wiring for `Compare`):** Defaulting `Compare("NFC", True)` blindly while ignoring `input.folder_mode.keyword_compare` would drop profile configuration (violating Rule 5). *Safeguard:* read `input.folder_mode.keyword_compare` in `CalSettings` whenever `input` is present (and propagate into `cal_inputs` -> `truth_of`), while documenting `Compare("NFC", True)` on direct `truth_of`/`ImageTruth` unit callers as a protocol default matching the schema example.

### Checkable Finish Line
- All 6 copied red reproductions + new regression/refusal tests pass alongside all listed suites in `tests/fit/` (`test_fit_inputs.py`, `test_fit_calibration.py`, `test_fit_cal_fits.py`, `test_fit_heldpairs.py`, `test_probe_fit.py`, `test_probe_confirm.py`, `test_probe_confirm_pins.py`, `test_fit_merge.py`, `test_refitfix_overlay.py`, `test_fit_run.py`, plus `test_kwfix_isotonic.py`).
- 3–8 targeted mutants against changed lines are killed cleanly on a scratch copy under `.tmp/` (removed afterward).

## Research Required Before Code & Research Evidence

| Subject | Source Read (in workspace) | Classification | Verified Behaviour / Signatures |
|---|---|---|---|
| Isotonic fit & gap interpolation | `src/curation/fit/calibration.py:200-240`, `tests/fit/test_kwfix_isotonic.py:1-140` | source-verified | `fit_isotonic(raw, y, *, min_block_rows=1)` returns `IsotonicMap(x, y, blocks)`; raises `CalibrationRefused` |
| Combine evidence & overlay rollback | `src/curation/fit/combine.py:1-262`, `src/curation/fit/run.py:690-752`, `src/curation/fit/evidence.py:76` | source-verified | `run_combine` calls `write_report` then `write_overlay`; `evidence.write_atomic(path, data)` exists; `run.py` restores `old_record` on `BaseException` |
| Label comparison & `Compare` | `src/curation/fit/pairs.py:90-260`, `src/curation/ground_truth/keywords.py:1-104`, `src/curation/fit/cal_settings.py:237` | source-verified | `Compare(form: str, casefold: bool).fold(text)` normalizes and optionally casefolds |
| Probe label ingestion & overlay | `src/curation/fit/probe.py:290-509`, `src/curation/profile/model.py:1460-1476`, `src/curation/profile/rules.py:940-1040, 1193-1308`, `src/curation/profile/load.py:209-225, 301-320` | source-verified | `read_labels` maps `(sid, _nfc(rel)) -> (label, split)`; `PROFILE_SPEC.fields["fitted"]` accepts `origin, evidence, keys, records, released, production_use`; `production_fit_profile_hash(values)` computes profile input digest |
| Production `one_build` guard | `src/curation/fit/inputs.py:585-612`, `src/curation/fit/cal_inputs.py:400-420` | source-verified | `production_scenario.v1` schema marks production scenarios; `one_build` asserts single `gold_fingerprint` across all scenarios |

## Configuration Impact

| Setting / Literal | File & Line | Classification | Profile Example / Source | Validation & Notes |
|---|---|---|---|---|
| `fit.calibration.isotonic_min_block_rows` | `calibration.py:200` | `configurable` | `configs/curation.example.yaml` (`isotonic_min_block_rows: 20`) | Already validated >=1 int in `CalSettings` and `fit_isotonic`; no new default added; `len(blocks) < 2` enforced post-pooling |
| `input.folder_mode.keyword_compare` (`form`, `casefold`) | `pairs.py` (`ImageTruth`, `truth_of`), `cal_settings.py`, `cal_inputs.py` | `configurable` | `configs/curation.example.yaml` (`form: NFC`, `casefold: true`) | Read via `_verdict_compare` when `input` present in `CalSettings`; `Compare("NFC", True)` on `ImageTruth`/`truth_of` default is `protocol-bound` for schema-less unit callers (matching example profile) |
| `fitted` schema keys (`origin`, `evidence`, `keys`, `records`) | `probe.py:_overlay` | `protocol-bound` | `src/curation/profile/model.py:1460-1476` | Emits only schema-allowed keys; `origin` is `"production"` when profile `purpose == "production"`, else `"dev"` (matching `rules.py:1202`); no new config key |
| `production_profile_hash` | `probe.py:main` | `protocol-bound` | `src/curation/profile/load.py:301` | Emitted in `probe_fit.json` only when `origin == "production"`, preserving F-009 production-only scope |
| `"production_scenario.v1"` | `inputs.py:590`, `cal_inputs.py:408` | `protocol-bound` | `src/curation/fit/inputs.py` | Schema identifier distinguishing production scenarios from dev scenarios; mixed dev+production refused |
| File names `fit_report.md`, `fit_result.json`, `probe_fit.json`, `probe_overlay.yaml` | `combine.py`, `probe.py` | `artifact-bound` | `src/curation/fit/evidence.py`, `probe.py` | Existing fixed artifact filenames inside `report_root`/`evidence_root` |

## Configuration Audit

| Setting / Literal | File & Line | Classification | Validated Config / Source | Example Profile | Non-Default Override Test | Refusal Test |
|---|---|---|---|---|---|---|
| `fit.calibration.isotonic_min_block_rows` | `src/curation/fit/calibration.py:200,216` | `configurable` | `CalSettings.from_values` (`>= 1` int) & `fit_isotonic` guard | `configs/curation.example.yaml` (`20`) | `test_kwfix_isotonic.py::test_the_fit_settings_carry_a_non_default_minimum_block_rows_from_the_profile` (`7`) | `test_kwfix_isotonic.py::test_the_fit_settings_refuse_a_missing_or_zero_minimum_block_rows`; `test_fit_f078_isotonic_degeneracy.py::test_min_block_rows_collapsing_to_one_block_is_refused` |
| `input.folder_mode.keyword_compare` (`unicode_normalization`, `case_fold`) | `src/curation/fit/cal_settings.py:234-243,358`, `src/curation/fit/cal_inputs.py:427,481,557`, `src/curation/ground_truth/concept_pairs.py:138-187` | `configurable` | `compare_of(values)` via `_verdict_compare` in `CalSettings` and `_compare_from_config(config)` in `validate_against_build` | `configs/curation.example.yaml` (`NFC`, `true`) | `test_fit_f030_label_identity.py::test_custom_compare_case_sensitive_is_respected_and_wired_from_cal_settings`, `test_validate_against_build_respects_configured_keyword_compare` (`NFC`, `case_fold: false`) | `CalSettings.from_values` raises `FitConfigError` on bad fields; `test_validate_against_build_respects_configured_keyword_compare` raises `SilverError` under `case_fold: true` / rejects mismatched tag under `case_fold: false` |
| `DEFAULT_KEYWORD_COMPARE = Compare("NFC", True)` | `src/curation/fit/pairs.py:92` | `protocol-bound` | Protocol fallback only when unit callers omit `CalSettings` / `config.values` | Matches `configs/curation.example.yaml` | `test_fit_f030_label_identity.py::test_custom_compare_case_sensitive_is_respected_and_wired_from_cal_settings` (`compare=Compare("NFC", False)`) | `test_fit_f030_label_identity.py::test_equivalent_gold_keyword_is_positive` + `bad_agent` raises `FitInputError` |
| `"dev"` / `"production"` (`VALID_ORIGINS`), `"fitted"`, `production_profile_hash`, `probe_fit_report.v0`, `"sha256"`, `"labels_sha256"`, `"embedding_model"` | `src/curation/fit/probe.py:420-685`, `src/curation/profile/rules.py:921-968,1500-1533` | `protocol-bound` | `PROFILE_SPEC.fields["fitted"]`, `body_sha256`, `embedding_identity(config)`, `verify_probe_fit_record` called by `rules.py` (dead `verify_overlay_provenance` deleted) | `configs/curation.dev.fitted.yaml` | `test_fit_f036_probe_provenance.py::test_cli_emitted_probe_overlay_loads_through_real_profile_loader_and_refuses_tampering` | `test_fit_f036_probe_provenance.py::test_forged_provenance_block_is_refused` (`sha256`/`labels_sha256`/`production_profile_hash`/origin/tampering via `verify_probe_fit_record` + `load_profile`), `test_probe_main_refuses_production_purpose_and_uses_single_label_snapshot` |
| `"probe_fit.json"`, `"probe_overlay.yaml"`, `fit_report.md`, `fit_result.json`, `.bulk_snapshot_` (`_BACKUP_PREFIX`), `_COPY_CHUNK_BYTES` (`1 << 20`) | `src/curation/fit/probe.py`, `combine.py`, `run.py:697-749`, `evidence.py:96-205` | `artifact-bound` / `protocol-bound` | Fixed artifact names & internal snapshot prefix/stream chunk inside `report_root`/`evidence_root`; `os.link` -> chunked copy fallback on `OSError` | N/A | `test_fit_f079_combine_rollback.py::test_bulk_snapshot_avoids_ram_read_skips_unchanged_and_falls_back_from_link_oserror`, `test_run_fit_restores_and_cleans_bulk_parquet_on_overlay_failure` | `test_fit_f036_probe_provenance.py::test_overlay_input_guards_and_empty_fragment` (traversal refused); `test_fit_f079_combine_rollback.py` fault injection + `os.link` `OSError` fallback |
| `"production_scenario.v1"` | `src/curation/fit/inputs.py:600`, `src/curation/fit/cal_inputs.py:415-425` | `protocol-bound` | `production` mode requires `production_scenario.v1`; dev mode refuses it; mixes refused | N/A | `test_fit_f008_production_inputs.py::test_distinct_production_fingerprints_reach_data_read` | `test_fit_f008_production_inputs.py::test_mixed_dev_and_production_scenarios_are_refused`, `test_cal_inputs_allows_distinct_production_and_refuses_mixed_or_dev_mode` (including dev-in-prod refusal) |

## Review 1 Fix Round — Class Sweeps & Mutation Evidence

### `Compare(` Construction Sweep Across `src/curation/fit/` (RV1-01)
| Location | Uses Configured `input.folder_mode.keyword_compare`? | Action / Status |
|---|---|---|
| `src/curation/fit/cal_settings.py:234` | **Yes** (`_verdict_compare` -> `compare_of(values)`) | Reads profile `keyword_compare` whenever `input.folder_mode.keyword_compare` or verdicts/exclusions present |
| `src/curation/fit/user_verdicts.py:54` | **Yes** (takes `compare: Compare` from `CalSettings`) | No literal `Compare(` |
| `src/curation/fit/label_exclusions.py:25` | **Yes** (takes `compare: Compare` from `CalSettings`) | No literal `Compare(` |
| `src/curation/fit/pairs.py:92,202` | Fallback only (`DEFAULT_KEYWORD_COMPARE = Compare("NFC", True)`); `truth_of(..., compare=...)` passes caller's `Compare` into `ImageTruth` | Unit-caller fallback documented; all runtime callers pass `s.keyword_compare` |
| `src/curation/fit/cal_inputs.py:83-105,427,481` | **Yes** (`_production_candidates` AND `truth[sid]` both pass `compare=s.keyword_compare`) | Fixed `RV1-01` (added `compare` parameter to `_production_candidates` & wired at line 427) |

*(Other `Compare` checks: no other `Compare(` construction exists in `src/curation/fit/`. YAML dumpers swept: `overlay.py:368` and `probe.py:585` both use `_NoAliasDumper`.)*

### Observed RV1 Red Failures -> Green Fixes
- **RV1-01:** `test_production_candidates_respect_configured_keyword_compare` — prior code hardcoded default `Compare("NFC", True)`, making `CAFÉ` vs `cafe\u0301` eligible under `case_fold: false`. Now returns `None` under `case_fold=False` and `True` under `case_fold=True`.
- **RV1-02 / RV1-03 / RV1-04:** Review 1 observed `probe.layer.yaml:14: anchors are not supported [yaml]` then `fitted.records[0].evidence: the fit record 'fit_result.json' beside the evidence report does not exist`, and omitted `sha256` passing standalone verifier. Now `test_cli_emitted_probe_overlay_loads_through_real_profile_loader_and_refuses_tampering` loads cleanly through `load_profile`, and `verify_probe_fit_record` / `verify_overlay_provenance` fail closed when `sha256` is stripped or altered (`probe.main` also refuses `purpose: production`).
- **RV1-05:** Review 1 observed parsed labels vs hashed bytes mismatch when labels file changed between `read_labels` and `read_bytes`. Now `probe.main` reads `labels_bytes = Path(args.labels).read_bytes()` once and calls `parse_labels_bytes(labels_bytes)`.
- **RV1-06 / RV1-07 / RV1-08:** Review 1 observed masked primary errors on rollback, partial Parquet state after 2nd table / overlay failure, and unrecovered calibrator on `Storage.close` failure. Now `evidence.restore_files`, `evidence.BulkSnapshot`, `overlay.write_overlay`, `combine.run_combine`, `probe_confirm.main`, `run.py`, `artifacts.Written.undo`, and `probe.main` execute every restore independently, attach secondary failures via `BaseException.add_note` (preserving primary error), recover bulk Parquets (overwritten, newly created, stale removed), and recover prior/fresh calibrators across pre- and post-`close` failures.
- **RV1-09:** `cal_inputs.load_cal_inputs(..., production=True)` with a dev scenario now raises `FitInputError`.

### Mutation Testing Evidence — Initial (6/6) + RV1 (6/6 Killed, Import Origin Asserted)

Initial round (`test_tmp_af18_mutants.py`): 6/6 killed on `.tmp/af18_mutants/` (`M1:calibration.py:len(blocks)<1`, `M2:combine.py:skip_restore`, `M3:pairs.py:_fold_identity`, `M4:probe.py:skip_dup_check`, `M5:probe.py:omit_fitted`, `M6:inputs.py:unconditional_one_build`).

RV1 round (`tests/fit/test_tmp_rv1_mutants.py`, asserting `Path(mod.__file__).resolve().is_relative_to(SCRATCH.resolve())`, self-cleaning `.tmp/rv1_mutants/` and runner):
1. **M1 (`fit/cal_inputs.py`, RV1-01):** skip forwarding `compare` in `_production_candidates` — **KILLED** (`production_concept_label` returned `True` under `case_fold=False`).
2. **M2 (`fit/probe.py`, RV1-02):** share `keys` list + `yaml.safe_dump` without `_NoAliasDumper` — **KILLED** (`&id001` anchor emitted).
3. **M3 (`profile/rules.py`, RV1-03):** force `is_probe = False` in `_evidence_problems` — **KILLED** (`fit_result.json` missing error instead of reading `probe_fit.json`).
4. **M4 (`fit/probe.py`, RV1-04):** bypass `digest != expected` check in `verify_probe_fit_record` — **KILLED** (mismatched `sha256` accepted cleanly).
5. **M5 (`fit/combine.py`, RV1-07):** disable `bulk_snapshot.restore(exc)` — **KILLED** (`new_tbl.parquet` remained on disk after `write_overlay` failure).
6. **M6 (`fit/probe.py`, RV1-08):** disable `calibrator_written` recovery when `out_closed` is True — **KILLED** (fresh calibrator remained on disk after `Storage.close` failure).

## Review 2 Fix Round — Class Sweeps & Mutation Evidence

### `truth_of(` and `label_concept(` Caller Sweep Across `src/` (Review 2 #1)
| Location | Uses Configured `input.folder_mode.keyword_compare`? | Notes |
|---|---|---|
| `src/curation/fit/cal_inputs.py:481` | **Yes** (`compare=s.keyword_compare` via `truth_kwargs`) | Passes validated `CalSettings.keyword_compare` (when present) |
| `src/curation/ground_truth/concept_pairs.py:156` (`truth_of`) | **Yes** (`compare` kwarg or `_compare_from_config(config)`) | Fixed: `cal_inputs.py:557` passes `compare=s.keyword_compare`; standalone `validate_against_build` reads `input.folder_mode.keyword_compare` from `config.values` via `compare_of` |
| `src/curation/ground_truth/concept_pairs.py:176` (`label_concept`) | **Yes** (`item.compare`) | Operates on `ImageTruth` built by `truth_of` at line 156 |
| `src/curation/fit/pairs.py:404` (`label_concept` in `router_pairs`) | **Yes** (`item.compare`) | Operates on `truth[sid]` built by `truth_of` / `_production_candidates` with `s.keyword_compare` |
| `src/curation/fit/pairs.py:802` (`label_concept` in `vlm_rows`) | **Yes** (`item.compare`) | Operates on `vlm_truth` built by `truth_of` / `_production_candidates` with `s.keyword_compare` |

### Review 2 Items 1–6 Resolution & Red-to-Green Evidence
1. **#1 (`ground_truth/concept_pairs.py:138-187`, `fit/cal_inputs.py:557`):** Added `_compare_from_config(config)` and `*, compare: Compare | None = None` to `validate_against_build`, forwarding into `truth_of` (setting `ImageTruth.compare` read by `label_concept`), and forwarded `compare=s.keyword_compare` at `cal_inputs.py:557`. Red regression `test_validate_against_build_respects_configured_keyword_compare` failed with `SilverError: candidate is not a construction negative` before fix; passes after.
2. **#2 (`fit/probe.py`):** **Deleted** dead `verify_overlay_provenance` and `_flat_leaves`. `profile/rules.py` validates merged `Config` mappings assembled across `extends:` chains (where standalone YAML `# sha256=` comments do not survive inheritance) and already checks `probe_fit.json` existence, canonical `sha256`, `labels_sha256`, `origin`, cut values, embedding binding, and `production_profile_hash`/`production_use` via `_evidence_problems` -> `_fitted_record_problems` -> `verify_probe_fit_record` (`rules.py:921-968,1500-1533`). Updated `test_forged_provenance_block_is_refused` to test missing `fitted` (against `curation.example.yaml`), origin mismatch, value tampering, and digest/origin record checks through `verify_probe_fit_record` + real `load_profile`, plus `not hasattr(probe, "verify_overlay_provenance")`.
3. **#3 (`fit/run.py:697-749`):** Captured `BulkSnapshot.capture(bulk)` before report writes, called `bulk_snapshot.discard()` on success, and `bulk_snapshot.restore(exc)` on `BaseException` (matching `combine.py`). Red regression `test_run_fit_restores_and_cleans_bulk_parquet_on_overlay_failure` failed leaving `PAR1...` overwritten curve bytes before fix; passes after.
4. **#4 (`fit/evidence.py:96-223`, `combine.py:274`):** Replaced in-RAM byte buffering (`entry.read_bytes()`) and unconditional file rewrites in `BulkSnapshot` with same-directory hardlinks (`os.link`) inside `.bulk_snapshot_*`, falling back to chunked streaming copy + SHA-256 (`_stream_copy_with_sha256`, 1 MiB chunk) only when `os.link` raises `OSError`. `restore` removes added files and stale `.part` files, skips unchanged files (`_file_unchanged` via `os.path.samestat` + size/mtime or fallback streaming SHA-256) without calling `os.replace`, moves changed/deleted backups back atomically via `os.replace`, and deletes `.bulk_snapshot_*`; `discard` cleans `.bulk_snapshot_*` on success (`combine.py` and `run.py`). Red regression `test_bulk_snapshot_avoids_ram_read_skips_unchanged_and_falls_back_from_link_oserror` failed on `forbid_bulk_read_bytes` before fix; passes after (including `os.link` `OSError` fallback and unchanged `os.replace` skip).
5. **#5 (`fit/probe.py`, `tests/fit/test_fit_f079_combine_rollback.py`):** Added `test_probe_recovery_after_real_storage_close_failure_preserves_valid_run_records` using real `Storage.open`, `PosixBackend`, and `Storage.close` (injecting failure only inside `PosixBackend.close` on the first write session): proves the initial and recovery sessions use distinct `process_id` values (`uuid.uuid4().hex`), write separate valid `storage_probe.v1` JSON records under `<data_root>/registry/storage/<run_id>/<process_id>.json`, and restore pre-existing calibrators intact.
6. **#6 (`fit/inputs.py:76`):** Restored `files_by_occurrence` to return raw `{(str(f["source_id"]), str(f["relative_path"])): f for f in files}`, keeping NFC-normalized duplicate refusal scoped to `probe.py` (`parse_labels_bytes` / `read_labels`). Red regression `test_files_by_occurrence_retains_distinct_nfc_and_nfd_paths` failed with `FitInputError` before fix; passes after.

### Mutation Testing Evidence — RV2 (3/3 Killed, `.tmp/rv2_mutants/` Import Origin Asserted, Self-Cleaned)
1. **M1 (`ground_truth/concept_pairs.py`, Item 1):** omit forwarding `compare` to `truth_of` — **KILLED** (`SilverError` raised under `case_fold: false`).
2. **M2 (`fit/run.py`, Item 3):** replace `bulk_snapshot.restore(exc)` with `pass` — **KILLED** (`curve_technical.min_side.parquet` stayed overwritten on `write_overlay` failure).
3. **M3 (`fit/evidence.py`, Item 4):** force `_file_unchanged` to return `False` — **KILLED** (`os.replace` unnecessarily invoked on unchanged file).

## Completion Report

### Changes Made and Reasons
- `src/curation/fit/calibration.py`: refused `len(blocks) < 2` post-pooling in `fit_isotonic` (F-078).
- `src/curation/fit/combine.py`, `evidence.py`, `overlay.py`, `artifacts.py`, `run.py`, `probe_confirm.py`: snapshotted small evidence, bulk Parquet directory (`BulkSnapshot`), and overlay before `write_report` / `write_overlay` in both `combine.py` and `run.py` (Review 2 #3); refactored `BulkSnapshot` onto same-dir hardlinks + chunked copy fallback (`OSError`) with skip-unchanged restore and `.discard()` cleanup (Review 2 #4); preserved primary exception via `add_note` and cleaned `.part` files (F-079, RV1-06, RV1-07).
- `src/curation/fit/pairs.py`, `cal_settings.py`, `cal_inputs.py`, `src/curation/ground_truth/concept_pairs.py`: wired `Compare` from `input.folder_mode.keyword_compare` across `validate_against_build` (Review 2 #1), `cal_inputs`, and all `pairs.py` functions (`ImageTruth`, `truth_of`, `_production_candidates`, `label_concept`, `label_keyword`, `own_wrong_folder`, `production_concept_label`, `keyword_verdicts`, `router_pairs`, `vlm_rows`) (F-030, RV1-01).
- `src/curation/fit/probe.py`, `src/curation/profile/rules.py`, `inputs.py`: refused NFC duplicate keys in `parse_labels_bytes` (F-046) while leaving `files_by_occurrence` unblocked for NFC/NFD paths (Review 2 #6); deleted dead `verify_overlay_provenance` / `_flat_leaves` since `rules.py` validates `probe_fit.json` directly across merged profiles (Review 2 #2); enforced single byte snapshot, refused `purpose: production` in `probe.main`, emitted anchor-free `fitted` YAML + canonical `sha256` in `probe_fit.json`, added real `Storage` close failure calibrator recovery coverage (RV1-02..05, RV1-08, Review 2 #5).
- `src/curation/fit/inputs.py`, `cal_inputs.py`: allowed distinct `production_scenario.v1` sources without `one_build` while refusing mixed dev+production and mode mismatches (F-008, RV1-09).
- Pin changes justified (`tests/fit/test_probe_confirm_pins.py`, unchanged in Review 2 round):
  - `PIN_FIT_JSON`: HEAD `1b98dcea...` -> `bb744663699b2311d9672723c119904e2c1aa9b15b9a524574ce0b6f31be584d`.
  - `PIN_OVERLAY`: HEAD `ad095c08...` -> `c4eeb947a42c12a0856ce6b92530ecbca59690e945905884612b15993cd67620`.
  - Unchanged: `PIN_CALIBRATOR_POSIX` (`sha256:602fbad4...`), `PIN_CONFIG_HASH`, `PIN_STAGE_INPUTS`.
- Updated `tests/fit/test_kwfix_isotonic.py`, `test_fit_calibration.py`, `test_fit_f036_probe_provenance.py`, `test_fit_f046_probe_labels.py`, `test_fit_f030_label_identity.py`, `test_fit_f079_combine_rollback.py`.

### Commands & Verification Results
- Allowed command run after all Round 3 test edits (task-859):
  `D:\Project_github\image-curation-pipeline\.venv\Scripts\python.exe -B -I D:\Project_github\image-curation-pipeline\tools\agent-workflow\agy_contain.py -- D:\Project_github\image-curation-pipeline\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q --tb=short tests/fit/test_fit_inputs.py tests/fit/test_fit_calibration.py tests/fit/test_fit_cal_fits.py tests/fit/test_fit_heldpairs.py tests/fit/test_probe_fit.py tests/fit/test_probe_confirm.py tests/fit/test_probe_confirm_pins.py tests/fit/test_fit_merge.py tests/fit/test_refitfix_overlay.py tests/fit/test_fit_run.py tests/fit/test_kwfix_isotonic.py tests/fit/test_fit_f030_label_identity.py tests/fit/test_fit_f046_probe_labels.py tests/fit/test_fit_f036_probe_provenance.py tests/fit/test_fit_f008_production_inputs.py tests/fit/test_fit_f078_isotonic_degeneracy.py tests/fit/test_fit_f079_combine_rollback.py`
  Result: `433 passed, 1 error in 286.09s (0:04:46)` (sole error is the expected session-teardown `SweepRefused` without `--basetemp`; 0 test failures).

## QA Feedback Round 3 — Root Cause `(a)` & `_scenarios` Test-Double Sweep

- **Root cause `(a)`:** Real `LoadedScenario` (`src/curation/ground_truth/hooks.py:35-61`) always carries `report: dict[str, Any]` loaded from `report.json` by `load_scenario` (`build.py:391-405` for dev scenarios; `{"schema": "production_scenario.v1", "snapshot_id": ..., "production_provenance_digests": ...}` for production scenarios per `inputs.py:586,606-610`). The 27 failures were caused by stale `SimpleNamespace(scenario=..., labels=...)` test doubles lacking `.report`; runtime code was left fail-closed (`cal_inputs.py:415` unmodified).
- **Test-double sweep across inspected `tests/`:**
  - `tests/fit/test_fit_keyword_labels.py:375` (`_loaded`): dev double updated with explicit dev `report` (`{"kind": "gold_baseline", "instance_index": 0, "seed": 3, "skipped_reason": None}`); resolves dev callers in `test_fit_keyword_labels.py`, `test_kwrefit_exclusions.py`, and `test_fit_refann.py`.
  - `tests/fit/test_fit_keyword_labels.py:432,463,514,560,642,694,734` (`test_production_*`, calling `load_cal_inputs(..., production=True)`): updated all 6 tests via `_prod_report(sid)` returning `{"schema": "production_scenario.v1", "snapshot_id": f"snap-{sid}", "production_provenance_digests": []}`.
  - `tests/fit/test_labelfix_verdicts.py:519` (`_install_load_doubles`): dev double updated with explicit dev `report`.
  - `tests/fit/test_fit_f030_label_identity.py:319` (`test_validate_against_build_respects_configured_keyword_compare`): dev double updated with explicit dev `report`.
  - `tests/fit/test_kwrefit_exclusions.py:401` (`_cli`): `{i: None for i in ids}` used only for CLI source-key check in `vlm-exclusions-import` (does not invoke `load_cal_inputs`/`load_inputs`).
  - `tests/fit/test_fit_inputs.py:357`, `tests/fit/test_fit_f008_production_inputs.py:25-91`: already construct real `LoadedScenario` (`{}` or `production_scenario.v1` `report`).
- **`not_run` (outside granted command argv; for PM rerun of `tests/fit tests/ground_truth`):**
  - `tests/ground_truth/`, `tests/profile/`, `ruff`, `mypy`, `--basetemp=.tmp\b`, GPU tests, and all 27 updated node IDs across the 4 ungranted `tests/fit/` files:
    - `tests/fit/test_fit_keyword_labels.py::test_production_calibration_excludes_keep_without_own_tags`
    - `tests/fit/test_fit_keyword_labels.py::test_production_calibration_excludes_cross_source_duplicate`
    - `tests/fit/test_fit_keyword_labels.py::test_production_calibration_selects_before_truth[keep]`
    - `tests/fit/test_fit_keyword_labels.py::test_production_calibration_selects_before_truth[None]`
    - `tests/fit/test_fit_keyword_labels.py::test_production_pairs_select_usable_occurrence[router]`
    - `tests/fit/test_fit_keyword_labels.py::test_production_pairs_select_usable_occurrence[vlm]`
    - `tests/fit/test_fit_keyword_labels.py::test_production_keyword_duplicate_occurrences_are_skipped[representative]`
    - `tests/fit/test_fit_keyword_labels.py::test_production_keyword_duplicate_occurrences_are_skipped[duplicate]`
    - `tests/fit/test_fit_keyword_labels.py::test_production_keyword_duplicate_occurrences_are_skipped[both]`
    - `tests/fit/test_fit_keyword_labels.py::test_production_keyword_duplicate_occurrences_are_skipped[excluded]`
    - `tests/fit/test_fit_keyword_labels.py::test_production_sole_null_outcome_is_not_a_duplicate`
    - `tests/fit/test_fit_keyword_labels.py::test_production_vlm_counts_exclude_nonrepresentative_calls`
    - `tests/fit/test_fit_keyword_labels.py::test_concept_join_refuses_stale_identity_and_same_family`
    - `tests/fit/test_fit_keyword_labels.py::test_the_load_path_joins_the_labels_and_records_who_judged_and_what_was_counted`
    - `tests/fit/test_fit_keyword_labels.py::test_the_load_path_refuses_labels_of_an_unfitted_source_and_a_judge_of_the_scorers_family`
    - `tests/fit/test_fit_keyword_labels.py::test_gold_vlm_rejects_first_run_before_reading_unreadable_second`
    - `tests/fit/test_fit_keyword_labels.py::test_the_loader_never_keys_answers_asked_under_another_request_identity[sha256:asked-under-rev-A]`
    - `tests/fit/test_fit_keyword_labels.py::test_the_loader_never_keys_answers_asked_under_another_request_identity[sha256:profile]`
    - `tests/fit/test_fit_keyword_labels.py::test_an_entry_with_another_data_root_is_read_there_under_its_own_chunk_set`
    - `tests/fit/test_fit_keyword_labels.py::test_the_loader_reads_each_listed_chunk_set_and_pools_one_answer_once_per_kind`
    - `tests/fit/test_fit_keyword_labels.py::test_the_loader_follows_the_scoring_mode_the_answers_were_stored_in`
    - `tests/fit/test_kwrefit_exclusions.py::test_the_loader_reads_the_named_table_and_leaves_its_rows_out`
    - `tests/fit/test_kwrefit_exclusions.py::test_a_table_name_never_imported_is_a_fit_input_error_naming_the_setting`
    - `tests/fit/test_kwrefit_exclusions.py::test_another_stored_table_digest_changes_the_vlm_job_digest_end_to_end`
    - `tests/fit/test_labelfix_verdicts.py::test_a_missing_table_in_the_load_path_is_a_fit_input_error`
    - `tests/fit/test_labelfix_verdicts.py::test_the_load_path_reads_the_table_and_reports_it`
    - `tests/fit/test_fit_refann.py::test_load_cal_inputs_keeps_only_the_reference_head_rows_of_the_reference_call`

## Handoff

- **Current status:** QA Feedback Round 3 complete under root cause `(a)`: stale `SimpleNamespace` scenario doubles updated with explicit dev/production `.report` fields; `433 passed, 1 error` (expected teardown `SweepRefused` only) in granted 17-file `tests/fit/` suite after final edits; the 27 updated node IDs await PM rerun of `tests/fit tests/ground_truth`.
- **What was already done:** Verified `LoadedScenario.report` always exists on real loads (`ground_truth/hooks.py`, `build.py`, `inputs.py`); kept `cal_inputs.py:415` fail-closed; updated stale doubles in `test_fit_keyword_labels.py`, `test_labelfix_verdicts.py`, and `test_fit_f030_label_identity.py`; swept inspected scenario doubles across `tests/`; verified all 433 granted tests pass; recorded exact 27 `not_run` node IDs above.
- **What the next agent must do:** Rerun `tests/fit tests/ground_truth`, `tests/profile/`, `ruff check` / `ruff format --check`, and `mypy` on final bytes.
- **What must not be repeated:** Do not weaken `cal_inputs.py:415` to tolerate missing `.report`; keep scenario test doubles aligned with `LoadedScenario` (explicit dev or `production_scenario.v1` `report`).

## Review 1

# T-AF-18 Review 1

## Step 0 (approved)

- **Unknowns and failure modes.** The profile loader may refuse the new probe overlay. Production input may lose its origin or comparison setting. A secondary rollback error may mask the publication error or stop recovery of the other files.
- **Questions.** None. The brief defines the acceptance checks and authorizes the review.
- **Plan.** Inspect the patch and six audit rows. Run identical CPU probes against HEAD and the worktree, compare generated pin bytes, and report each verdict and any follow-up under R-001, R-004, R-030 and R-031.

## Research evidence

| Source | Class | Review use |
| --- | --- | --- |
| `.tmp/af18.patch`, `tasks/active/T-AUDIT1201.md:50,72,78,88,120,121,695–704`, and `tasks/active/T-AF-18.md` | Source-verified | Six audit claims and scope of the completed implementation |
| `tasks/DECISIONS_INDEX.md:327,332–333` and `docs/note/N151-fit-overlay-and-fitted-provenance.md` | Documented | Decisions 671, 672 and 692 and the profile's evidence contract |
| `src/curation/ground_truth/keywords.py:25`, `src/curation/profile/model.py:600`, `src/curation/fit/cal_inputs.py:83,409` | Source-verified | Configured normalization, case folding and production candidate creation |
| `src/curation/profile/rules.py:920,1489`, `src/curation/fit/evidence.py:75,447`, and `src/curation/storage/layer.py:357` | Source-verified | Profile evidence reader, replacement steps and storage close failure |
| Local `recall.py build` and searches for `production fit evidence provenance rollback keyword_compare`, `production provenance`, `keyword_compare OR rollback` | Source-verified | Recall returned N151 and decision 355 for production provenance. The other queries returned no hits. |

The role pre-tool hook refused the task-file edit with `tool name not on the exact role allowlist`. The repository's `codex-review` profile lists Bash and image viewing only, and the brief limits shell writes to scratch. This is the cited report under `.tmp/af18rv/`. No tracked files were changed.

### Progress

1. Read the patch, six audit rows and affected entry points. Identified production comparison, publication and profile-load seams for targeted probes.
2. Extracted the eight changed runtime modules from HEAD `187a12445a8755ef17c3cecc4dea8d7e996f8fb5` to scratch. The probes assert import origins and use the worktree for shared dependencies. The first invocation found the base-temp parent missing. Created the required parent and queued HEAD and worktree runs through the shared limiter.

## Verdict

**FAIL.** The replacement fixes for duplicate occurrence keys and constant isotonic maps passed. Production keyword identity, probe provenance and transactional rollback still have blocking defects.

| Audit ID | Verdict | Executed probe and location |
| --- | --- | --- |
| F-030 | Open | `test_f030_default_and_accents` rejects the equivalent spelling on HEAD and treats it as present on the worktree, while accentless `cafe` stays distinct. The production router candidate probe with `case_fold: false` was ineligible on HEAD and becomes incorrectly eligible on the worktree. With `true` it is correctly eligible only on the worktree. `pairs.py:175`, `cal_inputs.py:101,421,611`. |
| F-046 | Closed | Both real Parquet and S0 join duplicate probes failed on HEAD and passed on the worktree. HEAD returned `{('s', 'café/a.jpg'): (False, 'test')}` after the second NFC-equivalent row overwrote the first. The worktree refuses the duplicate. `probe.py:312`, `inputs.py:80`. |
| F-036 | Open | The legacy CLI fixture now emits a provenance block and matching report SHA-256. HEAD omits both. The new YAML anchors are refused by the profile loader, and the worktree verifier accepts modified evidence after the digest comment is removed. The production-purpose and label snapshot probes exposed two more binding defects. `probe.py:412–415,579–585,650–675`, `profile/rules.py:1507`. |
| F-008 | Closed for the production CLI and the original two-source guard | Both loaders reached the stage reads for two different production fingerprints on the worktree. HEAD refused both before reading. Equal-fingerprint mixed dev/production input and production calibration in dev mode were refused only on the worktree. The public production provenance guard rejected a dev scenario on both revisions. A direct `load_cal_inputs(production=True)` call with dev-only data still falls through. `inputs.py:443–448,600–604`, `cal_inputs.py:409–419`, `run.py:492`. |
| F-078 | Closed | Reversed labels and minimum-block pooling both produced constant maps on HEAD and were refused on the worktree with `one constant level: no informative map`. In the method-selection probe HEAD retained a constant 0.5 isotonic candidate. The worktree excluded it, recorded the reason and kept only the independently fitted Platt candidate. No guessed cut was involved. `calibration.py:215–217,328–336`. |
| F-079 | Open | The original pre-replace overlay failure left new small evidence on HEAD. Worktree probes restored or removed both small evidence files and preserved the overlay at that boundary. Later write steps can leave changed Parquet evidence or a new calibrator. Secondary rollback failures can replace the original error and stop restoration. `combine.py:247–271`, `evidence.py:447–467`, `overlay.py:586–591`, `probe.py:468–481`, `probe_confirm.py:349–355`. |

### Findings index

| ID and severity | Location and scenario | Observed and expected | Minimal fix |
| --- | --- | --- | --- |
| RV1-01 P2 | `src/curation/fit/cal_inputs.py:101,421`. Production router candidate has `CAFÉ` in gold and lowercase decomposed `café` in the scored concept. Config has `case_fold: false`. | Worktree candidate uses `Compare("NFC", True)` and becomes eligible. The configured case-sensitive profile should keep the strings distinct. Production router and VLM both use these candidates. | Pass the validated `s.keyword_compare` to candidate `truth_of` calls as well as the existing per-scenario calls. |
| RV1-02 P1 | `src/curation/fit/probe.py:579–585`. Load a generated probe overlay through a smoke profile's ordinary `extends` chain. | Reusing the list object for `fitted.keys` and `records[0].keys` writes `&id001` and `*id001`. The strict profile reader refuses anchors. A generated overlay should load. | Emit anchor-free YAML and test CLI output with the real profile loader. |
| RV1-03 P1 | `src/curation/profile/rules.py:1507`. After expanding only the generated YAML alias, load the same fragment. Builder's out-of-scope sibling. | The evidence reader derives the sibling `fit_result.json` from the cited `probe_fit.json`. It needs a verified binding to the actual probe report or a canonical fit record emitted by the writer. | Align the writer and profile consumer on a supported record format. Preserve report/value checks and exercise the real loader. |
| RV1-04 P2 | `src/curation/fit/probe.py:395–430,650–675`. Run the probe CLI with a production-purpose profile and four-column labels. In a separate verifier probe, remove the digest comment and change the report bytes. | The writer assigns production origin from profile purpose alone. The standalone verifier accepts the report when the digest is absent. Production needs attested input evidence, and a missing digest must fail closed. The verifier has no runtime caller. | Require the normal attested production-input path or refuse production probe fit, and validate a required digest in the canonical evidence record the profile reader consumes. |
| RV1-05 P2 | `src/curation/fit/probe.py:399,413–415`. Substitute labels at the same path after the CLI reads them but before it hashes them. | The output reports SHA-256 `3641ffd7...a4465b822d` from the replacement file. Parsed labels came from `fb49bc6d...c90a336470`. | Hash and parse the same immutable byte snapshot. |
| RV1-06 P1 | `src/curation/fit/combine.py:264–271`, `overlay.py:586–591`, `probe.py:475–481`, `probe_confirm.py:349–355`. Inject one publication error and a second error on the first restore. | The secondary failure becomes the raised error and can stop the remaining restores. A failed overlay undo can leave the new overlay pointing to old evidence. Expected best-effort restoration of every target and the original failure as the primary exception. | Attempt each undo independently, attach restoration diagnostics to the original error and include the overlay in the caller's recovery scope. |
| RV1-07 P2 | `src/curation/fit/combine.py:247–271`, `evidence.py:452–467`. Fail staging or replacement of the second Parquet output, or the overlay write after both tables. | The first Parquet stays new after the second fails. Both stay new after overlay failure. The previous run's artifacts should recover together, including removal of newly created ones. | Stage bulky evidence with the report and overlay or journal every touched output, including any stale-file removals. |
| RV1-08 P1 | `src/curation/fit/probe.py:468–481`, `src/curation/storage/layer.py:357–377`. Commit the calibrator then make store close fail. | The JSON report and YAML overlay roll back. A new or overwritten calibrator remains in the consumer slot. Expected recovery of the calibrator with the other outputs. The real storage close can raise after publication. | Include the prior calibrator in the transaction and restore it or remove the new artifact on post-write failure. |
| RV1-09 P3 | `src/curation/fit/cal_inputs.py:409–419`, `src/curation/fit/inputs.py:443–448`. Use the calibration loader directly with production enabled and one dev scenario. | Data reads are reached. The top-level production provenance gate refuses this input, so the demonstrated gap is in the standalone loader. | Refuse whenever the selected live scenario origins disagree with the requested mode. |

### Rollback checkpoints

| Path and injected step | Worktree result |
| --- | --- |
| Combine Markdown and JSON staging and replacement | Prior named files preserved or restored. Newly published named files removed. Replacement failures can leave staged `.part` files. |
| Combine first Parquet stage and replacement | The small evidence recovers. The failing Parquet target is unchanged. |
| Combine second Parquet stage and replacement | Small evidence recovers. The earlier curve remains changed for both fresh and existing prior output. |
| Combine overlay staging and replacement | Old overlay remains byte-identical and both small evidence files recover or are removed. Bulky Parquet outputs stay changed. Normal combine requires an existing overlay. |
| Combine reload after overlay replacement followed by overlay rollback failure | Small evidence recovers and the new overlay remains. The restoration error masks the reload error. |
| Combine first attempted small-evidence rollback failure | Secondary rollback failure masks the original. The other evidence write remains new. |
| Probe and probe-confirm report/overlay staging and replacement | Both named outputs recover byte-for-byte or are removed if new when the injected failure occurs once. A failed first restore masks the original in each command. |
| Probe calibrator write refusal and close failure after write | A pre-write refusal rolls back the report and overlay. A post-write close failure leaves the calibrator changed in both fresh and existing destinations. |

### Digest pins

The two tests in `tests/fit/test_probe_confirm_pins.py` passed. The independent byte projection reproduced the HEAD report exactly by removing `origin`, `profile_config_hash` and `labels_sha256`. It reproduced the HEAD YAML exactly by dropping the `fitted` block and restoring the old evidence comment. Every cut line was identical.

| Pin | HEAD | Worktree |
| --- | --- | --- |
| `PIN_FIT_JSON` | `1b98dcea698f58ae4365efaf08d4fecbbbebbafcd376440ea9c0cba21233b862` | `0a8adcdc0272b1c07b8698a93e19f4f64df8e62413def2f55269213eeaa44636` |
| `PIN_OVERLAY` | `ad095c085e399e2ff4282cb9b9f0315c2fad2b4af29b20fce5e1b853b53a5004` | `65f912ff79450a2a2c8f8b400dc6ea4468b0041025505ff095d1917896aa14cd` |
| `PIN_CALIBRATOR_POSIX` | `602fbad4f7b333bb1b8149b15e0e7dc99ddc535ac587a088f67132b8b62b32ad` | Same |
| `PIN_CONFIG_HASH` | `8996d31df61da8763098ab75101d7e52a39aa34bca3166bc5a3d09650029cf77` | Same |
| `PIN_STAGE_INPUTS` | `f462e5e02799690aaa44473b243588e81ae610887529820e15db1ad2f2f0c24e` | Same |

The raw Windows calibrator hash also moved from `b0e4ed2c…85a9f0dab7636e6d8815385a259a90a6` to the POSIX pin. Its evidence report path is now serialized with POSIX separators, and that also changes its inner hash.

### Configuration audit

| Behavior | Validated configuration path and example | Override or refusal evidence | Classification |
| --- | --- | --- | --- |
| Keyword label identity | `input.folder_mode.keyword_compare`, `configs/curation.example.yaml:26`. Normalization enum and Boolean validated by `profile/model.py:600` and `ground_truth/user_verdicts.py:92`. | Worktree production routing failed `case_fold: false`. NFC and accent distinction passed. The comparator was missed on the candidates path. | Configurable. Default in that production path is a defect. |
| Origin and scope | `purpose` plus the production fitting path and its provenance validation. Smoke and production examples are in `configs/curation.dev.example.yaml` and `configs/curation.example.yaml`. | Mixed origin and wrong mode refused by the public fit path. Production-purpose probe accepted arbitrary four-column labels. | Configurable purpose, protocol-bound origin, defect in probe origin assignment. |
| Report and evidence storage | `fit.report_root`, `fit.evidence_root`; `evidence.report_dir` validates containment for combine. | Pin fixture overrides the report root. Published file paths, prior bytes and fresh paths exercised by rollback probes. Reused filename contract disagrees with the profile reader. | Configurable roots, protocol-bound file names and digest. |
| Minimum isotonic size | `fit.calibration.isotonic_min_block_rows`, `configs/curation.example.yaml`. The fit rejects a nonpositive or nonintegral block limit. | Tested the minimum under both uninformative labels and pooling, and an independently fitted Platt map without an isotonic candidate. | Configurable row minimum, safety-bound informative map requirement. |
| Occurrence identity and shape | Existing occurrence and label schema, including source ID and split. | Real NFC-equivalent conflicting Parquet labels and S0 occurrence keys refused. | Protocol-bound path normalization, safety-bound no overwrite. |


### Result and evidence

Commands used the canonical project venv with user-site and bytecode disabled, the worktree's `src` on `PYTHONPATH`, scratch-local `TEMP` and `TMP`, and serial pytest to reuse the requested base temp. `run_review.ps1` set `AF18_REVISION` and ran the following from the worktree. `<venv>` was `D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe`.

- HEAD, CPU synthetic/unit and fault injection: `<venv> -B tools/agent-workflow/test_slot.py -- <venv> -m pytest -p no:cacheprovider -q -rA --tb=short --basetemp=.tmp/pmb/af18r .tmp/af18rv/test_review.py` yielded 4 passed and 41 failed. Probes assert the desired behavior, so the baseline reproductions appear as failures.
- Worktree, same probes plus the pin suite: same command followed by `tests/fit/test_probe_confirm_pins.py` yielded 34 passed and 13 failed. Both pin tests passed. The first profile fixture supplied a list to a single-parent loader. Its setup failure was excluded from the verdict and replaced with a single-parent probe.
- Worktree supplemental probes, same command with `.tmp/af18rv/test_delta.py` as the test path, yielded 9 passed and 3 failed. Exact byte projection passed. Fault injection exposed the mismatched label snapshot and partial Parquet publish. The generated anchor was refused by the real loader before evidence validation. The single-parent fixture was then reduced to the baseline example profiles and required schema for the HEAD control and the alias-free reader check.
- `git diff --check HEAD -- src/curation/fit tests/fit` exited clean. PM reported Ruff check and format and native and Linux-platform mypy clean. Those static checks, all other suites, targeted mutants, real production ingestion using manifests, GPU and service activity are `not_run` in this review. Production ingress, score tables and write failure injection used labelled doubles. Profile parsing, file replacements, duplicate Parquet parsing and calibration were real CPU implementations.
- Initial broad Git status was refused access to the restricted directory during enumeration. Scoped Git status subsequently covered only the review paths. The workspace retains the builder's source, test and task-file changes. Review work was confined to scratch. No Git writes were issued.

- Final single-parent consumer check, same limiter command on `.tmp/af18rv/test_delta.py -k single_parent_chain`: HEAD 1 passed, 11 deselected. Worktree 1 failed, 11 deselected. HEAD read back the expected cut through `extends`. The worktree refused the emitted YAML with `probe.layer.yaml:14: anchors are not supported [yaml]`. After expanding only the alias in the same scratch fragment, the real loader produced exactly one error: `probe.layer.yaml:25: fitted.records[0].evidence: the fit record 'fit_result.json' beside the evidence report does not exist (R-004) [cross]`. This confirms RV1-03 independently of RV1-02.
- Reproduction layout: use the legacy pin fixture to emit `reports/pin-run/probe_fit.json` and its overlay. Place the emitted YAML body in a scratch parent layer that extends `configs/curation.dev.example.yaml`, with a child extending that parent and enabling the probe. Use the shipped base and dev example and the VLM role schema. Keep the emitted report path unchanged. Retest the same child after expanding the shared keys list into two literal lists. The worktree fails first at YAML parsing and then at the evidence lookup.

### Handoff

- **Current status:** REVIEWING. Review 1 verdict FAIL on blocking defects above.
- **What was already done:** Six findings compared across revisions, pin outputs byte-projected and the multi-write paths exercised.
- **What the next agent must do:** Fix RV1-01 through RV1-08 and rerun the affected regressions, including the standard profile consumer and a secondary failure during restoration. PM should record RV1-09 as a follow-up and bring the sibling reader into scope if the fix needs it.
- **What must not be repeated:** A neighbour's data-read sentinel proves the loader guard only. A pinned output or stand-alone verifier cannot prove that the real profile loader accepts the produced artifact.
- **Lessons learned:** A YAML emitter can introduce anchors through shared object identity even when every mapping value is correct. Profile artifact tests need to load emitted bytes through the repository's real reader.


## Worker completion

- [x] Changes: Saved Review 1 and its findings in the cited scratch report. The review role hook denied the task-file edit.
- [x] Checks: Ran the HEAD/worktree probes, both pin tests, the byte comparison, and the real profile-loader reproduction through the test-slot runner. Review verdict is FAIL.
- [x] Cleanup: Removed the generated fixtures, temporary test directory, and probe scripts. Verified that only the cited report remains in review scratch.
- [x] Remaining: The builder must resolve blockers in F-030, F-036, and F-079. The PM needs to copy Review 1 into the task file.

## Review 2

**Verdict: PASS WITH FINDINGS.** I found no proven P0–P2 defect. I read the patch and the surrounding source; I did not run any code or tests. The PM's suites are the executed evidence.

**Findings (all P3, none blocking)**

| # | Where | Scenario → observed vs expected | Minimal fix |
|---|---|---|---|
| 1 | `ground_truth/concept_pairs.py:156,176` | The same F-030 class remains outside the swept `fit/` directory. Silver pair validation calls `truth_of(...)` and `label_concept(...)` with no `compare`. With `case_fold: false`, `gold_label` is computed with NFC+casefold, where the profile's `keyword_compare` was expected. | Pass the profile's `keyword_compare` into both calls. |
| 2 | `fit/probe.py:1094` (`verify_overlay_provenance`) | This function checks the overlay header sha256 and cut/evidence agreement. No source module outside `probe.py` calls it, so the profile reader never enforces the header digest. The reader checks only the record's own `sha256` and that `labels_sha256` has the right format. It does not check the labels file itself. | Call it from the reader, or delete it. |
| 3 | `fit/run.py:731-741` | `run_fit` still has the RV1-07 gap. A failure after `write_report` leaves the new bulk Parquets beside the old restored record. The bulk directory is Git-ignored. | Use `BulkSnapshot` as `combine.py` does. |
| 4 | `fit/evidence.py:289-300` | `BulkSnapshot.capture` reads every bulk file into RAM. `restore` rewrites unchanged files. This is a memory risk on large tables. | Snapshot by hardlink or rename, or restore only the files that changed. |
| 5 | `fit/probe.py:925-952` | Recovery after a failed `Storage.close` reopens storage with the same `run_id` and closes it again. I did not verify how the second close interacts with the first run record. | Cover it with a real-storage test. |
| 6 | `fit/inputs.py:76-90` | `files_by_occurrence` aborts the whole fit on two files in one source whose paths differ only in NFC/NFD. | Scope the refusal to the probe-label path. |
| 7 | `fit/pairs.py:449` | `DEFAULT_KEYWORD_COMPARE` is a silent fallback. It is unreachable from a validated profile, which always has `keyword_compare`. | Acceptable as `protocol-bound`; no change needed. |
| 8 | `fit/combine.py` | A failed first write leaves an empty evidence directory behind. | Cosmetic. |

**Done check**

- **(a) Per item.**
  - Closed: RV1-01 (`cal_inputs.py:86-90,429,479`, apart from finding 1), RV1-02 (`probe.py:1040`), RV1-03 (`rules.py:1347-1363`, `rules.py:1313-1316`), RV1-04 (`probe.py:399-403,1058-1060`), RV1-05 (`probe.py:805-807`), RV1-06, RV1-08 (`probe.py:909-951`), RV1-09 (`cal_inputs.py:75-85`).
  - RV1-07 is closed for `combine` (`combine.py:243-262`); `run_fit` is not covered (finding 3).
  - F-030 is closed with the finding 1 residual. F-046 is closed (`probe.py:765`, `inputs.py:357`). F-036 is closed with the finding 2 caveat. F-008 is closed (`inputs.py:597-602`); `content_splits` still covers leakage. F-078 is closed (`calibration.py:216`); the `CalibrationRefused` callers handle it. F-079 is closed for `combine`.
- **(b) Rollback.**
  - Every target is restored or removed independently (`evidence.py:248-258`). The original exception stays primary and restore failures attach through `add_note`. `.part` files are removed in `write_atomic`, `_parquet`, `write_report`, `write_overlay` and `restore_files`.
  - `write_overlay` failures are re-covered by the caller's restore in `combine`.
  - `BulkSnapshot.restore` deletes only files absent from the snapshot. `restore_files` removes a file only when it did not exist at capture. A concurrent writer is the only way either could remove a file the run did not create.
- **(c) Profile reader.**
  - `verify_probe_fit_record` runs from `rules.py:1313-1316` on `probe_fit.json`. It fails closed on a missing or wrong `sha256`, an invalid `origin`, a missing or invalid `labels_sha256`, and a production origin without a profile hash.
  - The embedding model is checked through `_embedding_binding_problem` for the `router.probe.*` keys, because `router.` is in `EMBEDDING_FITTED_PREFIXES` (`enums.py:170`). A record carrying only `decision.probe.*` keys would not be bound to an embedding model (P3).
  - An overlay that cites `fit_result.json` for probe keys is still refused with "does not exist (R-004)". An old `probe_fit.json` without the new fields is refused with "lacks a valid canonical sha256". No profile under `configs/` cites either file, so no committed profile breaks.
- **(d) `purpose: production` refusal.** It removes no supported route. HEAD's `probe.py` had no `origin` or `purpose` handling, so no route to remove. Decisions 619 and 625 govern `run_fit` with attested production inputs, and that path is untouched.
- **(e) Pins.** The new record fields and the anchor-free `fitted` block explain the move. The overlay also gains a header `sha256=` and now uses `yaml.dump` with floats coerced via `float(v)` (`probe.py:1028`). That is more than "new fields plus anchor-free". I have not run the pins; that is for the PM's pin suite.
- **(f) Literals.**
  - `protocol-bound`: `PROBE_FIT_RECORD`, `probe_fit_report.v0`, `VALID_ORIGINS`, `_SHA256_RE`, the `.part` suffix, `DEFAULT_KEYWORD_COMPARE`.
  - `safety-bound`: the hard-coded `origin = "dev"` (production is refused first) and the 1-D logits guard.
  - No keyword compare, threshold or route is hard-coded.
