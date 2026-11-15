# T-CI54FIX: CI 54 byte-pin failures in tests/fit

Brief: PM, 2026-11-15. CI run 43674380196 on `2444f22`. Worker output below.

## Task brief

- **Goal:** identify and fix the CI 54 report byte-pin failures (R-004, R-031).
- **Done check:** establish root cause with file:line; both failing tests and affected byte-pin class pass; requested fit/decision sets and hash/depth checks pass; bare mypy and Ruff pass; one fix mutant killed.
- **Scope:** evidence-writing and byte-pin paths demonstrated to be affected, related tests, and this task file. No unrelated changes or Git writes.
- **Constraints:** project interpreter and worktree test slot; scratch under `.tmp/T-CI54FIX`; no secrets, GPU, provider or paid calls. Budget approximately 40 calls / 45 minutes. Trivial: no.
- **Research required before code:** compare listed merges and exact report bytes, inspect all report-byte SHA-256 pins and their ordering/platform dependencies; record sources and experiments.

### Configuration impact

No new operational setting is anticipated: report paths and format use existing fit configuration. If root cause requires a runtime change, inventory affected settings and classify literals before editing; byte-pin changes require proof that the changed bytes are intended.

## Step 0

**Unknowns and failure modes:** local Windows passes while CI fails on two OSes; differing report content, Parquet/library versions, locale, ordering, and extra output remain possible. A dict's display order is not evidence of unequal key sets; dict equality ignores order. Baseline hashes alone cannot identify the changed bytes. OS-independent pinning must preserve meaningful regression coverage and evidence hash scope.

**Questions (ranked):** None currently blocking. Recommend inspecting actual per-file differences and historical changes before deciding whether output or a pin is defective; do not update pins without evidence.

**Plan:**
1. Inspect requested merge history and exact CI/local artifacts, and enumerate SHA-256 report byte-pin tests; isolate mismatched files and platform/order causes.
2. Apply the smallest proven fix to every affected class member; preserve evidence semantics and document any intended byte changes.
3. Run the specified fit and decision tests, evidence depth and hash-scope coverage, bare mypy and Ruff through the prescribed environment; kill one targeted mutant on a scratch copy.
4. Record root cause with file:line, class sweep, configuration audit, exact checks and limitations, and complete the worker and handoff sections.

**Initial experiment:** with the main checkout `.venv`, worktree slot, `HYPOTHESIS_PROFILE=ci`, worktree `PYTHONPATH` and `.tmp/T-CI54FIX/bt`, both individually named tests passed locally: `2 passed in 1.04s`. Root cause remains unproven. `tests/fit/test_fit_cv_evidence.py:117` and `tests/fit/test_noise_other_pins.py:69` hash the returned paths into dictionaries; `src/curation/fit/evidence.py:297-298` documents that the report writer returns paths with Markdown first.

## Completion report

- **Work completed:** replaced three fit report byte pins with canonical fingerprints in `tests/fit/report_pin.py`; added `tests/fit/test_report_pin.py`. Runtime behavior is unchanged.
- **Result and evidence:** both originally failing tests and the third report pin pass under both tested CPU dispatches; full fit/decision, mypy, Ruff and one mutant are recorded below.
- **Important changes and reasons:** report pins now hash JSON values and Parquet schema/rows with floats rounded to seven decimal places, and similarly normalize decimal text in Markdown. They still detect filename, structural, schema, text and material numeric changes. The original raw bytes themselves are not pinned; changes below rounding precision may escape detection, and rounding boundaries may still cause platform differences.
- **Problems, risks and remaining work:** the CI runner's actual CPU dispatch and output contents were not recorded; the alternate dispatch reproduces the failure class, not its exact CI hashes. PM should rerun the CI matrix.

## Approved-plan investigation

