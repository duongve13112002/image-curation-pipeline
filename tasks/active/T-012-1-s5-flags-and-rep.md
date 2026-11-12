# T-012 piece 1: S5 soft flags and the representative stage

## Task brief

- **Task name:** piece 1 of [T-012](T-012-flags-router-decisions.md): S5 soft flags ([docs/stages/S5-soft-flags.md](../../docs/stages/S5-soft-flags.md)), the `possible_dup` flag over S4's `possible` pairs, and the `dedup_rep` stage that writes `is_rep` and `rep_occurrence_id` after S5 ([S4](../../docs/stages/S4-dedup.md)). R-IDs: R-001, R-002, R-003, R-004, R-005, R-031, R-032.
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** medium feature; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: policy over many S1/S2/S4 columns, `not_run` while cut points are sentinels, a representative that must stay stable on resume.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Current status:** built; Completion report and Handoff below; waiting for the PM review.
- **What was already done:** see the parent task file; approach note of the scout under `.tmp/T-012/approach.md` (local).
- **Expected output:** stages `flags` and `dedup_rep`, resumable per shard, Parquet tables per [contracts](../../contracts/README.md), CPU tests on tiny synthetic tables.
- **Constraints and security cautions:** as the parent; decision 138 confirmed: `dedup_rep` writes its own table and S4's `clusters` stays unchanged; S5 reports `not_run` while its cut points are sentinels.
- **What must not be repeated:** a typed threshold; a reject on one signal; changing S4, T-010 or the other pieces' files.
- **Ignored evidence paths:** None.

### Research required before code

Answered from files already read (class: source-verified unless stated); every row goes into `Research evidence` before code.

