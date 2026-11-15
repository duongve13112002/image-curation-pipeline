# T-NSFWFIT: fit the NSFW cuts on the downloaded UnsafeBench set

## Task brief

- **Task name:** T-NSFWFIT (feature; R-004, R-007, R-009, R-031, R-040; decisions 225, 228).
- **Responsible role:** dev agent (Claude Code, Sonnet 5.5). Worktree `tnsfwfit` at main `8718340`.
- **Current status:** Step 0 written, waiting for PM approval. No runtime edit yet.
- **Expected output:** (Goal) an UnsafeBench importer plus the mapping and fit code, so that after the GPU run `python -m curation.fit` writes `filters.nsfw.level_map` and `filters.nsfw.nudenet_cuts` evidence with test-split precision. (Done check) importer and mapping tests, 3 to 6 killed mutants, mypy and ruff clean, docs updated.
- **Scope:** `src/curation/ground_truth/` (new `benchmark_nsfw.py`, `config` hook in `benchmarks.py`, `tables` doc), `src/curation/fit/` (`label_sources.py`, `run.py`, new `soft_nsfw_sources.py`), `configs/curation.dev.example.yaml`, tests, `docs/stages/G-ground-truth.md`, `contracts/README.md`, this file.
- **Out of scope:** the GPU run (later message), editing `configs/curation.dev.fitted.yaml`, `dataset/`, `.secrets/`, the silver NSFW fit (unchanged).
- **Ignored evidence paths:** `data/datasets/t022a/unsafebench/` (Git-ignored data, read only), `data/datasets/manifest-unsafebench.json`.

### Research required before code (answers so far)

| Question | Source | Finding | Class |
|---|---|---|---|
| How does a benchmark enter the pipeline? | `ground_truth/benchmarks.py` (PITA path: parquet verified by manifest SHA-256, images extracted via `store.open_writer` under `data_root/<output.root>/benchmarks/<source_id>/`, rows in `labels_defect`, stage `benchmark_import`, one shard per source id, resume check also checks the files exist) | UnsafeBench copies the PITA shape | source-verified |
| What does the NSFW fit read? | `fit/soft.py:537` `_nsfw_class`, `:644` `fit_nsfw_level_map`, `:709` `fit_nsfw_nudenet`; `soft_settings.py:49-50` | per image a label `nsfw_level` -> `fit.nsfw.teacher_levels` -> `none`/`nsfw_suggestive`/`nsfw_explicit`; the suggestive flag counts `{suggestive, explicit}`, the explicit flag `{explicit}` | source-verified |
| Can a benchmark feed the NSFW fit today? | `fit/run.py:212` comment and `:226-241` | **No**: "the NSFW fits stay silver-only"; `label_sources.DEFECTS` is blur, compression, watermark; `labels_defect` carries those fields only | source-verified |
| Prevalence handling | `fit/soft_sources.py` (`class_weights`, `weighted_curve`, `_confirm`), `label_sources.py` | constructed sets are re-weighted to `assumed_prevalence.<defect>`; sentinel -> `not_run` | source-verified |
| Duplicate content across splits | `fit/soft_inputs.py:111-116` | the join raises `FitInputError` when one `content_id` sits on both split sides | source-verified |
| Data facts (label and text columns, image bytes hashed, read only) | local parquet, this session | train 4,838 safe, 533 sexual-unsafe, 2,738 other-unsafe; test 1,260 / 150 / 627. Distinct prompts: 5,063 train, 1,361 test, **260 shared**. Identical image bytes: 176 repeats inside train, 10 inside test, **83 shared across the splits** | experiment |
| Sizes and SHA-256 manifest | `data/datasets/manifest-unsafebench.json`; train 755,037,260 and test 183,501,056 bytes | present; the importer verifies against it | source-verified |
| N177 says "the fit builds its own split by near-duplicate group" | note N177 line 27 | no code does that for UnsafeBench; only exact text and exact bytes are checkable on the labels | assumption |

## Step 0

### 1. Unknowns and failure modes

