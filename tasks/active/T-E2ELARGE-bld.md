# T-E2ELARGE-bld: crawl-like corpus builder, ground-truth label table and scorer (phase 1b)

Worker `e2ebld` (Claude Sonnet 5.5; effort not set by me). R-IDs: R-001, R-003, R-005, R-007, R-011, R-013, R-029, R-030, R-031, R-037; decisions 358, 360-363. Task: [T-E2ELARGE.md](T-E2ELARGE.md) (read only). Nothing committed; no `src/` change.

## Step 0

**Unknowns, ranked (user-approved scope, decision 363; I continued with my proposed answers; PM decision pending user review for each):**
1. **Split values in the key tables.** `labels_gt.split` accepts only `dev` and `test` (`fit/result.py:38`, `fit/inputs.py:_split_of`). Answer taken: calibration rows are written with `dev` into one Storage root, held-out rows with `test` into another; the label table keeps `calibration`/`held_out`.
2. **Scenario ids and kinds.** The fit joins labels to S0 `files` on `(scenario_id, relative_path)`: the key scenario id equals the pipeline input source name (`web-folders`, `mixed-crawl`, `root-files`, `gold-copy`); the `kind` comes from the spec (`key_scenarios`; example: `wrong_folder`, `free_style_mix`, `free_style_mix`, `composed_crawl`). `load_inputs` lists a kind it does not use as ignored, so **only `web-folders` (kind `wrong_folder`) feeds the folder-health fit**; the technical and duplicate fits get nothing from this corpus unless the PM changes a kind in the spec (a scenario has one kind; `near_duplicates` would then stop the health fit for it).
3. **Annotator of public-set rows.** `benchmark` (tier `gold`), so user-label consumers (`concept_reference_rows`) never take them; the gold copy keeps `user`.
4. **Gold copy edits.** The 40% edit chains apply to non-gold files only; the gold copy is exactly what `composed_crawl` wrote through `build_all`.
5. **Hard outcomes.** `plan.py` has `keep` and `non_image`; the documented decision outcome `invalid` (contracts Enums) is used for truncated, animated, tiny and zero-variance files (`construction_only`); soft edits (blur, watermark, caption), off-topic images and near-duplicate group members get `expected_outcome` null (R-003, `composed.py:_row`).

## Handoff (four labels)

**Current status:** DONE for the done check; ready for review. 68 tests pass; demo build and score run done; 10 of 10 mutants killed; ruff, ruff format, mypy clean on `experiments/e2elarge`.

**What was already done:** package `experiments/e2elarge/` (`spec`, `sources`, `augment`, `defects`, `layout`, `split`, `realize`, `build`, `label_table`, `score`, `__main__`, test helper `tiny_corpus`, tests `test_spec_split`, `test_build`, `test_score`), `corpus.example.yaml`, `names.example.yaml`, `score.example.yaml`. CLI: `python -m experiments.e2elarge build --spec <yaml> --out <dir>` and `score --labels <parquet> --manifest <parquet> --split held_out --out <dir>`.

**What the next agent must do:** (a) put the food101, flowers102, oxfordpet downloads in `data/datasets/<set>/gold/<class>/` (the example spec refuses a missing root; `names.example.yaml` has no entries for them, so their folders come out plain or numbered only; add translated or ambiguous entries when class names are known); (b) run the real build from the main checkout (`project_root: ../..` resolves from `experiments/e2elarge/`); the real plan on caltech256 + voc2012 + the three pools already gives 11,184 files, 100 folders, edited share 0.40 (the other three sets and the gold copy add the rest toward about 15,900); (c) install the key tables into the run's data root before the calibration fit (copy `<out>/key/calibration/shards/` for the calibration pass; the fit and `load_scenario` read the run store, and no installer command exists, see Noticed); (d) add `experiments/e2elarge` to `ci.yml:166`.

**What must not be repeated:** the scout research (the plan holds it); do not run the demo with the whole `dataset/real_dataset` (189 MB copied three times: corpus copy, baseline crawl, composed crawl); keep `output_root` short (key-table paths hit the Windows 259-character limit: a 267-character path failed in the first test run).

## Behaviour