1. Input columns: `FILES_SCHEMA`/`FEATURES_SCHEMA` (`src/curation/decode/tables.py`), `SCORES_SCHEMA` (`gpu_pass/tables.py`; signals `iqa`, `nsfw_level` = sum of label position x p over the model's own label order, `watermark_p`), S4 `clusters`/`dup_edges` (`dedup/tables.py`; `possible` = exactly one signal passes). Answered.
2. Profile keys and sentinels: `profile/model.py` 522-557, `reads.py` 170-181 (`tolerant_in=("score",)`), `rules.py` `watermark_cuts`. Answered. **Gap:** `possible_dup_band` and `nsfw.level_map` are `Opaque` (shape stated nowhere; `implementation-notes.md` line 229 leaves them to this task); `blur.threshold` and `compression.threshold` are one scalar over two or more signals; `min_side`, `aspect`, `file_bytes` have no `actions` key. See Q1, Q2.
3. Stage pattern: `dedup/run.py` (`not_run` as `PhaseResult`, `resume_check`, `shard_writer`, input digest from upstream `attempt_id`s), `storage/shards.py`. Answered; `flags` and `dedup_rep` reuse it (one writer per shard, no process-local lock, decision 92).
4. Folder mode of an occurrence: `files.source_id` -> `input.sources[].mode` (`folder` | `free_style`). Answered.
5. NSFW second model (NudeNet, N035), OCR text area and pixel AI detector: no adapter in the repository (S2 doc: text area is T-008b, `aigc_p` phase 2). Documented; those filters are `not_run`.
6. Notes N143 to N145: only for an external claim I add (none planned; this is project-owned policy over stored scores).

### Configuration impact

Read (existing keys, validated in `profile/model.py`): `filters.<name>.{enabled,actions,signals}`, `filters.min_side.flag_below`, `filters.aspect.flag_above`, `filters.file_bytes.flag_below`, `filters.blur.threshold`, `filters.compression.threshold`, `filters.watermark.thresholds`, `filters.nsfw.{level_map,uncertain,reject_requires_two_models}`, `filters.text_heavy.threshold`, `filters.ai_detected.threshold`, `dedup.possible_dup_band`, `dedup.representative_order`, `input.sources[].mode`, and the runtime/storage keys the S4 stage reads. Each becomes a typed settings field (`flags/settings.py`); a sentinel is `None` plus a `not_run` reason; a missing or mistyped value is refused with its dotted key.
Proposed additions (need the PM, Q1/Q2): shapes of `dedup.possible_dup_band` and `filters.nsfw.level_map`; `actions` for `min_side`, `aspect`, `file_bytes`; `dedup.possible_dup_action`. Each goes into `model.py`, `reads.py`, `profile.v0.schema.json` and both example profiles, with an override and a refusal test.
Literals to classify: flag names (protocol-bound, `contracts/README.md#enums`). No threshold, device, worker count or action typed in source.

## Step 0

**1. Unknowns and failure modes**
- Opaque or ambiguous threshold shapes (above): guessing one is the main R-004 risk.
- A sentinel reaching a comparison (`TypeError`) or a silent skip: settings carry `None`; the filter is `not_run` with its key named.
- Partial `flags` (some filters `not_run`) feed the election; a later fit changes `flags`, so `dedup_rep`'s digest changes and later stages go stale (PM answer 2). S6-S8 refuse in `route`/`decide` while a sentinel remains.
- Representative instability: the order must be total (last key `occurrence_id` ascending), a null key (no `iqa` head) sorts last, a rerun is byte-identical.
- One content_id has several occurrences (exact duplicates): the representative is an occurrence.
- R-001: `watermark_obvious: reject` rests on one detector; NSFW reject is blocked by PM answer 3.
- Windows 259-character paths; no GPU, network or `.secrets/`.

**2. Questions (ranked, each with a proposal)**
1. **Threshold shapes.** `possible_dup_band = {phash_hamming_max, sscd_cosine_min}` (a `possible` edge raises `possible_dup` when inside either bound; sentinel -> `not_run`). `nsfw.level_map = {suggestive_min, explicit_min, uncertain_margin}` on `nsfw_level` (within the margin of a cut -> `uncertain`, action `review`). `blur.threshold` = fraction in (0,1): flag when every listed signal present is in the lowest fraction of the run's own scores (no image-type model yet). `compression.threshold` = same rule on `bytes_per_pixel`. OK?
2. **Hidden actions.** `min_side`, `aspect`, `file_bytes`, `possible_dup` have no action key. Add `filters.{min_side,aspect,file_bytes}.actions: {low_quality: flag}` and `dedup.possible_dup_action: flag|review` (example `flag`), validated, so no `flag` literal sits in source. OK?
3. **`not_rejected`.** No `flags` row with action `reject` AND no hard reason read (read only) from `files`/`features` (`status`, `below_min_side`, `zero_variance`). `watermark_obvious: reject` follows the profile as written (R-001 stays with the user's profile). OK?
4. **`clusters_rep` shape.** One row per occurrence: `occurrence_id`, `content_id`, `cluster_id`, `is_rep`, `rep_occurrence_id`. Order by `representative_order`: `folder_mode_first` from `input.sources[].mode`, `resolution` = width x height, higher `iqa` first, larger `file_bytes` first, then `occurrence_id`. OK?
5. **Nothing fitted yet.** `flags` commits what can run (e.g. `ai_metadata`), its report lists each filter `ran` or `not_run: <key>`; `dedup_rep` runs on whatever `flags` holds and records that list. Alternative: `dedup_rep` `not_run` until every enabled filter ran. Which?

**3. Plan** (finish line: `tests/flags/test_s5_*.py`, `tests/profile` and touched trees green once through `test_slot.py`; `ruff check` and `ruff format --check` clean; Configuration audit complete)
1. `src/curation/flags/settings.py` plus profile key additions (after approval): `model.py`, `reads.py`, schema json, both example profiles.
2. `flags/filters.py` (signal -> level -> action, pure) and `flags/run.py` (stage `flags`: read features/scores/edges, shard commit, per-filter `not_run`).
3. `flags/rep.py` and stage `dedup_rep` (own table; digest binds S4 `clusters` and S5 `flags`).
4. Tests on tiny synthetic tables: override and refusal per key, sentinel -> `not_run`, NSFW single model -> review, `possible_dup` band, election order, stability on resume, idempotent rerun, Hypothesis on level/percentile functions; 3 to 10 mutants on changed lines.
5. Docs once: S5 doc, `contracts/README.md` (`flags` and `clusters_rep` rows only), `implementation-notes.md`; audit and report in this file.
Budget: about 70 tool calls.

## PM answers to Step 0 (decision 138 follow-up; each a PM decision pending user review)

1. Shapes: `possible_dup_band = {phash_hamming_max, sscd_cosine_min}` (both `fit_from_audit`, A7); `nsfw.level_map` = label -> `none`/`nsfw_suggestive`/`nsfw_explicit`/`review` (margin only if the stored columns need one: none needed, `scores.extra` holds labels and probabilities); `blur`/`compression` = share of the run's own scores, lowest first, flag only, fitted; image-type limitation in the implementation note. 2. New action keys accepted. 3. `not_rejected` as proposed. 4. `clusters_rep` shape accepted, `occurrence_id` last. 5. `flags` commits what can run, each filter `ran`/`not_run: <key>`; `dedup_rep` runs on the partial table; its digest binds the `flags` commit (tested).

## Steps

- Profile (done): `model.py` (`possible_dup_band` as an object with the whole-key sentinel, `possible_dup_action`, `actions` on min_side/aspect/file_bytes, `blur`/`compression` thresholds as fractions, `nsfw.uncertain` flag|review), `reads.py` (`dedup.possible_dup_action`, `input.sources[].id|mode` read by S5), `rules.py` (band hash distance within `features.phash_bits`), `configs/curation.example.yaml` (the dev example extends it), `contracts/schemas/profile.v0.schema.json` regenerated; `tests/profile` helpers and cases updated (band and level_map shapes, blur fraction, new keys, refusals).
- Code (done): `src/curation/flags/{errors,settings,tables,inputs,filters,rep,run,__init__}.py`; stages `flags` and `dedup_rep`, one global shard each, resumable, digests as in contracts.
- Tests (done): `tests/flags/{conftest,s5_helpers}.py`, `test_s5_{settings,filters,rep,stage,storage_inputs}.py`: 167 tests pass (`pytest -n 2`, one run after the last edit still to repeat once at the end); `ruff check` and `ruff format --check` clean on `src/curation`, `tests/flags`, `tests/profile`.
- Docs (done): `docs/stages/S5-soft-flags.md` (as built), `contracts/README.md` (S5 tables), `docs/implementation-notes.md`. No new note (no external claim added): N143 to N145 unused.
- Open: mutants (3 to 10), final single test run, Research evidence and Configuration audit tables, report.

## Completion report

- **Work completed:** stages `flags` (S5) and `dedup_rep` in `src/curation/flags/` (settings, readers, pure rules, election, two resumable global shards); the profile keys and shapes of the PM answers; example profile, schema JSON, `tests/profile` helpers and cases; docs (S5 stage doc, contracts S5 tables, implementation notes). No GPU, network, paid call, `.secrets/` or Git write.
- **Result and evidence** (each run once after the last edit of its files, `CUDA_VISIBLE_DEVICES=-1`, through `test_slot.py`, `-n 2`, basetemp `.tmp/b/`):
  - `tests/flags`: **167 passed** (34 s): settings (every key overridden, refused and, where required, absent), filters, rep (incl. Hypothesis order-independence and `lowest_fraction` properties), stage (resume, `not_run`, changed flags -> new representative and stale `dedup_rep`, two racing writers), storage readers over the real decode pass and the GPU-pass doubles (`test_s5_storage_inputs.py`, S4 tables written by the test: faiss not needed).
  - `tests/stages/test_settings.py`, `tests/ground_truth/test_gt_profile.py`, `tests/vlm/test_vlm_secret.py` (the trees that load the example profile): 151 passed, 1 skipped.
  - `tests/profile`: the whole tree is too slow for one run here (a full run passed 5% in about 15 minutes and was stopped; no failure seen). Run in two parts instead, results in `.tmp/profA.out` (schema_export, reserved_words, examples_and_modes, canonical_and_cli, roles, paths, yaml_strict) and `.tmp/profB.out` (validation, config_key_effect); final lines: part A `830 passed, 2 skipped in 800.14s`; part B `383 passed in 699.74s`. Together they cover every module of the tree (1213 passed, 2 skipped, 0 failed).
  - `ruff check src/curation tests/flags tests/profile`: "All checks passed!"; `ruff format --check src/curation/flags tests/flags src/curation/profile tests/profile`: 42 files already formatted. `mypy --strict` (a scratch config that adds `tests/flags` to `mypy_path`; the repository's `pyproject.toml` is untouched): "Success: no issues found in 14 source files" (`src/curation/flags`, `src/curation/profile`, the six test files).
  - **Mutants (10, on changed lines, scratch copy with its own `pytest.ini` so the unmutated `src` is not first on `sys.path`; report `.tmp/mut.out`): 10 killed, 0 survived.** m1 tie at the share cut flagged; m2 one NSFW model may reject; m3 same-cluster `possible` edge kept; m4 merge keeps the mildest action; m5 `not_rejected` inverted; m6 `dedup_rep` digest without the `flags` commit; m7 `aspect` ignores tall images; m8 blur signals OR instead of AND; m9 watermark obvious cut exclusive; m10 `uncertain` may be `reject`. A first run reported all survivors: the worktree's `pyproject.toml` (`pythonpath = ["src"]`) put the unmutated source first; found, fixed, rerun.
- **Important changes and reasons:** see the PM answers above and [implementation notes](../../docs/implementation-notes.md). Notably: `flags` gained a `filter` column and merges rows that share a flag (`low_quality`), keeping the (`content_id`, `flag`) key; `nsfw.uncertain` and `possible_dup_action` refuse `reject` (R-001); the `dedup_rep` digest is `clusters` attempt + `flags` attempt, so even an identical recompute of `flags` reruns it (decided).
- **Problems, risks and remaining work:**
  - **Watermark (user decision 148, option A, applied in the QA round):** three levels with one cut point key each (`slight_min`, `medium_min`, `obvious_min`), strictly ordered at load, flag-only by default; `actions.watermark_slight` is now used. The NSFW `uncertain:<label>` flag name stays as a PM decision pending user review.
  - **QA round checks (after the last edit):** `tests/flags` + `tests/dedup` 332 passed; `tests/profile` (validation, schema_export, examples_and_modes, config_key_effect, reserved_words) 1014 passed and 2 failed, both in my new refusal cases, which expected the cross-field error at the key that was set; fixed by two `REPORTED_AT` entries and the 14 `-k watermark` cases rerun: 14 passed (the other profile modules do not touch the watermark keys; they ran in the earlier round). ruff and `mypy --strict` clean. Mutants of the ordering check (`.tmp/mut2.out`): 4 of 4 killed (equal cut points accepted in settings and in the profile rule, slight stacking on medium, unfitted cut compared).
  - **QA round also:** `tests/dedup/dd_helpers.py` now carries the profile shape of `possible_dup_band` (and `possible_dup_action`).
  - **Open question (PM):** a label mapped to `review` writes the flag `nsfw_suggestive` with `level` `uncertain:<label>` (no new flag name in the enum).
  - S5 trusts the committed S4 `clusters` state (it cannot recompute S4's stage hash); clusters that do not cover the current images are refused.
  - Partial `flags` feed the election while sentinels remain; S6 to S8 refuse in their modes while a sentinel remains.
  - `blur` and `compression` rank against the whole run (no image-type model); `jpeg_q_est` and the spectrum are unused.
  - `runtime.shard_size` is read by nothing in S5 (global shard); `profile/reads.py` still lists S5 for it.
  - CI: the PM adds the `tests/flags` step and the `pyproject.toml` `mypy_path`/`files` entries at the merge (not edited here).
  - `not_run`: GPU runs, real models, the real S4 stage with faiss, CI on Linux, a dev-machine smoke. Noticed, not done: `tests/dedup/dd_helpers.py` still carries the old list shape of `possible_dup_band` (S4 never reads it; not changed, outside scope).

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| What S2 stores for NSFW, watermark, IQA | `src/curation/gpu_pass/shard.py` 387-404, `tables.py` `SCORES_SCHEMA` (this worktree) | raw | `nsfw_level` = sum of label position x p, `extra` JSON `{labels, p}`; `watermark_p` = p of the positive label; `iqa` raw metric; one row per (content, signal) | source-verified |
| Meaning of `features.aspect`, `blur_lap`, `bytes_per_pixel` | `src/curation/decode/features.py` 282, `tables.py` `FEATURES_SCHEMA` | raw | `aspect` = width / height (so a tall image is below 1: S5 uses long over short side); `blur_lap` and `jpeg_q_est` may be null | source-verified |
| S4 tables S5 reads | `src/curation/dedup/tables.py` `CLUSTERS_SCHEMA`, `EDGES_SCHEMA`; `contracts/README.md` S4 tables | raw | `kind` `near`/`possible`, `phash_dist` int16, `sscd_cos` nullable float32, `cluster_id` = smallest content id, one clusters row per node | source-verified |
| Stage commit, resume, one writer per shard | `src/curation/storage/shards.py` `ShardWriter`, `resume_check`; `dedup/run.py` clusters phase; decision 92 | raw | attempt id per commit, state file written last, `resume_check` compares stage hash and input digest; two racing writers each commit an attempt (tested) | source-verified + experiment (`test_s5_two_writers...`) |
| Decode-pass index and GPU-pass freshness | `src/curation/decode/index.py` `read_index`, `gpu_pass/reader.py` `check_current`, `plan.py` `plan_jobs` | raw | a stale or open index or a GPU shard under another stage hash raises; S5 maps these to `FlagsInputError` | source-verified + experiment (`test_s5_storage_inputs.py`) |
| Profile sentinels and object keys | `src/curation/profile/spec.py` 56-113, 374-403; `sentinels.py` | raw | a key that lists a sentinel accepts it as the whole value; `Obj` with `sentinels=(FA,)` exports `anyOf` in the schema; `Opaque` refuses reserved words inside | source-verified |
| Exact floor of share x n | Python `fractions.Fraction(float)` is exact; `math.floor(Fraction)` returns an int (standard library) | summary | used so a float share never rounds up by representation error; behaviour pinned by `test_s5_lowest_fraction_*` and its Hypothesis property | documented + experiment |
| Thread pool order | `concurrent.futures.ThreadPoolExecutor.map` yields results in input order (standard library) | summary | shard tables are concatenated in listing order, so the first-seen rule is deterministic | documented |
| pyarrow struct column from dicts | pyarrow (installed) `pa.array(list of dict, type=struct)` | experiment | `clusters_rep` `occurrence_id` struct reads back as `{source_id, relative_path}` dicts (`test_s5_stage`) | experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Cut points `filters.min_side.flag_below`, `aspect.flag_above`, `file_bytes.flag_below` | same keys; `flags/settings.py` `_threshold`; `profile/model.py` | `min_side` integer >= 2 (a side is >= 1 px: 1 flags nothing); `aspect` number >= 1 (long over short side: lower flags every image); `file_bytes` integer >= 1 (review round 1, class sweep); `fit_from_gt` -> `None` -> `not_run: not fitted: <key>`; other sentinel refused | `curation.example.yaml` (`fit_from_gt`); dev example extends it | `test_s5_settings` OVERRIDES + REFUSALS; `test_s5_filters` resolution tests; `tests/profile/test_validation` | Configurable |
| `filters.blur.threshold`, `filters.compression.threshold` (share of the run's own scores) | same; `_threshold` kind `share` | number strictly between 0 and 1 (profile model: `fraction(FG, lo_open, hi_open)`): 0 flags nothing and 1 every image, `enabled` switches a filter off | `fit_from_gt` | `test_s5_settings` (0.9; 0, 1, 1.5, -0.1, nan, text refused); `test_s5_blur_*`, `test_s5_compression_*`; profile cases 0.2 / 0.999 / 0 / 1 / 1.5 / -0.1 | Configurable |
| `filters.blur.signals` | same; `_filter` | non-empty distinct subset of `lap_fixed`, `iqa` | `[lap_fixed, iqa]` | `test_s5_settings` (`["iqa"]`, empty, duplicate, unknown); `test_s5_blur_honours_the_signal_list...` | Configurable |
| `filters.watermark.{slight_min, medium_min, obvious_min}` (decision 148, replaces `thresholds`) | same; `_threshold` kinds `unit_above_0` (slight) and `unit`; `_require_rising`; `rules.watermark_cuts` | `slight_min` in (0, 1] (0 flags every scored image), the others in [0, 1]; the fitted ones strictly rising | `fit_from_gt` each | `test_s5_settings` (override, range, order, absent, partial sentinel); `test_s5_watermark_three_ordered_levels...`; `test_s5_property_the_watermark_level...`; profile `test_validation` override and refusal cases | Configurable |
| `filters.nsfw.level_map` | same; `_threshold` kind `level_map`; profile model `MapOf(enum(NSFW_LEVEL_TARGETS), min_items=1, FG)` (the vocabulary lives once, in `profile/enums.py`); labels checked against the stored labels at run time | non-empty map label -> `none`/`nsfw_suggestive`/`nsfw_explicit`/`review` refused at profile load too; labels are plain names (letters, digits, `_`, `-`); keys must equal the model's labels | `fit_from_gt` | `test_s5_settings`; `test_s5_nsfw_*` (map, review target, label mismatch refused); profile cases (override, bad target, action as target, sentinel target, dotted label, empty, list) | Configurable |
| `filters.nsfw.uncertain`, `reject_requires_two_models` | same; `_filter` | `flag`/`review` (never `reject`, R-001); bool | `review`, `true` | `test_s5_settings`; `test_s5_nsfw_rejects_when_the_profile_does_not_require...`; profile case `uncertain=reject` refused | Configurable; the refusal of `reject` is safety-bound |
| `filters.<name>.actions.<flag>` for min_side, aspect, file_bytes (`low_quality`), blur, compression, watermark (3), nsfw (2), ai_metadata, ai_detected | same; `_action` | flag/review/reject; every flag of the filter required, a stray key refused | example profile | `test_s5_settings` (each key overridden and refused); `test_s5_resolution_...worst_action`, `test_s5_watermark_...`, `test_s5_nsfw_*`, `test_s5_ai_metadata_*` | Configurable. `watermark_slight` is used since decision 148 (three flag-only watermark levels, each its own cut point key; row above) |
| `filters.text_heavy.{threshold,actions}`, `filters.ai_detected.threshold` | same | number; flag/review/reject | `fit_from_gt` | `test_s5_settings`; filters are `not_run` (no model): `test_s5_a_filter_without_a_model...` | Configurable, validated, not consumed until a model exists |
| `filters.<name>.enabled` | same | bool | example profile | `test_s5_settings`; `test_s5_a_disabled_filter_writes_nothing` | Configurable |
| `dedup.possible_dup_band` | same; `_band`; model `Obj` + `FA`; `rules._hamming` | `{phash_hamming_max int >= 0 and below features.phash_bits (profile rule: equal makes every edge qualify), sscd_cosine_min in (-1, 1]}`; sentinel -> `None` -> `not_run` | `fit_from_audit` | `test_s5_settings`; `test_s5_possible_dup_*` (both bounds inclusive); profile cases (refusals incl. cosine -1 and a hash band as wide as the hash) | Configurable |
| `dedup.possible_dup_action` | same; model `enum(flag, review)` | `flag`/`review`, never `reject` (one signal, R-001) | `flag` | `test_s5_settings`; `test_s5_possible_dup_follows_the_band_and_the_action...`; profile cases | Configurable; the refusal of `reject` is safety-bound |
| `dedup.representative_order` | same; `_settings` | non-empty distinct names of the five criteria | `[folder_mode_first, not_rejected, resolution, iqa, file_bytes]` | `test_s5_settings`; `test_s5_rep_*` (each criterion, order, subset) | Configurable |
| `input.sources[].mode` (`folder_mode_first`) | same; `_source_modes` | `folder`/`free_style` per configured source | example profile | `test_s5_settings`; `test_s5_rep_folder_mode_comes_first...` | Configurable |
| `runtime.cpu_workers` (threads reading shard tables) | same | `auto` or integer >= 1 | example profile | `test_s5_settings` (5, `auto`, 0 refused) | Configurable |
| Retained literals | `flags/*.py` | flag names (`contracts/README.md#enums`), `NSFW_SIGNALS = ("nsfw_level",)`, `NO_MODEL` reasons, `LEVEL_TARGETS`, `REPRESENTATIVE_KEYS`, `BLUR_SIGNALS`, `SOURCE_MODES`, `ACTION_RANK`, `STATUS_OK = "ok"`, stage, shard and file names, `CODE_VERSION` | n/a | n/a | protocol-bound (schema vocabulary, stored-table vocabulary); `POSSIBLE_ACTIONS` and `UNCERTAIN_ACTIONS` safety-bound (R-001); no `defect`. Not read: `runtime.shard_size` (S5 is one global shard) |

## Review round 1 (review `.tmp/r1/review.md`, FAIL on one P2; causes and fixes)

- **F1 P2, ci/lint:** cause: the PM added `s5_helpers` to ruff `known-first-party` (`pyproject.toml:40`) at merge, after my clean ruff run, and did not rerun ruff, so the import blocks of the five `tests/flags/test_s5_*.py` modules (third-party block when I linted) became I001. Fix: `ruff check --fix tests/flags`. Class sweep: every `known-first-party` name has one file (14 of 14); every `tests/flags` module is matched by the mypy `files`, and `tests/flags` is in `mypy_path`; the bare-name imports `gt_helpers`, `gt_world`, `test_spawn`, `test_storage_scratch`, `race_child` are not listed, which is consistent today (ruff clean) and not in this change.
- **P3-1 test gap:** cause: my boundary tests covered the hash bound (`<=`) only; the cosine bound (`>=`) was exercised by values away from the edge. Fix: `test_s5_possible_dup_a_value_on_either_bound_is_inside_the_band` (0.75 is exact in float32).
- **P3-2 latent R-001:** cause: I counted NSFW signals present in the run (`len(models) >= 2`), which is true for every image once one image has a second score. Fix: per-image count of the models that scored the image (`scored_by[node] < 2` caps to `review`), test with a second model scoring another image. Agreement on the level stays with the mapping of the second model (T-008c).
- **P3-3 config and the class sweep:** cause: I bounded each threshold by its type (`> 0`), not by the values that make the comparison vacuous. Swept every key of this change; refused at profile load and in the S5 settings: `aspect.flag_above` < 1, `min_side.flag_below` < 2, `blur`/`compression` share 0 and 1, `watermark.slight_min` 0, `possible_dup_band` cosine -1, `possible_dup_band` hash distance equal to `features.phash_bits` (profile rule). Left as they are, with the reason: `file_bytes.flag_below` 1 flags only empty files (not vacuous), `watermark.obvious_min` 1 flags only a score of exactly 1, `text_heavy.threshold` and `ai_detected.threshold` have no model and no known scale (filters are `not_run`).
- **P3-4 config:** cause: the shape of `level_map` was left to S5 at Step 0 and the profile spec kept `Opaque`. Fix: `MapOf(enum(NSFW_LEVEL_TARGETS))` (vocabulary once in `profile/enums.py`, shared with S5); labels must be plain names.
- **P3-6 docs:** cause: I updated the watermark rows for decision 148 but not the actions row (line 118). Fixed, and the handoff's open-questions sentence.
- **P3-5 (S4 currency trusted, documented):** unchanged by design (implementation notes); S4 hashes need S4's whole profile block.
- **P3-7 hygiene:** scratch removed (see the report), `.tmp/r1/review.md` kept.

## Handoff

- **Current status:** built and self-reviewed against the Step 0 plan and the PM answers; waiting for the PM review and merge.
- **What was already done:** everything under Steps and Completion report; no commit (the PM commits).
- **What the next agent must do:** PM: add the `tests/flags` CI step and `mypy` entries, merge piece 1 first; piece 2 reads `flags.parquet` (`content_id`, `flag`, `filter`, `level`, `action`, `signal_value`) and `clusters_rep.parquet` (`occurrence_id` struct, `content_id`, `cluster_id`, `is_rep`, `rep_occurrence_id` struct); S6 to S8 must bind the `dedup_rep` state attempt in their input digest. The two former open questions are answered (watermark: decision 148; NSFW `uncertain:<label>`: kept).
- **What must not be repeated:** a typed threshold; a reject on one signal; pytest run inside `.tmp` without its own ini file (the worktree `pyproject.toml` wins `sys.path`); a long `tmp_path` root for a shard test (Windows 259 characters).

## AUTO PROGRESS 2026-11-12T07:40:18+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012-s5\.tmp):
  - `## t012-s5`
  - `M ../configs/curation.example.yaml`
  - `M ../contracts/README.md`
  - `M ../contracts/schemas/profile.v0.schema.json`
  - `M ../docs/implementation-notes.md`
  - `M ../docs/stages/S5-soft-flags.md`
  - `M ../src/curation/profile/model.py`
  - `M ../src/curation/profile/reads.py`
  - `M ../src/curation/profile/rules.py`
  - `M ../tasks/active/T-012-1-s5-flags-and-rep.md`
  - `M ../tests/profile/profile_helpers.py`
  - `M ../tests/profile/test_reserved_words.py`
  - `M ../tests/profile/test_validation.py`
  - `?? ../src/curation/flags/`
  - `?? ../tests/flags/`
- last changed files: `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t012-s5/tasks/active/T-012-1-s5-flags-and-rep.md`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t012-s5/tests/flags/test_s5_rep.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t012-s5/tests/flags/test_s5_filters.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t012-s5/src/curation/flags/rep.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t012-s5/src/curation/flags/filters.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t012-s5/docs/stages/S5-soft-flags.md`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t012-s5/.tmp/mutants.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t012-s5/.tmp/dbg.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t012-s5/.tmp/where.py`; `D:/Project_github/image-curation-pipeline/.tmp/worktrees/t012-s5/docs/implementation-notes.md`
- last assistant text: Status: both profile runs are progressing without failures so far (part A about 8%, part B started). I'm waiting for them to finish.
