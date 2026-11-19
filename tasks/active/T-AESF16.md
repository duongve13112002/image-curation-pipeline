# T-AESF16: configurable storage dtype for T-AESTHETIC embedding tables

Kind: code. R-IDs: R-030, R-031, R-004; decision 333; standing rule S23. Edits left uncommitted.

## Step 0

Unknowns (ranked): (1) how a legacy float64 table reaches `score_cli`, which always calls `embed_profile` first (see Open issues); (2) whether the example digest is pinned elsewhere (grep: no); (3) none blocking. Plan: validator + example/harness value, `storage.py` (Arrow type map and reader check), explicit schema + dtype identity in `embed_cli.py`, reader checks, tests, mutants. Finish line: audit rows green, 0 failures, lint/mypy clean, mutants killed.

## Configuration impact

New profile value `embedding.storage_dtype` (`float32` | `float16`, required, no default, no source constant selecting it). The model still computes in `runtime.precision`. Literals: `WRITE_TYPES` in `storage.py` is `protocol-bound` (Arrow type names); `_READ_TYPES` (float16/32/64) is `protocol-bound` (legacy float64 stays readable).

## Research evidence

| Claim | Class | Source |
|---|---|---|
| pyarrow 26.0.1 has `pa.float16()` (`halffloat`), no `bfloat16` | experiment | PM check, re-run in the venv |
| `list<halffloat>` writes to Parquet as `fixed_len_byte_array(2)` with `Float16` logical type, reads back as `list<element: halffloat>`; schema `equals` the written one | experiment | `.tmp/aesf16/r.py` run (removed): printed the Parquet schema above and `r.schema.equals(t.schema) == True` |
| `to_pylist` returns Python floats exact for the half value (0.1 -> 0.0999755859375); `flatten().to_numpy(zero_copy_only=False)` gives `float16` | experiment | same run |
| Python float above 65504 becomes `inf` in a halffloat array (no error) | experiment | same run (`70000.0 -> inf`); hence the finite check before writing |

## Configuration audit

| Field | Validated config | Example profile | Non-default override test | Refusal test |
|---|---|---|---|---|
| `embedding.storage_dtype` | `profile.py` (`_object` exact keys + `WRITE_TYPES`) | `profile.example.json` = `float16`; harness `stage_harness.py` = `float16` | `test_embed_dtype.py::test_storage_dtype_override_changes_stored_type_and_halves_size` (float32 vs float16: stored type, shard record, size < 0.65x); `test_config_audit.py` override matrix uses `float32`; `test_profile.py::test_storage_dtype_accepts_each_arrow_native_value` | `test_profile.py::test_storage_dtype_refuses_unknown_values` (float64, bfloat16, FLOAT16, "", 16, None, list), `test_storage_dtype_has_no_silent_default`, `test_embed_dtype.py::test_unknown_storage_dtype_has_no_arrow_type` |

Literals in the changed path: `WRITE_TYPES`, `_READ_TYPES` protocol-bound; no `defect`.

## Behaviour

- `embed_cli.py` builds an explicit schema (identity/score/split types from the dataset table, `embedding` = `list<float>` or `list<halffloat>`), rounds through numpy in the configured dtype, refuses non-finite values after rounding (half-precision overflow), records `storage_dtype` in the shard identity (pending and state JSON), refuses a pending or state record with another or missing dtype (`_require_recorded_dtype`), and refuses a shard Parquet whose stored type differs.
- `fit_cli.py`, `score_cli.py` call `check_readable_embedding` (list of float16, float32 or float64, else refused) and keep casting to float32 (`np.asarray(..., dtype=np.float32)`). `evaluate_cli.py` and `judge_pilot.py` read no embedding column (score/dataset tables only): unchanged.
- Tests: `test_embed_dtype.py` (new, 7 tests, tiny real SigLIP on CPU), `test_fit_cli.py` (float16/32/64 fit the same head; non-float column refused), `test_score_cli.py` (candidates 2-5 x float64/float32/float16 tables), `test_profile.py`, existing tests updated for the new key.

## Checks (actual)

