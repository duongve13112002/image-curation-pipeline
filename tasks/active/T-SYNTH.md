# T-SYNTH: labelled positives for the blur, compression and watermark fits

Brief: PM, 2026-11-15 (decisions 221, 222). Worker output below.

## Step 0 (R-004, R-007, R-003, R-031, R-030, R-032): PM approval needed, no code written

### Research evidence (read in the tree; Pillow probed in the project `.venv`: 13.0.0, freetype2 present)

| Question | Source | Finding | Class |
|---|---|---|---|
| Gaussian blur | `ImageFilter.GaussianBlur(radius: float \| Sequence[float] = 2)` | radius is a profile value | source-verified |
| Motion kernel | `ImageFilter.Kernel(size, kernel, scale, offset)`; its docstring: "only supports 3x3 and 5x5" | **a motion line longer than 5 px cannot be a Pillow kernel.** Build it as the mean of N integer-shifted copies at an angle with numpy 2.4.6 (already in `requirements-base.txt`), or `cv2.filter2D` (opencv-python-headless, also pinned) | source-verified |
| Text overlay | `ImageDraw.ImageDraw.text(xy, text, fill, font, anchor, ..., stroke_width)`, `textbbox`, `ImageFont.load_default(size: float \| None)` returns a `FreeTypeFont` | **no font file has to ship**: Pillow's bundled default at a profile-set size. Cost: one typeface, so no font diversity in the positives | source-verified |
| Fit label join | `fit/soft_inputs.py::join_soft_data` builds `SoftImage(split, content_id, values, nsfw_label, labels{field: level})` from `silver_labels`, joined on `(source_id, relative_path)` to S0 `files`, S1 `features`, S2 `scores`. `soft.py::_fit_share` and `fit_watermark` read `labels["blur" / "compression" / "watermark"]`; positive = `settings.positive_levels` (`mild`/`severe`) or watermark rank | a new source only has to yield the same `{field: level}` rows. **Its images must first pass the score mode (S0/S1/S2; `iqa` and `watermark_p` need the GPU pass, which is not in this task)** | source-verified |
| Stage and resume keys | `fit/run.py::_experiment`: `stage_hash = _digest(FORMAT_VERSION, name, RULE_REVISIONS[name], settings.view())`, `input_digest = _digest(FORMAT_VERSION, name, data_for_digest)` | a new label source enters `SoftSettings.view()` (source list and parameters); each source's label-table digest enters `data_for_digest`; `RULE_REVISIONS` of `soft.blur/compression/watermark` go 2 to 3 | source-verified |
| Existing pins | `tests/fit/test_noise_other_pins.py` pins the soft/VLM report bytes; `tests/ground_truth/test_t020b_pins.py` pins the split assignment and hash | a profile listing only `silver` and no new scenario must keep the report bytes: new output is append-only and absent for silver-only. Whether the whole-block `config_hash` pins move is **to be checked at build** (assumption) | source-verified / assumption |
| Benchmarks | N182 (Kwentar: 350 triplets, 1,050 JPG, class = folder and `_S/_F/_M` suffix, no splits, no severity) and N181 (PITA: 19,516 rows, 512x512 JPEG, all watermarked, `category_id` 1/2 unmapped, no opacity column) | PITA gives positives only | documented + measured |

### 1. Unknowns and failure modes
1. Gold images already blurry, watermarked or heavily compressed make the paired negative noisy.
2. Synthetic positives are cleaner and more uniform than crawl defects (one font, straight text, Gaussian or linear blur): the fitted cut may be too easy.
3. **F3 prevalence:** a share fitted on a set whose positive rate I set by construction does not transfer to a crawl; precision at the cut has the same problem for all three fits.
4. The level of a synthetic defect (`mild`/`severe`, `slight`/`medium`/`obvious`) is a semantic choice; it must not be a hidden mapping in source.
5. PITA has no clean images and no strength, Kwentar no severity; domain shift (COCO 512 px, phone 6000 px, gold) lets a head separate by domain instead of by defect.
6. PITA is Parquet bytes: images must become files under `data_root` (never under `data/datasets/`); Kwentar JPGs can be read in place as a free-style input root.
7. S1 `blur_lap` and `bytes_per_pixel` depend on size and format: each synthetic op starts from the source bytes and applies one defect (no chains).
8. The configs sweep, schema export and `test_config_key_effect.py` read every new key.

