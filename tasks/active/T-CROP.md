# T-CROP: crop copies as near-duplicates, a validated profile option, default off

## Brief header

- **Goal:** an enabled `dedup.crop_copies` option merges crop copies in S4 only when two independent signals agree; off it changes nothing (decision 213; decision 211 covers the code; T-022/S4 work).
- **Done check (this turn):** this Step 0 is complete; no code. Build done check (after approval): the test sets below pass, the default-off golden pins hold, schema `--check` passes.
- **Scope (build):** `src/curation/dedup/`, `src/curation/fit/dedup.py` and `fit/run.py`, `src/curation/profile/{model,reads,rules}.py`, `configs/curation.example.yaml`, `contracts/schemas/profile.v0.schema.json`, S4 docs, `docs/note/`, tests. **Out of scope:** S5 review route for single-signal crop pairs, widening the `start` envelope, any GPU or model run, the fit run on real data, `data/`.
- **Output:** reply about 10 lines; details here.
- **Step budget:** this turn about 30 tool calls (used about 20).
- **Run limit:** 35 minutes; no GPU, model, provider, network or paid call; no Git writes.
- **Trivial:** no.

## Task brief

- **Task name:** T-CROP. **Role:** dev (Step 0 only). **Model:** Sonnet 5.5, no effort set by me.
- **R-IDs:** R-005, R-001, R-003, R-004, R-030, R-031, R-032. **Map:** `.tmp/T-CROP/T-CROP-map.md` (facts; lines re-verified below).
- **Current status:** Step 0 written, waiting for approval. **Already done:** read the map, `pairs.py`, `clusters.py`, `stagehash.py`, `model.py:512-540,628-687`, `S4-dedup.md`, `fit/run.py:50-80`, grep of `fit/dedup.py`, `gpu_pass/tables.py`. **Must not be repeated:** re-scouting the map.
- **Ignored evidence paths:** none (no local run evidence used; T-E2E-SMOKE numbers are quoted from its record).

### Facts I verified (beyond the map)

1. `near` = hash AND cosine, `possible` = XOR, only `near` merges (`clusters.py:57-62`, `:3-5`). A crop pair at 0.9 fails both, so it is no edge today.
2. Stored data S4 could use without a model or new compute: the 144-bit pHash, the SSCD descriptor (`copy_descriptor.parquet`), and the main-model embedding (`gpu_pass/tables.py:18` `EMBEDDING_FILE`, rows carry `model_id`, `:46-52`). S4's corpus reads only the first two (`corpus.py:36-37`). Thumbnails are located in the corpus; `opencv-python-headless` is in `requirements-base.txt:58`.
3. The fit's `DupPair` has `a, b, dist, cos, positive, split` only (`fit/dedup.py:72-78`): truth is "same `near_dup_group`", with no transform label. So a fitted second-chance band cannot be crop-specific, and needs no hand rule about crops: it covers the gold positives that `near` misses.
4. The envelope is a hard reach: pairs outside `start.*` are never stored (`pairs.py:61-72`). The three smoke crops had cosine 0.867, 0.9196, 0.869, all at or above 0.86; whether top-(k+1) returned them is unknown (map hazard 14).
5. `tests/profile/test_config_key_effect.py` and the S4 hash tests (`tests/dedup/test_dedup_settings.py:189-193`) compare hashes for change, not against pinned digests (map section 4); `test_evidence_hash_scopes` and `test_json_depth` do not exist (grep of `tests/` and `tools/`).

## Step 0

### 1. Unknowns and failure modes

1. Whether the semantic (main-model) embedding is independent enough from SSCD: both read the same thumbnail; their errors correlate on same-scene shots. Unknown until the fit measures precision on hard negatives (same-folder non-copies). If no bounds reach `fit.dup_merge_precision_min` on dev and confirm on test, the band stays a sentinel and the option is refused as `not_run`. That is the honest outcome, not a failure to hide.
2. Whether `embedding.main_model.chosen` is fitted and whether `embedding.parquet` exists for every content (S2a); a missing table must be refused, never replaced by a fallback.
3. Whether crop copies below cosine 0.86 exist in real data (keep_fraction under about 0.9): they are outside the envelope and unreachable without widening `start`.
4. Whether the existing guard values (`max_cluster_size`, `medoid_cosine_min`) already cover crop groups: the fit's groups are by `near_dup_group` and include every copy, so the dev medoid cut 0.7836 (`curation.dev.fitted.yaml:60`) probably already spans them; confirm at build, do not assume.
5. Sweep test treatment of a key read by two stages conditionally (see pre-mortem 3).

### 2. Design: ranked options and recommendation