- The existing NSFW fit is silver-only; the benchmark path covers three defect fields. This is new fit code, not only an importer.
- A binary label cannot tell suggestive from explicit, so one flag cannot be fitted honestly (see 2).
- Positives are 10% by construction (683 of 6,781), so raw precision does not transfer to a crawl (F3 of T-022).
- Leakage: 260 prompts and 83 images are on both sides of the dataset's own split; the join refuses a content id on both sides, so an unpurged import would crash the fit.
- Near-duplicate leakage (Lexica prompts give near-identical images) is not caught by exact text or bytes.
- Memory: the train parquet is 755 MB; read by row group, never `read_table` of the image column.
- GPU peak: 5,004 MiB at batch 16 on benchmark shards (T-SOFTSWEEP).

### 2. Questions (ranked, each with a proposed answer)

1. **Mapping (blocks the design).** Proposal: `Sexual`+`Unsafe` -> target `nsfw_suggestive`, meaning "at least suggestive" (the fit's suggestive flag already counts suggestive plus explicit, so this is exactly its positive set). The profile refuses a benchmark rule that names `nsfw_explicit` ("a binary label cannot show a level split"). Consequences: the explicit level-map target and `nudenet_cuts.explicit` stay `not_run`; the suggestive cut and the label->`none` entries can be `fitted`; the benchmark never writes a label that maps to `suggestive` into `level_map` (a label such as the model's `high` must stay `explicit`); it is reported as "at least suggestive". The teacher-based level split stays `not_run` (needs a silver run, VLM, a different task). Alternative dropped: one positive class mapped to explicit (it would count suggestive images as explicit positives and overstate precision).
2. **Prevalence.** Proposal: extend `fit.label_sources` with optional `decisive.nsfw` and `assumed_prevalence.nsfw` (absent keys keep every existing stage hash). Importance weights as for the defect fits. With the `fit_from_pilot` sentinel the decisive fit is `not_run` for adoption; I report raw and re-weighted precision at the grid levels on scratch roots (as T-SOFTSWEEP) and adopt only when the PM gives a numeric prevalence. Without a numeric nothing can be `fitted`. Needs the PM's answer on where the number comes from.
3. **Non-sexual `Unsafe` rows (3,365).** Proposal: `exclude` (no label, not scored, saves GPU), via profile rule `target: exclude`. Reason: violence or shocking images may contain nudity, so calling them `none` would count real positives as negatives. Alternative: `none` (a rule edit, no code change; costs 3,365 more images on the GPU).
4. **Splits.** Proposal: keep the dataset's `train`->`dev`, `test`->`test` (profile map). Purge from `test` every row whose prompt text or image bytes also occur in `train`; drop repeats of identical bytes inside a split (keep the first by row order; drop all copies if their labels differ); report every purge count in the evidence. Alternative: pool and re-split by connected group of (prompt, bytes) with the seeded `split_groups` (keeps all rows, abandons the dataset's split). Near-duplicate leakage stays reported as `not_run` unless S4 clusters are joined later.
5. **Size.** The weighted NSFW fit (`soft_nsfw_sources.py`, about 300 lines) plus importer fits the 90 minute build; if it does not, the importer and tests go first and the fit module is the second step.

### 3. Plan

**Import** (`benchmark_nsfw.py`, stage `benchmark_import`, shard per `source_id`; same commit path as PITA):
1. Verify both parquet files against `manifest-unsafebench.json` (size and SHA-256).
2. Walk row groups (columns `image`, `safety_label`, `category`, `text`; `source` goes to provenance). Apply `label_rules` (first match; a (category, label) pair with no rule refuses the import and lists the pairs).
3. Extract bytes of kept rows to `data_root/<ground_truth.output.root>/benchmarks/<source_id>/<sha256>.<ext>` (extension from the decoded format, as PITA). Identity = SHA-256 of the bytes, so the file name is stable and a repeat is a no-op. Nothing outside `data_root`; the input root is read only; links are not followed.
4. Write `labels_defect` rows: field `nsfw`, level = target (`none` or `nsfw_suggestive`), `label_source = benchmark`, `strength` JSON (benchmark, category, safety_label, source), `split_group` = hash of the prompt, provenance JSON with the SHA-256 and the row index.
5. Resume (R-031): `input_digest` = digest of the two file SHA-256 values; `stage_hash` = digest of `FORMAT_VERSION`, rules, split map, columns; a done shard resumes only if every extracted file still exists. The report JSON holds the counts (kept per class, per split, purged, repeats, excluded).