- CI log delivered: `.tmp/T-CI54FIX/ci54-failed.log` records seven mismatched router files; soft/VLM evidence also differs. The log has hashes, not report contents.
- Root cause reproduced: the pins at `tests/fit/test_fit_cv_evidence.py:117-118` and `tests/fit/test_noise_other_pins.py:69` hash raw fitted floating-point results; `src/curation/fit/calibration.py:55,72-76,97-98` uses NumPy arithmetic and a BLAS/LAPACK solve. With the same Windows environment and synthetic inputs, `OPENBLAS_CORETYPE=Sandybridge` plus `NPY_DISABLE_CPU_FEATURES=AVX2,FMA3` made both tests fail; without those settings both pass. The router JSON ECE changed from `0.02818136663979962` to `0.028181366640328536`, the keyword threshold from `0.4435274001051407` to `0.44352740009835057`; the VLM Platt Brier changed from `0.0956724341909638` to `0.09567243419096381`. This establishes CPU-dispatch-sensitive pin fragility, not the exact CI CPU dispatch (not available in the log).
- CI-shaped local run: `test_slot.py -- python -m pytest -q -p no:cacheprovider -n 2 --basetemp <worktree>/.tmp/T-CI54FIX/bt tests/fit`: **629 passed in 46.51s**. Source `tests/fit/cv_helpers.py:20-24` uses seeded synthetic rows; `tests/fit/conftest.py:71-75` gives each test a fresh output root; `tests/fit/test_fit_run.py:36-40` reads the tracked example profile. This does not prove every possible ignored-file dependency absent.

- Step 1: the two targeted tests passed locally with `PYTHONHASHSEED=1` through `11`, each through `test_slot.py`; the original unseeded run also passed. This does not rule out other environmental causes.
- Step 1: local Python is 3.12.10, NumPy 2.4.6 and PyArrow 26.0.1; `2444f22:requirements-base.txt` pins the same NumPy and PyArrow versions. This does not establish wheel/build identity or floating-point equivalence. CI runs fit tests with xdist `-n 2`.
- Step 1 blocked: `gh run view 43674380196 --log-failed` exited 1 because the sandbox denied access to the GitHub CLI configuration. The async question tool was also blocked by the host allowlist. Need the full CI assertion diff (file names and got/expected digests) from the PM to identify the differing bytes before choosing a fix, as required by the brief.
- Step 1: initial text search found the two affected fit test files plus other `sha256`/`read_bytes` uses in apply, GPU smoke, review and VLM tests; the class sweep is incomplete. A subsequent shell formatting command was blocked by the host guard and was not retried. No production or test files changed.

### Implementation and verification

- Step 2: `tests/fit/test_fit_cv_evidence.py` router pin and both `tests/fit/test_noise_other_pins.py` pins now hash canonical report values. Canonical hashes were computed from locally passing prechange outputs; the altered CPU-dispatch outputs produced identical canonical hashes for all 17 files in the two failing tests. The third report pin's raw bytes passed both CPU modes but its Parquet representation is also serialization-version dependent, so it uses the same canonical form.
- Step 2: `tests/fit/test_report_pin.py::test_report_fingerprint_detects_material_change` checks JSON, Markdown and Parquet: a small numeric difference is tolerated and a change from `0.123456701` to `0.1235` is detected. Schema, row order and values remain included in the Parquet hash; file-list order is irrelevant because the test compares mappings.
- Step 3: worktree slot, `python -m pytest -q -n 2 tests/fit tests/decision --basetemp <worktree>/.tmp/T-CI54FIX/bt`: **812 passed in 49.90s**. This included `tests/fit/test_fit_cv_evidence.py`, `test_fit_run.py` and `test_fit_inputs.py` (depth and config-hash scope). This run preceded the final conversion of the third report pin; the modified test files were subsequently rerun.
- Step 3: worktree slot, `python -m pytest -q tests/fit/test_fit_cv_evidence.py tests/fit/test_noise_other_pins.py tests/fit/test_report_pin.py --basetemp <worktree>/.tmp/T-CI54FIX/bt-final`: **10 passed in 1.85s**, both with default CPU dispatch and with `OPENBLAS_CORETYPE=Sandybridge` and `NPY_DISABLE_CPU_FEATURES=AVX2,FMA3`.
- Step 3: bare `python -B -m mypy`: `Success: no issues found in 485 source files`; `python -m ruff check src tests`: `All checks passed!`; `python -m ruff format --check src tests`: `553 files already formatted`.
- Step 4: scratch mutant replacing `_normalize`'s `round(value, 7)` with `0.0`, run via slot against `.tmp/T-CI54FIX/test_report_pin.py`: **killed**, JSON and Parquet material-change cases failed, Markdown passed. No mutation in the working source tree.

### Byte-hash class sweep