| Rank | Option | Verdict |
|---|---|---|
| 1 | **(c) fitted crop band over two signals**: SSCD cosine in `[band.sscd_cosine_min, near.sscd_cosine_min)` AND main-model embedding cosine at least `band.semantic_cosine_min`, whatever the pHash distance. The second signal is option (b)'s stored one. | **Recommended** |
| 2 | (a) crop-band edges go to review, not merge | Safe but does not do what decision 213 asks ("count as near-duplicates"); a single SSCD band reaches only review. Kept as the fallback rule for one-signal pairs, built later in S5 (out of scope here). |
| 3 | (b) alone, a new signal with no fitted band | Not a rule without cuts. Geometric verification (ORB or SIFT plus RANSAC, `opencv-python-headless`, on stored thumbnails, candidates only) is the strongest independent signal but adds a dependency path, per-pair CPU cost, thumbnail reads in S4 and its own fit. **Dropped as too narrow-risky for now; it is the named follow-up if the semantic band fails its fit.** |

**R-001 reasoning.** Removal happens only through a merge (every non-rep becomes `duplicate`, a hard reason, R-003). A merge needs two independent signals. pHash is global and breaks under crop (smoke: 32 to 48 against a cut of 6), so it cannot be the second signal. SSCD is a copy descriptor ([N002](../../docs/note/N002-sscd.md); its crop robustness is a claim to verify, not recorded); the main-model embedding is a different network, objective, training data and preprocessing (N131: SigLIP square resize). Independence is partial, so it is measured, not assumed: the fit scores merge precision on dev including same-folder negatives, and the test split confirms. A pair where only SSCD is in the band is not an edge (as today for any single failing signal), so no single signal can remove an image. Doubt stays unmerged (R-001: a wrong keep is cheaper than a wrong removal).

**Rule (a pure function of stored values, R-002).** `crop = ~near & (cos >= band.sscd_cosine_min) & (sem_cos >= band.semantic_cosine_min)`; precedence near, then crop, then possible; merge set = near | crop, through the same union-find and chaining guard. New `dup_edges.kind` value `crop`. `signal_masks` (shared with S5 and the fit) is untouched.

**Values that must come from a fit (R-004, none typed):** `dedup.crop_copies.band.sscd_cosine_min` and `dedup.crop_copies.band.semantic_cosine_min`, one sentinel `fit_from_audit` for the pair (same shape as `possible_dup_band`). `enabled` is a user choice (default false), not a threshold. The four existing S4 values stay fitted by the same experiment; when enabled, the guard values are re-confirmed on the same fit run.

**Fit experiment and confirmation.** Extend experiment `dedup` (A7, `fit/dedup.py`) with a `crop_copies` section; `RULE_REVISIONS["dedup"]` 3 to 4 (`fit/run.py:56-60`), name added to `DEDUP_NAMES` (`:74-77`). Input: stored `pairs` (needs the new `sem_cos` column; `DupPair` gains `sem: float | None`). Truth: unchanged (same `near_dup_group`), positives that `near` misses are the gain; negatives are every stored pair of different groups, same-folder siblings included. Scenarios: the `near_duplicates` scenarios that carry crop ops (`configs/curation.example.yaml:681`, `:700`; names verified at build) mixed with the others, so negatives are plentiful; dev for selection, test for confirmation. Selection: over bounds drawn from the observed dev pair values (as `_best_near` does, no typed grid), pick the pair that merges the most extra true pairs while merge precision of near | crop stays at least `fit.dup_merge_precision_min` (design value 0.99, `curation.example.yaml:621`); ties to the tighter bounds. Confirmation: `meets(t_tp, t_n, dup_merge_precision_min, settings.confirm, method, conf)` on the test split, exactly as `fit_near` (`fit/dedup.py:227`); an empty or too-small split never confirms (`_too_few`, `ground_truth.min_items_per_class`). The evidence names how many true pairs lie outside the envelope (unreachable). The real fit run needs a pairs run with the option on: `not_run` in this task.

### 3. Profile keys, schema, example, read rules