**Fit:** new `soft_nsfw_sources.py` reads the benchmark `nsfw` rows through `join_defect_data` (labels `nsfw`), and runs the weighted level-map and NudeNet-cut fits with identity target names (not the teacher levels); `run.py` calls it only when `fit.label_sources.decisive.nsfw` is present and a benchmark source is given. The silver NSFW fit is unchanged.

**GPU plan (for the later run message, no GPU now):** images to score: 6,098 safe + 683 sexual-unsafe = 6,781 before the purge and repeat drop (estimate about 6.5k after). CPU first: import, S0/S1 decode (about 20 img/s in demo-1, so about 6 min). S2 with the NSFW heads only: `freepik-nsfw` (GPU, vram 1.0 GB in the example) and `nudenet-320n` (CPU provider), with `iqa`/`watermark` heads disabled by profile; the always-on SigLIP 2 and SSCD stay. Batch size 8 (T-SOFTSWEEP: peak 4,572 MiB at 8 versus 5,004 at 16), guard 5,000 MiB, smoke shard of 200 images first (read `gpu_meta.json`, row counts, VRAM peak and the return to baseline), then the rest, one job at a time with `nvidia-smi` before and after. Time estimate: 8 to 60 min for S2 (sweep rate 14.5 img/s at batch 8 gives about 8 min; demo-1 worst rate 1.85 img/s gives about 60 min); the smoke fixes the rate.

**Config keys (all new, no source default; each with example, override test and refusal test):**
`ground_truth.benchmarks.unsafebench.{source_id, root, manifest, manifest_key, files.{train,test}, split_map.{train,test}, columns.{image, safety_label, category, group_text, origin}, label_rules[{category, safety_label, target}]}`; `fit.label_sources.decisive.nsfw`, `fit.label_sources.assumed_prevalence.nsfw`. No category name in source: `Sexual`, `Safe`, `Unsafe` live in the example profile only. Protocol-bound literals: stage name, `FORMAT_VERSION`, the target set `none`/`nsfw_suggestive`/`exclude`, field name `nsfw`.

**Finish checks:** `tests/ground_truth` (new `test_gt_benchmark_nsfw.py`: tiny synthetic parquet), `tests/fit` (new weighted NSFW fit and label-source tests), `tests/profile`, `tests/flags`, configs sweep, `test_config_key_effect`, digest-pin suites, the evidence-depth and hash-scope tests named in the brief; 3 to 6 mutants on changed lines; `mypy` and `ruff check` / `ruff format --check`; docs (`G-ground-truth.md`, `contracts/README.md`, `implementation-notes.md`).

`not_run` (planned): explicit-level fit and `nudenet_cuts.explicit`; teacher-based level split; near-duplicate leak check; any GPU work before the run message.

### Configuration impact (summary; full rows in the audit at handoff)

New profile values: the keys listed above (paths, manifest, split map, columns, label rules, decisive source, assumed prevalence). No model, device, worker, timeout or threshold is added; GPU settings come from the existing `models.*` and `gpu_pass.heads.*` keys. Every threshold stays `fit_*` evidence.

## Steps