- `test_slot.py ... pytest experiments/aesthetic tools/ci/tests/test_workflow_and_assert.py -n 2 -rs`: 427 passed, 5 skipped (4 data/checkpoint absent: `test_datasets.py:39`, `test_qjudger.py:69`, `test_v25_head.py:37`; 2 symlinks unavailable `test_judge_pilot.py:343`), 1 warning (the expected half overflow cast in the refusal test). The same suite passed 412 + 5 before the last test additions.
- `ruff check experiments/aesthetic`: All checks passed. `ruff format --check experiments/aesthetic`: 63 files already formatted. `mypy --platform linux --follow-imports=silent` on the 10 changed Python files: Success, no issues (the repo mypy config does not list `experiments/`, so files were passed explicitly).
- `tests/profile/test_config_key_effect.py` and the configs sweep do not cover the experiment profile (grep: only `tools/ci/tests/test_workflow_and_assert.py` names the path; run). No pinned example digest changed.
- `not_run`: GPU, real tower, any re-embedding, the metric change float32 vs float16 (a later run worker).

## Mutants (scratch copy `.tmp/aesf16/mut`, imports verified from the copy)

| Mutant | Killed by |
|---|---|
| `storage.py` float16 -> `pa.float32()` | `test_storage_dtype_override_changes_stored_type_and_halves_size`, `test_shard_file_with_a_different_stored_type_is_refused` |
| `embed_cli.py` finite check removed | `test_value_outside_the_storage_range_is_refused[float16-True]` |
| `embed_cli.py` dtype record check disabled | `test_resume_refuses_a_shard_written_with_another_dtype`, `test_resume_refuses_a_pending_shard_with_another_dtype` |
| `storage.py` reader type check removed | `test_fit_refuses_a_non_float_embedding_column` |
| `profile.py` validator allowlist removed | `test_storage_dtype_refuses_unknown_values[float64]`, `[FLOAT16]` |
| `embed_cli.py` shard stored-type check disabled | `test_shard_file_with_a_different_stored_type_is_refused` |

(An earlier run of the same mutants imported the unmutated package and all survived; discarded, rerun with the scratch path first on `sys.path` and an assertion on the import origin.)

## For the PM: profiles under `runs/t-aesthetic/profiles/` (not edited): see Round 2 below

## Open issues

- **Closed in Round 2** (legacy candidates 1-3 and `score_cli`): `score_cli.py` runs `embed_profile` before reading the table. The shard identity contains the profile hash, so adding the key to a legacy profile already invalidates its old shards, and an old shard record has no `storage_dtype`, so `embed_profile` now refuses it ("written with storage dtype None"). `fit_cli.py` reads the float64 table directly (tested). Scoring an existing candidate table without re-embedding therefore needs a PM decision (for example score with the table only, or accept this refusal and re-embed in float16). Not done: out of scope.
- The float16 vs float32 metric change is not measured here.

