# T-HEADBIND: score another dataset with a fitted aesthetic head of the same tower (decision 352)

Decision 352: a fitted aesthetic head may score another dataset's embeddings made by the same tower; bind the fitted head to the tower artifact and the head digest instead of the scored table, so candidate 1 (fitted on TAD66K) gets an AADB score. High-risk evidence binding (AGENTS.md section 13): pre-mortem, then build, then two reviewers of different families.

## Current binding

`experiments/aesthetic/score_cli.py:132-144`: for candidate 1, the fitted head record must carry `embedding_sha256` equal to the digest of the embedding table being scored and `profile_sha256` equal to the current profile hash, so a head fitted on the TAD66K embeddings refuses the AADB embeddings (STATUS: AADB part 3, candidate 1 blocked; candidates 2 and 3 scored: AADB Spearman 0.4856 and 0.3778).

## Invariants

- A head scores only embeddings produced by the same tower artifact (repository, revision, file hashes) and the same embedding settings (image preparation, dtype, normalization) it was fitted on; any difference is refused.
- The scored evidence names the head digest, the fit dataset and its embedding table digest, and the scored dataset and its embedding table digest; a same-dataset rescore keeps today's evidence bytes unless a field must be added (state which).
- No evidence file written before this change is reinterpreted; old head records without the new fields keep today's strict behaviour or are refused, never silently widened.

## Pre-mortem and Step 0 (Opus, read-only)

Scout (Opus 5.5, read-only, 19/11). Inspection: read-only project-Python script (scratch, removed) over `runs/t-aesthetic/profiles/`, `runs/t-aesthetic/state/{cand1,aadb-cand1}/`. Paths below are relative to the repository root; `S` = `experiments/aesthetic/`.

### Facts found (source-verified unless marked)

- **F1 Head record today** (`S/fit_cli.py:69-85`, one row, no schema metadata): `weights`, `bias`, `best_epoch`, `tune_mse`, `embedding_sha256` (fit table digest, `:34,76`), `profile_sha256` (whole fit profile, `:35,77`), `seed`, `epochs`, `learning_rate`, `batch_size`, `device`. **No tower identity, no embedding settings, no fit dataset digest.** The tower is bound only through the whole-profile hash, which also binds paths, so no other dataset can match.
- **F2 Score check** (`S/score_cli.py:132-144`): `embedding_sha256 == digest(scored table)` and `profile_sha256 == digest(current profile)`; `details = {dataset, embedding, head}` (`:105,117,136`) enters every score shard identity (`:213-221`) and the run `input_sha256` (`:423-427`). Scoring is `float32 features @ weights + bias` (`:266,288-291`); with `embedding_table_sha256` set, the embed stage and tower file check are skipped (`:112-114`), so scoring never loads or verifies the tower.
- **F3 Run metadata** is a strict key set: `S/score_table.py:15-27,60` (`set(run) != RUN_KEYS` refuses). Evidence copies selected keys (`S/evaluate_cli.py:66-103`); `aadb-cand2.json` has no fit/scored dataset distinction (only `score_input_sha256`, `profile_sha256`, `artifact_sha256` of *all* pins).
- **F4 Settings that change vectors** are `S/embed_cli.py:30-45` `embedding_stage_config` (`tower_kind`, `precision`, `max_image_pixels`, `storage_dtype`) plus tower artifacts `{id, revision, sha256}` (`:108`). Image preparation and normalization come from the pinned `preprocessor_config.json` (artifact `siglip2-preprocessor`, `S/local_models.py:72`) and `S/towers.py:29-37` (CLIP L2-normalized, SigLIP pooled raw); both are code paths selected by `tower_kind`. The installed `transformers`/`torch` versions are **not** recorded anywhere (resize kernels can change across versions; assumption, not verified).
- **F5 Embedding tables carry no metadata** (all four inspected: `metadata_keys []`). Tower identity lives only in shard states:
  - AADB `runs/t-aesthetic/state/aadb-cand1/embedding-shards/*.json` (8 states, current format): `artifacts` (siglip2-config/preprocessor/model, revision `e8e487298228002f3d8a82e0cd5c8ea9c567f57f`, sha256 `73477b47…`, `fb2817d3…`, `9f4f4a49…`), `config {max_image_pixels 8000000, precision float32, storage_dtype float16, tower_kind siglip}`, `dataset_sha256 88e96aea…`. Table `embeddings.parquet` sha `0ac0554c7025…` (1000 rows, `list<halffloat>`), equal to `scoring.embedding_table_sha256` in `aadb-cand1.json`.
  - TAD66K `runs/t-aesthetic/state/cand1/embedding-shards/*.json` (519 states, **legacy format**): `artifacts` (same three pins), `profile_sha256 6d5d7943…` (= `profiles/cand1-siglip2-head.json`, still that digest, no `storage_dtype` so float64), **no `config`, no `storage_dtype`**; `dataset_sha256 1da6faab…`. These shards assemble `embeddings.parquet` sha `9786430c…` (`list<double>`). `embeddings-f16.parquet` sha `c0b447c9…` (`list<halffloat>`) is not from shards; most likely `S/storage.py:34` `cast_embedding_table` of the float64 table (assumption: no cast record found under `runs/t-aesthetic/*.py`).