| Test or category | Scope and order/platform sensitivity |
|---|---|
| `test_fit_cv_evidence.py::test_default_router_report_bytes_match_prechange_evidence` | Written report map; file order irrelevant; raw numeric/Parquet bytes CPU and serializer dependent. Converted. |
| `test_noise_other_pins.py::test_soft_and_vlm_fit_report_match_prechange_bytes` | Written report map; file order irrelevant; raw numeric/Parquet bytes CPU and serializer dependent. Converted. |
| `test_noise_other_pins.py::test_default_other_fit_report_matches_prechange_bytes` | Written report map; file order irrelevant; raw Parquet serialization can vary by library. Converted. |
| `test_noise_concept_pairs.py` default row digest | In-memory deterministic JSON, not a written report; no file-list order, ordered synthetic rows and primitive literals. Left unchanged. |
| `test_apply_run.py:342`, `test_gpu_smoke.py:159`, `test_s7s_stage.py:605`, `test_vlm_images.py:203-205` | Hash image inputs or compare a file with itself, not report pins; same-run bytes, no cross-OS expected hash. GPU smoke sorts its filenames. |
| `test_rvw_keyword_judge.py:172`, `test_rvw_silver_judge.py:185,361` | Hash prompt bytes at runtime for binding, not report pins; no hardcoded cross-platform expected hash or file listing. |

Search used `sha256.*read_bytes|read_bytes.*sha256` across `tests/**/*.py` plus inspection of fit `sha256` and `read_bytes` uses. The three report tests above were the matching written-report hash pins before this fix.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Local reproduction | Worktree tests named in brief, test slot, 2026-11-15 | Experiment | Both passed locally, 2 tests | experiment |
| Comparison form | `tests/fit/test_fit_cv_evidence.py:117`, `tests/fit/test_noise_other_pins.py:69` | Raw | Dictionaries map returned file names to SHA-256 digests | source-verified |

### Configuration audit

No runtime setting, profile, model, provider, resource, path, evidence or digest behavior changed. Seven decimal places is a **test-only** tolerance; tests pin schema, text and rounded values, and explicitly exercise a tolerated difference and a material change. No new operational value requires an override or refusal test.

## Worker completion

- [x] **Changes:** fix round 2 narrows Markdown numeric boundaries and adds context tests; no production code changed.
- [x] **Checks:** 653 fit tests and 31 targeted tests in each CPU mode passed; bare mypy, Ruff and the old-lookahead mutant check passed.
- [x] **Cleanup:** no processes left running; existing scratch and supplied CI log retained for PM cleanup.
- [x] **Remaining:** PM fix-round-2 delta review and CI matrix rerun; actual runner CPU dispatch remains unverified.

## Handoff

- **Current status:** REVIEWING; fix round 2 ready for delta review.
- **What was already done:** Markdown context and identifier fixes verified under both CPU modes, including a killed old-lookahead mutant.
- **What the next agent must do:** review the fix-round delta and run CI on both operating systems; clean retained scratch.
- **What must not be repeated:** do not infer a failure from dictionary display order or claim the actual CI dispatch was observed.

## Review (Haiku)

Scope: delta `1e07745..e588fc2`. Production code unchanged (diff touches only tests and the task file). Verdict: **FAIL** (one P2, minimal fix below).

### Findings

- **P2, `tests/fit/report_pin.py:14` and `:33`:** negative zero is not canonical. `round(-1e-12, 7)` is `-0.0`, and `json.dumps` writes `-0.0`, so roundoff that flips an exact `0.0` to a tiny negative changes the hash, the same noise class the helper exists to absorb.
  - Reproduction: scratch probe `.tmp/T-CI54FIX-rv/test_probe_helper.py`, run through `test_slot.py`. JSON `{"ece": 0.0}` vs `{"ece": -1e-12}` gives different hashes; Markdown `ece: 0.0` vs `ece: -0.00000001` also differs (3 failed, see below).
  - Observed: hashes differ. Expected: equal.
  - Minimal fix: add `+ 0.0` after each rounding (`round(value, 7) + 0.0` at line 14; `str(round(float(match.group()), 7) + 0.0)` at line 33). IEEE `-0.0 + 0.0` is `+0.0`. I did not run this fix.
  - Not shown: whether any of the three pinned reports contains a value that flips sign of zero. The pinned tests still pass.

### Checks

