# T-003 Ground-truth scenarios (documentation part)

Kind: docs
R-IDs: R-007, R-018, R-004, R-030, R-032
Task file: tasks/active/T-003-ground-truth-scenarios.md

## Brief header

- **Goal:** a complete, implementable specification of the ground-truth scenario builder over the user's gold set `dataset/real_dataset/`, so that the later code task needs no product decision: scenario definitions, the answer-key tables, the configuration keys and the labelling instructions.
- **Done check:** `.venv/Scripts/python.exe -B -I tools/agent-workflow/setup_project.py check` reports 0 fail; every scenario listed in `dataset/README.md` rule 2 has a section in the scenario specification with its inputs, its construction steps, its answer-key columns and the metric it feeds; every answer-key table and column appears in `contracts/README.md`; every tunable value is a named profile key in the example profile with its validation. List the commands and output in this file.
- **Scope (may change):** `docs/stages/G-ground-truth.md`, `contracts/README.md` (ground-truth tables only), `configs/curation.example.yaml` (ground-truth block only), `dataset/README.md` (rules for agents only), `docs/test-plan.md` (ground-truth part), `docs/implementation-notes.md`, `tasks/IMPLEMENTATION_PLAN.md` (split the T-003 row into this documentation part and the code part; add experiment A16 to the experiments list), `prompts/README.md` (the concept line now carries keywords, noticed in T-KW), this task file.
- **Out of scope:** any code; building any scenario; copying, moving, renaming or editing anything under `dataset/`; any threshold value; the teacher panel experiment A10 itself (specify only what it needs from the scenarios); `tasks/STATUS.md` and `tasks/DECISIONS_INDEX.md`.
- **Output:** a reply under 15 lines in the ORCHESTRATION 8.4 format; details in this file.
- **Step budget:** about 40 tool calls; past it, stop and report.
- **Run limit:** 60 minutes; no GPU, no network, no paid calls, no installs. Reading image files is not needed; read `info.txt` files and directory listings only.
- **Trivial:** no.

## The user's decisions (verbatim, do not narrow)

- R-007 and the opening prompt: "Ground truth là folder dataset/ tôi gán nhãn sẵn"; agents mix and merge its folders into test scenarios; a verifier is never scored on labels from its own family.
- Decision 80: "tui cũng mới copy folder dataset/real_dataset/ trong đó có tập dataset nó sẽ là tập test cho bạn".
- Decision 81, answer 3: every image of a multi-keyword folder shows all of that folder's keywords ("mặc định là đúng do tui đã manual").
- Decision 71 and R-004: no threshold is guessed; S36: "tránh hardcode hay rulebase brute force".

## Facts (measured by the PM on 2026-11-11)

43 concept folders, 936 images (jpg, webp, png), every folder has a two-line `info.txt`; 9 folders have several keywords; the same keyword occurs in several folders; 4 folders hold 438 `*.ideogram.json` side files (non-image rows, decision 67). The gold label of an image is the full keyword list of its folder; it says nothing about keywords of other folders the image might also show.

## Required content

1. **Scenarios** (each reproducible from a seed and written as copies or manifests under `data_root` or `.tmp/`, never in place): merged folders; an image placed in a wrong folder; a split folder; added near-duplicates (resized, re-encoded, cropped copies); folders without `info.txt`; a mapping CSV instead of text files; a free-style mix; and the multi-keyword cases that decisions 79 and 81 make testable (for example a composite folder that receives images from a single-keyword folder sharing one of its keywords, and a composite folder split into its keywords). For each: what is known from gold and what is not (state the limits honestly: a moved image is known not to belong to the composite only as far as gold says).
2. **Answer keys:** Parquet tables keyed by the occurrence and content identifiers of `contracts/README.md`, with the expected outcome, expected tags and the scenario and seed that produced the row.
3. **Configuration:** seeds, proportions, transformation parameters of the near-duplicate copies, output locations and scenario selection are profile values with validation; nothing is typed in source. Name the override and refusal tests the code task must add.
4. **Metrics and use:** which experiment each scenario feeds (the fitted thresholds of S6 and S8, experiments A6, A10, A16), with confidence intervals because the set is small, and the independence rule (a model never scores labels it produced).
5. **Labelling instructions** for agent reviewers who judge review batches (what to look at, the verdict vocabulary of `contracts/README.md`, what to do when unsure).
6. Record every choice the decisions do not state in `docs/implementation-notes.md` as a PM proposal.

