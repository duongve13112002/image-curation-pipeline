# T-E2EXFP: extras key carries the base corpus's gold fingerprint

R-004, R-006, R-007; decisions 365, 367. Kind: code. Worktree e2exfp (main `a884adc`). Trivial: no. Step budget about 40 calls.

## Step 0
1. **Unknowns/failure modes:** (a) a re-key must not need the public sets or a rebuild; (b) `install-key` replaced silently would hide evidence changes; (c) replacing the `ground_truth` shard might invalidate stage state; (d) Windows 259-character key paths in tests; (e) another writer of `gold_fingerprint` splitting a pool.
2. **Questions (proposed answers):** none blocking. Proposed: `--rekey` and `--replace` are explicit flags, default off.
3. **Plan:** extras `_write_key` uses `xs.base.digest` (fingerprint and shard input digest); `rekey_extras` + `build-extras --rekey`; `install-key --replace`; tests (pooled fit loading, foreign base refused, legacy repair, mutants); docs step 3b. Finish: tests, ruff, mypy x2, LF check, 3-5 mutants.

## Class audit of `gold_fingerprint` writers (grep `experiments/`, `src/`, `tests/`)
| Writer | Digest | Verdict |
|---|---|---|
| `label_table.py:349,394,406` (main key) | base spec digest | correct |
| `soft_labels.py:204` (soft-edit key) | `base.digest` | correct |
| `extras.py` `_write_key` (was `xs.digest`, also the shard `input_digest`) | extras spec digest | defect, fixed: base digest (`config_hash` stays `xs.digest`) |
| `install.py:_write` | copies the source scenario's value | pass-through |
| `src/curation/ground_truth/build.py:427` | `gold.fingerprint` of the gold-tree builder (another build kind, not e2elarge) | out of scope |
Readers: `fit/inputs.py:222` (`one_build`), `fit/cal_inputs.py:245,252`, `fit/evidence.py` (unchanged; the refusal is NOT relaxed). No T-E2EX test pooled extras with main scenarios; `test_extras_fingerprint.py` now does.

## Answers to the brief
- `build-extras` rerun on the same output root: passes the `build_state.json` digest check, rewrites the key (new shard attempt). Costs a re-read and re-hash of every public-set source. New cheap path: `build-extras --rekey`.
- `install-key` before: a changed digest was REFUSED ("different key table"); only an identical table gave `already_installed`. Now `--replace` (explicit) rewrites it; `--dry-run --replace` gives `would_replace`.
- S0-S7 state: `load_scenario` is read only by `fit/inputs.py` and `fit/cal_inputs.py`; stage name `ground_truth`; the S-stages keep their own stage names/state (tested: another stage's state for the same source is identical after `--replace`). Stored S7 answers are reused. Replacing leaves the old attempt directory orphaned (storage sweep's job).

## Configuration impact
No profile or spec key added or changed. New CLI flags `--rekey` (build-extras) and `--replace` (install-key), default off, no value. Spec digest inputs unchanged, so no digest pin moves; the configs sweep and `tests/profile/test_config_key_effect.py` are not affected (not run: no profile key changed).

## Configuration audit
| Value/behaviour | Config path | Validation | Example | Override + refusal test | Class |
|---|---|---|---|---|---|
| extras `gold_fingerprint` | derived: `xs.base.digest` (no user value) | n/a | n/a | `test_extras_key_carries_the_base_digest_...`; foreign base refused: `test_a_scenario_of_another_base_build_is_still_refused` | protocol-bound (the fit's one-build rule) |
| `--rekey` | CLI flag, default off | refuses missing build, other spec, changed file | docs step 3b | `test_rekey_and_replace_repair...`; `test_rekey_refuses_a_missing_other_or_changed_build` | configurable |
| `--replace` | CLI flag, default off | without it a changed key is refused | docs step 3b | same repair test; `test_dry_run_writes_nothing_and_a_different_table_is_refused` (existing) | configurable |
| `STAGE`, file names | existing constants | - | - | existing | protocol-bound |
No new literal.

## Evidence
- New tests `experiments/e2elarge/test_extras_fingerprint.py`: 5 passed. Test set (`experiments/e2elarge`, `tests/fit/test_fit_calibration_only.py`, `tests/fit/test_fit_inputs.py`, -n 2): 198 passed.
- ruff check: All checks passed; ruff format: clean; mypy `--platform win32` and `linux` on the 4 changed files: no issues.
- Mutants (scratch copy, `.tmp/e2exfp/mutate.py`), all killed: M1 extras fingerprint back to the extras digest; M2 `--replace` always allowed; M3 rekey skips the sha256 check; M4 dry-run replace writes; M5 rekey ignores the spec digest. (A first run imported the unmutated tree because `python -m pytest` puts the cwd first; fixed by running from the scratch root.)
- `not_run`: any live re-key of `data/e2elarge-x*` (main checkout data is out of scope); configs sweep and `test_config_key_effect.py` (no profile key changed).

## PM commands (main checkout, after merging; `$PY` = `.venv\Scripts\python.exe -I`, `PYTHONNOUSERSITE=1`)
```
$PY -m experiments.e2elarge build-extras --spec experiments/e2elarge/corpus.extras2.e2elarge.yaml --out data/e2elarge-x2 --rekey
$PY -m experiments.e2elarge install-key --built data/e2elarge-x2 --side calibration --profile runs/e2elarge/calxb-layer.yaml --project-root . --dry-run --replace
$PY -m experiments.e2elarge install-key --built data/e2elarge-x2 --side calibration --profile runs/e2elarge/calxb-layer.yaml --project-root . --replace
```
Optional, same with `corpus.extras.e2elarge.yaml`, `data/e2elarge-x` and the profile that installed `calx-cal`. Expect `would_replace` then `replaced`, then `already_installed` on a repeat. Then rerun the pooled `fit --calibration-only` command.

## Handoff
- **Current status:** code, tests, docs done in the worktree; nothing committed.
- **What was already done:** see Evidence.
- **What the next agent must do:** PM merges, runs the commands above, reruns the pooled fit.
- **What must not be repeated:** do not relax `one_build`; do not rebuild the extras images to re-key.
- **Noticed, not done:** the orphaned old shard attempt after `--replace` is left to the storage sweep.