### 2. Questions (ranked; proposal each; if the PM is away I take the proposal and log "PM decision pending user review")
1. **Strength to level.** Proposal: each defect entry in the profile carries its own `level` (`{op: blur, kind: gaussian, radius: 3.0, level: mild}`), recorded in provenance; no mapping code, no default. The evidence reports precision per strength so a wrong level shows.
2. **Prevalence (F3).** Proposal (ambitious): the fit computes TPR and FPR per cut and reports precision and, for blur and compression, the flagged share **re-weighted to `fit.label_sources.assumed_prevalence.<defect>`** (profile value from the silver-estimated crawl rate; missing = refused), next to the raw numbers. Narrow option dropped: write no blur or compression value from synthetic or benchmark data (evidence only).
3. **Which source writes the threshold.** Proposal: `fit.label_sources.decisive.<defect>` names one source; the others are cross-checks (counts, test-split precision at the chosen cut), never pooled, because pooled labels from different distributions have no single prevalence.
4. **Negatives.** Proposal: synthetic = the unmodified source image (paired, same domain, best control); Kwentar blur = the 350 `_S` images paired with their `_F`/`_M` (same scene and camera; gold would add domain shift); PITA watermark = no negatives in PITA, so gold `gold_exact` images and Kwentar `_S` serve as clean negatives, stated as domain-shifted: the PITA fit is a **cross-check, never decisive**.
5. **Benchmark split.** Proposal: Kwentar by triplet base name, PITA by `image_id`, seeded with a profile `dev_fraction`; PITA capped by `benchmark.pita.max_images` (seeded sample) so S0/S2 stay bounded. Synthetic copies inherit the source image's gold split. Alternative: PITA's own train/val/test.