- Schema, `profile/model.py` inside `dedup=obj(` (near `:662-683`): `crop_copies=obj(enabled=Bool(), band=Obj(fields={"sscd_cosine_min": number(min=-1, max=1, min_open=True), "semantic_cosine_min": number(min=-1, max=1)}, sentinels=(FA,)))`, shape borrowed from `possible_dup_band` (`:671-678`). Cross-field rules in `rules.py` (beside `:489-520`): band `sscd_cosine_min` at most `near_dup.sscd_cosine_min` and at least `start.sscd_cosine_min` (the search could not have found pairs below it, same as the envelope rule); an enabled option with a fitted band needs nothing else; `enabled: true` with the band a sentinel is allowed (the pairs phase runs, the clusters phase reports `not_run`, as for unfitted thresholds).
- Example: `configs/curation.example.yaml` dedup block (`:410-414`): `crop_copies: {enabled: false, band: fit_from_audit}` with a comment. Dev overlays get the fitted band only from a real fit run (`not_run` here).
- Read rules, `profile/reads.py:187-199`: `dedup.crop_copies.enabled` read by S4 (pairs and clusters), `dedup.crop_copies.band.**` read by S4 and FIT, `tolerant_in=("score",)` for the band like `:191-195`. S4 takes the semantic model identity from `model_id` of the stored embedding rows (artifact-bound, as the descriptor does, `corpus.py` `RawInputs.model_id`), so no read rule on `embedding.main_model.chosen` is added.
- Refusals: `enabled` not a bool, band bound out of range, unknown field, band lower cut above the near cut or below the envelope, a non-`fit_from_*` sentinel, enabled with no embedding table (stage error, not a fallback).

### 4. Stage hash and `CODE_VERSION`

- `stagehash.py`: `pairs_hash` gains a `crop` entry **only when enabled** (`{"semantic_model": <stored model_id>, "rule": CROP_RULE}`), and `clusters_hash` gains `{"enabled", "band"}` **only when enabled**; off, both key dicts are the old ones. `recall_hash` follows `pairs_hash` unchanged. Block size, devices, workers stay out (`stagehash.py:1-4`).
- **`CODE_VERSION`:** the brief asks for a bump. A bump of the shared `dedup.v2` (`:15`) changes every hash, so every off-path S4 state of every existing run goes stale and is recomputed (identical tables, wasted GPU work). Recommendation (question 2): keep `dedup.v2` for the off path and put a new artifact-bound `CROP_RULE = "dedup.crop.v1"` in the enabled-only entry; that is the same effect on the enabled path and keeps the off path resumable. If the PM prefers a bump, it is one constant and one accepted recompute.
- Downstream binding: S5 and S8 are bound to `clusters` (`contracts/README.md:138`); an enabled-path `clusters` hash therefore stales them, as designed.

### 5. Byte-identity of the default-off path

Off: no `sem_cos` column and no read of `embedding.parquet`; `PAIRS_SCHEMA` and `dup_edges` unchanged; `Thresholds` carries `crop=None` and `edge_masks` is not touched; hashes equal the old ones. Proof: at build start, before any edit, capture golden digests (center, pairs exact and ANN, recall, clusters) and the Parquet table bytes of a fixed synthetic-corpus run from the unchanged tree, commit them as test pins, and assert them after the change. Mutant: dropping the `enabled` condition on the hash entry must fail the pin.

### 6. Docs that change

`docs/stages/S4-dedup.md` (`:5`, `:12`, `:21-23`, `:39`, failure modes `:35`); `contracts/README.md` (`:37`, `:114-127`, `:124` kind, `:138`); `docs/execution.md` S4 phases and `#stage-hash`; `configs/curation.example.yaml`; `contracts/schemas/profile.v0.schema.json` (regenerated by `python -B -m curation.profile.export --dir contracts/schemas`); `docs/implementation-notes.md` (the conditional-hash choice, the dropped geometric option); new notes in `docs/note/` plus its index (below); `docs/stages/S5-*` only if a consumer of `kind` needs a line (check at build). PM-owned, reported not edited: `tasks/STATUS.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_INDEX.md` (decision 213 stays at `applied: tasks/STATUS.md`).

### 7. Research required before code (before the first build edit)

| Question | Source | Class to reach |
|---|---|---|
| Does SSCD (augmentation set, crop behaviour, reported crop results) support using it as one crop-robust signal? | arXiv 2202.10261 primary text, the repo README, `N002` (which records no crop claim) | documented; record as a new note, else `assumption` |
| What embedding does the main model give (L2, dimension, `model_id`), and is raw cosine meaningful without centering? | `docs/note/N131`, `gpu_pass/tables.py:46-52`, installed model card | source-verified; centering stays an open fit question |
| FAISS: none planned. The semantic cosine is a dot product of stored vectors in numpy, like `pair_cosine` (`pairs.py:38-46`); the search call is unchanged. | N135, N156 (installed 1.16.0) | If a build change touches `search.py`, re-verify, else a one-line `no new FAISS API` row |
| Geometric verification (dropped option): only if the PM asks for it | OpenCV 5.0.0.93 source in `.venv` | not started |

### 8. Tests (names for the build)