- **F6 Candidate 1 heads:** `cand1/head-e100.parquet` sha `56d274a9…` (fitted on float64 `9786430c…`, profile `cand1-e100.json` `a7718917…`, test Spearman 0.4752279586) and `cand1/head-f16-e100.parquet` sha `f471f45e…` (fitted on float16 `c0b447c9…`, profile `cand1-f16-e100.json` `56eaeea2…`, Spearman 0.4752254029). **`profiles/aadb-cand1.json` `paths.head_artifact` points to `aadb-cand1/head-e100.parquet`, a byte copy of the float64-fitted head**, while the AADB table is float16. Also `cand1-e100.json` declares `storage_dtype: float16` but its bound table is float64: a profile's declared settings can disagree with the table it scores.

### (1) Pre-mortem (failure → test that catches it)

| # | Way a cross-dataset binding goes wrong | Test |
|---|---|---|
| P1 | Tower revision or file differs (other siglip2 revision, re-quantized `model.safetensors`, edited `preprocessor_config.json`) but the head scores. | `test_cross_refuses_tower_artifact_change`: head binding vs scoring profile/shard artifacts differing in each of `revision`, `sha256` (one per artifact id incl. preprocessor), artifact id set; all refused. |
| P2 | Image preparation differs (`max_image_pixels`, preprocessor file, `transformers` resize kernel). | `max_image_pixels` and preprocessor sha in the binding (P1 covers file); `test_cross_refuses_setting_change[max_image_pixels]`. Library versions: not bound (Q3). |
| P3 | dtype / normalization drift: tower `precision` differs, stored type differs (float64-fitted head on float16 table: the live AADB profile today, F6), or `tower_kind` (CLIP normalized vs SigLIP raw). | `test_cross_refuses_setting_change[precision|tower_kind]`; `test_cross_refuses_stored_type_mismatch` uses the **actual** Arrow element type of both tables, not the profile's `storage_dtype` (F6 shows the profile can lie). |
| P4 | Head fitted on another candidate's tower (candidate 3 SigLIP 1 table; candidate 2 CLIP, same dimension or not). | `test_cross_refuses_other_candidate_tower`: binding from siglip1 pins vs siglip2 head; plus dimension check `len(weights) == embedding width` (`test_cross_refuses_width_mismatch`). |
| P5 | Stale or edited head file: weights edited after fit, binding columns edited to match the new tower, head swapped mid-run. | Head digest already in `details` and rechecked at `S/score_cli.py:412`; add `binding_sha256` column = SHA-256 of canonical binding JSON and recompute on read (`test_cross_refuses_edited_binding`); existing mid-run swap test stays green. Weight edits are only detectable by digest: evidence names the head digest (P7). |
| P6 | Profile change alters scoring on the cross path (profile hash no longer compared): scoring profile's `head` section disagrees with the head's own settings, or `embedding` section differs from what made the scored table. | `test_cross_refuses_head_settings_mismatch` (profile `head.{seed,epochs,learning_rate,batch_size}` must equal record); scored side binding is read from the scored table's shard states and must equal the profile's `embedding`/pins (`test_cross_refuses_profile_vs_shard_mismatch`). |
| P7 | Evidence cannot tell fit vs scored dataset (today's `aadb-cand2.json` shape). | `test_cross_evidence_names_both_sides`: report has `head_binding = {head_sha256, fit_embedding_sha256, fit_dataset_sha256, fit_profile_sha256, scored_embedding_sha256, scored_dataset_sha256, binding_sha256, fit_binding_source}`. |
| P8 | Resume/shard state keyed on the old binding: shards scored with head A resume under head B or after a binding change. | Cross path adds `head_fit_embedding` and `head_binding` to `details` → in shard identity; `test_cross_resume_refuses_changed_head` (write shards, swap head with same tower, expect "score shard state does not match"). |
| P9 | Old head records (no binding columns) silently widened to cross scoring. | `test_old_head_record_cross_refused` (record of F1 shape, other table digest → refused with "head predates tower binding"); `test_old_head_record_same_dataset_unchanged`. |
| P10 | Same-dataset rescore changes bytes (new keys leak into identity/run metadata) and invalidates existing shards and evidence. | `test_same_dataset_golden_bytes`: fixed tiny fixture; score table bytes, shard JSON and evidence JSON equal committed golden digests, generated once from `55f8ed0` code before the change. |
| P11 | Scored table not made by the declared tower (copied/cast table with a valid digest pin but no provenance). | Scored side must be proven by its shard states: every state's `artifacts`/`config` equal the binding, `output_sha256` matches, concatenated shard tables `.equals` the scored table (`test_cross_refuses_unproven_scored_table`: cast copy with no shards; shard tampered). |
| P12 | Old run metadata readers break (strict `RUN_KEYS`) or old score tables become unreadable. | `test_read_score_table_accepts_old_and_new_run_keys`; refusal for any other extra key. |

### (2) Minimal identifying fields (new columns of the head record, written by `fit_cli`)

- `tower_binding` (string, canonical JSON, `sort_keys`): `{"artifacts": [{"id","revision","sha256"} for embedding.artifact_ids, in profile order], "config": embedding_stage_config(profile) with "storage_dtype" replaced by the fit table's actual stored type name (from `check_readable_embedding`, `S/storage.py:26`)}`. Exactly the identity the embed stage already uses (`S/embed_cli.py:108,126-134`), so no new notion is invented.
- `binding_sha256` = SHA-256 of `tower_binding` bytes.
- `fit_dataset_sha256` = digest of `paths.dataset_table` at fit time.
- `fit_binding_source` = `"shards"` (fit table proven by current-format shard states, as P11) or `"declared"` (legacy shards or cast table: profile pins and settings only). TAD66K f16 will be `"declared"` (F5). See Q1.
- Kept unchanged: `embedding_sha256`, `profile_sha256`, all fit settings.

### (3) Metadata coverage

- Embedding tables: none (F5). AADB table: provable via its current-format shards (artifacts + config + dataset). TAD66K float64 table: shards carry artifacts and a profile digest (`6d5d7943…`, file still present), not `config`. TAD66K float16 table: no provenance beyond its digest.
- Candidate 1 TAD66K heads (F6): F1 fields only; no tower binding. Under invariant 3 neither can score AADB; a refit with the new code is required (CPU, `device: cpu` as both e100 fits were).

### (4) Build plan

1. `S/head_binding.py` (new, pure): `tower_binding(profile, table) -> dict`, `canonical(binding) -> bytes`, `prove_from_shards(shard_root, table, binding, chunk) -> bool` (all states current-format, equal `artifacts`/`config`, `output_sha256` ok, concat `.equals(table)`). No literals except schema key names (protocol-bound).
2. `S/fit_cli.py`: add the four columns (2); `fit_dataset_sha256` read before and rechecked after fitting like `:65-68`.
3. `S/score_cli.py:132-144`: same path = today's condition, untouched (`details` unchanged). Else cross path only if the record has all four columns, `binding_sha256` recomputes, record binding == scored binding (from current profile + actual stored type), scored table proven by `paths.embedding_shards` (P11), profile `head` == record settings, width matches; then `details["head_fit_embedding"] = record["embedding_sha256"]`, `details["head_binding"] = binding_sha256`; else refuse naming the first mismatch. Run metadata gains `head_binding` (dict of P7) only on the cross path.
4. `S/score_table.py:15-27,60`: accept `RUN_KEYS` or `RUN_KEYS | {"head_binding"}`; `S/evaluate_cli.py`: copy `run["head_binding"]` into the report when present (absent → same bytes).
5. **Profile key: none** (recommended): the head path already names the head explicitly and the record decides; no default is introduced. Alternative in Q2.
6. Tests: P1-P12 in `S/test_head_binding.py` (tiny synthetic tables, CPU, doubles labelled), Hypothesis property test on `canonical` (key order/whitespace invariance, any field change changes digest; `ci` profile). Golden bytes (P10) generated from `55f8ed0` before editing. Targeted mutants (3-10) on the new comparisons.
7. Docs at acceptance: `docs/implementation-notes.md` entry; T-AESAADB part 3 note.
8. Live run (CPU, after merge approval; profiles under `runs/t-aesthetic/profiles/`, new files, never overwrite): (a) `cand1-f16-e100-bind.json` = `cand1-f16-e100.json` with new `head_artifact` `runs/t-aesthetic/state/cand1/head-f16-e100-bind.parquet`; `.venv/Scripts/python.exe -B -m experiments.aesthetic --project-root . --profile runs/t-aesthetic/profiles/cand1-f16-e100-bind.json fit-head`; check weights and bias equal `head-f16-e100.parquet` (`f471f45e…`) exactly (deterministic seed, same device), else report; (b) `aadb-cand1-bind.json` = `aadb-cand1.json` with `runtime.device: cpu`, `head_artifact` → the new head, new `score_table`/`score_shards`/`evidence_report` (`evidence/aesthetic/aadb-cand1.json`), `head` section = record; then `... --profile runs/t-aesthetic/profiles/aadb-cand1-bind.json score` and `... evaluate`.

**Finish line (checkable):** P1-P12 tests pass through `test_slot.py`; golden-byte test equal to `55f8ed0` output; `ruff check`/`ruff format --check` clean; refit weights equal `f471f45e…` head; `evidence/aesthetic/aadb-cand1.json` exists with 1000 scored, `head_binding.fit_embedding_sha256 = c0b447c9…`, `scored_embedding_sha256 = 0ac0554c…`, `fit_binding_source = "declared"`; existing `aadb-cand2/3`, `cand1*` evidence untouched.

### (5) Questions (each with recommendation)

1. **Fit-side proof strength.** TAD66K float16 table has no shard provenance (F5), so the fit binding is the fit profile's declaration plus the table digest. *Recommend:* accept `"declared"` on the fit side, recorded in evidence as `fit_binding_source`; require `"shards"` proof on the scored side (cheap for AADB). Rejected alternative: rebuild proof for TAD66K (legacy shards → float64 → recast and compare `c0b447c9…`) in code; worth one manual check by the builder, logged in this file, not a code path.
2. **Opt-in profile key?** *Recommend:* none (the record and an explicit head path decide; old records stay strict). Alternative: required `scoring.head_scope` (`same_table` | `same_tower`), which forces edits to every profile, example and fixture.
3. **Library versions (`transformers`, `torch`) in the binding?** *Recommend:* not now; record them as an open risk in implementation notes (both embeddings were made in the same `.venv`; assumption), because no existing stage records them and adding them would refuse every existing table.

**Progress:** read sources and data (about 25 calls); section written; scratch `.tmp/hbind-pm/` removed.
