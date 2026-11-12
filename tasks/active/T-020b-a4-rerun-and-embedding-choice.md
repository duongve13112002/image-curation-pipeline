# T-020b: A4 rerun with more data, and the main embedding as a profile choice

## Task brief

- **Task name:** T-020b (decision 156). Kind: feature. R-IDs: R-004, R-007, R-008, R-014, R-037.
- **Responsible role:** dev worker (worktree `.tmp/worktrees/t020b`, branch `t020b` from `af5342e`).
- **Task difficulty and assigned model:** set by the PM (not claimed here).
- **Current status:** (a) to (d) are done. The GPU smoke ran for both models, and the GPU is back at 0 MiB with nothing running. (e) waits for the user's Q1 to Q3 and new gold. The run-1 pin is `evidence/a4/split_pin_run1.parquet`.
- **What was already done:** T-020a (A4 harness, Qwen adapters, set-valued `SLOT_ADAPTERS`, `EMBEDDING_TEXT_PAIRS`, `embedding.bakeoff.*`), run 1 verdict "no winner" (`evidence/a4/report.md`).
- **Expected output:** (A) the main embedding switchable by profile and runnable through the normal S2/S3 stages; (B) the A4 rerun on an enlarged gold set under a rule recorded before the run.
- **Constraints:** `dataset/` read only; no `.secrets/`; GPU only after the PM's peer notice; stop only own PIDs.
- **What must not be repeated:** the run-1 GPU passes on the same 936 images as "new evidence"; a rule or metric change after new numbers exist.
- **Ignored evidence paths:** `runs/a4/` (run-1 profiles and logs, Git-ignored; tracked copies in `evidence/a4/`); `.tmp/T-020b/approach-note.md` (this Step 0's evidence).

## Step 0 (2026-11-12; full evidence in `.tmp/T-020b/approach-note.md`)

### 1. Unknowns and failure modes (ranked)

1. **Gold is exhausted (experiment, `.tmp/T-020b/gold_count.py`):** 43 folders, 936 images, 1140 keyword units, 47 keywords, 34 keyword components = everything run 1 used (19 dev + 15 test groups). No group can be added from gold; a rerun on the same images is a re-analysis, not more data.
2. **Power (estimate, normal approximation from the published interval, SE 7.19 at 19 dev groups):** 80 % power needs about 79 dev groups at the dev estimate (-9.9), 37 at -14.5 (mean of dev and test), 21 at the test estimate (-19.5); today's power at -9.9 is about 28 %. In folders: about 36 to 120 new independent folders (about 1,000 to 3,300 images). Assumptions listed in the note.
3. **Split reshuffle:** `assign_split` shuffles all blocks with one stream (`ground_truth/split.py:86`); adding folders can move old (seen) components across sides. Needs pinned sides.
4. **Silent reuse of fitted values:** `concepts.health.*` fitted from SigLIP S3 scores carry no model identity (fit record, `fitted_origin`); a Qwen profile extending `curation.dev.fitted.yaml` would read them. The router calibrator is already bound (`router/calibrator.py:135`).
5. **Coupled keys, late failure:** a switch must change `embedding.main_model.chosen`, `concepts.text_model`, `embedding.query_instruction`, `concepts.query_text.lowercase` and the query form together; overlays cannot carry them; the text-twin pair is checked only when S3 loads. A switch also reruns all S2 slots (one S2 stage hash).

### 2. Questions (ranked; each with a proposal)

1. **(user) More labelled folders:** recommend at least about 36 new concept folders with new keywords and `info.txt` (about 1,000 images); about 120 for 80 % power at the dev estimate. None: close A4 as "no winner", SigLIP 2 stays (decision 156 default).
2. **(user) Metric siblings (F8, decision 81):** recommend primary `keyword@1` with the image's other gold keywords removed from the competitors (`embedding.bakeoff.primary.siblings: exclude`), recorded before the run; the old form reported beside it. Rest of the rule unchanged.
3. **(user) Pooled verdict and the second look:** recommend the verdict on old + new gold with old components pinned to their sides; new-only numbers reported as a reading; the report states the second look.
4. **(PM) Ownership:** binding embedding-dependent fitted values to the model touches T-022's `fit/` and `rules.py`; recommend this task adds it, coordinated with T-022.
5. **(PM) S2 single stage hash:** recommend out of scope (Noticed, not done); follow-up only if model switching becomes frequent.

### 3. Plan and finish line

Exists: both adapters and the S2/S3 registry; S3 refuses stale S2 shards; S6 refuses a calibrator of another model; A4 harness. Missing: the one-place switch, the load-time pair rule, the fitted-value binding, pinned split, the sibling option, more gold.

Steps:
- **(a) Profile choice (CPU):** `configs/curation.dev.qwen3vl.example.yaml` (extends the dev example; the A4 Qwen arm values), coupled-key comments in `curation.example.yaml`; rule `main_text_pair` at load; tests (override and refusal per audit row); docs S2/S3/config.
- **(b) Fitted-value binding (CPU, if Q4 = this task):** model field in the fit record; `fitted_origin` refuses a mismatch; tests.
- **(c) Rerun harness (CPU):** `ground_truth.split.pinned` with tests; `embedding.bakeoff.primary.siblings` if Q2 = yes; cluster-bootstrap per-arm intervals in the report (F7); rerun profiles with SHA-256 listed here.
- **(d) GPU pipeline smoke (after the PM's peer notice):** S2 one shard + S3 per model through the stage CLIs; `nvidia-smi` before and after each job.
- **(e) Rerun (when the new gold exists):** SigLIP then Qwen, one heavy model at a time (VRAM peaks 1958 / 5314 MiB of 8151); `compare`; `evidence/a4/report-rerun.md`. Expected GPU time about 25 min at 2,000 images, about 40 min at 4,300.

Finish line (checkable): `test_slot.py -- python -m pytest tests/profile tests/gpu_pass tests/concepts tests/embedding_eval tests/ground_truth tests/fit -q` green once after the last edit; `ruff check` and `ruff format --check` clean; both dev profiles load and give S2 main-slot adapters `siglip2_vision` / `qwen3vl_embedding_vision` with different stage hashes; a mismatched text twin and a SigLIP-fitted health value under the Qwen profile are refused at load; the GPU smoke log shows one shard of S2 + S3 per model with VRAM back to baseline; the rerun report names a winner by the recorded rule or states "no winner", or (no new gold) step (e) is `not_run: no new labelled folders` and SigLIP 2 stays.

### Research required before code

| item | status |
|---|---|
| Split, verdict, readers of the main embedding, fitted-value provenance | answered (source-verified at `af5342e`, note section 3) |
| Power method | estimate with stated assumptions (note section 1); no external number |
| Qwen loader, pooling, prompt | N152, N154 (reused, not re-read) |
| Intervals and bootstrap | N153 (reused) |

### Configuration impact

Existing keys reused: `embedding.main_model.chosen`, `concepts.text_model`, `embedding.query_instruction`, `embedding.concept_queries`, `embedding.query_pooling`, `concepts.query_text.lowercase`, `models.qwen3-vl-embedding-2b*.{batch_size,vram_gb}`. New: rule `main_text_pair`; `fitted` record field for the embedding model; `ground_truth.split.pinned`; `embedding.bakeoff.primary.siblings` (if approved). Audit rows (validation, both examples, override and refusal tests): note section 3. Retained literals: the adapter pair table (protocol-bound), the A4 Qwen arm values in the dev variant (configurable, experiment-sourced).

## Steps

PM approval 2026-11-12: steps (a) to (d) approved; (e) waits for the user's Q1 to Q3. Q4: the fitted-value fix is done here. Q5: the S2 stage-hash split is a follow-up (below). Q2 and Q3 are built as profile options whose example values keep the pre-registered rule: **PM decision pending user review** (`embedding.bakeoff.primary.siblings: count`, `embedding.bakeoff.verdict_on: pooled`).

1. **(a) Profile switch (CPU, done).** `configs/curation.dev.qwen3vl.example.yaml` (extends the dev example; chosen, text twin, query instruction, `lowercase: false`); rule `main_text_pair` (load-time adapter twin check; repository, revision and dim stay S3's check, see implementation notes). Probe: all three example profiles load, the Qwen file resolves to `qwen3vl_embedding_vision` / `qwen3vl_embedding_text`.
2. **(b) Fitted-value binding and (c) options (CPU, code done).** Fit record field `embedding_model`; `fitted_origin` refuses a mismatch; `ground_truth.split.pinned` with `pin-split` CLI; `embedding.bakeoff.primary.siblings`, `embedding.bakeoff.verdict_on`; per-arm group-bootstrap intervals. `tests/embedding_eval tests/ground_truth tests/fit`: 493 passed, 1 skipped (existing fixtures given the new required keys). Next: new tests per audit row, then the other suites.
3. **Tests per audit row, lint, types (done).** New: `tests/profile/test_t020b_profile.py`, `tests/fit/test_t020b_fitted_binding.py`, `tests/ground_truth/test_t020b_pins.py`, `tests/embedding_eval/test_t020b_options.py` (59 passed). `ruff check src tests`: "All checks passed!"; `ruff format --check src tests`: "338 files already formatted" (formatter hunks applied with Edit); mypy on the changed packages and tests: no issues. Next: mutants on a scratch copy, docs, then the full suites once.
4. **Mutants (done; scratch copy `.tmp/T-020b/mut`, never in place, each file restored byte for byte and compared).** 8 mutants, targeted tests through `test_slot.py`: 7 killed on the first pass; M4 survived. Its new test `test_pinned_dev_images_count_toward_the_dev_fraction` was added, and the rerun killed M4.

   | # | file | mutation | result |
   |---|---|---|---|
   | M1 | `profile/rules.py` | text-twin check `got != wanted` → `==` | killed |
   | M2 | `profile/rules.py` | embedding binding `if current != fitted:` → `if False:` | killed |
   | M3 | `ground_truth/split.py` | pinned block appended to the free blocks | killed |
   | M4 | `ground_truth/split.py` | pinned dev images not counted (`dev_images = 0`) | survived, then killed by the new test |
   | M5 | `embedding_eval/compare.py` | sibling option inverted | killed |
   | M6 | `embedding_eval/compare.py` | unpinned scope `not in` → `in` | killed |
   | M7 | `ground_truth/config.py` | pin digest left out of the stage hash | killed |
   | M8 | `fit/evidence.py` | `embedding_model` not written to the fit record | killed |
5. **Docs (done).** S2 (the switch, coupled keys, single-hash cost), S3 (load-time pair rule, fitted binding), G (pinned split, `pin-split`, the `split.pinned` audit row), contracts (split pins table), implementation notes (T-020b section), N151 (embedding binding). No note was added, so the notes index is unchanged.

## Follow-up (Q5, not done here)

S2 has one stage hash over all slots, so a main-model switch also reruns SSCD and every head. Splitting the hash per slot is a separate task, worth doing only if switching becomes frequent (PM, 2026-11-12).

## Configuration audit

Example profiles: `configs/curation.example.yaml` (sha256 `92b66d0d…`) holds every new key; `curation.dev.example.yaml` (unchanged, `50a65cec…`) inherits them; `configs/curation.dev.qwen3vl.example.yaml` (new, `1767ea64…`) is the switched profile.

| setting | validation | example values | override test | refusal test | class |
|---|---|---|---|---|---|
| `embedding.main_model.chosen` | existing key; rule `main_text_pair`: adapter must be a main-embedding adapter | SigLIP (base, dev); `qwen3-vl-embedding-2b` (Qwen dev) | `test_the_qwen_dev_profile_switches_the_main_embedding_through_s2_and_s3` | `test_a_main_model_that_is_not_a_main_embedding_adapter_is_refused` | configurable |
| `concepts.text_model` | rule `main_text_pair`: a `models` key whose adapter is the main adapter's twin | `siglip2-so400m-text`; `qwen3-vl-embedding-2b-text` | same as above; control in `test_a_switch_that_forgets_the_text_side_is_refused_at_load` | `test_a_switch_that_forgets_the_text_side_is_refused_at_load`, `test_a_text_model_that_is_not_a_key_is_refused` | configurable |
| `embedding.query_instruction`, `concepts.query_text.lowercase` | existing validation, unchanged | dev values; Qwen dev `null`, `false` | `test_the_qwen_dev_profile_switches_the_main_embedding_through_s2_and_s3` | existing T-020a and T-009 refusals (unchanged) | configurable |
| fit record `embedding_model` | written by the fit mode; `fitted_origin` compares (model, repository, revision) for `concepts.health.*` and `router.*` | written per fit run; no profile value | `test_health_values_fitted_on_the_chosen_model_load`, `test_values_independent_of_the_embedding_need_no_binding` | `test_a_profile_that_switches_the_main_model_is_refused_naming_both`, `test_another_revision_of_the_same_model_is_refused`, `test_a_record_that_names_no_embedding_model_is_refused` | artifact-bound |
| `EMBEDDING_FITTED_PREFIXES` | constant (`concepts.health.`, `router.`) | n/a | covered by the rows above | covered by the rows above | protocol-bound |
| `ground_truth.split.pinned` | null or project-relative path; the table checked on read; required key | `null` (all three) | `test_pinned_folders_keep_their_side_and_new_folders_are_split`, `test_a_build_keeps_the_pinned_sides_after_gold_grows_and_the_pin_enters_the_stage_hash`, `test_a_non_default_option_reaches_the_config` | `test_a_pinned_value_that_is_not_a_project_relative_path_is_refused`, `test_a_missing_pinned_key_is_refused_not_defaulted`, `test_a_bad_pin_table_is_refused`, `test_a_missing_unreadable_or_outside_pin_file_is_refused`, `test_a_build_with_a_pin_gold_cannot_keep_is_refused_before_any_write`, `test_a_missing_option_is_refused_not_defaulted[pinned]` | configurable |
| `embedding.bakeoff.primary.siblings` | enum `count`/`exclude`; `exclude` only at keyword level; required | `count` (PM decision pending user review) | `test_the_sibling_option_decides_whether_a_sibling_counts_as_a_miss`, `test_a_non_default_option_reaches_the_config`, `test_the_options_accept_non_default_values` | `test_a_bad_option_is_refused_naming_the_key`, `test_a_bad_or_missing_option_is_refused_naming_its_key`, `test_a_missing_option_is_refused_not_defaulted[siblings]` | configurable |
| `embedding.bakeoff.verdict_on` | enum `pooled`/`unpinned`; `unpinned` needs a pin; required | `pooled` (PM decision pending user review) | `test_the_unpinned_scope_scores_only_the_folders_added_after_the_pin`, `test_the_unpinned_scope_loads_with_a_pin` | `test_a_bad_option_is_refused_naming_the_key`, `test_a_missing_verdict_scope_is_refused_not_defaulted`, `test_pinned_folders_must_come_exactly_with_the_pin_setting` | configurable |
| per-arm group interval | no new key: `embedding.bakeoff.bootstrap.{resamples,seed}`, `ground_truth.intervals.confidence` | unchanged | `test_the_group_interval_is_the_bootstrap_of_the_rate_and_holds_it`, `test_every_arm_rate_carries_a_group_interval_and_the_report_shows_the_options` | existing bootstrap refusals | configurable (reused) |
| Qwen `batch_size`, `vram_gb` | existing registry values, unchanged | from the dev example | n/a (unchanged) | n/a | configurable |
| pin table columns, `PIN_MAX_BYTES`, metric names `keyword`/`keyword-nosib` | wire constants | n/a | round trip test | `test_a_bad_pin_table_is_refused` | protocol-bound |

## Tests (T-022 tests rerun: all of `tests/fit`, including `test_fit_run.py`, `test_fit_inputs.py`, `test_fit_profile.py`, `test_fit_intervals.py`)

- **Final run (once, after the last code edit):** `test_slot.py -- python -m pytest tests/embedding_eval tests/gpu_pass tests/concepts tests/fit tests/profile tests/ground_truth tests/router/test_s6_settings.py tests/vlm/test_vlm_secret.py -n 2 -q -p no:cacheprovider` (this covers the configs sweep and `test_config_key_effect`): **2709 passed, 11 skipped, 7 warnings in 385.86 s** (torch.jit deprecation warnings). `ruff check src tests`: "All checks passed!"; `ruff format --check src tests`: "338 files already formatted".
- `test_evidence_hash_scopes`, `test_json_depth`, the "digest-pin" suites: **not present in this tree** (no file or function matches; the names come from the generic brief-lint list). The configs sweep (`rg -l "configs/" tests`) and `tests/profile/test_config_key_effect.py` ran.
- `tools/ci/tests`: `not_run` (no CI file and no tree list changed).
- `not_run`: step (d) GPU smoke (waiting for the PM's peer notice); step (e) rerun (waiting for Q1 to Q3 and new gold).

## Step (d) GPU pipeline smoke (2026-11-12, PM start notice sent; `purpose: smoke`, outputs never enter thresholds, calibration or the bake-off)

**Gate 1, pin (done before any GPU job):** `python -m curation.ground_truth pin-split --profile runs/t020b/smoke.siglip.yaml --project-root . --out .tmp/worktrees/t020b/evidence/a4/split_pin_run1.parquet` (project root = the main checkout, which holds `dataset/` and `models/`; code from this worktree). Output "pinned 43 folders {'dev': 26, 'test': 17}". The new tracked file is `evidence/a4/split_pin_run1.parquet`, sha256 `6b9fdedabe4d18920c20108cd1fc29d234b19780b25dfa1fac6955b6bf95a49a`. A check (`.tmp/T-020b/check_pin.py`) shows it equals the build's split and reproduces run 1: images `{'dev': 472, 'test': 464}`, groups `{'dev': 19, 'test': 15}`, the same as `evidence/a4/a4_numbers.md`.

**Gate 3, profile digests (in place of `run_approval_gate.py`, T-TOOL-4 D7), recorded before the first job:**

| file | sha256 |
|---|---|
| `runs/t020b/smoke.siglip.yaml` (extends the worktree's `configs/curation.dev.example.yaml`) | `9b2bb706c8e993a54efb2fb8c727a8d7f1463bcb7aa34fc3e616aa650b5c8571` |
| `runs/t020b/smoke.qwen.yaml` (extends `configs/curation.dev.qwen3vl.example.yaml`) | `dd304493d8ddff558c7368d5d5b386715c33815c97fd3bf35209fb5dfde794f0` |
| `configs/curation.example.yaml` / `curation.dev.example.yaml` / `curation.dev.qwen3vl.example.yaml` | `92b66d0d…` / `50a65cec…` / `1767ea64…` |
| `runs/t020b/drive.py` (copy of `runs/a4/drive.py`, unchanged) | `1bf62f8d8492bfd71ab0f1fd3f411e6b10966f6c4b7eb0e8178c4be2b2062e7a` |

The smoke profiles fill only resource and runtime keys: run 1's `a4.base.yaml` values, plus `model_store.download.enabled: false`. The fill blocks of the two files are byte-identical (diff). There are two deviations from run 1. First, every dev head stays on. Second, `runtime.shard_size: 1500` holds the whole gold source (1417 files) in one S2 shard, because S3 needs every S2 shard of a source (`concepts/inputs.py` `plan_s2`), so "one shard plus S3" means the whole source.

**Run (GPU live, 14:22 to 14:30 +07:00).** Environment: project root = the main checkout; `PYTHONPATH=<worktree>/src`; `PYTHONNOUSERSITE=1`; `HF_HUB_OFFLINE=1`; `TRANSFORMERS_OFFLINE=1`; `TEMP`, `HF_HOME`, `TORCH_HOME` and `XDG_CACHE_HOME` under `.tmp/T-020b/`. Commands: `python -B runs/t020b/drive.py {decode|gpu --max-shards 1|concepts} --profile runs/t020b/smoke.<model>.yaml --project-root . --run-id <id> --out runs/t020b/stage_<job>.json`. Every GPU job had `nvidia-smi` before and after it (`runs/t020b/vram_log.txt`); one job ran at a time, and the next started only after the reading was back at baseline.

| job | wall s | result | sampled peak MiB | worker-reported peak MB | VRAM before / after (MiB) | holders after |
|---|---|---|---|---|---|---|
| decode SigLIP root (CPU) | 8.2 | 1 shard, 936 ok, 438 non_image | n/a | n/a | n/a | n/a |
| S2 SigLIP (whole source, 1 shard; worker PID 13544) | 121.3 | 931 ok, 0 failed, `vram_error` empty | 4422 | 4266 | 0 / 0 | none |
| S3 SigLIP | 32.8 | 43 concepts, 133 texts, 931 scored | 1630 | text 1574 | 0 / 0 | none |
| decode Qwen root (CPU) | 7.9 | same decode hash `08d13be9…` | n/a | n/a | n/a | n/a |
| S2 Qwen (1 shard; worker PID 3348) | 193.4 | 931 ok, 0 failed, `vram_error` empty | 5186 | 3226 (see open issue) | 0 / 0 | none |
| S3 Qwen | 45.5 | 43 concepts, 133 texts, 931 scored | 5254 | text 5104 | 0 / 0 | none |

- **Model identity** (from `gpu_meta.json`; files checked by size and SHA-256 against the registry before load, downloads off):
  - SigLIP: `google/siglip2-so400m-patch14-384@e8e487298228002f3d8a82e0cd5c8ea9c567f57f`, fp16, `model.safetensors` sha256 `9f4f4a49…e2c2`.
  - Qwen: `Qwen/Qwen3-VL-Embedding-2B@9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda`, bf16, `model.safetensors` sha256 `c73fa9ca…09c1`.
  - The S3 text towers come from the same folders. The heads (SSCD, TOPIQ-NR, Freepik NSFW, watermark, NudeNet 320n on the CPU) ran in both passes.
  - S2 stage hashes differ: SigLIP `0c116f1c…`, Qwen `ca412f7c…`.
- **Durations:** startup and steady state are not separable. Each model ran one shard, and the harness logs only wall time, which includes spawn, hashing, load and inference. Run 1's per-image figures are in N154; this run does not re-measure them.
- **931 against 936:** 5 contents occur twice (byte-identical files), and S2 runs per content.
- **Sanity:**
  - Embeddings are L2-normalised (norm 0.9998 to 1.0002); widths 1152 and 2048.
  - Folder health coherence is null, because the fitted values are sentinels (expected).
  - Own concept at rank 1 of 43: SigLIP 694/931 (74.5 %), Qwen 612/931 (65.7 %); within top 5: 854 and 864. This is a smoke reading on the whole gold set, not A4 evidence.
- **Sample** (`.tmp/T-020b/sample.py`, seed 20261112, the same 3 items for both models; output `runs/t020b/sample.txt`; images opened):
  1. `Ho_Chi_Minh_City_skyline/…000246.jpg`, a clear Saigon skyline: SigLIP rank 1 and Qwen rank 1, both **meets target**. The runner-up `Landmark_81` is plausible.
  2. `Non_la_ao_ba_ba/ao_ba_ba_001143.jpg`, which shows both keywords: SigLIP rank 2, **partial** (top 1 is the near-twin `Non_la_ao_baba_khan_ran`, same garments plus a scarf); Qwen rank 1, **meets target**.
  3. `Luc_quan_xuan_he/…002090.jpg`, an officer in green service dress: SigLIP rank 3, **partial**; Qwen rank 6, **misses**. Both models rank other Lục quân uniform concepts first (Mùa hè, đại lễ phục, lễ phục). These are fine-grained near-identical classes, hard even by eye.
- **Final reading:** GPU 0, 0 MiB of 8151, no compute process. No process of this task runs.
- **Teardown:** the scratch `.tmp/t020b-scratch-{siglip,qwen}` was removed; outputs stay in `runs/t020b/` (Git-ignored, 201 MB).
- **Open issues:**
  1. The worker-reported S2 peak (3226 MB for Qwen) is below the sampled 5186 MiB. It probably covers only the last model group (Qwen needs two groups under the 7 GB budget, and `process_loads` is 6). Not proven; a follow-up for `gpu_pass` peak reporting.
  2. The SigLIP text-tower warning `eos_token_id … got 49407` also appears in run 1's log (pre-existing, no effect seen).

## Fix round 1 (review of `fd14228`, `.tmp/r20b/review.md`: PASS, three P3)

| finding | root cause | fix | test |
|---|---|---|---|
| F1 hash-equality claim had no test | the doc stated a stage-hash equality, but I wrote only the assignment-equality test; the hash tests compared pinned against unpinned, never against the pre-T-020b block | `test_no_pin_keeps_the_stage_hash_written_before_the_pinned_key_existed` (3 kinds: the hash with `pinned: null` equals the hash of the block without the key); the implementation note names both tests | the reviewer's mutant C (`split.pop` → `pass`) is now killed |
| F2 reading mislabelled | the other-scope reading reuses the arms chosen on the verdict scope, but the field and the report line were named as if the whole rule had run on that scope | field `verdict_if_it_decided` → `verdict_with_these_arms`; the report line says the arms come from the verdict scope's dev and are not re-chosen | report needles and the field set in `test_every_arm_rate_carries_a_group_interval_and_the_report_shows_the_options` |
| F3 pin overwrite race | an existence check followed by `os.replace` is not atomic | the table bytes are built first, then the file is created with `open(path, "xb")`; a failed write removes only its own file | `test_a_pin_created_by_a_concurrent_run_is_never_overwritten`, `test_a_failed_write_removes_only_its_own_partial_pin` |

- **Class sweep:**
  - Claims of tests: all 6 test names that my doc changes cite exist; the only claim sentence was F1's.
  - Scope labels: the per-arm table and the images/groups line were already labelled with the verdict scope. Two more fields were fixed in the same way: the unit counts now say "units in all scopes", and the query-form heading names the scope its dev choice used (both asserted in the report test). `evidence/a4/a4_numbers.md` is run-1 output and is left as written.
- **Mutants** (scratch copy, restored byte for byte, rerun on the final test bytes): `split.pop` → `pass`; `xb` → `wb`; the partial-file unlink → `pass`; the field renamed back. All 4 killed.
- **Checks:** `pytest tests/ground_truth tests/embedding_eval -n 2`: 307 passed, 1 skipped, 40.3 s (once, after the last edit). `ruff check`: clean. `ruff format --check`: 338 formatted. mypy on the 5 changed files: no issues. The configs sweep, `test_config_key_effect` and the digest-pin suites are not applicable (no key, hash input or digest changed).

## Handoff (build, 2026-11-12)

- **Current status:** (a) to (c) are done on the CPU and green. Stopped at (d), waiting for the PM's peer notice. (e) waits for the user's Q1 to Q3. No Git writes; the worktree is uncommitted (29 modified, 7 new files).
- **What was already done:**
  - The Qwen dev profile and rule `main_text_pair`.
  - The fit record's `embedding_model` binding, refused on a mismatch.
  - `ground_truth.split.pinned` and `pin-split`; `bakeoff.primary.siblings` and `bakeoff.verdict_on` (examples: `count`, `pooled`, `null`; pending user decision); per-arm group intervals.
  - Tests, 8 mutants, docs, the audit above.
- **What the next agent must do:**
  1. (d) and the run-1 pin are done (section "Step (d)"). The PM sends "GPU free" to the peer session.
  2. After the user answers, set the options in the rerun profile (`ground_truth.split.pinned: evidence/a4/split_pin_run1.parquet`, `siblings`, `verdict_on`); no code change is needed.
  3. Fix the S2 peak-reporting follow-up if wanted (open issue 1).
- **What must not be repeated:**
  - Do not count the run-1 images as new evidence.
  - Do not change the metric or the scope after new numbers exist.
  - Do not reuse SigLIP-fitted health or router values under Qwen (refused now).
  - Do not rerun the full suites on the same bytes.

## AUTO PROGRESS 2026-11-12T14:05:12+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\t020b):
  - `## t020b`
  - `M configs/curation.example.yaml`
  - `M contracts/schemas/profile.v0.schema.json`
  - `M src/curation/embedding_eval/__main__.py`
  - `M src/curation/embedding_eval/compare.py`
  - `M src/curation/embedding_eval/report.py`
  - `M src/curation/embedding_eval/retrieval.py`
  - `M src/curation/embedding_eval/settings.py`
  - `M src/curation/embedding_eval/stats.py`
  - `M src/curation/fit/evidence.py`
  - `M src/curation/fit/inputs.py`
  - `M src/curation/fit/run.py`
  - `M src/curation/ground_truth/__main__.py`
  - `M src/curation/ground_truth/build.py`
  - `M src/curation/ground_truth/config.py`
  - `... 16 more lines`
- last changed files: `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t020b\.tmp\T-020b\mutate.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t020b\tasks\active\T-020b-a4-rerun-and-embedding-choice.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t020b\tests\ground_truth\test_t020b_pins.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t020b\src\curation\ground_truth\build.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t020b\tests\profile\test_t020b_profile.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t020b\tests\ground_truth\test_gt_config.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t020b\tests\fit\test_t020b_fitted_binding.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t020b\tests\fit\test_fit_run.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t020b\tests\fit\test_fit_inputs.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t020b\tests\embedding_eval\test_t020b_options.py`
- last assistant text: Writing the mutation driver (scratch copy, byte-for-byte restore, every pytest through the slot limiter).