- `tests/dedup` all (stage, settings, clusters, guard, groups, engines, storage inputs, mih, unionfind) plus new: off-path golden pins, `crop` kind merges and `possible`/`near` precedence, one-signal pair is no edge, missing embedding table refused, enabled-and-sentinel is `not_run`, resume with a changed band or model id recomputes only clusters (band) or pairs (model), block-size independence still holds.
- S4 hash pins: `tests/dedup/test_dedup_settings.py:189-193` extended: each new key changes only its hashes and, enabled only, the entry exists; off equals golden.
- `tests/fit` (the dedup fit): `test_fit_run.py` (`RULE_REVISIONS` 4 forces recompute), `test_fit_inputs.py`, `test_fit_header.py`, plus new dedup crop-band tests: below-precision stays sentinel, test split confirms or refuses, too-few groups, outside-envelope count reported. Evidence JSON depth: `tests/fit/test_fit_cv_evidence.py` (`MAX_RECORD_DEPTH`, `depth()`, `:33-97`) extended to the new evidence record; evidence hash scope: the config-hash tests in `tests/fit/test_fit_cv_evidence.py`, `test_fit_run.py`, `test_fit_inputs.py` (a changed band or option moves the right shard hash only; verified by grep to import `config_hash`).
- `tests/profile`: the configs sweep over every shipped config (`profile_helpers.py:28-30`) plus an enabled variant; `test_config_key_effect.py` (`:129` owner, `:138` rule match, `:148` effect on the owner stage only); `test_schema_export.py:57-62`; new schema tests for the refusals above with override and refusal rows.
- Every test importing a changed module: found at build by `grep -rl "curation.dedup\|curation.fit\|curation.profile" tests`, including `tests/decision`, S5 tests that read `dup_edges.kind`, `tools/ci/tests/test_workflow_and_assert.py:126` (schema check).
- Mutants (3 to 10, changed lines only): drop the `enabled` guard on the hash entry; swap `&` to `|` in the crop mask; flip precedence near and crop; drop the lower bound of the band; drop the `NaN` handling of `sem_cos`; omit the band from `clusters_hash`.
- Hypothesis (`ci` profile) on the crop mask: never an edge when either signal fails or is NaN; never overlaps `near`.

### 9. Pre-mortem of my own new code

1. **Silent merge widening:** a NaN `sem_cos` (no embedding on a side) compares False in numpy, which is the safe direction; a mistake would be `~(sem < t)`. Test and mutant above.
2. **Chaining:** crop edges feed union-find; one wrong crop edge bridges two clusters. The guard (`medoid_cosine_min`) is the net; the fit re-confirms the guard values with the option on, and a precision shortfall keeps the sentinel.
3. **Sweep test:** `test_config_key_effect.py` requires each leaf to have an owner stage and a key change to alter only that stage; `dedup.crop_copies.enabled: false` in shipped configs means the S4 entries are absent, so a variant with `enabled: true` is needed or the test sees no effect. Unverified how the sweep handles a conditional entry; first build step reads that test and adds the variant.
4. **Pairs table layout:** a column present only when enabled means readers (`read_audit`, clusters, the fit) must tolerate both layouts; a resumed run with the option flipped is refused by the changed `pairs_hash`, not mixed.
5. **Cost:** reading `embedding.parquet` adds RAM (fp16 matrix) when enabled; held under `max_resident_gb` and refused above it, never streamed silently around the budget.
6. **Fit leakage:** the band is selected on dev and confirmed on test; the guard fit and the band share pairs, so dev and test split assignment must be the existing one, not recomputed.
7. **Documents contradicting code:** `S4-dedup.md:21` says exactly one signal is `possible` and `kind` has two values; both change in the same commit as the code.
8. **Envelope reach:** over-promising. The doc says the option reaches only crops whose SSCD cosine is at or above `start.sscd_cosine_min`; the fit reports the unreachable count.

### 10. Questions (at most 5, ranked)

1. **Merge or flag?** Recommend: enabled means merge, only when SSCD band AND semantic agree; single-signal band pairs remain no edge and an S5 review route is a later task. Alternative: review only (option (a)).
2. **`CODE_VERSION`:** recommend no bump on the off path, an enabled-only `CROP_RULE` entry instead (keeps off-path resume and byte-identity); a shared bump costs a recompute of every existing S4 state.
3. **Second signal:** recommend the stored main-model embedding with raw cosine, because it needs no new compute; if its fit fails precision, the next task is geometric verification on thumbnails (OpenCV is already pinned). Do you accept that fallback?
4. **Envelope:** recommend keeping `start` as it is (0.86); crops below it are reported as unreachable. Widening `start` changes the pairs hash and recall budget for everyone.
5. **Real fit run:** recommend a separate authorised task (needs pairs with the option on over the dev scenarios, CPU, no model call); this task ships code, tests and `not_run` for the fit.

### 11. Plan and finish checks