- **Spec** (`spec.py`): every key required, unknown keys refused, ranges and enums checked, source roots, output root and names file resolved through links and required inside `project_root` (`project_root` is a required key because the worktree's sources live in the main checkout); output may not overlap a source root; `gold_copy.ground_truth.split.dev_fraction` must equal `split.calibration_share`; the gold block is validated by `GroundTruthSettings.from_values`.
- **Layout** (`layout.py`): folder source `web-folders` (numbered, plain, translated, ambiguous or multi-keyword names; keywords from `info.txt`, `mapping.csv` or the folder name by the spec's shares; separator from the spec), free-style source `mixed-crawl` (opaque subfolders), root-level source `root-files`, off-topic images per folder, near-duplicate groups across folders (same split side), technical defects. Output names are opaque 12-hex tokens (no label in a name).
- **Edits** (`augment.py`): 1-3 distinct ops for `augment.share` of **all** non-gold files (first version applied it to the editable subset only and gave 32%; fixed: demo edited share now 0.400). Reused `apply_transform`: resize, reencode, crop, blur, watermark; added border, caption strip, screenshot frame, colour shift, rotation, format change. Caption and watermark text is the folder's first keyword (the dataset name where no folder), no word list. An op the image cannot take is recorded `applied: false` and the chain continues; `edit_count` counts applied ops only.
- **Defects** (`defects.py`): truncated JPEG, zero byte, non-image bytes, animated GIF/APNG/WebP, tiny, zero variance, each with the decision policy's reason (`TRUNCATED`, `NON_IMAGE`, `NON_IMAGE`, `ANIMATED`, `TOO_SMALL`, `ZERO_VARIANCE`). `TOO_SMALL` holds only while the run profile's `integrity.min_side_px` exceeds the generated side; the scorer reports it per reason.
- **Build** (`build.py`, `realize.py`): plan (pure) -> metadata files -> shards on a process pool (workers from the spec) -> gold copy through `composed_crawl` and `build_all` unchanged (store `<out>/gold_gt`, crawl copied into `corpus/<gold name>/`) -> label table -> disk verification (a missing, unlisted, wrong-size or `.part` file fails the build) -> key tables. A shard is done when its Parquet result exists and every file it lists matches; a rerun skips done shards; a plan or spec change redoes them; a build state of another spec is refused.
- **Split** (`split.py`): units are source items or whole near-duplicate groups; per stratum (source, topic) the units are ordered by edit signature and every k-th goes to calibration (systematic, seeded offset), so every stratum and every edit signature inside it is within 1 unit of `share * n`. Gold-copy sides come from `build.py`'s own dev/test split, whose `dev_fraction` the spec ties to the calibration share (keyword components stay whole).
- **Key tables** (`label_table.py`): per split a Storage root `<out>/key/{calibration,held_out}/`, one finished `ground_truth` shard per source, written with `store.shard_writer` and the same schemas (`LABELS_SCHEMA`, `FILES_SCHEMA`, `SCENARIOS_SCHEMA`); read back with `curation.ground_truth.load_scenario` in the test. The gold copy's rows are `build.py`'s own, ids remapped to the source name.
- **Scorer** (`score.py`): joins by full path, else path inside the source (ambiguous or duplicate rows are listed), computes 17 metrics with Wilson intervals overall and by source, seen/unseen, defect, folder-name kind, edit op, edit count; lists every wrong reject with its reasons (Parquet has all, Markdown the first `max_listed`, saying how many more); states every metric below its target (targets only where the rules give one: kept-correct recall 1.0, hard-defect removal 1.0; everything else prints `no_target`); lists unscored rows and manifest rows of another split; names what it cannot score (cluster pairs, Haiku, spend, VRAM, wall time).

## Results (commands run)

| Check | Command (through `tools/agent-workflow/test_slot.py`, `TEMP`/`TMP`/`--basetemp` under `.tmp/`, `-n 2`) | Result |
|---|---|---|
| Tests | `pytest experiments/e2elarge -q -n 2` | **68 passed** in about 13 s (free RAM 15.1 GB, free commit 25.3 GB before) |
| Lint | `ruff format --check experiments/e2elarge`, `ruff check experiments/e2elarge` | `16 files already formatted`; `All checks passed!` |
| Types | `mypy experiments/e2elarge` (MYPYPATH `src:tests/ground_truth`) | `Success: no issues found in 16 source files` |
| Demo build | `python -m experiments.e2elarge build --spec .tmp/demo/demo.spec.yaml --out .tmp/demo/out` (2 workers, 4 shards, 7.3 s) | 190 files from caltech256 + voc2012 `gold/` + 126 gold-copy files (6 of the user's folders copied to `.tmp/demo-gold`); `built 316 rows; disk check {'label_rows': 316, 'files_on_disk': 327, 'metadata_files': 11}`; edited share 0.400; edit counts {0: 114, 1: 41, 2: 25, 3: 10}; defects 3 of each of 6 kinds; 12 folders (3 each of 4 kinds); key tables calibration 79 rows, held-out 237 rows; report `.tmp/demo/keep/build_report.json` |
| Demo score | `python -m experiments.e2elarge score --labels ... --manifest <synthetic> --split held_out --out .tmp/demo/score` | `{'split': 'held_out', 'label_rows': 237, 'scored': 234, 'wrong_rejects': 2, 'below_target': 1}`: the join, Wilson intervals, below-target line (`kept_correct_recall 0.987 (151/153) < 1.0`), wrong-reject list, 3 unscored label rows and the 79 other-split manifest rows are in `.tmp/demo/score/score_report.md`. **The manifest is a synthetic test double that plants 2 wrong rejects and drops 3 rows; the numbers say nothing about the pipeline.** |
| Real-data plan | `plan_corpus` on the example spec restricted to caltech256 + voc2012 + 3 pools (no image read) | 11,184 files (base 5,584, off-topic 648, near-dup copies 435, defects 217, free-style 4,000, root 300), 100 folders (20/40/25/15), edited share 0.400, 0 unused pool images |
| Mutants (scratch copy `.tmp/e2ebld/mut/`, then deleted) | `.tmp/e2ebld/mutants.py` | **10 of 10 killed**: M1 share bound `<=`->`<` (2 failed), M2 missing keys not refused, M3 split step x1.5, M4 split ignores edit signature, M5 group members decided, M6 soft edits decided, M7 key split values swapped, M8 tiny file expected keep, M9 off-topic always forbidden, M10 Wilson z from confidence. While planning the mutants I saw by reading that M4 and M6 would have survived the first tests, so I added the per-signature property and the soft-row test before running them (the survival itself was not run) |

**Key tables in the existing reader:** `test_key_tables_load_in_the_existing_reader_per_split` calls `curation.ground_truth.load_scenario` for all four sources on both split roots (kind, scenario id, row counts equal the label table, split values only `dev` or only `test`, no row on both sides) and `curation.fit.inputs.split_of` and `gold_images` (the fit's own reader functions) on the gold-copy rows with synthetic S0 `files` rows. **Not run:** the `fit` and `evaluate` commands themselves (they need S0-S4 stage tables from a pipeline run on this corpus).

**Test sets named in the brief:** every test importing a changed module = the 3 new test files (nothing existing was changed, `src/` untouched, so no existing `tests/ground_truth` test imports a changed module). The configs sweep and `tests/profile/test_config_key_effect.py`: not needed, no `configs/` key changed. The digest-pin suites: not needed, no pinned digest input changed. Hypothesis: derandomized settings written into the tests (`derandomize=True`, `max_examples` 40-60); I did not find a registered `ci` profile for `experiments/` (`grep register_profile` in `tests/conftest.py` and `experiments/aesthetic/conftest.py` found none), so the tests carry the equivalent settings themselves. `not_run`: GPU, model, network, paid call, full suite, the real 15,900-file build (three sets not downloaded yet).

## Research evidence

| Claim | Class | Source |
|---|---|---|
| Key tables are read by `load_scenario(store, scenario_id)` from a Storage state (stage `ground_truth`, files `labels_gt.parquet`, `crawl_files.parquet`, `ground_truth_scenarios.parquet`, `report.json`); fits join on `(scenario_id, relative_path)` and accept split `dev` and `test` only | source-verified | `hooks.py:49`, `build.py:435`, `fit/inputs.py:51,420` |
| `composed_crawl` needs `Ctx` (gold-bound); `build_all(settings, store, project_root)` builds it; `jobs_of` always adds `gold_baseline` | source-verified | `composed.py`, `build.py:142,486` |
| Fits use only kinds `gold_baseline`, `merged_folders`, `wrong_folder`, `near_duplicates`; others are listed as ignored | source-verified | `fit/inputs.py:32-38,427` |
| Hard reasons: `NON_IMAGE`, `CORRUPT`, `TRUNCATED`, `ANIMATED` from `files.status`; `ZERO_VARIANCE`, `TOO_SMALL` (profile `integrity.min_side_px`) | source-verified | `decision/policy.py:27-36,257-260` |
| Pillow 13.0.0 writes animated GIF, APNG and animated WebP (`save_all`; 3 frames read back, `is_animated` true); WebP and FreeType present; the demo's 3 animated files decode with more than one frame (test) | experiment | `.tmp/e2ebld/probe_pillow.py`; `test_each_defect_is_a_hard_technical_fact[animated]` |
| `apply_transform` ops: resize (scale), crop, reencode (format, quality), blur (gaussian, motion), watermark (text); every op but reencode writes PNG | source-verified | `transforms.py:208-258` |
| Storage refuses a key path over 259 characters on Windows (data root plus about 116-character key plus 37 reserve) | experiment | first test run: `StorageKeyError ... 267 characters`; `storage/keys.py:187` |
| experiments tests import as `experiments.<pkg>.<module>` from the project root; CI lists `experiments/aesthetic` | source-verified | `experiments/aesthetic/test_splits.py`, `.github/workflows/ci.yml:166` |

## Configuration impact and audit

No `configs/` key and no `src/` file changed. New spec `experiments/e2elarge/corpus.example.yaml` (validated, every key required) and two small data files.

| Value (spec key) | Validated config | Example | Non-default override test | Refusal test | Literal class in changed path |
|---|---|---|---|---|---|
| `project_root`, `output_root`, source roots, `names_file` | `spec.inside`, `spec_from_mapping` | yes | tiny spec uses other roots | `test_roots_must_resolve_inside_the_project_and_not_overlap`, missing key test | configurable |
| `seed` | `v_int` | 20261119 | `test_seed_and_split_share_overrides_take_effect` (plan differs) | `test_every_top_level_key_is_required`, build state of another spec | configurable |
| `parallel.workers`, `shard_size` | `v_int` | 2, 250 | workers 1 gives identical bytes; tiny shard size 40 | `parallel.workers: 0` refused | configurable |
| `public_sets[]` (`max_classes`, `take_per_class`, `extensions`, `seen_by_earlier_fits`) | `v_obj` | 5 sets | tiny sets | empty list, missing key | configurable; `seen` flags are user facts |
| `defect_pools[]` | `v_obj` | 3 pools | tiny pool (`max_side_px` 64) | enum `defect` | configurable |
| `gold_copy.*` | `v_any_mapping` + `GroundTruthSettings.from_values` | yes | tiny gold tree, `enabled` | `dev_fraction` mismatch refused | configurable; `build.py` values untouched |
| `layout.*` (folder counts per kind, origin shares, separator, file names, description template, free/root counts) | `v_obj`, `v_weights` | yes | tiny counts; too many translated folders refused by the plan | `keyword_origin_shares` without text/csv, duplicate source names | configurable |
| `off_topic.*`, `near_duplicates.*` | `v_share`, `v_range` | 0.12/0.25; 0.04, [2,4] | tiny 0.2/0.5 and 0.2 | share above 1 refused | configurable |
| `augment.share`, `ops_per_image_weights`, `soft_ops`, `ops.*` parameters | `v_obj` per op | yes | soft-op weights 40 in tiny; each op alone (parametrized over all 11) | `augment.share` 1.5 / -0.1, range low above high, all-zero weights | configurable |
| `defects.*` (shares, truncate keep, frames, formats, tiny range, solid size, junk bytes, JPEG quality) | `v_obj` | yes | tiny shares 0.06 | `tiny_min_side_px` above max refused | configurable; `EXPECTED` reasons are **protocol-bound** (decision policy), checked by a literal in the test |
| `split.calibration_share` | `v_float(0.01, 0.99)` | 0.2 | 0.5 in the override test | `assign_split` refuses 0 and 1; gold mismatch | configurable |
| `key_scenarios.*` | `v_enum` | 4 kinds | not overridden in a build (only the example values are exercised) | `not_a_kind` refused | configurable; **gap:** no build test with other kinds |
| `storage` block | `v_any_mapping` + `StorageSettings.from_values` | yes | example values only | n/a (the Storage validator refuses) | configurable |
| `score` targets, `confidence`, `max_listed` | `load_targets` | `score.example.yaml` | `--targets` option | target 2.0 refused | configurable |
| Literals kept: `KEY_SPLIT` dev/test; `HARD_REASONS`; `OP_NAMES`, `DEFECT_NAMES`, `NAMING_KINDS`; `SPLIT_STRATEGY` string; 12-hex name token; 1e6 granularity of draws | | | | | `KEY_SPLIT`: protocol-bound (`labels_gt.split`); `HARD_REASONS`: protocol-bound; names tuples: protocol-bound (schema); `SPLIT_STRATEGY`: protocol-bound label (not in the contract's two values, see risks); token length and draw granularity: artifact-bound (name collision is checked) |

## Risks and open issues

- **Kinds limit the fits (unknown 2).** Only `web-folders` feeds the health fit; no kind feeds the technical or duplicate fit. The calibration pass owner decides the kinds.
- `split_strategy` is `per_source_item_stratified`; contracts list `keyword_components` and `per_folder`. The reader does not validate it (it is only reported), but the contract text should gain the value at acceptance.
- Public-set rows are `annotator benchmark`; fits that read only `user` rows ignore them (conservative); a consumer that wants public labels must be told.
- Gold-copy rows keep `build.py`'s own sides (keyword components, `dev_fraction` = calibration share): the calibration share of the gold copy is by keyword component, so its image share is approximate (demo: 35 of 126 = 28% for 0.2).
- Near-duplicate cluster accuracy is **not scorable from the manifest** (no cluster column): the scorer reports only groups with every member removed.
- Hard-defect labels assume the run profile's `integrity.min_side_px` is above `tiny_max_side_px`; `TOO_SMALL` rows are otherwise expected-removed but kept legitimately.
- Truncated JPEGs may be classed `CORRUPT` instead of `TRUNCATED` by S1; `hard_reason_recall:TRUNCATED` would then show the difference, while `hard_defect_removed_any` still counts the removal.
- The unseen slice needs the three downloads (food101, flowers102, oxfordpet are absent now): until they exist, a build has only "seen by earlier fits" public rows and the scorer's `unseen` slice is empty (it prints `no rows`, never a made-up value).
- Real-scale build time, memory and disk are unmeasured (demo 316 rows in 7.3 s); decode-time warnings from Pillow (decompression-bomb limit) are not handled for the 12 MP pool images (they are downscaled to `max_side_px` after decode).

## Noticed, not done (out of scope)

- No command installs the per-split key tables into the run's data root; today it is a file copy of `<out>/key/<split>/shards/`.
- `ci.yml:166` lists test trees; `experiments/e2elarge` is not in it (workflow edit is outside the brief's scope).
- `mypy` `files` in `pyproject.toml` do not cover `experiments/`; I ran it explicitly.
- `names.example.yaml` has no entries for food101, flowers102, oxfordpet (class names unknown to me).
- A `parquet manifests` reader for the downloaded sets was not written: the brief says the sets come with Parquet manifests but their layout was not available; the builder reads the `gold/<class>/` folders directly, which is the layout the brief names.

## Progress log

- Step 0 written; research done. Spec, sources, augment, defects written.
- All modules and tests written; ruff, ruff format, mypy clean; peer flag blocked runs until it disappeared.
- 67 then 68 tests pass; demo build, synthetic-manifest score run, real-data plan, 10 mutants killed; scratch trees removed (kept: `.tmp/demo/{demo.spec.yaml,keep/,score/}`, 6.6 MB, plus the small scripts in `.tmp/e2ebld/`).