Noticed, not done: `.venv` is absent from worktrees (used the main checkout's venv, as `.agents/project.json` binds it).

## Handoff

- **Current status:** implemented and checked; edits uncommitted in worktree `aesf16`.
- **What was already done:** field + validator + example/harness; `storage.py`; explicit write schema, dtype in shard identity and resume refusal; reader checks; tests and mutants above; `.tmp/aesf16/` removed.
- **What the next agent must do:** the PM adds `storage_dtype` to the six run profiles, decides the legacy-score question above, then a run worker measures float16 vs float32 on candidate 1.
- **What must not be repeated:** the mutant run must import from the scratch copy (verify `__file__`); do not infer the dtype from existing tables.

## Round 2: stage-scoped identity and scoring from a bound table (R-031, R-030, R-004; decisions 333, 335)

PM decision pending user review: the choices marked (P) below.

**Embedding stage identity** (`embed_cli.embedding_stage_config`, plus fixed parts of the shard identity). A shard record now holds `stage`, `shard`, `dataset_sha256`, `artifacts` (id, revision, sha256), `image_sha256` (also fixes the shard layout), `storage_dtype` and `config`:

| Field | Why it enters |
|---|---|
| `embedding.tower_kind` | selects the pooling path of the tower |
| `runtime.precision` | the tower computes in it |
| `runtime.max_image_pixels` | decides which images are accepted (the brief lists image limits) |
| `embedding.storage_dtype` | the stored column type |
| dataset table SHA-256, pinned artifacts, image hashes | inputs of the vectors |

Excluded (P): `head.*`, `scoring.*`, `metrics.*`, `vlm.*`, `qjudger.*`, `download.*`, later-stage paths (cannot change a vector); `runtime.device`, `batch_size`, `decode_workers`, `shard_size`, `vram_budget_bytes` (placement and scheduling). `runtime.device` was first included, then removed: a head refit on CPU (decision 335) must reuse GPU-made vectors, and `test_score_device_and_vram_budget_reach_the_budget_enforcer` needs a device change to reach the scorer. CPU versus GPU kernel rounding is an unmeasured assumption. The whole-profile-file hash is gone from the identity (a profile file edit no longer invalidates shards); `profile_path` stays in the signature, unused by the embedder.

**Reuse field:** `scoring.embedding_table_sha256` (required; `null` = embed as before; a lowercase SHA-256 = skip `embed_profile`, refuse unless `paths.embedding_table` is a regular file with that digest, exactly the columns `identity, split, score, embedding`, a float16/32/64 list column, and the same identity set as the dataset table; must be `null` for candidates 4-5). Validated in `profile.py`, `null` in `profile.example.json` and `stage_harness.py`. The dtype is never inferred. `storage.cast_embedding_table(source, destination, dtype, chunk_bytes=)` writes a float16 or float32 copy without the model (Arrow cast, finite check, new file only) and returns the copy's SHA-256 (pyarrow 26.0.1: float64 to halffloat cast works and silently overflows to `inf`; checked by experiment).

**Configuration audit (new field):**

| Field | Validated config | Example | Override test | Refusal test |
|---|---|---|---|---|
| `scoring.embedding_table_sha256` | `profile.py` | `null` in example and harness | `test_embed_reuse.py::test_reuse_with_the_right_digest_scores_without_the_embedder`, `test_legacy_float64_table_is_reused_by_digest`; `test_config_audit.py` override matrix (`"c" * 64`) | `test_profile.py` (malformed digests, non-null for candidate 4, missing key), `test_reuse_with_a_wrong_digest_is_refused`, `test_reuse_refuses_a_table_missing_a_dataset_identity` |

Literals: the `{identity, split, score, embedding}` column set is protocol-bound (the embedder's own schema). No `defect`.

**Tests:** `test_embed_reuse.py` (new, 8): stage config field set; head/scoring change keeps shards (no shard recomputed, records unchanged) while `precision` invalidates; reuse scores with the embedder double never called; wrong digest refused; missing identity refused; legacy float64 table reused by digest; float16 cast copy refits and scores by digest; cast refuses half overflow. `test_embed_cli.py` end of the resume test now asserts a profile-file edit is accepted and a `precision` change is refused.

**Checks:** `pytest experiments/aesthetic tools/ci/tests/test_workflow_and_assert.py -n 2 -rs`: 446 passed, 5 skipped (same 5 as round 1: absent label files, checkpoint and upstream source, symlinks), 1 expected overflow RuntimeWarning. `ruff check experiments/aesthetic`: All checks passed. `ruff format --check experiments/aesthetic`: 64 files already formatted. `mypy --platform linux --follow-imports=silent` on the 12 changed Python files: no issues. `not_run`: GPU, real tower, any re-embedding, the float16 metric comparison.

**Mutants (scratch copy, import origin asserted):**

| Mutant | Killed by |
|---|---|
| identity set gains `head.epochs` | `test_stage_config_lists_exactly_the_vector_changing_fields`, `test_head_only_change_keeps_embedding_shards_valid`, `test_tiny_tower_interrupted_shards_resume` |
| digest check disabled | `test_reuse_with_a_wrong_digest_is_refused` |
| embedder skip removed (`if True`) | `test_reuse_with_the_right_digest_scores_without_the_embedder` and 4 more |
| `precision` dropped from the identity | `test_stage_config_lists_exactly_the_vector_changing_fields`, `test_head_only_change_keeps_embedding_shards_valid` |

### PM note: keys per profile in `runs/t-aesthetic/profiles/` (not edited)

Table digests read from `runs/t-aesthetic/state/candN/embeddings.parquet` on 2026-11-19 (read-only; all `list<double>`, 66,327 rows): cand1 `9786430ccaeb775ff7ee73246f5c7f0d6db97a27162700cb39128b17ff585e6d` (465,348,483 bytes), cand2 `564812657a04bd197aab61eae6e925b8396154b7372aabb5adb2034d6aa2ecc0`, cand3 `085d40298a74400c46b729b28e523ee95b15927bc07310eaa2895cbab8a358eb`. Re-hash before use if a run still writes them.

Old embedding shard records (`profile_sha256`, no `storage_dtype`) are refused by the new embedder, so every existing profile of candidates 1-3 must score through the digest; none may reach `embed_profile`.

1. **cand1 refit at 100 epochs, reusing its table** (new copy of `cand1-siglip2-head.json`): `head.epochs` = `100`; `runtime.device` = `"cpu"` (fit and score both read it; decision 335); `embedding.storage_dtype` = `"float16"` (required, not used while the digest is set); `scoring.embedding_table_sha256` = the cand1 digest; `paths.embedding_table` unchanged. New outputs, because the fit refuses an existing head and the score state is bound to the old profile: `paths.head_artifact` `runs/t-aesthetic/state/cand1/head-e100.parquet`, `paths.score_table` `.../scores-e100.parquet`, `paths.score_shards` `.../score-shards-e100`, `paths.evidence_report` `evidence/aesthetic/cand1-e100.json`; new `scoring.run_id`. Run `fit` then `score` with that one profile file (the head record binds the profile file hash).
2. **float16-cast copy of the cand1 table:** offline script kept under the worker's `.tmp/`, run as `python -B script.py` with `PYTHONPATH` = the worktree root (not `-I`):
   `from pathlib import Path; from experiments.aesthetic.storage import cast_embedding_table; print(cast_embedding_table(Path("runs/t-aesthetic/state/cand1/embeddings.parquet"), Path("runs/t-aesthetic/state/cand1/embeddings-f16.parquet"), "float16", chunk_bytes=1048576))`
   It prints the copy's SHA-256 (refuses an existing destination and any value that overflows half precision). Second copy of the cand1 profile: as item 1 with `paths.embedding_table` = `runs/t-aesthetic/state/cand1/embeddings-f16.parquet`, `scoring.embedding_table_sha256` = the printed digest, `embedding.storage_dtype` = `"float16"`, `head.epochs` = `100`, `runtime.device` = `"cpu"`, its own `head-f16-e100.parquet`, `scores-f16-e100.parquet`, `score-shards-f16-e100`, evidence `cand1-f16-e100.json`, new `run_id`. Memory: `fit_cli` converts rows with `to_pylist` (about 76M Python floats for this table; unchanged behaviour, not measured here).
3. **cand2 and cand3 (head and table unchanged):** add `embedding.storage_dtype` = `"float16"` and `scoring.embedding_table_sha256` = their digests above, nothing else; they score from the existing tables without `embed_profile`. Profiles without the two keys are refused.
4. **`dataset.json`, `pilot-smoke.json`, `pilot.json`** (embedding sections, candidate 1 by default): add `embedding.storage_dtype` and `scoring.embedding_table_sha256` (`null` unless a finished table exists). `tad66k-labels.json` has no embedding or scoring section: unchanged.

Noticed, not done: `embed_profile` keeps an unused `profile_path` parameter (callers and tests pass it); `fit_cli` still hashes the whole profile file into the head record, which is why the refit and rescore must share one profile file.

## Handoff (round 2)

- **Current status:** implemented and checked; uncommitted in worktree `aesf16`.
- **What was already done:** stage-scoped identity, `scoring.embedding_table_sha256` with digest, columns and identities check, `cast_embedding_table`, tests, mutants, a note in `docs/implementation-notes.md`; `.tmp/aesf16/` removed.
- **What the next agent must do:** the PM decides the (P) points (device excluded from the identity) and edits the run profiles per the note; a run worker refits cand1 at 100 epochs on CPU from the digest-bound table, makes the float16 copy, refits and scores both.
- **What must not be repeated:** do not re-embed the legacy tables; do not infer a dtype from a table; do not hash the whole profile file into the embedding identity.

## Round 3 (two P3 findings, Gemini review PASS; R-031, R-030; decisions 333, 340)

- **`cast_embedding_table` temporary:** the write and the `os.replace` run in `try/except BaseException` that unlinks the temporary and re-raises, so an interrupted run leaves nothing. A temporary that exists before the call is refused with `temporary file <path> already exists; remove it and rerun`, checked before the source is read: nothing proves who wrote it, so it is never replaced or deleted. Tests: `test_interrupted_cast_leaves_no_temporary_and_the_rerun_succeeds` (simulated failure after partial bytes, then a rerun succeeds with the right digest), `test_cast_refuses_a_stale_temporary_and_leaves_it_alone`.
- **Reuse column check:** `test_reuse_refuses_a_table_missing_a_required_column_even_with_the_right_digest[split|score]` (the digest is the file's own; the embedder double records no call; error `reused embedding table columns are invalid`).
- **Checks:** `pytest experiments/aesthetic -n 2 -rs`: 435 passed, 5 skipped (same 5), 1 expected overflow warning. `ruff check`: All checks passed. `ruff format --check`: 64 files already formatted. `mypy --platform linux --follow-imports=silent` on `storage.py` and `test_embed_reuse.py`: no issues. Mutant (cleanup `unlink` replaced by `pass`, scratch copy, import origin asserted): killed by `test_interrupted_cast_leaves_no_temporary_and_the_rerun_succeeds`.
- **Handoff labels:** Current status: done, uncommitted. Already done: both findings fixed and tested. Next agent: none required. Must not be repeated: do not delete or overwrite a stale temporary automatically.