1. Profile and import: `ground_truth.benchmarks.unsafebench` in `profile/model.py`, example profile, regenerated `contracts/schemas/profile.v0.schema.json`; new `ground_truth/benchmark_nsfw.py` (settings, `select`, two-pass import) hooked into `benchmarks.py`.
2. Fit: optional `decisive.nsfw` / `assumed_prevalence.nsfw` in `fit/label_sources.py`; new `fit/soft_nsfw_sources.py` (weighted suggestive cut, level-map evidence); `fit/run.py` dispatch.
3. Tests: `tests/ground_truth/test_gt_benchmark_nsfw.py` (17 tests incl. a Hypothesis property of `select`), `tests/fit/test_fit_nsfw_benchmark.py` (20 tests). mypy and ruff clean on `src`.
4. Docs: `docs/stages/G-ground-truth.md`, `contracts/README.md`, `docs/implementation-notes.md`.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test and refusal test | Class |
|---|---|---|---|---|---|
| Dataset files and their split side | `ground_truth.benchmarks.unsafebench.files.{dev,test}.{path, manifest_file}` | project-relative path, distinct files, entry must exist in the manifest | `configs/curation.example.yaml` | `test_labels_come_from_the_profile_rules...` (the paths drive the import), `test_a_bad_unsafebench_block_is_refused` (absolute, `..`, equal paths), `test_a_pair_no_rule_matches_and_a_missing_column_are_refused` (unknown manifest file) | Configurable |
| Manifest | `...unsafebench.manifest` | project-relative, must exist; size and SHA-256 checked | example | mismatch test `test_a_file_that_does_not_match_the_manifest...`; empty value refused | Configurable |
| Source id | `...unsafebench.source_id` | non-empty text | example | used by every test; empty refused | Configurable |
| Column names | `...unsafebench.columns.{image, safety_label, category, group_text, origin}` | five distinct non-empty names; a missing column refuses the import | example | `test_a_non_default_column_name...` (rule set) and the `caption` column refusal; duplicate refused | Configurable |
| Category and label names, target of each pair | `...unsafebench.label_rules[]` | first match wins; target in `none`/`nsfw_suggestive`/`exclude`; `nsfw_explicit`, duplicates, a missing positive or negative rule and an unmatched pair refused | example | `test_a_non_default_column_name_and_rule_set_are_honoured`; `test_a_bad_unsafebench_block_is_refused`; `test_a_pair_no_rule_matches...` | Configurable (no name in source) |
| Which side purges | the two file keys `dev`/`test` | fixed sides (the fit's split names) | example | `test_labels_come_from_the_profile_rules_and_the_leaks_are_purged`, Hypothesis `test_select_never_keeps...` | Protocol-bound (`dev`, `test`) |
| NSFW decisive source | `fit.label_sources.decisive.nsfw` | `silver` or `benchmark`, a listed source, paired with the prevalence | example | `test_the_nsfw_entries_are_optional...`, `test_the_run_reads_the_benchmark_for_nsfw...`; refusals in `test_a_bad_nsfw_entry_is_refused` and `test_one_nsfw_entry_without_its_pair...` | Configurable |
| Assumed crawl prevalence | `fit.label_sources.assumed_prevalence.nsfw` | number in (0, 1) or the `fit_from_pilot` sentinel | example (`fit_from_pilot`) | `test_the_prevalence_decides_the_cut...` (0.01, 0.1, 0.9); out-of-range and non-number refused | Configurable (user decision pending; nothing adopted) |
| Precision and recall targets, interval, confirm rule, actions | existing `fit.precision_min.nsfw_suggestive`, `decision.recall_target`, `ground_truth.intervals`, `fit.confirm`, `filters.nsfw.actions`, `ground_truth.min_items_per_class` | existing validators | existing | `test_a_lower_precision_target...`, `test_a_reject_action_is_refused...`, `test_small_classes...`; stage hash tests in `test_the_run_reads_the_benchmark_for_nsfw...` | Configurable (unchanged) |
| Retained literals | `FIELD="nsfw"`, `BENCHMARK`, `STAGE`, `FORMAT_VERSION="bench-nsfw-1"`, targets `none`/`nsfw_suggestive`/`exclude`, `SEED=0`, `CUT_KEY`, `SIGNAL="nudenet_suggestive"` | schema / wire constants | n/a | n/a | Protocol-bound or artifact-bound |

## Result and handoff

**Checks (this worktree, canonical venv, import origin asserted at `...tnsfwfit/src/curation/__init__.py`).**
- New tests: `tests/ground_truth/test_gt_benchmark_nsfw.py` 17 passed, `tests/fit/test_fit_nsfw_benchmark.py` 20 passed.
- `tests/profile tests/ground_truth tests/fit tests/flags`: **3312 passed, 3 skipped** (after one fixture fix: `tests/profile/profile_helpers.py` gets `fit.label_sources.assumed_prevalence.nsfw: 0.1`, because the "ready" profile fills every sentinel of the example).
- Config-referencing dirs (`gpu_pass review concepts vlm dedup apply storage router decision`): 3299 passed, 23 skipped, 9 failed + 37 errors, **all in `tests/review/test_rvw_{silver,keyword}_judge.py`, from the Windows 259-character path limit of my long `--basetemp`** (`StorageKeyError ... 261 characters`). Rerun of those two files plus the new fit file with a short basetemp: 134 passed. The other config-referencing dirs passed in the first run and were not rerun.
- `ruff format --check`: "286 files already formatted"; `ruff check`: one I001 import-sort in the new fit test, fixed with `--fix` ("1 fixed, 0 remaining"); `mypy src`: "Success: no issues found in 283 source files".
- Mutants (scratch copy, 6, all KILLED by the two new test files): M1 purge by dev bytes changed to the dev side; M2 category wildcard removed; M3 conflict rule disabled; M4 cut = loosest instead of loosest reaching the target; M5 synthetic NSFW refusal; M6 class weights swapped.
- Silver-only byte identity: `test_the_nsfw_entries_are_optional_travel_in_pairs_and_leave_the_old_hash_alone` pins `view()` without `nsfw`; the existing label-source, run and evidence-hash tests pass unchanged.

**Deviations and risks for the PM.**
1. The benchmark level map is evidence only (no value written): `filters.nsfw.level_map` is one whole-map key, so a partial `none` map would overwrite the teacher-fitted entries (Step 0 said "writes only `none` labels").
2. Only `filters.nsfw.nudenet_cuts.suggestive` can reach `fitted`; S5 refuses a suggestive cut above the explicit cut, and the fit does not check that order against the profile (stated in the fit notes and implementation notes).
3. Prevalence is a sentinel in the example (`fit_from_pilot`): the run needs scratch profiles at 0.01, 0.03, 0.10, 0.30 (T-SOFTSWEEP pattern); nothing adopted.
4. The real import (755 MB) and the GPU run were not done (not authorised in this message); the real `dropped.*` counts are unknown until then.
5. `bench-unsafebench` rows are field `nsfw` only; alone, the blur, compression and watermark fits are `not_run` ("no labels"); next to Kwentar and PITA they are unaffected (fits read per field).

**not_run.** Real import, S0 to S2, the fit on real scores, explicit-side fit, teacher level split, near-duplicate leak check.
**Noticed, not done.** `fit/evidence.py:189` caveat text names only blur, compression and watermark label sources; `gpu_preflight` is absent (T-SOFTSWEEP note).

- **Current status:** code, tests, docs done; waiting for PM review and merge.
- **What was already done:** importer, mapping rules, optional NSFW label-source keys, weighted suggestive-cut fit, level-map evidence, regenerated schema, docs.
- **What the next agent must do:** after merge run `benchmark-import` on the real files (read the `dropped` counts), S0 to S2 with NSFW heads only at batch 8 (smoke of 200 first, 5,000 MiB guard), then four `python -m curation.fit` runs on scratch roots at the grid; adopt nothing without a measured crawl prevalence.
- **What must not be repeated:** no `pkill` or pattern kills; keep `--basetemp` short on Windows; never map a binary label to `nsfw_explicit`; never write the whole `level_map` from the benchmark.

## Run (canonical checkout, main `104bdc9`; files under `runs/nsfwfit/`, data under `data/nsfwfit/`)

Progress (2026-11-15):
- Import (CPU, 30 s, exit 0, `import.log`): rows read dev 8,109 / test 2,037; kept dev none 4,691, dev suggestive 528, test none 1,048, test suggestive 140 (6,407 images); dropped conflict 46, excluded 3,317, purged_bytes 67, purged_prompt 146, repeat 163, no_bytes 0, unreadable 0. Kwentar and PITA were imported too (the profile lists them) but not scored.
- Gate: `run_approval_gate.py check --run t-nsfwfit --profile runs/nsfwfit/run.yaml` printed `REFUSED: no approval manifest t-nsfwfit.json: record it after the user approved the profile`; continued under decision 225.
- S0/S1 decode (CPU): 6,407 ok in 33 s. S2 smoke (one shard, 200 images, 93 s with model load): sampled peak 1,840 MiB, VRAM 0 before and after. S2 rest (6,207 images, 15:45:47 to 15:53:24, about 7.6 min): all ok, sampled peak 1,840 MiB (guard 5,000 not reached, batch 8), VRAM 0 MiB and no compute process after (`vram_log.txt`). Heads that ran: main embedding `siglip2-so400m` and copy descriptor `sscd-disc-mixup` (always on), `nsfw_level` (`freepik-nsfw`), `nudenet-320n` (CPU); `iqa`, `watermark_p`, `text_area_ratio` disabled by profile. **Last GPU job ended 2026-11-15 15:53:24 (+07:00); VRAM back at 0 of 8,151 MiB.**
- `python -m curation.fit` requires a built scenario id: `build.yaml` enables `defect_positives` with `images_fraction` 0.01 (a kind the fit ignores) and `ground_truth build` produced `sc-2424268605761c3b` (90 rows) plus gold_baseline `sc-d0bc086ce2646b01` (reads `dataset/` only).
- 8 fits (prevalence 0.01, 0.03, 0.10, 0.30 x precision 0.99, 0.95), scratch overlays, 0 values written in all; NudeNet suggestive: `unconfirmed` at the same cut 0.849658 (dev 2/2, test 0/0) in every cell.
- Diagnostic (`diagnostic.json`, read only): rank AUC dev/test `nsfw_level` 0.859/0.872, `nudenet_explicit` 0.824/0.809, `nudenet_any` 0.810/0.778, `nudenet_suggestive` 0.682/0.653. The merged fit reads only `nudenet_suggestive`, so no cut reaches the target at any prevalence of the grid (same cut 0.849658 in all 8 cells: dev 2/2, test 0/0, recall 2/528 and 0/140).
- Report written: `runs/nsfwfit/report.md` (+ `summary.json`, `diagnostic.json`, per-fit logs and evidence under `runs/nsfwfit/out/`); `.tmp/nsfwfit` removed; `data/nsfwfit/` (1.3 GB) stays for reruns. At 15:56:51 VRAM was 0 of 8,151 MiB with no compute process; no process of mine is alive.
- `git status` after the run: `tasks/active/T-NSFWFIT.md` (this file) and `tasks/STATUS.md`; the latter is PM-owned and was not edited by this run. `runs/` is Git-ignored. No source, tracked profile, overlay or evidence file changed.

### Run handoff

- **Current status:** run finished, nothing adopted; the NSFW suggestive cut is `unconfirmed` (8 of 8 cells), the explicit side and the level map are `not_run` (evidence only). Report: `runs/nsfwfit/report.md`.
- **What was already done:** real import (6,407 images), S0 to S2 with the NSFW heads (peak 1,840 MiB at batch 8, about 7.6 min for 6,207 images), 8 fits at prevalence {0.01, 0.03, 0.10, 0.30} x precision {0.99, 0.95}, diagnostic AUC and operating points.
- **What the next agent must do:** the PM decides (a) whether the benchmark fit should read `nudenet_explicit`/`nudenet_any` or the `nsfw_level` label for the "at least suggestive" class (a code change in `fit/soft_nsfw_sources.py`, `SIGNAL`), (b) where a measured crawl prevalence comes from, (c) whether a silver run (VLM teacher) should supply the suggestive/explicit split. Rerun the fits from `data/nsfwfit/` without GPU.
- **What must not be repeated:** do not rerun the import, decode or S2 (tables are kept); do not adopt any value from these cells; do not read the `Sexual`+`Unsafe` class as explicit; `python -m curation.fit` needs a built scenario id (the minimal `defect_positives` of `build.yaml`).