## Task brief

- **Task name:** T-003 ground-truth scenarios, documentation part.
- **Responsible role:** documentation writer; Step 0 in this file, then stop until the PM approves.
- **Task difficulty and assigned model:** medium; Claude Code CLI worker, Sonnet 5.5 (the warm T-KW worker, same documents).
- **Reasoning effort and reason:** medium; a specification built on existing contracts.
- **Preloaded skills:** `handoff-report`.
- **Current status:** `docs/stages/G-ground-truth.md` describes the branch in general; `dataset/README.md` lists the scenario kinds in one rule; no answer-key table exists.
- **What was already done:** T-KW specified multi-keyword concepts (commit "Specify multi-keyword concepts"); the gold set is in place.
- **Expected output:** see the brief header.
- **Constraints and security cautions:** `dataset/` is read only; user text is quoted verbatim, never translated; never read `.secrets/`; the PM commits.
- **What must not be repeated:** inventing product semantics; hand-written content rules; a scenario whose answer key claims more than gold knows.
- **Ignored evidence paths:** `dataset/real_dataset/` (Git-ignored; listings and `info.txt` only).

### Research required before code

None: documentation of project-owned contracts and scenarios; no external API, library or algorithm is introduced (image transformations are named only as configurable parameters; their library is chosen by the code task with its own research).

### Configuration impact

A new ground-truth scenario block in the example profile (seeds, proportions, near-duplicate transformation parameters, output locations, scenario selection); schema and loader belong to T-005 and the code part of T-003.

## Step 0

**Read so far:** `docs/stages/G-ground-truth.md`, `dataset/README.md`, `contracts/README.md` (`labels_gt` row, identifiers, enums), the `ground_truth` block of `configs/curation.example.yaml` (gold_source, a 7-name scenario list, `min_items_per_class`, `split_by`), `prompts/README.md` (the `{name}` placeholder), the T-003 row of `tasks/IMPLEMENTATION_PLAN.md`, the test-plan table. Not yet read: `info.txt` files of the real folders (needed only for examples), `docs/gpu-execution.md` line 28. Existing facts: `labels_gt` already has the columns `occurrence_id`, `scenario_id`, `task`, `expected_outcome`, `expected_tags[]`, `label`, `tier`, `annotator`, `split`; no `seed`, no certainty column, no scenario table, no multi-keyword scenario in the profile list.

**Unknowns and failure modes**
- Gold knows only "this image shows all keywords of its own folder". It never says an image lacks a keyword of another folder, so any scenario that moves an image must not claim a negative that gold cannot support.
- The same keyword text lives in several folders; a scenario that merges or moves between such folders can make the "wrong" folder actually right. Dev/test split by folder then leaks keyword evidence across the split.
- The 438 `*.ideogram.json` side files are non-image rows (`non_image`, `remove=true`, decision 67); a scenario that drops them hides a tested outcome.
- Near-duplicate copies are not independent evidence: they must inherit their original's label and be split with it.
- A scenario built from outputs of the pipeline's own models would break independence (R-007); every key row must come only from gold, the seed and the construction record.