- Dispatch probe: `OPENBLAS_CORETYPE=Sandybridge NPY_DISABLE_CPU_FEATURES=AVX2,FMA3` on `tests/dedup/test_crop_off_path_pins.py` and `tests/fit/test_noise_concept_pairs.py` (both still hash float values) gives **11 passed**. Those digests did not reproduce the failure, so the byte-pin sweep finds no missed pin that fails in this probe.
- Helper probe, Markdown identifier: `requirement R-004.5 passes` vs `R-4.5` gives identical hashes, because the regex strips leading zeros in dotted identifiers. P3, non-blocking, not a finding: it hides only dotted identifiers with leading or trailing zeros.
- Coverage gap, P3, non-blocking: `tests/fit/test_report_pin.py` covers only numeric changes. The task-file claim that key, schema, row-count and string changes are detected is true by construction (JSON keys, Parquet schema and rows, Markdown text) but untested.
- Not checked: map or tuple Parquet columns (none in `src/curation/fit`, per grep), and the rounding-boundary flip rate (worker's own disclosed risk).
- Probes used: 2 test runs (the dispatch probe and the helper probe). Two earlier attempts failed before any test ran (wrong venv path). Scratch `.tmp/T-CI54FIX-rv/` removed after the run.

**FAIL**

## Fix round 2 (R-004, R-031)

- Step 1: changed only the test helper's Markdown pattern and added a one-line explanation. It accepts numeric units, sentence punctuation and range endpoints, preserves letter-hyphen identifiers and dotted versions, and handles signed integers in exponent notation. Existing report pin hashes remain unchanged.
- Step 1: research: `src/curation/fit/evidence.py:85-116,120-245` writes profile values in prose, JSON values, rates and confidence intervals in tables, percentages, brackets, names and notes; `:285-307` uses `render_markdown` for the fit report. `overlay.py` writes configuration overlay text rather than this report. Names, notes and metadata may contain other contexts; tests cover requested examples rather than claiming an exhaustive grammar.
- Step 2: class sweep in `test_markdown_numeric_contexts`: sentence end, suffix units, both ends of a range, percent, parentheses and brackets, table cell, explicit plus and minus signs, and decimal exponent; each tests both tolerated noise and a material change. `test_markdown_exponent_and_identifier_boundaries` covers `-1e-12`, `R-004.5`, `T-022` and dotted versions; previous identifier and signed-zero tests remain active.
- Step 2: via worktree slot: `python -m pytest -q tests/fit/test_report_pin.py tests/fit/test_fit_cv_evidence.py tests/fit/test_noise_other_pins.py --basetemp <worktree>/.tmp/T-CI54FIX/fix2-bt`: **31 passed in 3.04s**; with `OPENBLAS_CORETYPE=Sandybridge`, `NPY_DISABLE_CPU_FEATURES=AVX2,FMA3` and `fix2-alt` basetemp: **31 passed in 2.97s**.
- Step 3: via worktree slot: `python -m pytest -q -n 2 tests/fit --basetemp <worktree>/.tmp/T-CI54FIX/fix2-bt`: **653 passed in 59.16s**. Scratch mutant restoring `(?![\w.-])` was killed by the sentence-end, unit and first-range-end cases: **3 failed, 21 passed**, as expected.
- Step 3: bare `python -B -m mypy`: `Success: no issues found in 485 source files`; `python -m ruff check src tests`: `All checks passed!`; `python -m ruff format --check src tests`: `553 files already formatted`. No runtime configuration changed. CI matrix **not_run**, PM-owned; scratch retained for PM cleanup.

## Fix round 1 (R-004, R-031)

- Step 1: normalized signed zero after rounding for JSON, Parquet and Markdown, and restricted Markdown numbers to tokens not adjoining identifiers or hyphens. Existing pin values remained unchanged; no production or configuration change.
- Step 1: `test_numeric_boundaries` exercises zero, half-way, NaN and signed infinities for JSON, Markdown and Parquet, with float32/float64 Parquet columns; JSON/Markdown have no typed float32 representation. `test_markdown_identifiers_and_negative_zero`, `test_json_keys_strings_and_identifiers_are_preserved`, and `test_parquet_schema_and_string_changes_are_detected` cover identifiers and schema/type changes; `test_report_file_mapping_detects_missing_and_extra_files` covers file membership. Nonfinite values retain Python JSON/Markdown conventions rather than being coerced.
- Step 2: worktree slot: `python -m pytest -q tests/fit/test_report_pin.py tests/fit/test_fit_cv_evidence.py tests/fit/test_noise_other_pins.py --basetemp <worktree>/.tmp/T-CI54FIX/fix1-bt`: **20 passed in 5.14s**; with `OPENBLAS_CORETYPE=Sandybridge` and `NPY_DISABLE_CPU_FEATURES=AVX2,FMA3` and `fix1-alt` basetemp: **20 passed in 3.07s**.
- Step 2: worktree slot: `python -m pytest -q -n 2 tests/fit --basetemp <worktree>/.tmp/T-CI54FIX/fix1-bt`: **642 passed in 48.41s**. This preceded the final additional trailing-hyphen identifier check; the affected focused files were rerun after that change.
- Step 3: scratch mutant dropping both `+ 0.0` operations was killed by `test_numeric_boundaries`, `test_markdown_identifiers_and_negative_zero`, and `test_json_keys_strings_and_identifiers_are_preserved`: **8 failed, 5 passed**, expected mutant failure, via the slot.
- Step 3: bare `python -B -m mypy`: `Success: no issues found in 485 source files`; `python -m ruff check src tests`: `All checks passed!`; `python -m ruff format --check src tests`: `553 files already formatted`. CI matrix **not_run**, PM-owned.

## Re-review (Haiku)

Scope: delta `e588fc2..6af907b` (`tests/fit/report_pin.py`, `tests/fit/test_report_pin.py`; task file only otherwise). Verdict: **FAIL** (one P2 regression introduced by the fix).

### Findings

- **P2, `tests/fit/report_pin.py:32`** (Markdown lookahead `(?![\w.-])`): the fix over-restricts normalisation. A decimal followed by `.`, a letter, or `-` is no longer normalised, so platform noise in such a number fails the pin. The old pattern `(?<![\w.])-?\d+\.\d+(?:[eE][+-]?\d+)?` normalised these.
  - Reproduction: scratch probe `probe2.py` (run through `test_slot.py`) compares `report_hash` of `e588fc2` (old) and `6af907b` (new) on Markdown pairs that differ only by noise in the last digit.
  - Observed (e588fc2 / 6af907b): `threshold 0.12500000.` vs `0.12500001.` → equal / **differ**; `latency 0.12500000ms` vs `…01ms` → equal / **differ**; `band 0.12500000-0.3` vs `…01-0.3` → equal / **differ**.
  - Expected: equal (noise absorbed, as on e588fc2). No new test covers these forms, so the suite misses it. The current three pins still pass, so this is not shown to break CI today; it is the same noise class the helper exists to absorb.
  - Minimal fix: narrow the lookahead to `(?!\.\d)(?!-[A-Za-z_])` (keep the lookbehind `(?<![\w.-])`). Candidate run (scratch, not committed): the 13 tests in `tests/fit/test_report_pin.py` pass with it (`13 passed in 1.13s`). The three regressions above are reasoned to be normalised under it; not run as a probe.
- **P3, `tests/fit/test_report_pin.py` (`test_report_file_mapping_detects_missing_and_extra_files`):** asserts on dict literals built in the test, not on the production comparison in `test_fit_cv_evidence.py:117` or `test_noise_other_pins.py:37,68`. Non-blocking.
- **P3, pre-existing, not a regression:** Markdown exponent without a decimal point (`ece: -1e-12`) is not normalised on either version, so `0.0` vs `-1e-12` still differs. Not reached by the pinned reports as far as the probes show. Non-blocking.

### Checks

- Finding 1 (negative zero, P2 at e588fc2): **fixed** for decimal forms. Probe: `ece: 0.0` vs `ece: -0.00000001` → e588fc2 differ, 6af907b equal.
- Finding 2 (identifiers, P3 at e588fc2): **fixed**. `R-004.5 done` vs `R-4.5 done` → e588fc2 equal (hidden), 6af907b differ. `release 1.20.3` vs `1.2.3` also changes from hidden (e588fc2) to detected (6af907b).
- Finding 3 (tests, P3): **addressed** for numeric, identifier, JSON-key and Parquet-schema changes. Missing/extra file membership is covered by the production assertions, not by the trivial test above.
- Hidden-change check: the new regex matches a strict subset of the old matches (lookarounds only add exclusions), so it cannot hide a change the old pattern exposed. Numeric tolerance: any difference above 1e-7 maps to different 7-decimal bins, so it is detected.
- New tests vs e588fc2 (probe 1, `test_report_pin.py` against the e588fc2 helper, via slot): **8 failed, 5 passed**. Failing: `test_numeric_boundaries` (6 cases), `test_markdown_identifiers_and_negative_zero`, `test_json_keys_strings_and_identifiers_are_preserved`. Passing on e588fc2 by design: the three original material-change cases, `test_parquet_schema_and_string_changes_are_detected`, and `test_report_file_mapping_detects_missing_and_extra_files` (the last is tautological, see P3).
- `+ 0.0` is correct for IEEE signed zero: `round(-1e-12, 7) + 0.0 == 0.0`, and `json.dumps` then writes `0.0`.
- Probes used: 3 (probe 1 new tests vs e588fc2; probe 2 Markdown comparison of both versions; probe 3 candidate helper against the new test file). Probe 3 ran the candidate test file only, not the regression cases. Scratch `.tmp/T-CI54FIX-rv/` removed after the run.
- Not run: the three named test sets on `6af907b` (fix1 run by the worker is 20 passed in both CPU modes; not repeated, per delta-only scope); CI matrix; mypy and Ruff (worker reported them; not repeated).

**FAIL**

## Re-review 2 (Haiku)

Scope: delta `6af907b..3318e8b` (`tests/fit/report_pin.py`, `tests/fit/test_report_pin.py`; task file only otherwise). Verdict: **PASS**.

### Findings

None at P0-P2.

Noticed, not reported (P3, non-blocking): the Markdown hyphen lookbehind `(?<![A-Za-z]-)` at `tests/fit/report_pin.py:33` is ASCII-only. `Đ-004.5 done` and `Đ-4.5 done` hash equal, so a leading-zero change in a non-ASCII identifier is hidden. Probe: `.tmp/T-CI54FIX-rv3/p3/edge.py` (1 failed expectation). A fix would be `(?<![^\W\d_]-)`. Repository identifiers are ASCII (R-IDs), so this is outside the stated scope.

### Checks

- Round-1 P2 (negative zero): **fixed**. `+ 0.0` is applied in the JSON, Parquet and Markdown paths; the Markdown pair `-0.00000001` vs `0.0` is equal.
- Round-2 P2 (regression at `6af907b`): **fixed**. The old lookahead, run as the actual `6af907b` helper with the HEAD tests (probe 2, via slot), gives **5 failed**: `threshold {}.`, `latency {}ms`, both `range` contexts, and the exponent/identifier test. On HEAD the same pairs are equal.
- Class sweep on HEAD: sentence end, units, both range ends, percent, parentheses/brackets, table cell, signs and exponent all pass the noise and material-change checks in `test_markdown_numeric_contexts`.
- Hidden-change edge probe on HEAD (probe 3, via slot): 5 equal and 7 differ expectations met except the P3 above. Checked: `R-004.5`/`R-4.5`, `v1.20`/`v1.2`, `1.20-rc1`/`1.2-rc1`, `R-0.5`/`R-0.6`, `1.5-beta`/`1.5-gamma`. Exponent-only forms such as `1e-12` are now normalised, which is formatting and within the 1e-7 tolerance, not a hidden value change.
- New tests vs `e588fc2` (probe 1, HEAD test file with the `e588fc2` helper, via slot): **9 failed, 15 passed**. Failing: `test_numeric_boundaries` (6 cases), `test_markdown_identifiers_and_negative_zero`, `test_markdown_exponent_and_identifier_boundaries`, `test_json_keys_strings_and_identifiers_are_preserved`. `test_markdown_numeric_contexts` passes on `e588fc2` by design, because that helper normalises every decimal; it guards the round-2 regression and fails on `6af907b`.
- Named test sets on HEAD, in the worktree (read-only, via slot): `tests/fit/test_report_pin.py tests/fit/test_fit_cv_evidence.py tests/fit/test_noise_other_pins.py`: **31 passed**. `test_evidence_hash_scopes` and `test_json_depth` are not in this tree, as the brief said.
- Probes used: 3 scratch probes (1 each for `e588fc2`, `6af907b`, and the edge script) plus 1 in-tree run of the named test sets. Mypy and Ruff were not re-run (delta is tests only; worker's output is in the fix-round sections). CI matrix **not_run**.
