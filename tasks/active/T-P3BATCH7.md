# T-P3BATCH7: residual P3s of the T-HEADBIND reviews

Decision 352 code (evidence binding). No paid-call or failure-handling path is touched, so decision 347 does not apply; the existing head records and `evidence/aesthetic/aadb-cand1.json` must stay valid (no change to `binding_sha256` or to any byte the digest covers).

## Findings

| ID | Source | File | Finding |
|---|---|---|---|
| F-1 | T-HEADBIND Opus review P3-1 | `experiments/aesthetic/head_binding.py:172-184,199-208` | `fit_binding_source` and `fit_dataset_sha256` are not covered by `binding_sha256` (it covers only `tower_binding`), so editing a head record from `declared` to `shards`, or a fake `fit_dataset_sha256`, is accepted at scoring and appears in the evidence. A digest stored in the head file can be recomputed by whoever edits it, so this is documentation of a fit-time claim, not a security boundary. |
| F-2 | T-HEADBIND Opus review P3-2 | `experiments/aesthetic/head_binding.py:122,130` | The stored-type check and the stage/shard-index check of the shard proof can each be deleted with all tests passing (the stored-type check works per the reviewer's probe). |
| F-3 | T-HEADBIND Gemini review | `experiments/aesthetic/head_binding.py:215` | A fit or score profile without `paths.embedding_shards` raises `KeyError`, not a named refusal. |

## Root cause and decision (S31, written before any fix)

- F-1 root cause: `binding_sha256` is `sha256(tower_binding text)`; the other head columns were never part of any digest, by design (the digest must stay unchanged for existing heads and `aadb-cand1.json`). Decision: no digest change. Documented in the `head_binding.py` module docstring (fit-time claims recorded by `fit_cli`, shape-checked only at scoring). Pinned by `test_scoring_does_not_prove_fit_time_claims` (an edited head record's `shards` and fake `fit_dataset_sha256` reach the evidence). Proposal, not built: `fit_cli` writes an extra column `fit_claims_sha256` = sha256 of canonical JSON of `{fit_binding_source, fit_dataset_sha256, binding_sha256}`, checked at scoring only when present. It catches an accidental edit, not a deliberate one (the digest sits in the same file); old heads and the golden digest stay valid. The evidence JSON `aadb-cand1.json` was not touched, and `EVIDENCE_KEYS` is exact, so evidence wording lives only in the docstring (no key may be added).
- F-2 root cause: tests only covered the table/dataset/legacy/gap tampers; the stage/shard-index check (`:122`, now `:130` region) and the shard-state stored-type check (`:130`) had no case where only that check could refuse (the stored-type check needs state `config.storage_dtype` and top-level `storage_dtype` to agree with each other but not with the binding). Added `test_cross_refuses_shard_identity_and_stored_type` (stage, shard index, stored type).
- F-3 root cause: `profile["paths"]["embedding_shards"]` indexed bare in `fit_columns` and `cross_binding`; the profile loader (`profile.py:285-300`) validates the key for loaded profiles, but functions take plain dicts. Fix: `_shard_root(profile)` raises `ValueError("profile paths.embedding_shards is missing")`, no default. Test: `test_missing_embedding_shards_path_is_a_named_refusal` (score and fit).
- Sibling audit (same class): `cross_binding` read `weights`, `embedding_sha256`, `profile_sha256` and the `_HEAD_SETTINGS` keys bare, so a head record lacking one raised `KeyError`: now `ValueError("fitted head record lacks <key>")`. `score_cli.py` read `head["embedding_sha256"]` (before `cross_binding`) and later `head["weights"]`/`head["bias"]` bare: same named refusal added before the first use. `fit_cli.py`: every `profile[...]`/`paths[...]` key is validated by the loader's exact key sets (`profile.py`); no change. Other `profile[...]` reads in `head_binding.py` (`embedding`, `artifacts`, `head`) likewise rely on the loader's exact sections: left as is, noted not done.

## Results

- Config impact: no `configs/` key and no profile field changed (configs sweep and `tests/profile/test_config_key_effect.py` not needed, not run). No pinned digest input changed (`binding_sha256` code path untouched; `test_same_dataset_golden_bytes` unchanged and passing).
- Tests: every `experiments/aesthetic/test_*.py` that mentions head_binding, fit_cli, score_cli, score_table or evaluate_cli (17 files) via `test_slot.py`, `-n 2`, basetemp under `.tmp/p3b7`: 642 passed, 2 skipped, 1 failed (my test's `shard=` keyword clash, fixed). After the fix and `ruff format`, rerun of `test_head_binding.py` + `test_score_cli.py`: 61 passed. Whole 17-file set not rerun after the one-line test fix and formatting (`not_run`; changes were a parameter rename and line wrapping).
- Lint: `ruff check`: All checks passed; `ruff format --check`: 3 files already formatted (after `ruff format` on `score_cli.py` and `test_head_binding.py`); `mypy` on the 3 files: no issues.
- Mutants (scratch copies, 7, all killed by the intended test): drop the `lacks` check in `cross_binding`; same in `score_cli` (bias, embedding_sha256); drop the stored-type check; drop the `embedding_shards` presence check; drop the whole stage/shard check; drop only the shard clause; drop only the stage clause. Control copy passed (only a teardown error from the copy's location).
- Changed: `head_binding.py`, `score_cli.py`, `test_head_binding.py`, this file. Scratch removed.
- Noticed, not done: `evaluate_cli` report has no wording that these two fields are fit-time claims (keys are exact); docs note at acceptance.

Current status: all three findings fixed or pinned; mutants killed.
What was already done: code, tests, lint, mutants, sibling audit above.
What the next agent must do: PM review and commit; decide on the `fit_claims_sha256` proposal; docs note at acceptance.
What must not be repeated: do not change `binding_sha256` or `EVIDENCE_KEYS`; do not run the mutant copies without `PYTHONSAFEPATH=1` and `tests/protected_names.py` (else the real tree is imported).