**Ranked questions (proposed answers; per decision 78 I proceed with the proposal unless you correct it)**
1. **Honest keys for moved images.** Proposed: the answer key states per row `known_present_tags[]` (from gold: the keywords of the image's source folder) and `unknown_tags[]` (keywords of the destination folder it is not known to show), plus a column `label_certainty` (`gold_exact`, `gold_partial`, `construction_only`). Metrics are scored only on known parts: recall of known tags, and for the destination's keywords only "not auto-rejected" (an image moved into a composite folder must reach `keep` with its source keywords, `review`, or `KEYWORD_SUBSET`, never `reject`/`no_match`), no precision claim. Narrow alternative dropped: claiming `expected_outcome=no_match` for every moved image, which exceeds gold.
2. **Multi-keyword scenarios.** Proposed set: `composite_receives_single` (a composite folder gets images from a single-keyword folder that shares one of its keywords; known present: that one keyword), `composite_split_by_keyword` (one composite folder split into several one-keyword folders, each image keeping the full gold keyword list; tests that the pipeline retags to the folder's own keyword and keeps the rest of the evidence), `shared_keyword_folders` (folders sharing a keyword, one tag in the manifest). Selection is by structure (keyword-list relations from the `info.txt` files), never by keyword text rules.
3. **Duplicates and side files.** Proposed: near-duplicate copies (resized, re-encoded, cropped; parameters, counts and seeds are profile values) inherit the original's gold row (`label_certainty=gold_exact`), expected outcome `duplicate` for the non-representative member and the original's outcome for the representative; the ideogram side files stay in every scenario as expected `non_image` rows.
4. **No text file, CSV and free-style.** Proposed: `no_text_file` removes `info.txt` in the copy, so the concept is the folder name as one keyword (R-013) and `expected_tags` is that folder name; the metric is whether the pipeline still keeps the folder's images, not tag-text agreement with gold. `csv_mapping` writes the same keywords and descriptions into a mapping CSV (name column with the separator) and must produce the same decisions as the text-file baseline (an equivalence test). `free_style_mix` ignores folders: expected tags empty, and only integrity, duplicate and filter outcomes are scored.
5. **Split and materialisation.** Proposed: scenarios are materialised as real file copies (never links) under `data_root/ground_truth/<scenario_id>/` with the answer key in `labels_gt`, a new `ground_truth_scenarios` table (scenario, seed, config hash, construction steps) and the split `dev`/`test` assigned by connected components of folders that share a keyword, so a keyword never sits on both sides (stricter than "by folder", decision 61 style rule kept). Alternative: plain by-folder split, which leaks shared keywords; the choice is yours because it changes how many folders remain in the test set.

**Plan (finish line: `setup_project.py check` shows 0 fail; each scenario of `dataset/README.md` rule 2 plus the multi-keyword ones has a section with inputs, construction, answer-key columns and the feeding metric; every table and column is in `contracts/README.md`; every tunable is a named key in the example profile with its validation; commands and output listed in this file)**
1. Specification in `docs/stages/G-ground-truth.md`: one section per scenario (inputs, construction steps with seed use, known versus unknown from gold, key columns, metric and experiment A6/A10/A16), independence rule, intervals, labelling instructions for agent reviewers (what to look at, verdict vocabulary `keep`/`reject`/`unsure`/`refused`, when unsure choose `unsure`, never judge own key).
2. Contracts: extend `labels_gt` (`seed`, `known_present_tags[]`, `unknown_tags[]`, `label_certainty`, `source_occurrence_id`) and add `ground_truth_scenarios`.
3. Profile: expand the `ground_truth` block (seeds, per-scenario selection and proportions, near-duplicate transformation parameters, output root under `data_root`, split mode, `min_items_per_class`) with validation notes; name the override and refusal tests in `docs/implementation-notes.md`; `dataset/README.md` rule 2 and `docs/test-plan.md` ground-truth part.
4. Stale passages in scope: `docs/gpu-execution.md` middle-band share (uncertain plus partial), `prompts/README.md` placeholders (`keywords`, with the folder description), plan split of T-003 into docs and code rows plus experiment A16 (the plan file is PM-owned; edited because the brief names that edit).
5. Notes (PM proposals), run the done check, completion report.

Step budget: about 40 tool calls; no code, nothing under `dataset/` touched, no threshold values.

## Steps

PM answers applied (Q1 limit, Q5 split as profile value). Progress: done = `G-ground-truth.md` (rewritten: vocabulary, 11 scenarios, split, config table, labelling instructions), `contracts/README.md` (`labels_gt` extended, `ground_truth_scenarios`), example profile `ground_truth` block, `dataset/README.md` rule 2, `docs/test-plan.md` row, `docs/gpu-execution.md` middle bands, `prompts/README.md` (keywords, new `keyword_visibility_abcd_v0`). Left: IMPLEMENTATION_PLAN split row + A16, implementation-notes, PM scope addition (decisions 83 and 84: NFC + case folding; relabel approved proposals) across T-KW passages, done check, report.

## Completion report

**Result:** documentation only; no code, no scenario built, nothing under `dataset/` touched, no threshold set.

**Changed files:** `docs/stages/G-ground-truth.md` (rewritten: vocabulary, 11 scenarios, split, config table, labelling instructions), `contracts/README.md` (`labels_gt` extended, new `ground_truth_scenarios`, decisions 83/84 wording), `configs/curation.example.yaml` (`ground_truth` block, `input.folder_mode.keyword_compare`), `dataset/README.md`, `docs/test-plan.md`, `docs/gpu-execution.md`, `prompts/README.md`, `docs/implementation-notes.md`, `tasks/IMPLEMENTATION_PLAN.md` (T-003 split into T-003 docs and T-003b code; A16 added), `tasks/REQUIREMENTS.md` R-013.

**PM scope addition (decisions 83 and 84), applied also to T-KW passages:** `docs/stages/S3-concept-scores.md`, `docs/stages/S7-vlm.md`, `tasks/REQUIREMENTS.md` R-013 and the T-KW section of `docs/implementation-notes.md` (case folding replaces "NFC only"; the review-not-reject, data-problem and separator-refusal items are relabelled approved; the manifest spelling rule and the two S7 forms stay PM proposals). Reason: T-003 builds keyword indexes and must use the same comparison.

**Checks:**
- `.venv/Scripts/python.exe -B -I tools/agent-workflow/setup_project.py check`: 18 ok, 1 warn, **1 fail** (`settings`: hooks.SessionStart 4 example vs 3 live). Cause: `tools/agent-workflow/settings.example.json` is modified by another task (T-CI, uncommitted); not touched by T-003. Fix is `setup_project.py apply --force-settings`, left to the PM. Warn: no local codex profile (environment). Links check: no dead relative links.
- Coverage grep: all 11 scenario names are in G; the 10 configurable ones are in the example profile (`gold_baseline` is always built, no key); every new answer-key column is in `contracts/README.md`.
- Grep for "NFC only": only the intentional replacement note remains.

**Not run:** any test (no code); the A10 and A16 experiments.

**Noticed, not done:** `configs/curation.dev.example.yaml` still has `root: dataset` as the source (should be `dataset/real_dataset`); out of scope. The `kind` values of `ground_truth_scenarios` are defined in G, not repeated in contracts.

**Open PM proposals (pending user review):** see the T-003 section of `docs/implementation-notes.md` (split strategy, copies vs manifests, Wilson default, example counts).

## Handoff

- **Current status:** documentation complete; one environmental `check` fail not caused by this task.
- **What was already done:** full scenario specification, contracts, profile block, test-plan row, plan split, decisions 83/84 propagation.
- **What the next agent must do:** code task T-003b after an explicit implementation command: builder, writers, override and refusal tests per `ground_truth` key (list in implementation-notes).
- **What must not be repeated:** do not re-ask settled points (Q1 limit, split as profile value); do not invent per-keyword descriptions or keyword text rules (S36).

## Round 1

QA findings (fixed at the root, swept):
1. P2 contracts `relative_path` row: now "concept names after NFC, keywords after NFC and case folding (decision 83)". Sweep: no other "NFC only" about keywords remains (only history in the T-KW task file and the replacement note).
2. P2 per-key tests: the G configuration table has `Override test` and `Refusal test` columns with one named test per key; the test plan and implementation notes link to it.
3. P3 `dup_group` is equal bytes (SHA-256, scored on S4); new column `near_dup_group` holds an original and its transformed copies (scored on pHash and SSCD), because the two stages are scored differently. The G `near_duplicates` row uses it.
4. P3 every scenario row in G names its experiment or fit (A1, A4, A5, A6, A7, S6/S8 fit, A10, A16).
5. P3 S3 and the notes: "a duplicate (equal after trimming, NFC and case folding) keeps its first occurrence".

Additions:
- A (decision 89): `vlm.image_max_side` (null default; dev 1024) in S7 "Image preparation" with validation, config hash, per-value calibration and six named tests; `contracts/vlm-request.md`; both profiles; the per-role `image.long_side` is removed as superseded (format and quality apply to the downscaled copy only); `VLM_VERIFIER_RULES.md` rule 10 links to it. Labelled PM proposals: `vlm.image_resample`, copy format and quality, copy location.
- B (decision 86): G section "Pilot input (T-014, decision 86)" and the T-014 plan row; test `test_gt_pilot_requires_copies`.
- C: the dev profile source root is `dataset/real_dataset`.

Check: `setup_project.py check` 18 ok, 1 warn, 1 fail (settings hooks, from T-CI's change of `settings.example.json`; same as the first report). Not run: tests (docs only).