### 3. Design
**New label class, never gold.** New table `labels_defect` (schema in `ground_truth/tables.py`, `contracts/README.md`): `occurrence_id`, `scenario_id`, `field` (`blur`|`compression`|`watermark`), `level` (`none` or the `teacher_label.v0` values), `label_source` (`synthetic`|`benchmark`), `provenance` (JSON: op, kind, parameters, seed, library and version, source occurrence), `source_occurrence_id`, `split`, `split_group`, `seed`. `labels_gt` (tier gold) never receives these rows (R-007).
**Builder ops** (`transforms.py`, `config.py`): `TRANSFORM_OPS` gains `blur` (`kind: gaussian` with `radius`; `kind: motion` with `length_px`, `angle_degrees`, mean of shifted copies) and `watermark` (`kind: text`: `texts` list with a seeded choice, `font_size_fraction`, `opacity`, `position` a named anchor or `random`, `rotation_degrees`; `kind: logo`: `logo_paths` project-relative PNGs, `scale`); `reencode` is reused at the listed qualities. Every entry has a required `level`; values validated; unknown keys refused (`only_keys`). The step record keeps library, version, encoder.
**New scenario `defect_positives`** (`scenarios.py`): `images_fraction` of `gold_exact` images, each giving the unmodified negative plus one copy per defect entry (not chained; `near_duplicates` unchanged). Opaque names (no answer leak), `labels_defect` rows with `label_source=synthetic`, split inherited from the source's component.
**Benchmarks:** `python -m curation.ground_truth benchmark-import` reads `data/datasets/` read only, verifies the recorded SHA-256 (`extracted.sha256.json`, manifest) and writes under `data_root` `labels_defect` rows with `label_source=benchmark`. Kwentar: `_S` -> `blur/none`, `_F` and `_M` -> `blur/<level from profile>`. PITA: seeded sample decoded to files under `data_root/benchmarks/pita/`, `watermark/<level from profile>` (no strength in PITA; the text/logo id stays unused until N181's assumption is checked).
**Fit** (`soft_settings.py`, `soft_inputs.py`, `soft.py`, `run.py`, `evidence.py`, `__main__.py`): `join_defect_data` returns one `SoftData` per source (silver path untouched); the three fits run per configured source (`soft.blur[synthetic]` ...); only the decisive source writes the overlay. Too few positives or negatives on a side: `not_run` with counts, as today. **Evidence** per source: counts per split and class, precision with the profile interval on `test_split`, precision per strength; fixed caveats: F3 prevalence, "synthetic positives may not match the crawl distribution", paired-negative and domain-shift notes; no teacher is involved (labels come from provenance). Silver-only profile keeps today's bytes.
**Stage and resume (R-031):** `SoftSettings.view()` adds `label_sources`; `data_for_digest` adds each source's table digest and name; `RULE_REVISIONS` to 3; the builder scenario hash already covers its profile block; `benchmark-import` is an idempotent stage per (profile block, source SHA-256, seed), one shard per benchmark. Parquet only, parallel by shard, no brute force.

**Profile keys** (new, none optional, no source default; example in `configs/curation.example.yaml`; numbers are shape examples, to be set from an experiment, not recommendations):
```yaml
ground_truth:
  scenarios:
    defect_positives:
      enabled: true
      instances: 1
      images_fraction: 0.2
      defects:
        - {op: blur, kind: gaussian, radius: 3.0, level: mild}
        - {op: blur, kind: motion, length_px: 15, angle_degrees: 30, level: severe}
        - {op: reencode, format: jpeg, quality: 20, level: severe}
        - {op: watermark, kind: text, texts: ["sample", "(c) studio"], font_size_fraction: 0.08, opacity: 0.25, position: random, rotation_degrees: 0, level: slight}
  benchmarks:
    kwentar: {root: data/datasets/kwentar-blur/extracted/blur_dataset, levels: {defocused_blurred: severe, motion_blurred: severe}, dev_fraction: 0.5, seed: 11}
    pita: {root: data/datasets/pita-dea5711, level: medium, max_images: 2000, dev_fraction: 0.5, seed: 11}
fit:
  label_sources:
    sources: [silver, synthetic, benchmark]
    decisive: {blur: synthetic, compression: synthetic, watermark: synthetic}
    assumed_prevalence: {blur: fit_from_silver, compression: fit_from_silver, watermark: fit_from_silver}
```
**Files to touch:** `src/curation/ground_truth/{transforms,config,scenarios,tables,build,plan,__main__}.py` and new `ground_truth/{benchmarks,defect_labels}.py`; `src/curation/fit/{soft_settings,soft_inputs,soft,run,evidence,__main__}.py`; the profile schema module; `configs/curation.example.yaml` (+ dev examples); `contracts/README.md`; `docs/stages/{G-ground-truth,S5-soft-flags}.md`; `docs/implementation-notes.md`; new `docs/note/N183-*.md` (Pillow blur/text API, motion kernel limit) and `docs/note/README.md`; this task file.
**Tests importing a changed module (grep):** `tests/fit/{soft_helpers,test_fit_agent_labels,test_fit_folds,test_fit_soft_cuts,test_fit_soft_fits,test_fit_soft_run,test_noise_other_pins}.py`, `tests/ground_truth/{test_gt_transforms,test_gt_units,test_t020b_pins}.py`, `tests/profile/test_validation.py`, `tests/review/test_rvw_silver_judge.py`; plus the brief's sets (configs sweep, `tests/profile/test_config_key_effect.py`, schema export, `tests/ground_truth`, `tests/fit`, `test_fit_cv_evidence.py`, config-hash tests in `test_fit_run.py` and `test_fit_inputs.py`).

### 4. Configuration impact
New profile values: every defect parameter (kind, radius, length, angle, quality, format, texts, font size, opacity, position, rotation, logo paths, level), `images_fraction`, `instances`, benchmark roots, levels, caps, dev fractions, seeds, `fit.label_sources.{sources, decisive, assumed_prevalence}`. Paths resolve under the project root after link resolution; `data/datasets/` is read only; outputs go under `data_root`. No model, device, GPU, network or paid call. Retained literals to classify: PNG compress level (protocol-bound, existing), field and level vocabulary (protocol-bound, `teacher_label.v0`), Kwentar `_S/_F/_M` suffixes and folder names (artifact-bound), hash files (artifact-bound). Each key gets a non-default override test and a refusal test (bad value, outside path, missing level, unknown key).

### 5. Test plan
Ops: deterministic per seed; blur strength monotone (Laplacian variance falls with radius); motion length and angle change pixels; watermark changes pixels, opacity 0 refused, seeded text and position; reencode quality changes bytes; Hypothesis (`ci`) on the defect-entry validator. Builder: negative plus one copy per defect, opaque names, provenance per copy, no `labels_gt` rows, split inherited, resume, hash changes only with its block. Benchmarks: triplets in one split, `_S` negative, hash mismatch refused, PITA sample seeded and capped, nothing written under `data/datasets/`. Fit: per-source join, counts and test-split precision, only the decisive source writes the overlay, re-weighting against a hand-computed case, missing `assumed_prevalence` refused, silver-only report bytes unchanged, stage hash and input digest move with the source table, evidence JSON depth, plus the config sweep, schema export, `test_config_key_effect.py`, digest pins. 3-10 targeted mutants on changed lines. `not_run`: a real fit on S2 scores (GPU pass is out of scope; machinery proven on synthetic S2 fixtures). Done check: bare `python -m mypy`, `ruff check`, `ruff format --check`.

### 6. Finish line
(1) Three ops and the scenario write `labels_defect` rows from provenance, listed tests green. (2) `benchmark-import` writes Kwentar and PITA rows with verified hashes. (3) `python -m curation.fit` reports per-source counts and test-split precision for the six keys with the F3 and distribution caveats, and a silver-only profile is byte-identical. (4) Docs and contracts updated, configuration audit complete, mypy, ruff and the named suites pass.

## Steps (build, after PM approval; PM answers: all proposals accepted, no `logo` kind, numpy motion blur, no pin edited)

- Step 1 (done): `transforms.py` ops `blur` (gaussian, numpy-shift motion; kernel pinned in `test_gt_motion_blur_kernel_is_a_line_of_shifted_copies`) and `watermark` (kind text, bundled default font); `config.py` `_defects` validator, optional scenario `defect_positives`, `benchmarks` popped from the builder block; `plan.py`/`scenarios.py`/`tables.py`/`build.py` write `labels_defect.parquet` (DEFECT_SCHEMA) with no `labels_gt` rows; stage hash of other scenarios unchanged (test).
- Step 2 (done): `ground_truth/benchmarks.py` (`benchmark-import` CLI, Kwentar in place, PITA sample to files under data_root, SHA-256 verified, stage `benchmark_import`), `hooks.load_defect_rows`.
- Step 3 (done): fit: `fit/label_sources.py` (optional `fit.label_sources`, absent = silver only), `fit/soft_sources.py` (importance-weighted share and watermark fits per source, decisive source writes the value, others are cross-checks in `counts.label_sources`), `soft_inputs.read_stage_tables/load_defect_inputs`, `run.py` wiring (`--benchmark-source`), profile schema (all new blocks optional) + `contracts/schemas/profile.v0.schema.json` regenerated, example profile keys.
- Deviations to record in implementation-notes (PM must see): (a) assumed_prevalence sentinel is `fit_from_pilot` (an existing sentinel; `fit_from_silver` would touch contracts, schema and 6 test files); (b) `RULE_REVISIONS` NOT bumped: the silver path is unchanged and a bump would move stage hashes of existing silver runs; the new path carries `rule: label-sources-1` inside the hashed view only when `fit.label_sources` is set; (c) evidence per strength is RECALL at the chosen cut (flagged/positives per strength), not precision (negatives have no strength); (d) PITA negatives = Kwentar sharp (`clean_fields: [watermark]`), gold negatives are the untouched originals of the synthetic source; (e) re-weighted interval uses raw flagged count as n (approximation, labelled in notes); (f) kwentar checksum keys are relative to the root's parent folder (N182 layout).
- Tests so far: `tests/ground_truth/test_gt_defects.py` (33), `test_gt_benchmarks.py` (18), tests/profile passes (680, after adding 3 READY_VALUES in `tests/profile/profile_helpers.py`). mypy clean, ruff clean (src).
- Next: `tests/fit/test_fit_label_sources.py` (settings, weights by hand, share/watermark per source, cross-check, run wiring, silver-only bytes), run `tests/ground_truth` + `tests/fit` full + pin suites, docs (G-ground-truth, S5, contracts, implementation-notes with PM decision pending, N183 note + README index), mutants (3-10), audit table, completion report.
- Progress (context checkpoint): all code written; mypy and ruff clean on src; docs written (G-ground-truth section, contracts `labels_defect`, implementation-notes T-SYNTH with PM decision pending and deviations, N183 + README row). Tests: `test_gt_defects.py` 33, `test_gt_benchmarks.py` 18, `tests/fit/test_fit_label_sources.py` 37; `tests/fit` earlier 661 pass + 1 failure fixed (the example profile lists `fit.label_sources`; fixed by moving the block into `FitSettings.label_sources` and by skipping a listed class with no labels instead of refusing). Fix log: `StubConfig` tests forced `LabelSources` into `FitSettings`; `run_experiments(label_settings=...)` is passed via `extra` only when set (test lambdas patch it). Running now in background: `.tmp/tsynth/full1.log` (ground_truth + fit + review judge). Still to do: profile suite re-run, pin suites named, lint tests dir, 3-10 mutants on a scratch copy, Configuration audit + `## Worker completion` + four labels, cleanup of `.tmp/tsynth`.

## Configuration audit (row by row; "override" = a non-default value changes the result, "refusal" = a bad value is refused)

Test files: GD = `tests/ground_truth/test_gt_defects.py`, GB = `test_gt_benchmarks.py`, FL = `tests/fit/test_fit_label_sources.py`; profile suites in `tests/profile` (schema export, example sweep, `test_config_key_effect.py`).

| Key (profile) | Validated in | Example | Override test | Refusal test | Literal class |
|---|---|---|---|---|---|
| `ground_truth.scenarios.defect_positives.{enabled, instances, images_fraction}` | `ground_truth/config.py` (`SCENARIO_PARAMS`, optional scenario) | `configs/curation.example.yaml` | GD `..._levels_and_strengths_follow_the_profile_and_resume` | GD `..._is_optional_and_its_values_are_refused_when_bad` | configurable |
| `...defects[].op` (`blur` / `watermark` / `reencode`) | `config.py::_defects` | example, six entries | GD `..._writes_provenance_labels_and_no_gold_rows` | GD `..._defect_entries_are_refused_before_anything_is_written`, `..._list_must_not_be_empty_...` | protocol-bound (op vocabulary) |
| `...defects[].level` | `_defects` against `DEFECT_LEVELS` | example | GD `..._levels_and_strengths_follow_the_profile_and_resume`; mutant M7 killed | same refusal table | protocol-bound (`teacher_label.v0` levels); no level mapping in source |
| `...blur.kind`, `radius` (gaussian), `length_px`, `angle_degrees` (motion) | `_defects`, `v_positive`, `v_finite` | example | GD `test_gt_gaussian_blur_strength_is_monotone_...`, `..._motion_blur_length_and_angle_change_the_pixels`, `..._motion_blur_kernel_is_a_line_of_shifted_copies`; mutants M1, M2 killed | GD `..._gaussian_radius_is_accepted_exactly_when_finite_and_positive` (Hypothesis), refusal table | configurable; kernel construction is `protocol-bound` (stated in `motion_blur`, N183) |
| `...reencode.format`, `quality` | `_defects`; `preflight` checks the encoder | example | GD `..._reencode_defect_quality_changes_the_bytes` | refusal table | configurable |
| `...watermark.kind` (`text`), `texts`, `font_size_fraction`, `opacity`, `position`, `rotation_degrees`, `color` | `_defects`, `v_texts`, `v_color`, `validate_watermark_font` | example, two entries | GD `..._watermark_changes_pixels_inside_its_box_only_and_opacity_scales_it`, `..._text_and_position_are_seeded_and_every_value_matters` | refusal table (opacity 0, bad anchor, unknown kind, empty texts, no FreeType) | configurable; `WATERMARK_KINDS=("text",)` and anchors are `protocol-bound` (no `logo` kind: no stub) |
| `ground_truth.benchmarks.kwentar.{source_id, root, checksums, dev_fraction, seed, classes.<name>.{level, suffix, clean_fields}}` | `ground_truth/benchmarks.py::KwentarSettings`, `profile/model.py::_benchmarks` | example | GB `..._labels_come_from_the_profile_classes_and_triplets_stay_together`, `..._import_resumes_and_a_changed_level_is_a_new_import` | GB `..._values_are_refused_when_bad`, `..._rejects_unknown_and_missing_keys_...`, `..._a_file_without_the_class_suffix_is_refused` | configurable; the SHA-256 compare is `artifact-bound` (mutant M6 killed by the same-size-corruption test) |
| `ground_truth.benchmarks.pita.{source_id, root, manifest, manifest_key, level, max_images, dev_fraction, seed}` | `PitaSettings` | example | GB `..._pita_writes_a_capped_seeded_sample_as_files_and_labels_it_from_the_profile` | GB `..._pita_files_that_differ_from_the_manifest_are_refused`, `..._values_are_refused_when_bad` | configurable; manifest hash `artifact-bound` |
| `dev_fraction` split of benchmark groups | `split_groups` | 0.5 | GB `..._split_groups_is_seeded_and_leaves_both_sides_a_group`; mutant M9 killed | same | configurable |
| `fit.label_sources.sources` | `fit/label_sources.py::LabelSources.from_values`, `profile/model.py` | example | FL `..._the_decisive_source_writes_the_value_and_the_others_report_its_test_counts` | FL `..._a_bad_label_sources_block_is_refused`, `..._a_missing_key_of_the_block_is_refused` | configurable (names are `protocol-bound`) |
| `fit.label_sources.decisive.{blur, compression, watermark}` | `LabelSources` | example (blur: benchmark; compression, watermark: synthetic) | FL `..._a_cross_check_never_picks_a_value_and_reports_a_decisive_failure`, `..._decisive_source_with_no_labels_in_the_run_is_not_run...` | FL block refusals | configurable |
| `fit.label_sources.assumed_prevalence.<defect>` (fraction or `fit_from_pilot` sentinel) | `LabelSources`, profile `fraction(FP, ...)` | example sentinel | FL `..._the_assumed_prevalence_moves_the_watermark_cut`, `..._the_share_is_the_assumed_prevalence_not_the_construction_share`, `..._class_weights_give_the_positives_exactly_the_assumed_prevalence`; mutants M3, M10 killed | FL `..._a_sentinel_prevalence_writes_no_value_and_says_why`, `..._a_bad_label_sources_block_is_refused` | configurable (R-004: sentinel until fitted) |
| `fit.precision_min.<defect>`, `fit.confirm`, `fit.intervals` (existing keys, now read by the new fits) | `SoftSettings` | existing | FL `..._a_test_row_below_the_target_is_refused_under_the_point_estimate_rule`; mutants M4, M11 killed | existing settings refusals | configurable |
| `--benchmark-source` (CLI, repeatable) | `fit/run.py::run_fit` | n/a | FL `test_labelled_data_and_the_block_come_together_or_not_at_all` | same | configurable |

Retained literals in the changed path: PNG output for the new ops (`protocol-bound`, lossless defect copies); `labels_defect` column names and `label_source` values `synthetic`/`benchmark` (`protocol-bound`, contracts); `STRENGTH_SUFFIX` (`protocol-bound`, internal key); `rule: label-sources-1` in the hashed view (`protocol-bound`); the `EPS` compare slack in the weighted fits (existing constant, `protocol-bound`); no `defect`-class literal found. No hidden material default: a missing `assumed_prevalence`, `decisive` or `sources` is refused; an absent `fit.label_sources`, `defect_positives` or `benchmarks` block means "not used", not a default value.

## Worker completion (T-SYNTH, R-004, R-007, R-003, R-031, R-030, R-032)

**Work completed.** Finish line (1)-(4) met on synthetic fixtures; no real fit was run (it needs S0-S2 on a GPU).
1. `ground_truth/transforms.py` ops `blur` (gaussian; motion as the mean of numpy-shifted copies, kernel stated and pinned) and `watermark` (text, bundled FreeType font); scenario `defect_positives` writes `labels_defect.parquet` from provenance and never a `labels_gt` row.
2. `python -m curation.ground_truth benchmark-import`: Kwentar (in place, SHA-256 per file) and PITA (seeded capped sample written as files under `data_root`, manifest hash verified) as `label_source=benchmark`.
3. Fit: `fit/label_sources.py`, `fit/soft_sources.py`: importance-weighted share (blur, compression) and top-down bands (watermark) re-weighted to `assumed_prevalence`; the decisive source writes the value, other sources are cross-checks in `counts.label_sources`; evidence carries per-source counts, test-split precision, recall per strength, the F3 prevalence caveat and the "synthetic positives may not match the crawl distribution" caveat. A silver-only profile and every existing pin are byte-identical (the pin suites pass unedited).
4. Docs: `contracts/README.md`, `docs/stages/G-ground-truth.md`, `docs/implementation-notes.md` (PM decision pending), N183 + README index, regenerated `contracts/schemas/profile.v0.schema.json`, example profile.

**Result and evidence (exact commands, from the worktree, `.venv`).**
- `tools/agent-workflow/test_slot.py -- python -m pytest tests/ground_truth tests/fit` plus the pin suites: 1109 passed (before the last 2 added tests); `... tests/review/test_rvw_silver_judge.py tests/cli tests/flags/test_s5_filters.py tests/export/test_s9_settings.py tests/embedding_eval/test_a4_compare.py tests/profile -n 2`: **2137 passed, 2 skipped**; the three new files after the last edit: **89 passed**.
- `python -m mypy`: Success, no issues in 491 source files. `python -m ruff check`: All checks passed. `python -m ruff format --check`: **1 file would be reformatted, 1009 already formatted**; the file is `docs\dependencies-and-environments.md:72:44` (a Python snippet in a Markdown file), which this task did not touch (`git status` shows no change); `ruff format --check tests src`: 557 files already formatted. `eol_check.py`: clean.
- Mutants on a scratch copy (`.tmp/m`, not the worktree), run through the slot, 11 on changed lines: M1 motion dy sign, M2 motion centre, M3 positive weight, M4 point-estimate confirm, M5 R-001 guard off, M6 Kwentar hash compare dropped, M7 level vocabulary shared, M9 split keeps one side, M10 prevalence out of view, M11 weighted-precision slack: **all killed** (M4 and M6 first survived; I added `test_a_test_row_below_the_target_is_refused_under_the_point_estimate_rule` and `test_gt_kwentar_a_same_size_file_with_other_bytes_is_refused`, then re-ran them: killed). M8 (stage hash drops `label_sources`) **survives and is equivalent**: the same view is also in the input digest, so the resume key still moves; not killed, not claimed.

**Changes and reasons (deviations, all in `docs/implementation-notes.md`).** (a) assumed-prevalence sentinel is `fit_from_pilot` (a new sentinel would touch contracts and six test files); (b) `RULE_REVISIONS` not bumped, the new rule travels as `rule: label-sources-1` in the hashed view only when `fit.label_sources` is set (silver byte identity); (c) evidence per strength is recall at the cut (negatives have no strength); (d) PITA negatives are Kwentar sharp images (`clean_fields: [watermark]`), synthetic negatives are the unmodified originals; (e) the re-weighted interval uses the raw flagged count as n (approximation, labelled); (f) Kwentar checksum keys are relative to the root's parent (N182 layout). PM decision pending user review: decisive sources blur = benchmark, compression and watermark = synthetic.

**Risks.** F3: a share fitted on a set with constructed prevalence transfers only through the profile's `assumed_prevalence`, which is a sentinel until the silver estimate exists (blur and compression write nothing until then). Synthetic positives are cleaner and more uniform than crawl defects (one font, straight or rotated text, Gaussian or linear blur). The importance-weighted interval is an approximation. Benchmarks differ in domain from the crawl (PITA has positives only).

**Research evidence.** N183 (Pillow 13.0.0: `GaussianBlur`, `Kernel` 3x3/5x5 only, `ImageFont.load_default(size)` FreeType, `alpha_composite`), class source-verified; N181/N182 re-read for the benchmark layouts (documented plus measured). Table in Step 0.

**not_run.** The real fit on S2 scores (needs S0-S2 on a GPU, outside this task); GPU tests; any download or model call; full-suite run (worktree rule).

**Noticed, not done.** (1) `logo` watermark kind (needs logo assets; PM said none). (2) PITA `category_id` 1/2 text/logo mapping is unverified (N181), so it is not used. (3) `docs/dependencies-and-environments.md:72` is not `ruff format` clean (pre-existing; a bare `ruff format --check` fails on it). (4) One typeface only, so no font diversity in the positives.

**Current status.** Built and verified as above; nothing committed or pushed (PM commits); scratch removed.
**What was already done.** All of the above, including the tests and docs; every existing pin unmodified and green.
**What the next agent must do.** Run S0-S2 on the real data under a GPU authorisation, set `fit.label_sources.assumed_prevalence.*` from the silver estimate, then run `python -m curation.fit --benchmark-source ...` and commit the evidence report with the fitted values (R-004); decide the `logo` kind and the PITA category mapping.
**What must not be repeated.** Do not edit the existing pins; do not pool label classes into one fit; do not put synthetic or benchmark rows into `labels_gt`; do not bump `RULE_REVISIONS` without moving silver stage hashes on purpose; do not run pytest outside `test_slot.py` or with a long `--basetemp` on Windows.

## AUTO PROGRESS [synth-dev] 2026-11-15T12:40:06+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\tsynth):
  - `## tsynth`
  - `M configs/curation.example.yaml`
  - `M contracts/README.md`
  - `M contracts/schemas/profile.v0.schema.json`
  - `M docs/implementation-notes.md`
  - `M docs/note/README.md`
  - `M docs/stages/G-ground-truth.md`
  - `M src/curation/fit/__main__.py`
  - `M src/curation/fit/evidence.py`
  - `M src/curation/fit/inputs.py`
  - `M src/curation/fit/run.py`
  - `M src/curation/fit/settings.py`
  - `M src/curation/fit/soft.py`
  - `M src/curation/fit/soft_inputs.py`
  - `M src/curation/ground_truth/__main__.py`
  - `... 17 more lines`
- last changed files: `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tsynth\.tmp\e24.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tsynth\docs\note\N183-pillow-blur-and-text-overlay-api.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tsynth\.tmp\e22.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tsynth\.tmp\dbg.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tsynth\tests\fit\test_fit_label_sources.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tsynth\tasks\active\T-SYNTH.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tsynth\src\curation\ground_truth\benchmarks.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tsynth\tests\ground_truth\test_gt_benchmarks.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tsynth\.tmp\e12.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tsynth\tests\ground_truth\test_gt_defects.py`
- last assistant text: Now the fit tests.

## Review (Haiku)

Read-only review of `git diff 36adbb1 d9a8819` (tests and failure paths). Verdict: **PASS** (no proven P0-P2 defect).

**Probes (3 pytest runs through `test_slot.py`, interpreter `.venv`, `PYTHONPATH` = worktree `src`, `-p no:cacheprovider`):**
1. `tests/fit/test_fit_label_sources.py tests/ground_truth/test_gt_benchmarks.py tests/ground_truth/test_gt_defects.py`: **89 passed** (6.07 s).
2. Pins and hash tests (`test_noise_other_pins.py`, `test_t020b_pins.py`, `test_fit_run.py`, `test_fit_inputs.py`): 84 passed, 1 failed with `StorageKeyError: ... is 260 characters, over the Windows limit of 259`. Cause: my own long `--basetemp`, not the code.
3. `test_t020b_pins.py` rerun with `--basetemp=.tmp/r`: **27 passed**. The pin suites and `tests/fit/test_fit_run.py`/`test_fit_inputs.py` are unedited (`git diff --stat` empty for them).

**Checks against the brief:**
- Silver-only byte identity: `LabelSources.from_values` returns None without the block; `run.py` keeps the old `views`/`all_jobs` path; pins pass unedited. Holds.
- `labels_defect` never gold: `defect_positives` emits `DefectLabel` rows only, no `labels_gt` row; `labels_gt` readers (`hooks.py`, `embedding_eval/compare.py`) read `labels_gt.parquet` only; `load_defect_rows` is called only from the fit path. Holds (R-007).
- No fit value while a sentinel holds: `soft_sources.py` lines 204-209 and 343-348 return `not_run` for `pi is None`; cross-checks write no value; `SENTINEL_NAMES` includes `fit_from_pilot`. Holds (R-004).
- Stage hash and input digest: `views[soft.<defect>]` and `sources_digest` both carry `ls.view()`; `shards.py:216-220` refuses on `stage_hash` or `input_digest` mismatch. Holds (R-031).
- Synthetic copies and the split: `defect_positives` takes `side` and `group` from the source folder, so copies cannot straddle dev and test. Holds.
- `benchmark-import`: root and checksums go through `_under_project` (`resolve` + `is_under`); outputs through `check_output_root`; size and SHA-256 checked per file (`BuildError`); PITA manifest set equality checked. Holds. Not probed: a symlinked file inside a Kwentar class folder (`path.stat()` follows it; the hash still has to match).
- Profile keys: schema (3 `label_sources`/`assumed_prevalence` hits, 2 `defect_positives`/`benchmarks`) and example (fit block with `fit_from_pilot`) present; override and refusal tests per the audit table.
- **M8 (survivor): equivalent.** `sources_digest` carries `label_sources: ls.view()` into `input_digest` for each defect job, and resume refuses on either mismatch. Dropping the view from the stage hash alone does not change resume behaviour.
- **`RULE_REVISIONS` not bumped: safe.** A profile without the block gives unchanged stage hashes. With the block, `rule: label-sources-1` moves the hash. Silver-only output bytes rest on the pins (green), not on a proof, because `soft_inputs.py` (97 lines) and `evidence.py` (22) changed without a bump.

**Not run / open:** a real fit on S2 scores (GPU, out of scope); mutants not re-run (the worker's M1-M11 results are cited, not re-checked); the resume path was checked by reading, not by a live two-run probe.

**Noticed, not done:** (1) the 260-character Windows path in `test_t020b_pins` appears when basetemp is long; a shorter default basetemp would prevent it. (2) `_cross_share` with a sentinel (`pi is None`) flags by rank, which is a reporting shortcut; it is labelled `weighted_* = None`, so it is not a defect.

Scratch: `.tmp/tsynth-review/` and `.tmp/r` under the worktree, removed after the probes; no processes started.