1. Capture golden pins from the unchanged tree; read `test_config_key_effect.py` for conditional keys. 2. Research notes (SSCD crop claim, main embedding) before code. 3. Schema, rules, reads, example, schema export. 4. Corpus reads `embedding.parquet` when enabled; `pairs` column; hashes. 5. `clusters` crop kind and merge. 6. Fit section, `RULE_REVISIONS` 4. 7. Docs. 8. Tests and mutants through `test_slot.py`, `ruff`, `mypy` as the repo does. Finish: every test set above green, golden pins unchanged, `--check` clean, Configuration audit filled, `not_run` listed (real fit run, GPU, any data run).

### Configuration impact

| Value | Path | Validation | Example | Overrides and refusals | Class |
|---|---|---|---|---|---|
| option on or off | `dedup.crop_copies.enabled` | bool | `false` | override true runs pairs and S4 crop rule; non-bool refused | configurable |
| SSCD band cut | `dedup.crop_copies.band.sscd_cosine_min` | number in range, inside the envelope and under the near cut, sentinel `fit_from_*` only | `fit_from_audit` | fitted value merges; out of range, above near cut, below envelope refused | configurable, fitted |
| semantic band cut | `dedup.crop_copies.band.semantic_cosine_min` | number in range, sentinel `fit_from_*` only | `fit_from_audit` | as above | configurable, fitted |
| semantic model | none (stored `model_id` of `embedding.parquet`) | stored rows | n/a | missing table refused | artifact-bound |
| edge kind name `crop`, column name `sem_cos` | none | contract | n/a | n/a | protocol-bound |
| `CROP_RULE` | stage hash entry | n/a | n/a | n/a | artifact-bound |
| experiment revision `dedup` 4 | `fit/run.py` `RULE_REVISIONS` | n/a | n/a | recompute test | artifact-bound |

## Steps

- Step 0: approved by the PM with answers 1 to 5 (all "PM decision pending user review"): merge only through a fitted, test-confirmed band; no shared `CODE_VERSION` bump; stored main embedding is the second signal, geometric verification recorded as follow-up; envelope 0.86 kept; the real fit run is a separate task.
- Step 1 (golden pins first): `tests/dedup/test_crop_off_path_pins.py` captured from the unchanged tree (5 hashes with library versions fixed, table rows and schemas, report bytes): 2 passed before any source edit.
- Step 2 (profile): schema `dedup.crop_copies{enabled, band}`, rule `crop_copies_band_bounds`, read rows (enabled: S4+FIT; band: S4, tolerant in `score`), example `curation.example.yaml`, schema regenerated; `tests/profile` 1912 passed, 2 skipped (before the format pass).
- Step 3 (S4): settings, tables (`sem_cos`, `KIND_CROP`), corpus (reads `embedding.parquet` only when on), pairs (`sem_cos`), `crop_mask`, run (pairs column, clusters merge, edges kind `crop`, report), audit, stage hashes (`CROP_RULE`, entries only when on). `tests/dedup` 210 passed with the pins unchanged, then +26 crop tests and +4 real-reader tests.
- Step 4 (fit): `fit_crop` (cuts from observed true pairs, crop-edge precision, test confirmation, per-signal false-pair counts, unreachable count), `RULE_REVISIONS["dedup"]` 4, `DupPair.sem`, `DupData.semantic`; `tests/fit` 606 passed before `test_fit_crop` edits, 9 crop tests added.
- Step 5 (research and docs): N179 (SSCD crop robustness is NOT documented in the primary text read), N180, S4 stage doc, contracts, execution, implementation notes.
- Step 6 (checks): 12 mutants on a scratch copy, all killed; ruff check and format clean; mypy clean (277 files).

## Completion report

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Does SSCD document crop robustness? | arXiv 2202.10261 abstract page, the PDF and the repo README (https://github.com/facebookresearch/sscd-copy-detection), fetched 2026-11-15 | summary by a reader tool; the PDF sections 4.2, 5.3 and appendix B were not readable | No crop claim found; abstract: mixup/cutmix-aware contrastive learning; README: cosine above 0.75 is a copy at 90% precision on DISC. So crop robustness is unproven here and the design never relies on it (two signals, fitted, test-confirmed). Recorded in [N179](../../docs/note/N179-sscd-crop-robustness-not-documented.md). | documented (what is stated), assumption (crop robustness) |
| Three smoke crops' cosines | `tasks/active/T-E2E-SMOKE.md` Root causes table | the record, not recomputed | 0.867, 0.9196, 0.869 at keep_fraction 0.9, above the 0.86 envelope | experiment |
| What S2 stores as the main-model embedding and how S4 reads it | `gpu_pass/tables.py`, `gpu_pass/shard.py:340-350`, `dedup/corpus.py`; real-reader tests | source read | float16 L2-normalised vectors with `model_id`; non-finite rows absent; [N180](../../docs/note/N180-main-embedding-as-the-second-crop-signal.md) | source-verified |
| FAISS API | none new: the semantic cosine is a numpy dot product over stored pairs; the search call is unchanged | n/a | no row needed | source-verified |
| `ReadRule.when` and the key sweep for a key read only when enabled | `profile/reads.py:70-78,335`, `tests/profile/test_config_key_effect.py`, `config.py` stage_hash_input use | source read | `when` compares text; `stage_hash_input` is used by S8 only; unconditional S4 owner rows pass the sweep; no sweep rule added; covered by `test_the_crop_copies_keys_have_owners_with_the_option_on_or_off...` | source-verified, test |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Option on or off | `dedup.crop_copies.enabled` | bool (`model.py` `Bool()`; `DedupSettings` `_get` + type) | `configs/curation.example.yaml` `enabled: false` | override: `test_validation.py` case "on", `test_crop_copies.py::test_the_option_defaults...`; refusal: cases `"yes"`, `1`, `DedupSettings` "true or false" | configurable |
| SSCD cut of the band | `dedup.crop_copies.band.sscd_cosine_min` | number in (-1, 1], inside the envelope, not tighter than `near_dup` (rule `crop_copies_band_bounds` + `DedupSettings._check`) | `band: fit_from_audit` | override: cases "other band", "envelope edge", "as tight as near_dup"; refusal: below envelope, tighter, -1, missing | configurable, fitted (R-004) |
| Semantic cut of the band | `dedup.crop_copies.band.semantic_cosine_min` | number in [-1, 1], both fields required, unknown field refused | `band: fit_from_audit` | override as above; refusal: above 1, missing, unknown field, non-fit sentinel | configurable, fitted (R-004) |
| Band sentinel | same key | `fit_from_*` only; `None` in `DedupSettings`; clusters phase `not_run` while on | example | `test_an_enabled_option_with_an_unfitted_band...`, `test_a_sentinel_band_is_none...`, `test_the_crop_copies_keys_have_owners...` | configurable |
| Semantic model (second signal) | `embedding.main_model.chosen` (already read by S2 settings) | validated by the S2 slot rules; stored `model_id` must equal it | n/a | override: `test_main_embeddings_of_another_model...` (refused); hash: `test_a_changed_semantic_model_changes_the_pairs_hash...` | configurable (existing key) |
| Memory for the second matrix | `dedup.candidate_search.max_resident_gb` (existing) | the budget now counts both matrices | example | `test_the_memory_budget_counts_the_main_embeddings_too` | configurable |
| Edge kind `crop`, column `sem_cos`, report keys | none | contract (`contracts/README.md`) | n/a | `test_crop_copies.py` | protocol-bound |
| `CROP_RULE = "dedup.crop.v1"` | stage hash entry, only while on | pinned by the off-path pins | n/a | hash tests | artifact-bound |
| `RULE_REVISIONS["dedup"] = 4` | `fit/run.py` | experiment revision in its stage hash | n/a | `test_the_dedup_rule_revision...` (>= 2) and `tests/fit` | artifact-bound |
| Fit selection: precision target, confirm rule, intervals, min items | `fit.dup_merge_precision_min`, `fit.confirm`, `ground_truth.intervals.*`, `ground_truth.min_items_per_class` (existing) | `FitSettings` | example | `test_fit_crop.py` (stricter target, unconfirmed test split, too few) | configurable |
| Literals in the new code | none: no threshold, grid or default is typed; the fit's cuts are observed values | n/a | n/a | n/a | no `defect` found |

### Work completed, result and evidence

- **Behaviour:** default off changes nothing: `tests/dedup/test_crop_off_path_pins.py` (hashes, table rows and schemas, report bytes) was captured from the unchanged tree and still passes. On: pairs store `sem_cos`; a not-`near` pair merges (edge `crop`) only when SSCD and semantic cosine both reach the fitted band; fit mode fits the band when the audit carries `sem_cos`.
- **Commands (all through `test_slot.py`, venv Python, `PYTHONPATH=<worktree>/src`):** `pytest tests/dedup tests/fit -n 2`: 847 passed (after format); `pytest tests/profile -n 2`: 1912 passed, 2 skipped (before the format pass and before the added mode test; `tests/profile/test_examples_and_modes.py` re-run: 69 passed); `ruff check` and `ruff format --check src tests`: clean; `mypy src/curation` plus the two new test modules: no issues in 277 files; `curation.profile.export --check`: see below. Importer suites (apply, cli, concepts, decision, embedding_eval, export, flags, gpu_pass, ground_truth, review, router, stages, storage, vlm, tools/ci/tests): see the final line of the report.
- **Mutants (12, scratch copy, `.tmp/T-CROP/mutants.py`):** hash entry always on, band left out of the clusters hash, `&` to `|`, overlap with near, NaN passing, `possible` keeping merged pairs, crop edges not merged, tighter-than-near band accepted, fit ignoring the precision target, one-sided semantic cosine, fit scanning near pairs, model out of the pairs hash: all 12 killed by a real test failure; the unmutated copy passes.
- **Hypothesis (`ci` profile):** crop mask never overlaps near, needs both signals, never passes on NaN; the fit scan equals a brute-force optimum.
- **Not run (`not_run`):** the real fit on real data (separate task), any GPU or model run, any run over `data/`, `faiss` GPU paths, full suite (worktree rule).
- **Risks:** the semantic signal's independence from SSCD is unmeasured on real data; the semantic cosine is uncentered; a crop under the 0.86 envelope stays unreachable; enabling the option also merges the old "embedding only" `possible` pairs when the semantic cosine agrees.

## Fix round 1 (Gemini review of `8543cf0`: FAIL)

- **P1 fixed** in `src/curation/fit/dedup.py`: `_best_crop(x, near, p_min, c0)` takes the envelope `dedup.near_dup.start.sscd_cosine_min`; eligible pairs need `cos >= c0` and `cos > -1` (the open bound), so no pair under the envelope gives a cut; `_pack` clips `sem` to [-1, 1]. `fit_crop` counts true pairs per split as `in_envelope`, `below_envelope` (stored through the hash channel with SSCD under it) and `never_stored`; the reach figure in the reason is now "inside the envelope" and names the envelope and the outside pairs separately. `CROP_NOTE` and the module header say the same.
- **P2 fixed** in `contracts/README.md`: the `dedup_pairs` row lists `sem_cos` after `via` (as `PAIRS_SCHEMA_CROP` appends it) and says the `dup_edges` table puts it before `via`; schemas unchanged. New test `tests/dedup/test_crop_contract_columns.py` parses the documented column lists (the `dedup_pairs` row, the `dup_edges` row, the summary row) and asserts they equal `PAIRS_SCHEMA_CROP.names`, `EDGES_SCHEMA_CROP.names`, and, with `sem_cos` removed, the unchanged off-path `PAIRS_SCHEMA` and `EDGES_SCHEMA`. No earlier test compared the document with the schema.
- **Class sweep** (a fitted value's candidate range must equal what the profile accepts; every count names its envelope). All values the dedup fit returns, loaded together through `DedupSettings.from_values` and the `RULES` `dedup_envelope`, `possible_dup_band_bounds`, `crop_copies_band_bounds`:

| Fitted value | Fit candidate range | Validator rule | Pinning test (`tests/fit/test_fit_crop_envelope.py` unless named) |
|---|---|---|---|
| `near_dup.phash_hamming_max` | pairs with `dist <= start h` (`fit_near`, `:146`) | `dedup_envelope`; `DedupSettings._check` | `test_every_value_the_dedup_fit_returns_is_accepted_by_the_profile`; `test_fit_dedup.py` |
| `near_dup.sscd_cosine_min` | pairs with `cos >= start c` (`:146`) | `dedup_envelope`; `_check` | same |
| `possible_dup_band.{phash,sscd}` | `_scan_band` takes the envelope and the near cuts as limits | `possible_dup_band_bounds`; `_check` | same; `test_fit_dedup.py` band tests |
| `crop_copies.band.sscd_cosine_min` | **was** any stored true pair; **now** `[start c, near cut]`, above -1 (`_best_crop`) | `crop_copies_band_bounds`; `_check`; schema `(-1, 1]` | `test_true_pairs_under_the_envelope_never_give_the_crop_band_a_cut_under_it` (the QA repro), `test_a_pair_under_the_envelope_is_never_eligible...`, `test_an_envelope_of_minus_one...`; the brute-force property in `test_fit_crop.py` (draws `c0`) |
| `crop_copies.band.semantic_cosine_min` | cosines of eligible pairs, clipped to [-1, 1]; NaN excluded (`isfinite`) | model `number(min=-1, max=1)`; `_crop_band` | `test_a_semantic_cosine_that_rounding_pushed_past_one...`; sweep test |
| `max_cluster_size` | the largest legitimate dev group; groups under 2 members are dropped at `fit/inputs.py:233` | `integer(min=2)`; `_fitted_int(..., 2)` | `test_the_cap_and_the_medoid_cut_the_fit_returns_load_through_the_profile_too` (new); `test_fit_dedup.py` cap tests |
| `medoid_cosine_min` | smallest member cosine, finite only, clamped to [-1, 1] (`:751-767`) | `number(min=-1, max=1)`; `_fitted_cosine` | same new test (a descriptor of 1.0000001); `test_fit_dedup.py` |
| `reach` counts of the crop fit | `{dev,test}_true_pairs_in_envelope`, `_below_envelope`, `_never_stored` (each names the envelope in the reason) | n/a (evidence) | `test_the_evidence_counts_true_pairs_by_where_the_search_left_them`; `test_fit_crop.py` first test |

  No other defect found: the near and band fits already filtered to the envelope; the crop fit was the only range that exceeded its validator. The band fit's own recall counts (`no_edge`, `under_budget`) use the dev pairs the search stored, which lie inside the near/possible envelope by construction.
- **Checks (this round):** `tests/dedup tests/fit tests/profile/test_config_key_effect.py tests/profile/test_schema_export.py` through the worktree test slot with `-n 2`: 1393 passed (before the one added cap and medoid sweep test; that test and the envelope module re-run: 7 passed); `tests/dedup/test_crop_off_path_pins.py` unchanged (`git status` shows no change to it) and passing; bare `python -m mypy`: no issues (480 files); `ruff check src tests` clean; `ruff format --check`: one finding, `docs/dependencies-and-environments.md:72` (a Python block in a doc this task did not touch). The configs sweep is not touched (no new key); `test_evidence_hash_scopes` and `test_json_depth` do not exist, the evidence depth and hash-scope tests in `tests/fit` cover them and pass.
- **Mutants (this round, scratch copy `.tmp/T-CROP/mutants_r1.py`):** R1 drop the `>= c0` filter: KILLED (`test_fit_crop_envelope.py`, 1 failed); R2 drop the open-bound guard: KILLED; R3 sem not clipped to [-1, 1]: KILLED. The scratch copy was removed.
- **Not run:** the real fit on real data, any GPU or model run, the full suite (worktree rule), importer suites (no importer of the changed code besides `tests/fit`, which ran).

## Worker completion

- **Result:** both QA findings fixed and the class swept (table above). Changed files this round: `src/curation/fit/dedup.py`, `contracts/README.md`, `tests/fit/test_fit_crop.py`, new `tests/fit/test_fit_crop_envelope.py`, new `tests/dedup/test_crop_contract_columns.py`, this file. No schema, profile key, stage hash or `CODE_VERSION` change; the off-path pins are untouched and pass. `RULE_REVISIONS["dedup"]` stays 4 (the fit's output changes, the experiment revision was bumped in the build and not yet released).
- **Configuration audit:** unchanged from the build report; no new key or literal. The one retained literal in the new code is `-1.0` (the open bound of the SSCD cut and the cosine range): `protocol-bound`.
- **Noticed, not done:** in the build I edited a tracked file through a scratch script once, which the write guard flagged; later edits use the Edit and Write tools. `ruff format --check` flags `docs/dependencies-and-environments.md:72` (not mine).
- **Noticed, for the PM:** the `RULE_REVISIONS["dedup"]` bump to 4 already invalidates a cached dedup fit; whether to bump again for this fix is a PM decision pending user review (my pick: no, the fix has not been released).

## Handoff

- **Current status:** fix round 1 done and tested as above; uncommitted in this worktree (no Git writes by me).
- **What was already done:** schema, rule, reads, example, S4 code, fit code (now with the envelope-bounded crop scan and the three reach counts), tests, notes N179 and N180, docs, the contract column order, the column-order test.
- **What the next agent must do:** (PM) re-review the delta only (`_best_crop`, `fit_crop` counts, the contract row, three test files), commit; a separate authorised task runs S4 with `crop_copies.enabled` on the dev scenarios and then fit mode, writes the band into the fitted overlay or leaves the sentinel; optionally an S5 review route for one-signal crop pairs, or geometric verification if the semantic band fails its fit.
- **What must not be repeated:** typing any band value; bumping the shared `CODE_VERSION`; re-running the importer suites on unchanged bytes; taking a band cut from a pair the search envelope excludes.

## AUTO PROGRESS [crop-dev] 2026-11-15T11:05:46+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\tcrop):
  - `## tcrop`
  - `M contracts/README.md`
  - `M src/curation/fit/dedup.py`
  - `M tasks/active/T-CROP.md`
  - `M tests/fit/test_fit_crop.py`
  - `?? tests/dedup/test_crop_contract_columns.py`
  - `?? tests/fit/test_fit_crop_envelope.py`
- last changed files: `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tcrop\tests\dedup\test_crop_contract_columns.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tcrop\tasks\active\T-CROP.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tcrop\contracts\README.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tcrop\tests\fit\test_fit_crop_envelope.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tcrop\tests\fit\test_fit_crop.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tcrop\src\curation\fit\dedup.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tcrop\tests\profile\test_examples_and_modes.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tcrop\src\curation\dedup\stagehash.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tcrop\.tmp\T-CROP\mutants.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tcrop\docs\implementation-notes.md`
- last assistant text: Now update the existing assertion and the brute-force property call, then add the new tests.
