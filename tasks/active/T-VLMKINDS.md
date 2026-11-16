# T-VLMKINDS: VLM calibration per request kind, with own-concept and keyword negatives (decisions 190, 243, 251, 259, 260)

## Brief header

- **Kind:** feature. R-006, R-007, R-004, R-001, R-030, R-031. Approach note: [T-VLMCAL](T-VLMCAL.md) (why the pooled map was rejected). Worktree `.tmp/worktrees/tvlmkinds`, branch `tvlmkinds` from main c7470ef.
- **Goal:** the VLM verifier gets a calibration and cuts per request kind (own, candidate, keyword), each fitted only on that kind's labelled rows, with enough negatives per kind, so no kind's calibration degrades another's.
- **Done check (build):** the tests named at the end pass; a fit over a doubled collection yields one entry per kind or a named per-kind refusal; the free pre-count script prints the label balance of a real queue; no paid request sent by this task.
- **Out of scope:** T-CANDEXT (other worktree; merge plan below), any paid call, any GPU job, `.secrets/`.
- **Step 0 state:** read-only. No code, config or doc edited. Scratch scripts under `.tmp/tvlmkinds/` (`count.py`, `count2.py`); they call `Storage.open`, which writes one small probe record per run id (`vlmkinds-count-1`, `-2`) under `data/t022b-cal/registry/probes`, as the T-VLMCAL read-only scripts did.

## Background facts re-verified at file:line (c7470ef)

| Fact | Where |
|---|---|
| Key = (mode, provider, model, revision, prompt, image size, image source), no request kind | `vlm/stage_calibration.py:25-35`, `vlm/stage.py:308-322`, `fit/pairs.py:475-485` |
| Own and candidate requests share role SCORER and its prompt | `vlm/stage.py:224,234`; fit maps kind to role at `fit/pairs.py:510` |
| The fit pools by role and key; one fit per role/mode (`_the_fit` refuses 0 or 2+) | `fit/vlm.py:165-173,228-229` |
| `vlm_rows` labels with `label_concept` / `label_keyword`; `own_wrong_folder` exists but is never called there; a keyword in `unknown_tags` gives None, so `keyword_own_wrong_folder` rows are dropped too | `fit/pairs.py:87-100,103-106,522-528`; roles `own_wrong_folder` built only for S6 pairs (`pairs.py:390-392`) |
| The fit writes the artifact to `vlm.stage.calibration_artifact`, the same key S7 reads | `fit/vlm.py:221,226`; `fit/cal_settings.py:142`; `vlm/stage.py:618`; `configs/curation.example.yaml:516`; `fit/collect.py:37` refuses only `--name` equal to it |
| The fit reads `vlm/0, vlm/1, ...` until a state is missing, **no stage-hash check** | `fit/cal_inputs.py:118-132` |
| `build_queue`: `uncertain` band: own; `partial`: own keywords; then candidates; cut at `max_calls_per_cluster`; keyword requests only for the own concept | `vlm/stage.py:206-252` |
| S7 refuses to start if any role's exact key has no entry | `vlm/stage.py:619-627` |
| S8 compares one calibrated `p_present` to `decision.vlm_present_p_min` / `vlm_absent_p_max` for own AND candidate; candidate absent also unlocks `NO_MATCH` (`not doubtful`); a keyword is `verified` by `vlm.keyword_verification.p_min` | `decision/policy.py:266-279,294-323,371-409`; `vlm/stage.py:557-558`; `decision/settings.py:58-62` |
| ask_key (what is paid for) excludes source, scenario, calibration, stage hash: prompt text, content id, role and backend identity, image preparation | `vlm/stage.py:343-362` |
| `max_calls_per_cluster` and the stage hash do not re-ask an answered pair | `vlm/stage.py:284-287` (docstring), T-VLMCAL M=2 run (20 sent = 20 new) |

## Step 0

### 1. Unknowns and failure modes

1. **Where own-absent rows can come from (measured, see 3).** All 931 S6 representatives were `sc-098e622c3ce122e1` (`merged_folders`, every own pair present by construction); a `wrong_folder` copy is a non-representative member and only enters as a candidate. I re-read the 823 stored candidate rows under the member scenario's own folder (script `count.py`): **0** are own-wrong-folder rows (all 823 are other concepts of the representative's own source). So no relabelling of stored rows gives own negatives; a new S7 population is needed.
2. **Band of wrong-folder images.** 10 of 10 dev `own_wrong_folder` images of `sc-098e` landed in the uncertain band (all 10 asked, Haiku raw p 0.02 each). Unknown for the `wrong_folder` scenarios (n small, not a measurement); the free pre-count (plan step 5) measures it from the S6 table before any request. Also note those 10 are easy negatives: the own-absent class will look cleaner than the candidate-absent class (31% of candidate absent at raw p >= 0.8).
3. **ask_key reuse.** The own-present answers of a one-source run are free only if concept text matches: `concepts` keywords and description are identical for 41 of 43 folders of `sc-6333676d`, `sc-a5b96892`, `sc-9915e4dd` against `sc-098e` (`count2.py`); sibling keywords from the tree (`stage.py:164`) are not verified. A mismatch would re-ask up to about 830 own pairs. Guard: the free pre-count reports queue items without a stored answer before any request, and the run cap is set to the objects present plus the planned new count.
4. **Fit mixes runs.** `_vlm_calls` reads chunk states by index with no stage-hash check. A new, shorter collection in the same data root leaves old chunks `vlm/47..93` readable, so a fit would pool two runs. Failure mode, must be fixed in this task (refuse mixed stage hashes).
5. **Schema change.** Adding `request_kind` to the key changes `vlm_calibration.v0`. Existing artifacts (collection identity map, fitted scratch map, any committed fit) become unreadable by design; digest-pin suites and `contracts/README.md` must move together. Cost: one schema bump; alternative (a per-kind `prompt_id`) changes `ask_key` and would re-ask all 1850 answers.
6. **A kind without enough rows.** Today a key with too few rows gets no entry and S7 then refuses to start (`stage.py:619`). With three kinds, one unconfirmed kind (likely keyword, test present is 12) would make the whole artifact unusable. See question 4.
7. **Merge with T-CANDEXT** (edits `fit/pairs.py`, `fit/run.py`, `profile/model.py`, configs, schema). Conflict zones: `profile/model.py` (`fit` and `decision` blocks), `fit/pairs.py` (`vlm_rows`, `VlmRow`), `contracts/`. Plan: my edits are new blocks and new functions, no reordering or reformatting of existing lines; I rebase on main after T-CANDEXT lands and re-run the named suites.
8. **Pessimistic absent label.** `own_wrong_folder` labels count a visible sibling topic as absent, so an own-absent false-accept rate is an upper bound; reported with its own count (`pairs.py:9-12`), never mixed silently with gold-absent.

### 2. Questions (at most 5, ranked, with recommendation)

1. **How do own-absent rows reach S7?** Recommend: **no S7 code**; a calibration-collection profile with `input.sources` = the single `wrong_folder` scenario `sc-6333676d054a2b1b` (dev 48 / test 46 wrong-folder images). S0-S3 are per-source and stay resumed; S4-S6 recompute on one source on the dev machine's CPU (`compute: cpu`, `docs/stages/S4-dedup.md:18`); every content is then its own representative. Why not a union of wrong_folder scenarios: the same content sits in the right folder in another copy, and the tie-break can pick that copy. Needs your OK for the free CPU recompute writing stage states under `data/t022b-cal` (no GPU, no request). Rejected: S7 queue selection for non-representatives (they have no S6 row or band).
2. **Key shape.** Recommend `request_kind` as an 8th key field, artifact `vlm_calibration.v1` (v0 refused with a message naming the fix), configured by a map kind -> group name so a profile may still pool kinds on purpose. Rejected: separate prompt ids per kind (it changes `ask_key`, so up to 1850 answered pairs would be asked again, which breaks decision 259's count).
3. **Keyword probes.** Decision 260 asks for keyword negatives. Keyword **present** test rows are only 12 (<30), so negatives alone cannot make that kind fit. Recommend two probes in the collection only: other-concept keyword (negatives) and own keyword (positives), both seeded fractions, 0 = off in every production example. The other-concept choice is structural: the cluster's top-ranked candidate concept (S6's own model ranking), keyword drawn by seeded hash; no word list. Ceiling cost 130 requests; without the own-keyword probe (about 47) the keyword kind stays refused and the negatives would buy nothing.
4. **Unconfirmed kind at S7 start.** Recommend: keep today's refusal (R-001: no guessed map) but per configured kind, and the fit prints which kind blocks the artifact. Alternative (a kind-level `unadjudicate` mode that sends that kind to review) is a later task.
5. **Candidate cuts.** Recommend two new keys `decision.vlm_candidate_present_p_min` and `vlm_candidate_absent_p_max` (sentinel `fit_from_gt`; sentinel = candidates stay `UNCERTAIN`, so review, like `candidate_strong_p_min`), because candidate absent also unlocks `NO_MATCH` and must not use the own cut on another map's scale. Needs `fit.vlm_precision_min.candidate`.

### 3. Label balance before any paid request

Rows per kind x class x split as the fit sees them. "Stored" = committed `vlm/0..93` of the 14-source M=2 run, 1862 rows (`count.py`, fit reader, reproduces the T-VLMCAL numbers). "Final run" = the rows the fit would read after the planned collection (the fit reads one run's chunks only, so these are not stored + added). Bounds from gold are upper bounds; the exact queue count is the plan-step-5 gate.

| Kind | Class | Stored dev | Stored test | Final run dev (bound) | Final run test (bound) | New paid asks |
|---|---|---|---|---|---|---|
| own | present | 358 | 454 | <= 422 | <= 413 | 0 if ask_keys match (unknown 3) |
| own | absent (`own_wrong_folder`, pessimistic) | 10 (dropped today) | 0 | <= 48 | <= 46 | <= 94 |
| candidate | present | 9 | 23 | est. up to 48 (true folder as first candidate of wrong-folder images; not measured) | est. up to 46 | <= 94 (second slot, `max_calls_per_cluster 2`) |
| candidate | absent | 341 | 429 | about the same as stored, reused | reused | 0 if reused |
| candidate | unknown/partial, dropped | 18 | 2 | | | |
| keyword | present | 204 | 12 | 204 reused (partial band) + own-keyword probe | 12 + probe | probe about 47 (fraction 0.05) |
| keyword | absent | 0 | 0 | about 37 (fraction 0.04 of about 465 clusters per split) | about 37 | about 75 (fraction 0.08 of about 930) |

- Scenario and stage inputs: own-absent from `sc-6333676d054a2b1b` (kind `wrong_folder`, gold `own_wrong_folder` dev 48 / test 46, `own_wrong_folder` label `pairs.py:97`) with `input.sources` limited to it; the other two `wrong_folder` scenarios (`sc-a5b96892`: 48/46, `sc-9915e4dd`: 46/47) are alternates. Keyword rows from the new S7 probes (`vlm.stage.calibration_probes`) over the same queue.
- Minimum: `ground_truth.min_items_per_class` (30). Margins are 16 (own absent), small for candidate present and keyword; any kind below 30 in a split is refused by name, never fitted.
- **Paid request count (ceiling): 94 own-absent + 94 candidate slot + 75 other keyword + 47 own keyword = 310.** PM target is under about 300: dropping the own-keyword probe gives 263 (keyword kind then refused); dropping the candidate slot gives 216 (candidate kind then refused). Budget: 3000 - 1850 = 1150 left under decision 259; after the ceiling 1850 + 310 = 2160 answered. Smoke first (20 requests), as decision 259 requires; the PM states the final count in chat. This task sends none: the exact count comes from plan step 5 and goes to the PM before any run.
- Not counted in the ceiling: asks for the 2 destination folders of `sc-6333676d` that have no counterpart in `sc-098e` (their images are inside the 94).

### 4. Config keys proposed (all validated, none hard-wired)

| Key | Type / sentinel | Example values | Notes |
|---|---|---|---|
| `vlm.stage.calibration_kinds` | map {own, candidate, keyword} -> non-empty group name | dev: `{own: own, candidate: candidate, keyword: keyword}`; main: `design_required` | group name is the key's `request_kind`; same name = deliberate pooling; missing kind refused at load |
| `vlm.stage.calibration_probes` | `{seed: int >= 0, other_keyword_fraction: [0,1], own_keyword_fraction: [0,1], other_keyword_source: top_candidate or seeded_concept}` | production examples `0` / `0`; collection profile `0.08` / `0.05` | 0 = off, then queue and stage hash are byte-identical to today (pin test); `seeded_concept` is the structural fallback when a cluster has no candidate |
| `fit.vlm_artifact` | plain filename under the data root, **refused when equal to `vlm.stage.calibration_artifact`** | `vlm_fitted.json` | the fit writes here; the overlay then points `vlm.stage.calibration_artifact` at it; a refit on a profile already pointing at the fitted file is refused (the fit also refuses calibrated rows, `pairs.py:501-505`) |
| `fit.vlm_precision_min.candidate` | fraction in (0,1] / `ask_user` | dev fitted: 0.99 (the existing present/keyword values) | precision target of the candidate present cut |
| `decision.vlm_present_p_min`, `vlm_absent_p_max` | unchanged names, now the **own** kind's cuts | as today | no rename: keeps profiles and overlays valid |
| `decision.vlm_candidate_present_p_min`, `vlm_candidate_absent_p_max` | fraction / `fit_from_gt` | sentinel | S8 treats a sentinel as UNCERTAIN (review) |
| `vlm.keyword_verification.p_min` | unchanged | | keyword kind's own cut |

Literals classified in the changed path: kind names `own|candidate|keyword` (`protocol-bound`, existing `vlm_calls.request_kind`); schema id `vlm_calibration.v1` (`protocol-bound`); seeded hash domain string (`protocol-bound`); no model, threshold, count or path literal added.

### 5. Configuration impact

Affected settings: `vlm.stage.calibration_kinds`, `vlm.stage.calibration_probes.*`, `fit.vlm_artifact`, `fit.vlm_precision_min.candidate`, `decision.vlm_candidate_*`; existing `vlm.stage.calibration_artifact` (read side only), `ground_truth.min_items_per_class` (refusal per kind), `vlm.max_calls_per_cluster` (collection profile uses 2), `vlm.budget_calls.cloud_claude` (collection cap). Schema: `profile/model.py` (`vlm.stage`, `fit`, `decision` blocks), `profile/reads.py` rules (S7 reads the first two; S8 the candidate cuts), `profile/rules.py` (candidate absent below candidate present), `contracts/schemas/profile.v0.schema.json`, `vlm_calibration.v1.schema.json`. Profile sources: `configs/curation.example.yaml` (sentinels, probes 0), `configs/curation.dev.example.yaml` (values), a scratch collection profile under `.tmp/` (probes on, one source). No device, GPU, model, endpoint or timeout setting changes. Rows of the final Configuration audit (value, path, validation, example, override test, refusal test, literal class) are filled in the build for each key above.

### 6. Plan (build after PM approval; no paid call, no GPU)

1. **Key and contract (about 70 min).** `request_kind` in `Key`, `parse_calibration`, `calibration_key` (mapped through `calibration_kinds`), `collect-artifact`, `fit/artifacts.py`, schema v1, S7 start check per kind, `fit.vlm_artifact` and its refusal; `docs/stages/S7-vlm.md`, `contracts/README.md`. *Finish:* `tests/vlm`, `tests/fit/test_fit_collect.py`, profile tests green; a v0 file is refused with the fix named; equal fit/collection names refused.
2. **Per-kind fit (about 90 min).** `vlm_rows` returns own-absent rows from `own_wrong_folder` (and keyword rows from `keyword_own_wrong_folder`) with a population field and counts; `_group`/`_fit_key`/`_the_fit` per kind; own present/absent, candidate present/absent, keyword cuts; refusal per kind below `min_items_per_class` naming kind, class, split; `_vlm_calls` refuses mixed stage hashes; new keys in `cal_settings` and overlay. *Finish:* `tests/fit` green; a synthetic fit shows kind A's map unchanged when kind B's rows change (the "no kind degrades another" test); Hypothesis property test for the new validators.
3. **S7 probes (about 60 min).** `build_queue` adds the seeded other-concept and own-keyword requests when fractions > 0; stage hash entry only while nonzero. *Finish:* with both 0, queue and `stage_hash` equal the c7470ef values (pin test); with > 0, same inputs give the same queue (pure), the other-concept keyword never belongs to the own concept.
4. **S8 per-kind cuts (about 45 min).** `Policy` and `decision/settings.py` read the candidate cuts; sentinel gives UNCERTAIN; own path unchanged. Examples and docs updated once. *Finish:* `tests/decision`, `test_config_key_effect`, configs sweep (`rg -l "configs/" tests`), digest-pin suites green.
5. **Pre-count and review prep (about 40 min).** A free script `count_queue.py` (stored routing + truth, no request): kind x class x split of a real queue and the items without a stored answer; 3-10 targeted mutants on changed lines; the task file report. *Finish:* the table of section 3 with exact numbers printed from a route over `sc-6333676d`, handed to the PM with the request count **before any paid run**.

Total about 5 h. The route over one source (S4-S6 CPU) is run only after the PM approves question 1 and is part of step 5's input, not of the code steps.

### 7. Research required before code

Read and record in `Research evidence`: `vlm/stage.py` (S7 queue 206-252, answer store keys 343-362, resume and chunk commit 606-700, row calibration 530-559); `vlm/stage_calibration.py`; `vlm/stage_settings.py`; `vlm/stage_tables.py` (`request_kind`, `stage_hash` columns); `fit/pairs.py` (`vlm_rows`, `VlmRow`, `calibration_key_of`); `fit/vlm.py`; `fit/cal_cuts.py` (`small_reason`, precision/recall cuts); `fit/cal_inputs.py:118-170`; `fit/cal_settings.py`; `fit/collect.py`; `fit/artifacts.py` and `fit/overlay.py` (overlay merge, which keys it may write, scope check); `fit/run.py:478-520` (artifact and overlay write order); `decision/policy.py`, `decision/settings.py`, `decision/bind.py` (answers by request key); `profile/model.py`, `reads.py`, `rules.py` entries for the touched blocks; S4 representative tie-break (`dedup.representative_order`, `docs/stages/S4-dedup.md`) to confirm a one-source route makes every content its own representative; `VLM_VERIFIER_RULES.md`; T-CANDEXT task file for its edit list. External API claims: none (no new library); isotonic and Platt code is the project's own (`fit/calibration.py`).

### 8. Tests (to run in the build, each through `test_slot.py`, `-n` at most 2, base temp `.tmp/vk/`)

`tests/fit`, `tests/vlm`, `tests/decision`, `tests/profile`; configs sweep (`rg -l "configs/" tests`); `test_config_key_effect`; digest-pin suites; every test importing a changed module; Hypothesis for the new validators. `not_run`: class sets `test_evidence_hash_scopes` and `test_json_depth` (absent in this tree); the whole suite; any paid or GPU run.

## Task brief (template fields)

- **Task name / role:** T-VLMKINDS, dev (Claude Code, Sonnet 5.5; effort as set by the session, not changed).
- **Preloaded skills:** config-audit.
- **Current status:** Step 0 written; waiting for PM approval. **What was already done:** reads above, two read-only count scripts. **What must not be repeated:** the pooled single map; a collection without a label-balance count; relabelling stored candidate rows as own (0 rows qualify).
- **Ignored evidence paths:** `.tmp/tvlmkinds/count.py`, `count2.py` outputs (data under `data/t022b-cal` in the main checkout, Git-ignored), `.tmp/T-VLMCAL/*` of the main checkout.

## Noticed, not done

- The own-absent Haiku answers known so far (10, raw p 0.02) are easy negatives; the evidence report should say the own-absent class is a lower bound on difficulty.
- Whether other fit readers of committed chunks also lack a stage-hash check was not checked; only the S7 reader is in scope.

## PM answers to Step 0 (2026-11-16; PM decision pending user review)

1. Own-absent source approved: one-source profile over `sc-6333676d054a2b1b`, S4-S6 on CPU, no GPU, no request. **Change:** the 14-source run's committed stage states and chunks stay readable and untouched: the one-source route gets its own run namespace or data root (which one the code supports is stated in step 5).
2. Key shape approved (`request_kind` 8th field, `vlm_calibration.v1`, v0 refused naming the fix, `vlm.stage.calibration_kinds`).
3. Probes approved (other-concept keyword and own keyword), ceiling 310 paid requests within decision 259. Documented: the top-ranked-candidate keyword negative is a construction negative with the same pessimistic assumption as candidate rows.
4. Unconfirmed kind: refuse per configured kind, naming it.
5. Candidate cuts approved (`decision.vlm_candidate_present_p_min`, `vlm_candidate_absent_p_max`, `fit.vlm_precision_min.candidate`; sentinel = review).
6. **Added:** the fit reads an explicit configured list of collection runs (one entry per run, each refused if its chunks mix stage hashes), pooling labelled rows of all listed runs per kind; a row present in two runs (same ask_key and same image occurrence) counts once. The key goes into Configuration impact and the audit.
Target 5 h 30 min total; two task-file lines per step; stop and report if a step takes twice its estimate. No provider, GPU, approval gate or preflight in this task.

## Steps

(progress lines below; handed over mid-step 2 at the PM's request, S15: context near 290K)

### Done (source edits written; tests NOT yet adapted, so most suites fail until the test helpers are updated)

- **Step 1 key and contract:** `vlm/stage_calibration.py` (schema `vlm_calibration.v1`, `request_kind` 8th key field, v0 refused naming the fix, `RETIRED_SCHEMA_IDS`); `vlm/stage_settings.py` (`REQUEST_KINDS`, `ROLE_OF_KIND`, `CalibrationProbes`, `calibration_kinds_of`, `StageSettings.calibration_kinds/probes/group_of`, keys `vlm.stage.calibration_kinds.*` and `vlm.stage.calibration_probes.{seed, other_keyword_fraction, own_keyword_fraction, other_keyword_source}`); `vlm/stage.py` (`calibration_key(settings, kind, ...)`, start check per configured kind naming it, `calibration_kinds` in `stage_hash`); `fit/collect.py` (one entry per kind, refuses `--name == fit.vlm_artifact`), `fit/artifacts.py` (image-source index from `KEY_FIELDS`).
- **Step 2 per-kind fit:** `fit/pairs.py` (`VlmRow` + `population/relative_path/words/keyword`, `identity()` = content, kind, words, keyword, key: wider than the PM's "ask_key + occurrence", PM decision pending, so copies of a gold image in several scenarios count once; `calibration_key_of(..., group)`; `vlm_rows(..., kind_groups)` with `own_wrong_folder` / own-keyword-unknown rows labelled absent (population `own_wrong_folder`); `merge_runs` refuses same question with different label/raw); `fit/cal_settings.py` (`fit.vlm_artifact` with refusal when equal to `vlm.stage.calibration_artifact`, `fit.vlm_runs`, `fit.vlm_precision_min.candidate`, kind groups); `fit/cal_inputs.py` (`_vlm_calls(store, run_id)` refuses mixed stage hashes and repeated call ids; `_open_run_store` opens another data root with the profile's storage settings; multi-run reading + `merge_runs`; `run_id` param, passed by `fit/run.py`); `fit/vlm.py` rewritten (calibration per key incl. group; own, candidate, keyword cuts each on that kind's rows; `vlm_kind_balance` table; `kinds_without_entry` named in the result).
- **Step 4 S8 (done early):** `decision/settings.py` (`vlm_candidate_present_p_min/absent_p_max`, sentinel -> None, policy salt v5), `decision/policy.py` (`Policy` fields, `_candidate_state` uses them, None -> UNCERTAIN), `decision/run.py` (`CANDIDATE_VLM_UNFITTED` warning).
- **Profile and configs:** `profile/model.py` (vlm.stage keys, fit.vlm_artifact, fit.vlm_runs, fit.vlm_precision_min.candidate, decision.vlm_candidate_*), `profile/rules.py` (+ rule `vlm_candidate_bands`), `profile/reads.py`, `contracts/schemas/profile.v0.schema.json` (only the new cross-field rule entry so far), `configs/curation.example.yaml`, `configs/curation.dev.example.yaml` (kinds `own/candidate/keyword`), `configs/curation.dev.fitted.yaml` (candidate 0.99).
- **Tests run so far:** `tests/profile -n 2` (runner `.tmp/tvlmkinds/t.sh <name> <pytest args>`): 265 passed, 2 failed (`test_roles.py::test_a_sentinel_leaf_is_accepted...` and `test_examples_and_modes.py::test_ready_profile_loads_at_inspect_level_without_sentinels`: the ready-profile helper `tests/profile/profile_helpers.py` lacks values for the 3 new sentinel keys `decision.vlm_candidate_present_p_min`, `decision.vlm_candidate_absent_p_max`, `fit.vlm_precision_min.candidate`; `-x` stopped there). No other suite run.

### In progress / not done

- **Test helpers to adapt (they fail now):** `tests/profile/profile_helpers.py` (ready values ~lines 132, 172: add the 3 keys, `vlm.stage.calibration_kinds.*`, `vlm.stage.calibration_probes.*`, `fit.vlm_artifact` differing from the stage artifact, `fit.vlm_runs`), `tests/vlm/s7s_helpers.py` (calibration doc: schema v1, one entry per kind with `request_kind`; `s7s_config` sets kinds and probes), `tests/fit/cal_helpers.py` (+ `test_fit_collect.py`, `test_fit_calibration.py`, `test_fit_cal_fits.py`, `test_fit_round1.py`, `test_noise_other_pins.py`, `test_fit_keyword_labels.py`: `vlm_rows(..., kind_groups)`, `calibration_key_of(..., group)`, `write_collect_file(..., kind_groups)`, key tuples with 8 fields), `tests/decision/s8_helpers.py` + `test_s8_policy.py` (Policy needs the 2 candidate cuts), `tests/router/test_s6_schemas.py` (v1), `tests/profile/test_validation.py`, `test_t012p3_profile.py`.
- **Generated schema:** `contracts/schemas/profile.v0.schema.json` must also gain the new properties (vlm.stage, fit, decision); `tests/profile/test_schema_export.py` compares it with `profile.export.build_schemas` (generate the text to `.tmp/`, then apply with Edit/Write: shell writes to tracked files are blocked by the write guard). New file `contracts/schemas/vlm_calibration.v1.schema.json` (copy of v0 with `request_kind` in `key` and required list, `$id`/const v1); keep the v0 file as retired history with its `$comment` saying so; update `contracts/README.md`, `docs/stages/S7-vlm.md`, `docs/run-guide.md`, `docs/implementation-notes.md`, `docs/test-plan.md` if it lists suites.
- **Step 3 (S7 probes), not started:** in `vlm/stage.py` `build_queue`: after the routed items of a cluster are cut at `max_calls_per_cluster`, append probe items (kind `keyword`): other-concept keyword (concept = the cluster's top-ranked candidate whose source/concept is not the own one, `top_candidate`; or a seeded draw among the concepts of the source, `seeded_concept`, when no candidate) and own keyword, each selected by a seeded hash of (`probes.seed`, cluster id, domain tag) against the fraction; keyword drawn by the same seeded hash; probe items go AFTER the routed ones so the routed queue stays a prefix (S8 rebuilds it). `stage_hash` gets a `calibration_probes` entry ONLY while a fraction is > 0 (pin test: both 0 keeps the queue and hash of today). `decision/inputs.py::_QueueSettings` needs a disabled `probes` attribute (S8 rebuilds only the routed queue). `StageInputs.concept(source, ordinal)` gives keywords; the other concept's keyword count must come from it (or the routing row: check `candidates` struct fields).
- **Step 5 (not started):** free pre-count script `.tmp/tvlmkinds/count_queue.py`; targeted mutants (3-10, scratch copies); Configuration audit rows; `not_run` list.
- **Data-root finding for step 5 (answer to PM item 1):** the code has NO run namespace: a state is `registry/state/<stage>/<shard>.json` per data root (`storage/state.py:53`), S7 chunks are `shard_id_for("vlm", index)`; so the one-source route needs a data root of its own (`storage.data_root` is a profile value). A new root has no S0-S3 states, no answer store (`vlm_answers`) and no ledger (`vlm-budget`): without them S0-S3 would need a GPU recompute, every answered pair would be asked again, and the budget count would restart. Proposal for step 5: a scratch data root populated by copying `registry/`, `shards/` and `vlm-budget/` of `data/t022b-cal` (about 0.44 GB of the 2.9 GB; `ground_truth/` images stay in place, read only), then the one-source S4-S6 and the collection run there; the fit lists both roots in `fit.vlm_runs`. State the exact GB copied and ask the PM before copying; the ledger of the copy diverges from the original, so the PM must count the requests of both roots (decision 259).
- **Deviations to flag (PM decision pending user review):** row identity of `merge_runs` is wider than the PM's text (see above); `fit.vlm_artifact` default example name `vlm_calibration_fitted.json`; example `fit.vlm_runs: [{id: main, data_root: null}]`.
- **Time:** about 2 h of the 5 h 30 min used (estimate; step 1 and 2 code written, steps 3-5 and the test adaptation remain).
- **Session 2 (fresh builder) progress:** tests adapted and green: `tests/profile` + `tests/router/test_s6_schemas.py` (545 with schema export), `tests/vlm` (711 passed, 1 skipped; helpers moved to v1 keys, 6 entries = 3 kinds x 2 modes, v0/keyless refusal tests), `tests/decision` (222 passed; stage-hash pin re-pinned for salt v5, new candidate-cut policy and settings tests). `profile.v0.schema.json` regenerated (equals the generator output) and `vlm_calibration.v1.schema.json` written (v0 kept as retired history). Next: `tests/fit`.
- **Steps 1, 2, 4 finished (tests):** `tests/fit` 888 passed (+ new `test_fit_vlm_runs.py`: mixed stage hashes, repeated call id, no chunk; per-kind tests: "no kind degrades another", per-kind refusal named, pooled group, own-wrong-folder labels, copied gold image counts once, settings override/refusal/Hypothesis for `fit.vlm_runs`; evidence byte pin re-pinned, soft curves unchanged). Time used about 2 h 10 min of 3 h 30 min target. Next: step 3 (S7 probes).
- **Step 3 done (S7 probes):** `vlm/stage.py` (`build_queue(settings, tables, keywords_of)`: seeded `_unit` of (domain `vlm_probe.v1`, seed, tag, cluster); probes follow the routed items globally so the routed queue is an exact prefix; `stage_hash` gets `calibration_probes` only while a fraction > 0; `top_candidate` falls back to a seeded concept of the source when a cluster has no other candidate), `decision/inputs.py` (`_QueueSettings.probes` off). Tests `tests/vlm/test_s7s_probes.py` (off = unchanged queue/hash, prefix, own never the other concept, no repeat of a routed request, seeded purity and order independence, share within 0.08 of the fraction, Hypothesis, end-to-end stage run: a stored routed answer is not re-asked) and the settings tests (override/missing/sentinel/out-of-range for the 7 new keys): `tests/vlm` all green. Next: step 5.
- **PM item 2 answer (data root, file:line):** the profile CANNOT split roots: `vlm.budget_ledger` is a folder name under `data_root` (`vlm/settings.py:149`, schema kind `filename`); the answer store is the stage `vlm_answers` under the same root (`vlm/stage_answers.py:36`); `storage.data_root` is one value (`storage/settings.py:141,181`). So the one-source route uses a scratch data root with a COPY of the state trees: `.tmp/tvlmkinds/data-vk1` (inside the worktree, Git-ignored) = `registry/` + `shards/` + `vlm-budget/` + `router_calibrator.json` + `vlm_collect_haiku.json` of `data/t022b-cal`: **0.43 GB (444,058 KiB, 6,079 files), under the PM's 0.6 GB gate**; images in `data/t022b-cal/ground_truth/` stay in place (input roots, read only); no per-source pruning (state shard ids are hashes of plan inputs, S4 reads only the profile's sources through the S2 plan, so the other sources' states are inert). The paid-request ledger of the copy diverges from the original: the PM counts original ledger + new ledger objects (decision 259: 3000 answered in total). Run with `--project-root` = main checkout (input roots are relative to it), data_root and scratch inside this worktree.
- **State at the context nudge (about 3 h 20 min used):** tests green: profile, router schemas, vlm, decision, fit (see lines above). NOT done: step 5 script `count_queue.py` + the one-source S4/S5/S6 CPU route (S6 reads S5's `rep` state, so S4 -> S5 -> S6 are run through `run_dedup`, `run_s5`, `run_router` directly from a script; never `route`, which would start S7), mutants, config audit rows, docs (S7-vlm.md, contracts/README.md, run-guide.md, implementation-notes.md, test-plan.md), `test_config_key_effect`, digest-pin suites, configs sweep, ruff.
- **Step 5 PRE-COUNT RESULT (free; no request, no GPU; CPU route S4->S5->S6 over ONE source, scratch root `.tmp/tvlmkinds/data-vk1` 0.43 GB, written by the route: small S4/S5/S6 shards; command: `bash .tmp/tvlmkinds/run_cq.sh --route --label-profile .tmp/tvlmkinds/vk14.yaml` = `count_queue.py` with `CUDA_VISIBLE_DEVICES=-1` through `test_slot.py`; logs `.tmp/tvlmkinds/cq3.log` (sc-6333 incl. what-if 3 and 4), `cq4.log`, `cq_a5b9.log`, `cq_9915.log`, reports `report1.json`, `report_a5b9.json`, `report_9915.json`).** One source = 931 contents, all singleton clusters (each is its own representative). Probe settings of the scratch profile: seed 1, other 0.08, own 0.05, `top_candidate`, `max_calls_per_cluster 2`. The labeller is the fit's own `vlm_rows`; the STORED table reproduces T-VLMCAL (candidate absent 341/429, present 9/23, keyword present 204/12, own present 358/454, own-absent 10/0 dev/test).
  - **sc-6333676d054a2b1b (the PM's source), max_calls 2:** queue 1535 = 1431 routed + 104 probes; stored answer found 1332 (ask_key match, free); **NEW paid = 203** = own 49 + candidate 38 + routed keyword 12 + probe keyword 104 (all probes are new). Pooled final fit rows (stored run + queue rows, merge identity) dev/test: own present 572/827, **own absent (own_wrong_folder) 28/31**, candidate absent 537/778, **candidate present 22/47**, keyword present 394/36, keyword absent 35/37 (construction 23/33 + own_wrong_folder 12/4). NEW rows by label dev/test: own absent 18/31, candidate absent 3/19, candidate present 1/1, keyword absent 35/37, keyword present 20/24. 31 queue requests give no row (own 2, candidate 29; 14 of them NEW).
  - **Cause of the own-absent size:** of the gold own_wrong_folder representatives (dev 48 / test 46 incl. partial), only the `uncertain` band with a healthy folder is queued as an own request: dev 18, test 31; 20 dev and 10 test are in `folder_review` folders (never queued by design), 10/5 are `partial` (keyword requests).
  - **Consequence vs `ground_truth.min_items_per_class` 30:** with sc-6333 alone the fit refuses the OWN kind (absent dev 28 < 30) and the CANDIDATE kind (present dev 22 < 30) by name, and fits keyword. Alternates, same count: **sc-a5b968921837a27d**: queue 1758, NEW 231 (own 59, candidate 38, routed keyword 26, probe 108), pooled own absent 32/30 (passes), candidate present 26/46 (dev 26 < 30), keyword absent 54/38; **sc-9915e4ddefdfa4da**: queue 1540, NEW 196 (probe 100), pooled own absent 35/27 (test 27 < 30), candidate present 27/43 (dev < 30). Candidate present dev needs `max_calls_per_cluster` 3: sc-6333 what-if 3 gives candidate present 39/49 with NEW 801 (candidate +533), what-if 4: 60/51 with NEW 1410. Options for the PM (decision 259, 3000 answered in total; existing answered 1850): (a) sc-6333 alone at 2: 203 paid, own and candidate refused on dev; (b) sc-6333 + sc-a5b968921837a27d: about 203 + 231 = 434 paid at most (the two scenarios' rows overlap only where content, own concept words and keyword coincide; exact total needs both routes pooled, not computed here), own absent passes, candidate present still short at 2; (c) add max_calls 3 for the candidate slot: +about 600 paid (801 total for sc-6333). Not decided here.
  - **Budget arithmetic for the PM:** existing ledger objects in `data/t022b-cal/vlm-budget` (the original, untouched) + the new run's ledger objects in the copy; the run cap must be set from that sum (3000 answered in total, decision 259); a copy of the ledger diverges from the original, so never count only the copy.
- **Lint/format:** `ruff check` on the 35 changed/new Python files: `All checks passed!`; `ruff format` reformatted 18 files, then `ruff format --check`: `35 files already formatted`; `eol_check`: clean.
- **Still to do after the context nudge (about 4 h 10 min used, over the 3 h 30 min target; the PM asked to stop and report at twice an estimate; step 5 itself ran about 65 min, within its 80):** targeted mutants (3-10), re-run the named suites once after `ruff format`, `test_config_key_effect`, digest-pin suites, configs sweep (`rg -l "configs/" tests`), tests importing changed modules outside the four dirs, Configuration audit rows, `docs/implementation-notes.md` entry, cleanup of `.tmp/tvlmkinds` scratch (keep small reports; the 0.43 GB `data-vk1` is regenerable with the documented copy + route and is removed at the end unless the PM wants the paid run on it), final handoff report.
- **Next concrete step (old):** adapt `tests/profile/profile_helpers.py` and rerun `bash .tmp/tvlmkinds/t.sh prof tests/profile -n 2`; then `tests/vlm`, `tests/fit`, `tests/decision`.

## Final results (session 2)

- **Time:** about 5 h in total against the 3 h 30 min target (the post-format suite re-run alone took about 35 min, `tests/profile` 9 min; the first mutant pass was void and repeated). Reported, not hidden.
- **Suites after `ruff format` (each through `test_slot.py`, `-n 2`, base temp `.tmp/vk/`):** `tests/profile` 2012 passed, 2 skipped (includes `test_config_key_effect`, digest pins, configs sweep); `tests/vlm` 751 passed, 1 skipped; `tests/decision` 222; `tests/fit` 894 (+1 new assertion block, `test_fit_cal_fits.py` 58 passed); `tests/router` 196; `tests/stages` 298 passed, 1 skipped; `tests/storage` 578 passed, 4 skipped; `tests/ground_truth` 468 passed, 1 skipped; `tests/gpu_pass` 645 passed, 14 skipped (CPU doubles); `tests/export` 110; `tests/dedup` 243; `tests/concepts` 321; `tests/cli` 85; `tests/apply` + `tests/embedding_eval` 180 passed, 1 skipped; `tests/review` + `tests/flags` 711 passed, 3 skipped (final run).
  - **Found and fixed:** `tests/flags/test_s5_filters.py` built `Policy(...)` positionally with the old arity (1 failure); two candidate cuts added, equal to the own cuts, so behaviour is unchanged.
  - **Unexplained:** the first pass of `tests/review` gave 5 failed and 37 errors; two later runs of the same suite (alone and with `tests/flags`) passed in full (461, then 711 with flags). The first run overlapped with my edits of the task file and `docs/implementation-notes.md`; the cause is not established, so it is reported as a one-time failure, not as proven flaky.
- **Lint/format:** `ruff check` and `ruff format --check` clean on the 35 changed files plus the two test files edited afterwards (`tests/flags/test_s5_filters.py`, `tests/fit/test_fit_cal_fits.py`); `eol_check`: clean.
- **Mutants (10, on scratch copies of `src`; pytest's `pythonpath = ["src"]` overrides `PYTHONPATH`, so the copy is given as `-o pythonpath=`; the first pass, which used `PYTHONPATH` only, tested nothing and was discarded):** killed 10 of 10 after one test was added. m01 own concept as "other" probe, m02 probe repeats a routed request, m03 stage hash always holds probes, m04 key group = raw kind (S7), m05 key group = raw kind (fit rows), m06 wrong-folder label for any kind, m08 row identity adds the path, m09 disagreement between runs not refused, m10 class minimum `or` to `and`: killed. **m07** (row identity drops `keyword`) SURVIVED the first time; added the two-keywords assertion in `test_a_gold_image_copied_into_two_scenarios_counts_once_and_runs_agree_or_are_refused`; m07 is killed now (checked directly).
- **`not_run`:** `test_evidence_hash_scopes` and `test_json_depth` (the classes do not exist); the whole suite; any paid request; any GPU job; the one-job smoke, `run_approval_gate.py check` and `gpu_preflight` (not applicable: no paid or GPU run in this task); a Hypothesis `explore` profile hunt (only the derandomized `ci` profile ran).
- **Cleanup:** removed `.tmp/tvlmkinds/data-vk1` (0.43 GB scratch root), mutant copies, scratch temp and schemas. Kept the small reports and logs (`cq*.log`, `report*.json`, `mut_results.log` (the second pass; m07 is shown as SURVIVED there, killed afterwards), `suites1.log`, scratch profiles `vk*.yaml`, `count_queue.py`, `run_cq.sh`). **Left in place: `.tmp/vk/`** (pytest base temp of this task): it holds 33 link entries made by tests, and a safe removal command was refused by the guard, so the orchestrator's cleanup (ORCHESTRATION section 4) should delete it. No process of mine is running (the one stuck `du` was stopped by id).
- **Git:** no git write command was run; every change is uncommitted in the worktree for the PM.

### Handoff labels
- **Current status:** build done and verified as above; step 5 pre-count delivered; no paid request, no GPU job.
- **What was already done:** per-kind calibration and cuts, `fit.vlm_runs` pooling, `own_wrong_folder` population, S7 probes, schemas, docs, implementation notes, pre-count for three sources.
- **What the next agent must do:** wait for the PM's choice among the options (a), (b), (c) of the pre-count; then, in a separate task and only with the run gate, copy the one or two sources' states and run the collection; re-run the pre-count of the chosen set pooled (exact total) before the paid run; set the run cap from the existing ledger plus the new count (decision 259: 3000 answered in total).
- **What must not be repeated:** the suites are green on these bytes (do not re-run the full suites for this change); do not use `PYTHONPATH` to point a mutant at another source (the ini `pythonpath` wins); do not copy the 0.43 GB root again before the PM picks the source set.

## Reconcile and pre-count (QA feedback after the merge `00d49c6`; no request, no GPU)

- **Merge check:** the one conflict was in `docs/implementation-notes.md`; both sections are kept and my heading was `###` while every other section is `##`: now `## T-VLMKINDS` (same level as `## T-CANDEXT`). Nothing else conflicted; the merged tree imports and the suites below pass.
- **Root cause confirmed and fixed (`src/curation/fit/owned.py`):** `SCALE_BOUND` lacked `decision.vlm_candidate_present_p_min` and `decision.vlm_candidate_absent_p_max`, so a VLM refit with another map would have left both standing on a scale that no longer exists. Both are added, bound to `vlm.stage.calibration_artifact`. That key IS the file the fit writes and S7 reads: `vlm.calibration` adopts `vlm.stage.calibration_artifact: <fit.vlm_artifact>` (`fit/vlm.py:287`) and `planned_artifact_hashes` is keyed by that same name (`fit/vlm.py:296`, `fit/artifacts.py:128`), so the merge compares the hash of the file the fit writes; the collection file name in the base profile is never an artifact of the fit. The binding is not changed to the raw setting `fit.vlm_artifact` (not an overlay value, so the merge would find no name; mutant n5 shows it is refused by the tests). Comment in `owned.py` states this.
- **Class sweep (every overlay key this branch adds or rebinds), against `SCALE_BOUND` and `planned_artifact_hashes`:**

| Key | Written by | In `SCALE_BOUND` | Released when | Test |
|---|---|---|---|---|
| `decision.vlm_candidate_present_p_min` | `vlm.candidate_present` | **added now** | the VLM file is rewritten with another SHA-256 | `test_fit_vlm_overlay.py` |
| `decision.vlm_candidate_absent_p_max` | `vlm.candidate_absent` | **added now** | same | same |
| `decision.vlm_present_p_min`, `decision.vlm_absent_p_max` (own kind) | `vlm.present`, `vlm.absent` | yes (main) | same | same + `test_external_cut.py` |
| `vlm.keyword_verification.p_min` (keyword kind) | `vlm.keyword` | yes (main) | same | same |
| `vlm.keyword_verification.form` | `vlm.keyword` | no, on purpose: a choice of how keywords are asked, not a probability | never by a scale change | `test_the_vlm_fit_adopts_every_vlm_cut...` names it as the one non-cut |
| `vlm.stage.calibration_artifact` (the pointer) | `vlm.calibration` | no: it names the file, it is not a cut | replaced by the next VLM fit | same test |
| per-kind entries of the artifact | inside the one file `fit.vlm_artifact` | n/a: one file, one SHA-256 over all entries | a refit that changes any entry changes the hash and releases every VLM cut (coarser than a kind, never unsafe: a released cut is a sentinel, the item goes to review) | `test_a_vlm_refit_with_another_map_releases...` |
| `fit.vlm_artifact` renamed by the user | n/a (user value) | n/a | the new name has no hash in the record, so every cut is released | `test_a_new_fit_vlm_artifact_name_releases...` |

  Tests (new file `tests/fit/test_fit_vlm_overlay.py`, real `fit_vlm` and `fit_router` results over seeded labelled doubles; the key list is a literal on purpose): the fit adopts exactly the five cuts the table binds; a VLM refit with a changed map (same run id and report, so only the map differs) releases all five; a same-hash refit keeps all five; a router refit leaves all five alone; a renamed `fit.vlm_artifact` releases all five. The key-set pin of `tests/fit/test_external_cut.py` lists the two new keys. Mutants (5, scratch copies of `src`, `-o pythonpath=`): drop candidate present, drop candidate absent, bind a candidate cut to the router file, drop the keyword cut, point the table at `fit.vlm_artifact`: **5 of 5 killed** by the new behavioural tests (first draft derived its key list from the table, so four of them were killed only by the pin test; fixed with the literal list, then 2 tests fail per mutant).
- **mypy on `src` found 3 errors from my own earlier build** (`fit/cal_inputs.py:346-349`: the VLM branch re-used `got` and `counts` that the router branch typed as `list[PairRow]` and `dict[str, int]`); fixed by renaming (`run_rows`, a direct dict). Now `mypy src`: `Success: no issues found in 291 source files`. `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `595 files already formatted`; `eol_check`: clean.
- **Suites on the merged tree (through `test_slot.py`, `-n 2`, base temp `.tmp/vk2/`, deleted afterwards: 1.762 GB, 193,897 files, 32 test-made links removed as links by `clean_tree.py`; the old `.tmp/vk/` of the first pass, 2.571 GB, was deleted too):** `tests/fit` 951 passed (re-run after the `cal_inputs` rename: 951 passed); `tests/vlm` 751 passed, 1 skipped; `tests/decision` 222; `tests/router` 196; `tests/stages` 298 passed, 1 skipped; `tests/export` 110; `tests/cli` 85; `tests/flags` 250; `tests/dedup` 243; `tests/concepts` 321; `tests/ground_truth` 547 passed, 1 skipped; `tests/apply` + `tests/embedding_eval` 180 passed, 1 skipped; `tests/storage` 578 passed, 4 skipped; `tests/gpu_pass` 645 passed, 14 skipped; `tests/profile` 2033 passed, 2 skipped (includes `test_config_key_effect`, the digest-pin suites and the configs sweep: every test that reads `configs/` is under `tests/profile` or the dirs above; `rg -l "configs/" tests` outside them: none). Every test importing a changed module sits in these directories.
- **`tests/review` (cause found, not retried away):** the chain run gave `10 failed, 414 passed, 3 skipped, 37 errors`; first error: `curation.storage.errors.StorageKeyError: the path for key 'shards/2351bd68…/concept_pair_judge/0' is 275 characters, over the Windows limit of 259; use a shorter data_root or shorter names` (test files `test_rvw_keyword_judge.py`, `test_rvw_silver_judge.py`, one `test_rvw_run.py` assertion that followed). **Cause: the test's base-temp name, not the code:** the worktree path is long already, and `--basetemp .tmp/vk2/s2_review` (and `.tmp/vk/s_review` in the first pass) adds enough characters to cross 259. Proof: the same suite with the base temp `.tmp/vk2/s2_review_long_name_probe` failed again (96 failed before the stop at 60), and with short names (`rvy`, `rvz`, `r9`, foreground or background) it passed in full: `461 passed, 3 skipped` (last run after the final source edit). This explains the first-pass failure of the earlier task as well (names `s_review`; the passes used `rv2`, `rv3`). Not a defect of this branch; use short base-temp names for `tests/review`.
- **`not_run`:** the class sets `test_evidence_hash_scopes` and `test_json_depth` (absent in this tree); the whole suite; any paid request or GPU job; the one-job smoke, `run_approval_gate.py check` and `gpu_preflight` (not applicable); the Hypothesis `explore` profile.

### Free pre-count, three sources, merged tree (no request, no GPU, no model)

- **Commands (CPU, `CUDA_VISIBLE_DEVICES=-1`, through `test_slot.py`):** `bash .tmp/tvlmkinds/run_cq3.sh`, which runs `run_cq.sh --route --label-profile .tmp/tvlmkinds/vk14.yaml` once per source (profiles `vk1.yaml` = sc-6333676d054a2b1b, `vk-sc-a5b96892.yaml`, `vk-sc-9915e4dd.yaml`: one source each, `max_calls_per_cluster` 2, probes 0.08/0.05, seed 1, `top_candidate`): S4 dedup, S5 flags, S6 router on CPU, then `count_queue.py` rebuilds the S7 queue (S7 never ran), looks each request up in the answer store by ask_key (stored = free) and labels it with the fit's own `vlm_rows`. Pooling: `python -B -I .tmp/tvlmkinds/pool.py 30 report2_a.json report2_b.json report2_c.json`: rows once per merge identity (content, kind, words, keyword, key), paid requests once per ask_key (the second source reads the first source's answers: one data root, one answer store). Reports: `.tmp/tvlmkinds/report2_{a,b,c}.json`, `pooled2.json`, logs `cq2_{a,b,c}.log`, `pool2.log`.
- **Data root:** one scratch root, a copy of `registry/`, `shards/`, `vlm-budget/`, `router_calibrator.json`, `vlm_collect_haiku.json` of `data/t022b-cal`: **444,058 KiB (0.43 GB, 6,079 files), under the 0.6 GB gate**; at removal the root held 6,166 files, 0.447 GB of file bytes (the routes' S4-S6 shards included) plus 0.056 GB of node-local scratch (1,223 files); the original is untouched; **all scratch roots deleted** (`data-vk1`, `scratch-vk1`, mutants, temp, mypy cache).
- **Reproduction check:** the per-source counts equal the pre-merge counts of the first pre-count (queue 1535 / 1758 / 1540, new 203 / 231 / 196, own absent 28/31, 32/30, 35/27), so the merge changed no routing or queue.
- **Pooled rows, dev/test (present | absent per kind, all populations), minimum 30 per class and split (`ground_truth.min_items_per_class`):**

| Rows | (i) sc-6333 + sc-a5b96892 | (ii) all three scenarios | sc-6333 alone (for reference) |
|---|---|---|---|
| **New paid requests** (union of ask_keys; 203 + 231 = 434 before the 115 shared questions are counted once) | **319** | **396** (203 + 231 + 196 = 630 before sharing) | 203 |
| own present | 703 / 884 | 715 / 891 | 572 / 827 |
| own absent (`own_wrong_folder`) | 50 / 61 | 75 / 88 | **28** / 31 |
| candidate present | 39 / 65 | 55 / 83 | **22** / 47 |
| candidate absent (construction) | 667 / 828 | 683 / 833 | 537 / 778 |
| keyword present | 430 / 38 | 433 / 52 | 394 / 36 |
| keyword absent (construction + `own_wrong_folder`) | 71 / 43 | 73 / 44 | 35 / 37 |
| **Kinds reaching 30 in every class and split** | **own, candidate, keyword (all three)** | **own, candidate, keyword (all three)** | keyword only |

  Margins: (i) is tightest at candidate present dev **39** (9 above 30) and keyword present test **38** (8 above); (ii) at keyword present test **52** and candidate present dev **55**. Both options are under the 650-request ceiling: (i) leaves 331, (ii) leaves 254 for refusals, retries or failed answers (a paid request with no usable answer gives the fit no row; in the sc-6333 count 14 of the 203 new requests would give no row by the label rules; of the 1535 queue requests 31 give none: own 2, candidate 29; the other two sources give 13 of 231 and 12 of 196). Other pairs, same method: sc-6333 + sc-9915e4dd 304 new, all three kinds reach 30; sc-a5b96892 + sc-9915e4dd 318 new, all three reach 30. Any single source leaves at least one kind below 30 (a: own and candidate; b: candidate; c: all three).
  Caveats, stated once: the labels are the gold of the ground-truth scenarios; `own absent` and the `own_wrong_folder` part of `keyword absent` are the pessimistic negatives of the S6-time population (a false-accept rate on them is an upper bound); the keyword class with the fewest rows on test is keyword present (36-52, all sources). A count on test below 30 would refuse that kind on its own; the other kinds are still fitted.
- **Ledger rule (decision 259):** the run cap is set from existing ledger objects (1850 answered now) plus the new count (319 or 396): 2169 or 2246 of the 3000 in total, which leaves 831 or 754 (the T-014 pilot rerun needs room). The scratch copy of the ledger is deleted; nothing was written to `data/t022b-cal`.
- **Noticed, not done:** (1) the second source's routes should be started only after the first run's answers are stored, or its 115 shared questions would be paid twice (one data root, one answer store; two roots would cost 434); (2) a later task may add a profile feature that splits `data_root` for S0-S3 states and the ledger from S4-S7 (still absent); (3) time: about 2 h for this task against the 90 min target (`tests/profile` alone takes 9 min; the review failure cost one extra investigation); (4) `tests/review` needs a short base-temp name on Windows (the worktree path leaves little room); (5) `docs/stages/S7-vlm.md` and `S8-policy.md` were not changed by this round (they do not describe the overlay release).

### Handoff labels (this round)
- **Current status:** reconcile done and verified; pre-count delivered; uncommitted in the worktree (the PM commits).
- **What was already done:** `SCALE_BOUND` + five tests + five mutants + one pin update; `mypy` fix in `fit/cal_inputs.py`; heading level; suites on the merged tree; three-source pre-count.
- **What the next agent must do:** the PM picks (i) or (ii); then, in a separate gated task, copy the state trees for the chosen sources, run the collection one source after the other in one data root, and refit with `fit.vlm_runs`.
- **What must not be repeated:** do not give `tests/review` a long base-temp name; do not derive the key list of a table test from the table; do not copy the 0.43 GB root again before the choice.

## Configuration audit (row by row; literal class: configurable, protocol-bound, artifact-bound, safety-bound, test-only, defect)

| Setting | Value / default | Path | Validation | Example profile | Override test | Refusal test | Literal class |
|---|---|---|---|---|---|---|---|
| `vlm.stage.calibration_kinds.{own,candidate,keyword}` | group names, example own/candidate/keyword | `vlm/stage_settings.py` `group_of`, `vlm/stage.py` `calibration_key` | all three kinds required; names validated strings | `configs/curation.example.yaml`, dev example | `tests/vlm/test_s7s_calibration_and_prompts.py` (key's last field follows the profile), `tests/fit/test_fit_cal_fits.py::test_the_request_kind_group_is_the_last_key_field_and_follows_the_profile`, `::test_two_kinds_named_one_group_pool_their_rows_on_purpose` | `tests/vlm/test_s7s_settings.py::test_s7s_a_design_required_kind_group_is_refused` | configurable |
| `vlm.stage.calibration_probes.seed` | int >= 0, example 0 | `vlm/stage_settings.py`, `vlm/stage.py` `_unit` | integer, not bool, >= 0 | both examples | `test_s7s_a_non_default_value_reaches_the_settings`, `test_s7s_probes_on_change_the_stage_hash_by_each_probe_value`, `test_s7s_probes_are_pure_seeded_and_order_independent` | `test_s7s_a_missing_key_is_refused_with_its_name`, `test_s7s_an_out_of_range_value_is_refused` (-1, 1.5) | configurable |
| `vlm.stage.calibration_probes.other_keyword_fraction` | float in [0, 1], example 0 (off) | same | finite number in [0, 1] | both examples | same + `test_s7s_a_fraction_is_the_share_of_clusters_asked` (0.1/0.5/0.9) | out-of-range (1.5, -0.1), string, NaN refused | configurable |
| `vlm.stage.calibration_probes.own_keyword_fraction` | float in [0, 1], example 0 | same | same | both examples | same | NaN and "0.1" refused | configurable |
| `vlm.stage.calibration_probes.other_keyword_source` | `top_candidate` or `seeded_concept` | same | closed set of the two modes | both examples | `test_s7s_without_a_candidate_the_other_concept_is_a_seeded_draw...`, stage-hash test | "any_concept" refused | configurable (the two names are protocol-bound) |
| `fit.vlm_artifact` | file name, example `vlm_calibration_fitted.json` | `fit/cal_settings.py`, `fit/collect.py`, `fit/artifacts.py` | non-empty name under the artifacts directory, refused when equal to `vlm.stage.calibration_artifact` | both examples | `tests/fit/test_fit_cal_fits.py::test_a_non_default_vlm_kind_run_and_artifact_setting_is_taken` | `::test_a_bad_calibration_setting_is_refused_with_its_key` (a path, and the collection file's own name, parametrized at `test_fit_cal_fits.py:709-711`) | configurable |
| `fit.vlm_runs` | list of `{id, data_root}`, example `[{id: main, data_root: null}]` | `fit/cal_settings.py`, `fit/cal_inputs.py`, `fit/pairs.py` `merge_runs` | non-empty, distinct ids, distinct roots, `data_root` null or a contained path | both examples | `test_a_non_default_vlm_kind_run_and_artifact_setting_is_taken`, `tests/fit/test_fit_round1.py` (two runs), `test_a_gold_image_copied_into_two_scenarios_counts_once...` | `test_property_fit_vlm_runs_accepts_exactly_distinct_ids_and_distinct_roots`, `tests/fit/test_fit_vlm_runs.py` (no chunk, mixed stage hashes, repeated call id) | configurable |
| `fit.vlm_precision_min.candidate` | fraction, example `ask_user` / dev value | `fit/cal_settings.py`, `fit/vlm.py` | validated fraction (`fraction()` of `fit/cal_settings.py`); sentinel refused | both examples | `test_no_kind_degrades_another_a_kinds_map_and_cuts_ignore_the_other_kinds_rows` | `test_a_bad_calibration_setting_is_refused_with_its_key` | configurable |
| `decision.vlm_candidate_present_p_min` | fraction or `fit_from_gt` | `decision/settings.py`, `decision/policy.py`, `fit/vlm.py` (written) | fraction or sentinel; must exceed the candidate absent cut (`profile/rules.py`) | both examples, fitted overlay | `tests/decision/test_s8_policy.py::test_a_confident_candidate_absent_needs_the_candidate_absent_cut` and neighbours | `tests/decision/test_s8_settings.py::test_unfitted_candidate_cuts_load_as_none_and_the_run_warns_naming_the_kind`; `tests/profile` rule tests | configurable (value comes from the fit, R-004) |
| `decision.vlm_candidate_absent_p_max` | fraction or `fit_from_gt` | same | same | same | same | same | configurable (fit) |
| `vlm.stage.calibration_artifact` (read side) | file name | `vlm/stage_calibration.py` | schema `vlm_calibration.v1`; v0 refused naming the fix; every configured kind needs an entry at S7 start | both examples | existing S7 tests re-pinned | `test_s7s_calibration_and_prompts.py` (v0, missing kind) | configurable |
| Literals in the changed path | `vlm_calibration.v1`, `vlm_probe.v1`, tags `other/other_concept/other_keyword/own/own_keyword`, kind names `own/candidate/keyword`, populations `gold/construction/own_wrong_folder`, policy salt v5, the 8 key fields | `vlm/stage.py`, `vlm/stage_calibration.py`, `fit/pairs.py`, `decision/policy.py` | n/a | n/a | n/a | n/a | protocol-bound (schema, domain, wire and artifact tags) |
| `ground_truth.min_items_per_class` (existing, user's value) | user's 30 | `fit/cal_cuts.py` `small_reason` | unchanged | unchanged | `test_a_kind_without_enough_rows_is_named_and_the_others_are_still_fitted` | same (per kind, dev and test) | configurable, unchanged |

No hidden default, no device/endpoint/timeout/budget change, no unclassified literal found in the changed path; a missing probe field is refused. Scratch profile values (seed 1, 0.08/0.05, max calls 2) live only under `.tmp/tvlmkinds/` and are PM decision pending user review.

## Review (Opus)

**Step 0 (read-only role, continued without waiting).** Unknowns: whether `merge_runs` identity equals the ask_key; whether S8 can read probe answers; whether the pre-count's pooled rows dedup the way the fit does. Plan: read the diff of `fit/{pairs,vlm,cal_inputs,cal_settings,collect,owned,overlay}`, `vlm/{stage,stage_settings,stage_calibration}`, `decision/{policy,settings,inputs,bind}`, docs/configs; probe `merge_runs`; re-pool the stored pre-count reports; 3 mutants and 1 hunk revert on single-file scratch copies. Finish line: every one of the brief's 6 checks gets a verdict with file:line.

**Commands (all through `test_slot.py`, `-n 2` for the baseline, base temp `.tmp/rv/bt`, removed afterwards: 0.029 GB, 2,526 files, 0 links; scripts in `.tmp/rv/`).** Baseline: the 9 changed test files plus the probe file `.tmp/rv/test_probe_merge.py`: `360 passed`. Mutants loaded by a meta-path plugin (`.tmp/rv/mutplug.py`, scratch copy = the one changed file): **r1** (S8 candidate present compared with the own cut, `decision/policy.py:279`) killed; **r2** (fit/collection name refusal off, `fit/cal_settings.py:116`) killed; **r3** (split check dropped from `merge_runs`, `fit/pairs.py:618`) **SURVIVED**; revert spot-check **rv_owned** (`fit/owned.py` at 473e319, no candidate cuts in `SCALE_BOUND`) killed by `test_fit_vlm_overlay.py`. r1 is also the second spot-check revert (the candidate hunk of `_candidate_state` back to the own cut).

### Findings

| ID | Sev | File:line | Finding |
|---|---|---|---|
| F1 | P2 | `src/curation/fit/pairs.py:494` (`identity`), `:618` | The merge identity `(content, kind, words, keyword, key)` does not hold the prompt text. The prompt also holds the description and sibling keywords (`vlm/stage_prompts.py:59-60`, `vlm/stage.py:170-172`), and so does the ask_key (`stage.py:482-491`). Two runs that ask about one content and a concept with the same keywords but a different description or different siblings (Step 0 item 3: 2 of 43 folders differ; siblings come from each scenario's tree and were never checked) are two paid questions with two raw values. `merge_runs` calls them one question and **refuses the whole fit** ("different answers or labels ... the runs do not describe one collection"). Reproduction: `.tmp/rv/test_probe_merge.py::test_p1_two_questions_with_one_identity_but_two_prompts_refuse_the_whole_fit` passes, so the fit is refused. Expected (PM answer 6): rows count once only when the ask_key is the same; distinct ask_keys stay as two rows. Not measured: whether the planned run set (i)/(ii) triggers it (the pre-count could not show it, see F2). Minimal fix: a stored answer is one value per ask_key, so the same identity with a different `raw` is a different question. Keep both rows (count them as `distinct_prompt`) and refuse only a disagreement on label or split at equal raw. Better: put the ask_key into `vlm_calls` and key the identity on it. |
| F2 | P2 | `.tmp/tvlmkinds/count_queue.py:79-97,134,149-154`; task file lines 152, 206-219; `docs/implementation-notes.md` pre-count bullet | The pre-count's **pooled row tables double-count**. `pseudo_call` stamps every queue row with the configured role mode (`score_first_token`), but the stored rows carry the mode the answer was scored in (`structured_answer`, all 1,840). So no queue row ever matches a stored identity, and "pooled" = stored + every queue row, including the ~1,300 whose answer is the same stored question. Reproduction: `python -B -I .tmp/rv/probe_pool.py report2_a.json [report2_b.json [report2_c.json]]`. With the mode it reproduces the task file exactly; without it, sc-6333 alone gives own present **358/454** (reported 572/827), candidate absent 344/448 (537/778), keyword present dev 224 (394), candidate present 21/47 (22/47). For (i): candidate present **37/63** (39/65), own absent 50/61, keyword absent 71/43, keyword present test 38. For (ii): candidate present 53/78 (55/83), own absent 75/88. The conclusion holds: all three kinds reach 30 in (i) and (ii), but the tightest margin of (i) is **7**, not 9. The paid-request counts (319, 396, by ask_key) are unaffected. Minimal fix: in `pseudo_call`, take the scoring mode of the stored answer when one exists (or drop key field 0 from the pooling identity), rerun `pool.py`, and correct the two tables and the implementation-notes bullet before the PM's paid-run choice. |
| F3 | P3 | `src/curation/fit/pairs.py:618`; `tests/fit/test_fit_vlm_runs.py` | The split-disagreement refusal of `merge_runs` (the leakage guard of check 3) has no test: mutant r3 survives `test_fit_cal_fits.py` and `test_fit_vlm_runs.py`. The guard itself is right, and split is per gold structure (`ground_truth/split.py:1-8`: a copy inherits its original's side). Fix: add a two-run test with the same identity and raw but different splits, expect `FitInputError`. |

### Checks of the brief

1. **Per kind: pass.** Keys carry the group (`stage.py:457`, `pairs.py:577`). Calibration is per exact key (`fit/vlm.py:236`); cuts run on that kind's rows only (`vlm.py:298,363`); `small_reason` refuses per key and names the kind (`vlm.py:124`); the fit fills nothing from another kind (`_kind_fit`, `vlm.py:195-211`). S7 maps by `item.kind` (`stage.py:687`) and refuses at start per kind (`stage.py:755-768`). v0 is refused naming the fix (`stage_calibration.py:93`), and an entry without `request_kind` is refused (`:133`). No 0.5 threshold.
2. **Labels: pass.** Own negatives come from gold `unknown_tags` provenance (`pairs.py:562-570`, the same rule as T-KWLEAK `:390`). Keyword negatives are structural (top candidate or a seeded concept, `stage.py:247-266`), with no word list. Probes cannot reach S8: `bind_routes` binds only call ids of the rebuilt routed queue (`decision/bind.py:69-78`), and the rebuild has probes off (`decision/inputs.py:143`).
3. **Runs: partial.** A shared question counts once, but the identity is wider than the ask_key (F1). Split leakage is prevented by the gold split and the guard (F3: untested). The fit writes only `fit.vlm_artifact`, refused when equal to the read file (`cal_settings.py:116`, r2 killed).
4. **Cuts: pass.** The candidate cuts are `fit_from_gt` in the main example, and the sentinel leads to UNCERTAIN (`policy.py:279-283`, `settings.py:69`). All five VLM cuts are in `SCALE_BOUND` (`owned.py:36-41`), and the revert is killed. The overlay refuses two adopters of one key (`overlay.py:255`). No other result writes the new keys.
5. **Pre-count: requests pass, rows fail (F2).** It imports the real `build_queue` and `ask_key_of` and the `AnswerStore`; there is no client, provider or network import (`count_queue.py:24-41`).
6. **Config audit: pass.** The 11 rows have validation, examples, override and refusal tests. Mutants r1 and r2 and the revert are killed. Docs match the code on S7, S8, contracts and the run guide (spot-checked by diff; `docs/test-plan.md` not checked). No out-of-scope edit found.

**Noticed, not done:** (1) the scratch collection profile configures `score_first_token` while every stored answer is `structured_answer`. `_kind_fit` matches the configured mode (`vlm.py:203`), so a refit on such a profile would find 0 keys and leave every cut `not_run`; check the paid-run profile's role mode (pre-existing T-LOGPROBFB behaviour, not this diff). (2) `_vlm_calls` still pools trailing chunks of an older routing that share the stage hash and have disjoint call ids (only the hash and the repeated id are checked); not proven to occur.

**not_run:** the full suite; Hypothesis `explore`; any GPU, provider or paid call.

**Verdict: FAIL** (F1, F2 at P2; F3 P3 non-blocking).

## Fix round 1 of 3 (F1, F2, F3, scoring mode; fresh worker, Sonnet 5.5)

**Step 0:** approved earlier (brief: fix round, Step 0 not repeated). Finish line: F1, F2, F3 and the scoring-mode note fixed with tests, sweep table, corrected tables, audit rows, lint/mypy quoted.

### Class sweep (done BEFORE the fix): where two rows are "the same question", and where the scoring mode comes from

| # | file:line (before the fix) | What it uses as identity or mode | Verdict |
|---|---|---|---|
| 1 | `fit/pairs.py:493` `VlmRow.identity` (merge of runs) | (content, kind, words, keyword, key): a rebuild of the ask_key without description or siblings | **defect (F1)**; now the stored `ask_key` itself |
| 2 | `fit/pairs.py:618` `merge_runs` disagreement check | label, split, raw of one identity | correct, but the split branch had no test (**F3**); now tested (3 cases) |
| 3 | `vlm/stage.py:798,821` S7 answer reuse, `stage_answers.py` | `ask_key_of` (prompt text, content, preparation, role, backend) | correct (the source of truth) |
| 4 | `vlm/stage.py:801-808` chunk digest | `call_id` + ask_key + folder | correct |
| 5 | `fit/cal_inputs.py:148` repeated call id in one run | call_id (a within-run position id, not a question) | correct for its purpose |
| 6 | `decision/bind.py:69-78` S8 binds routes to calls | call ids of the rebuilt routed queue | correct (a queue position, probes are off in the rebuild) |
| 7 | `.tmp/tvlmkinds/count_queue.py:79-97,134,149-154` pre-count | queue rows stamped with the configured role mode, then a merge identity with the mode in the key; the match of a queue request to a stored answer is by ask_key (correct) | **defect (F2)** for the row tables; fixed (`_scored_mode`), paid counts were right |
| 8 | `.tmp/tvlmkinds/pool.py` pooling identity | key with the mode | **defect (F2)**; mode dropped from the identity |
| 9 | `vlm/stage.py:445,690` `calibration_key` at S7 | mode of the stored answer (`a.scoring_mode`) | correct |
| 10 | `fit/pairs.py:496,577` `calibration_key_of`, row keys | mode of the stored row (`c["scoring_mode"]`) | correct |
| 11 | `fit/vlm.py:203` `_kind_fit` (every limit and the keyword cut) | the profile's role mode | **defect (mode note)**; roles now carry the stored mode (`modes_of_answers`) |
| 12 | `fit/collect.py:54-58` collection file keys | the profile's role mode | correct as is: `Calibration.calibrate` returns None for a collection file, so the key's mode is never matched; the S7 start check uses the configured mode on purpose (below) |
| 13 | `vlm/stage.py:763` S7 start check `calibration.has(key)` | the profile's role mode | correct, pre-existing (T-LOGPROBFB): S7 needs an entry for the mode the role is configured in; stated in the fit's summary now |
| 14 | `fit/cal_inputs.py:322-326` roles | the profile's role mode | feeds 11; now replaced after the rows are read |

### Design choices (PM decision pending user review)
- **ask_key stored, not derived:** `vlm_calls.ask_key` (nullable string, additive) set in the S7 chunk loop from the same `keys` dict that keys the answer store (`stage.py` chunk loop). A derivation in the fit would need the prompts, the concept infos and the backend identity, i.e. a second copy of S7. `CODE_VERSION` bumped to `vlm_stage.v5` (it enters the stage hash), so existing chunks are rebuilt by running S7 again **for free** (stored answers are never asked again); the fit refuses a chunk without the column naming that fix. Documented in `contracts/README.md`, `docs/stages/S7-vlm.md`, `docs/implementation-notes.md`.
- **Identity = ask_key alone** (no occurrence, no key): a gold image copied into several scenarios asks one question, as before.
- **Scoring mode:** the profile's role mode is part of the ask_key, so changing the role to `structured_answer` would buy every stored answer again. Chosen: the fit reads the mode from the stored rows; a role whose rows include its configured mode is unchanged; one whose rows all hold another mode follows them and the calibration summary says so and that S7 will refuse to start until the role's mode is that one; several modes and none the configured one are refused. The scratch profiles (`.tmp/tvlmkinds/vk*.yaml`) read only and are not changed.

### Results of fix round 1
- **Code:** `vlm/stage_tables.py` (+`ask_key`), `vlm/stage.py` (set from the store's key, `vlm_stage.v5`), `fit/pairs.py` (`VlmRow.ask_key`, identity = ask_key, `vlm_rows` refuses a row without it naming the fix, `merge_runs` refuses an empty key and a label/split/raw disagreement, `modes_of_answers`), `fit/cal_inputs.py` (applies it), `fit/vlm.py` (summary states the consequence). Docs: `contracts/README.md`, `docs/stages/S7-vlm.md`, `docs/implementation-notes.md`.
- **Tests (new):** `test_fit_cal_fits.py` (two prompts for one image = two rows; split/label/raw disagreement x3 refused (F3); no ask_key refused; mode rules; fit with the stored mode), `test_fit_keyword_labels.py` (loader follows the stored mode, end to end through `load_cal_inputs`), `tests/vlm/test_s7s_answers.py` (every row stores the store's ask_key). Test helpers carry `ask_key`.
- **Corrected tables (F2):** the reviewer's recount, reproduced by `.tmp/tvlmkinds/pool.py` with the mode dropped from the identity (log `.tmp/tvlmkinds/pool3.log`); it agrees with `.tmp/rv/probe_pool.py` row for row (own present 367/454 and candidate present 37/63 for (i); 368/454 and 53/78 for (ii)). Full tables are in the `docs/implementation-notes.md` entry; the rows in "Free pre-count, three sources" above (lines 206-219) are SUPERSEDED: own present, candidate absent, keyword present and candidate present change, own absent and keyword absent do not; paid counts 319 / 396 unchanged; all three kinds still reach 30 in (i) and (ii); tightest margin (i) is 7 (candidate present dev 37), (ii) 22 (keyword present test 52). **Not recounted by a new route:** `count_queue.py` is fixed (`_scored_mode`) but was not re-run (needs the 0.43 GB copy and about an hour of CPU); the rows come from the stored reports. The brief's "run one after another in one data root" recount of the paid count is therefore the earlier one (319/396 by ask_key), `not_run` again.
- **Suites (through `test_slot.py`, `-n 2`, base temps `.tmp/f1/s1..s6`, short):** `tests/vlm` 752 passed, 1 skipped; `tests/fit` 959; `tests/decision` 222; `tests/router` 196; `tests/review` 461 passed, 3 skipped; `tests/profile` 2033 passed, 2 skipped (includes `test_config_key_effect`, digest pins, configs sweep). The stage-hash change (`vlm_stage.v5`) broke no pin. After a comment-only edit: `tests/vlm/test_s7s_answers.py` + `test_fit_cal_fits.py` 82 passed.
- **Mutants (10, scratch copies of `src`, `-o pythonpath=`; `.tmp/f1/mut.py`, log `.tmp/f1/mut_results.log`):** m1 identity rebuilt from parts (the F1 defect), m2 split check dropped (the reviewer's r3), m3 label check dropped, m4 modes never followed, m5 several modes not refused, m6 loader does not apply the stored mode, m7 reader accepts no ask_key, m8 merge accepts empty ask_key, m9 S7 does not store the key, m10 summary note dropped: **10 of 10 killed**.
- **Lint:** `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `595 files already formatted`; `mypy src`: `Success: no issues found in 291 source files` (one error found and fixed: `merge_runs` `seen` dict type); `eol_check`: clean.
- **Configuration audit changes:** no new user setting. Rows unchanged except: `fit.vlm_runs` (identity is now the stored ask_key; test `test_two_prompts_for_one_image_and_keywords_are_two_questions_not_a_refusal`, refusal tests `test_one_ask_key_with_another_split_label_or_raw_answer_is_refused`); new literals: column `vlm_calls.ask_key` and `vlm_stage.v5` (protocol-bound); the scoring mode is no longer a deployment value the fit takes from the profile where the answer's own mode exists (stored mode wins, refusal for several stored modes none configured).
- **not_run:** `test_evidence_hash_scopes`, `test_json_depth` (absent); the whole suite; a new S4-S6 route and `count_queue.py` re-run; any paid call, GPU job; Hypothesis `explore`.
- **Noticed, not done:** (1) the existing collection data (1850 answers) has chunks without `ask_key`: S7 must be run again on that data root (free, the stage hash changed) before the fit can read it; not done here (no data root touched). (2) The paid profile keeps `score_first_token` on a backend that answers in `structured_answer`; S7 refuses to start on a fitted file for that mode until the role says `structured_answer`, which changes every ask_key (re-buy): a PM decision. (3) `_vlm_calls` trailing-chunk check (Opus noticed (2)) untouched. (4) `.tmp/f1/` scripts remain (small); the PM may delete.
- **Git:** no git write command run; uncommitted.

### Handoff labels (fix round 1)
- **Current status:** F1, F2 (tables), F3 and the scoring-mode note fixed and verified as above; not committed.
- **What was already done:** class sweep, ask_key column and identity, mode rule, tests, 10 mutants, docs, corrected tables.
- **What the next agent must do:** re-review the delta; PM decides the production role mode for the Haiku backend; before any fit on the stored collection, run S7 again on its data root (free) so chunks carry `ask_key`.
- **What must not be repeated:** do not identify a question by a rebuilt subset of the ask_key; do not take the scoring mode of a row from the profile; do not re-run the full suites for this delta.

## Re-review 1 (Opus)

**Step 0 (read-only, continued).** Scope `git diff 955f8d1 HEAD` (3eb4f45). Plan: read the source delta; rerun the changed test files with my probes; spot-check one fix against 955f8d1; verify the fixer's scoring-mode claim with a new S7 probe. Finish line: brief checks 1-4 each with a verdict and file:line.

**Commands (through `test_slot.py`; base temp `.tmp/rv/bt`, removed: 0.007 GB, 826 files, 0 links; scripts `.tmp/rv/run2.sh`, probes `.tmp/rv/test_probe_merge.py`, `.tmp/rv/test_probe_mode.py`).**
- `test_fit_cal_fits.py`, `test_fit_keyword_labels.py`, `test_s7s_answers.py` + merge probe: `1 failed, 114 passed`. The one failure is my F1 probe: the refusal it reproduced is gone, which is expected.
- Spot-check on scratch, only the identity hunk reverted to 955f8d1 (`identity` = content, kind, words, keyword, key): `tests/fit/test_fit_cal_fits.py -k "two_prompts or ask_key"` gives `1 failed, 4 passed`. The failure is the F1 refusal ("raw 0.1 vs 0.35 ... do not describe one collection"), so the fix is killed by its test.
- Mode probe (tests/vlm conftest loaded as a plugin): `1 failed, 1 passed`. The defect test passes, so S7 refuses (see F4). The control fails only on its `p_present` assertion; its first assertion held: every row is keyed `structured_answer`.

### Findings

| ID | Sev | File:line | Finding |
|---|---|---|---|
| F1 | fixed | `fit/pairs.py` `VlmRow.identity` = stored `ask_key`; `vlm/stage.py:849` | The column is set from the same `keys` dict that keys the answer store (`stage.py:797`, `:821`, `:917`), not a copy of the formula. `ask_key_of` does not hold `CODE_VERSION` (`stage.py:482-500`, only `ANSWER_LAYOUT`), so the v5 bump rebuilds chunks from stored answers with no request (source-verified; not run on real data). A chunk without the column is refused naming the fix (`pairs.py`, `vlm_rows`). `contracts/README.md:41` lists the column. |
| F2 | fixed (tables) | task file "Results of fix round 1", `docs/implementation-notes.md` | The corrected numbers equal my `probe_pool.py` recount. `count_queue.py` was fixed but not re-run (`not_run`, stated). |
| F3 | fixed | `tests/fit/test_fit_cal_fits.py` | The refusal on split, label or raw disagreement is tested (the fixer's m2 = my r3, killed). |
| F4 | **P2** | `src/curation/vlm/stage.py:758-768` (start check), class-sweep row 13 | **The fixer's claim is true as the code stands, and the check is a defect.** The start check keys on the profile's role mode (`r.mode`). But a first-token role on a backend with `logprobs: unsupported` (forced for `anthropic`, `vlm/settings.py:379-382`) is always answered in `structured_answer`: `client.py:396-397` `_initial_plan`. S7 maps each row by the answer's own mode (`stage.py:688-690`). So the fitted file, which now holds only the `structured_answer` entries the answers need (`modes_of_answers`), is refused at start, and an entry for a mode that backend can never produce is demanded. Reproduction: `.tmp/rv/test_probe_mode.py::test_defect_a_file_with_only_the_mode_actually_used_is_refused_at_start` passes (`CalibrationError: no entry for the 'own' requests`, `d.count == 0`). Expected (R-006, per mode actually used; fallback in `docs/gpu-execution.md`): S7 requires the entry for the mode the role is answered in. The only route given (role mode to `structured_answer`) changes `_plain(role)` in every ask_key (`stage.py:489`), so every stored answer is bought again: about 1,850, beyond what decision 259 leaves. **Minimal fix, no answer re-bought:** move the static part of `_initial_plan` (role mode, `adapter.supports_logprobs`, `backend.logprobs`) into one pure function in `vlm/`, used by the client and by the S7 start check. `unsupported`, or an API without logprobs, gives `structured_answer`; `supported` gives the role mode; `probe` accepts an entry for either of the two modes `_plan_from_record` allows (`client.py:401-405`). The ask_key is unchanged. Test: the probe above, made to pass; plus a `probe` case. The fit summary sentence in `fit/vlm.py` and sweep row 13 then change with it. |

**Check 4 (class-sweep rows marked correct):** rows 3-6, 9, 10 and 12 are re-read and correct. Row 12 holds because the collection file keys on the configured mode, which the start check demands, and the rows are not mapped. **Row 13 is wrong (F4).** `modes_of_answers` keeps the configured mode whenever it is present, and refuses several modes when none is the configured one; that is fine.

**not_run:** the full suite; S7 rerun on the real data root (source-verified only); a `count_queue.py` re-run; Hypothesis `explore`; any GPU or paid call.

**Verdict: FAIL** (F4 P2; F1-F3 fixed).

## Fix round 2 of 3 (F4: S7 start check expects the configured mode; fresh worker, Sonnet 5.5)

**Step 0:** approved by the PM (brief). Finish line: F4 fixed with tests, sweep table, lint/mypy quoted, handoff labels.

### Class sweep (BEFORE the fix): every place that predicts or assumes the scoring mode of answers before they exist

| # | file:line (before the fix) | Mode it uses | Verdict |
|---|---|---|---|
| 1 | `vlm/stage.py:763` S7 start check | the role's configured mode | **defect (F4)**; now `expected_modes_of` |
| 2 | `vlm/client.py:396-397` `_initial_plan` | role mode + `adapter.supports_logprobs` + `backend.logprobs` | right, but the second copy of the rule; now calls the same function |
| 3 | `vlm/client.py:401-405` `_plan_from_record` `allowed` | role mode -> modes a STORED probe record may hold | correct, a validity check of stored data, not a prediction; kept (looser on purpose: a record is never refused for a backend setting changed later) |
| 4 | `fit/collect.py:58` collection file keys | the role's configured mode | **defect** (row 12 of fix round 1 called it correct; it was only because the start check used the same wrong mode): with F4 fixed the start check wants `structured_answer` on an `unsupported` backend, so the collection file must hold it; now `expected_modes_of(...)[0]` |
| 5 | `fit/vlm.py:289` fit summary sentence "S7 refuses to start ... until the role's mode is that one" | text about the start check | **defect (stale)**; reworded, test `test_a_fit_on_answers_scored_in_another_mode...` follows |
| 6 | `fit/pairs.py:608` `modes_of_answers`, `fit/vlm.py:203` `_kind_fit`, `fit/cal_inputs.py:327,361` | the STORED mode of the rows (the profile's only as the default before rows are read) | correct (fix round 1) |
| 7 | `vlm/stage.py:688-690` S7 row mapping, `:445` `calibration_key` | the stored answer's mode | correct |
| 8 | `vlm/stage.py:467` `prompts_of` (`structured` flag), `ask_key_of` (`_plain(role)`) | the role's configured mode (a request property: prompt text, hash of the role) | correct and must stay: it IS the ask_key; changing it would re-buy every answer |
| 9 | `fit/cal_inputs.py`/count scripts, pre-count, run approval, reports (`rg "\.mode\b" src`) | pre-count (`.tmp/tvlmkinds/count_queue.py`) reads the stored mode (fix round 1); no run-approval or report code predicts a mode | correct; nothing else found |

### Fix
- New `src/curation/vlm/answer_modes.py`: pure `expected_answer_modes(role_mode, adapter_supports_logprobs, backend_logprobs)` (first element = the mode the client starts with) and `expected_modes_of(role, backend)` (reads the adapter's static `supports_logprobs`). Rule: non-first-token role keeps its mode; first-token role: `unsupported` or an API without logprobs -> `structured_answer`; `supported` -> `score_first_token`; `probe` -> both. An unknown `logprobs` value raises.
- Callers (no second copy): `client._initial_plan` (`[0]`), `stage.run_adjudication` start check (any of the modes needs an entry; the error names the modes), `fit/collect.write_collect_file`.
- ask_key unchanged: `ask_key_of` untouched; `tests/vlm/test_answer_modes.py::test_the_stored_ask_keys_equal_the_ones_pinned_before_the_fix` pins the stored keys of two clusters for `unsupported` and `supported`; the pinned values were produced by the code at HEAD 3eb4f45 (`git archive HEAD src` into `.tmp/f2/head`, `.tmp/f2/pin.py`) and equal the keys of the new code (both printed identical).
- Docs: `docs/stages/S7-vlm.md` (fitted-calibration bullet), `docs/implementation-notes.md` (round-1 entry marked superseded; round-2 entry). Fit summary sentence reworded.

### Results
- **Tests (new):** `tests/vlm/test_answer_modes.py` (12-row table, unknown value refused, Hypothesis property over role mode x adapter x backend value, S7 start: `unsupported` structured-only file starts and every row maps; `unsupported` first-token-only file refused with 0 requests; `supported` first-token starts, structured-only refused; `probe` either mode starts, neither refused naming both; ask_key pin x2); `tests/fit/test_fit_collect.py::test_the_collection_file_keys_the_mode_the_answers_will_carry`. The reviewer's probe is the `unsupported` cases (defect test inverted: the file with only the used mode now starts).
- **Suites (through `test_slot.py`, `-n 2`, base temp `.tmp/f2/b`, short):** `tests/review tests/vlm tests/cli tests/concepts tests/router tests/export tests/ground_truth`: 2494 passed, 5 skipped; `tests/fit tests/decision`: 1182 passed (final bytes). `tests/profile` (includes `test_config_key_effect`, digest pins, configs sweep): 2033 passed, 2 skipped, run BEFORE the rename of one local variable in `stage.py` (`keys` -> `entry_keys`, a mypy fix; behaviour identical, `tests/vlm` was rerun after it). An earlier `tests/review` run showed 14-27 setup errors "project root ... is 94 characters; need at most 93": my base temp was too long (`.tmp/f2/bt/r6`), not a defect; with `.tmp/f2/b` it passes.
- **Mutants (8, scratch copies of `src`, `.tmp/f2/mut.py`, log `.tmp/f2/mut_results.log`):** m1 unsupported goes first-token, m2 probe accepts first-token only, m3 adapter support ignored, m4 non-first-token role changed, m5 start check wants all modes, m6 start check back on the configured mode, m7 client starts on the last mode, m8 collect file on the configured mode: **8 of 8 killed**.
- **Lint:** `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `597 files already formatted`; `mypy src`: `Success: no issues found in 292 source files` (first run found 5 errors from my reuse of the name `keys` in `run_adjudication`; fixed); `eol_check`: clean.
- **Configuration audit changes:** no new user setting. `vlm.backends.<n>.logprobs` (existing, `configurable`, override and refusal tests in `tests/vlm/test_logprobs_support.py`) now also decides the S7 start check and the collection file key; override tests: the S7 start cases above for `unsupported`, `supported`, `probe`. New literals: none (the mode names are protocol-bound constants from `vlm/types.py`).
- **not_run:** `test_evidence_hash_scopes`, `test_json_depth` (absent); the whole suite; `tests/gpu_pass` (GPU); Hypothesis `explore`; any paid call, GPU job, download; S7 on the real data root (still needs the free rerun for the `ask_key` column).
- **Noticed, not done:** (1) `tests/profile` was not rerun after the one-variable rename (see above). (2) The paid profile can now stay `score_first_token` on its `unsupported` backend; the fitted file holds `structured_answer`, S7 starts, no answer is bought again (PM decision pending user review: confirm). (3) `.tmp/f2/` scripts and logs remain (small); `.tmp/f2/head` (git archive of `src`, a few MB) removed.
- **Git:** no git write command run; uncommitted.

### Handoff labels (fix round 2)
- **Current status:** F4 fixed and verified as above; not committed.
- **What was already done:** class sweep, `answer_modes.py`, three callers, collect file key, ask_key pin (before = HEAD 3eb4f45), 8 mutants, docs, suites.
- **What the next agent must do:** re-review the delta (F4 only); PM commits; run S7 again on the real data root (free) before the fit, then a fit and an S7 start on the fitted file to see the start check pass on the real backend setting.
- **What must not be repeated:** do not key the start check, the collection file or any pre-answer check on the role's configured mode; do not change the role's mode to reach a different calibration entry (it changes every ask_key); do not use a long base temp for tests that need a short project root.

## Re-review 2 (Opus)

**Step 0 (read-only, continued).** Scope `git diff 3eb4f45 HEAD` (108028e). Plan: read the delta; grep for a second copy of the mode rule; run the changed test files and the inverted mode probe; check the collection-key change against old files and pooling. Finish line: brief checks 1-4 each with a verdict.
- Progress: source delta read (`answer_modes.py`, client `_initial_plan`, S7 start check, `collect.py`, fit summary). Next: grep for a duplicate rule, then tests.

**Commands (through `test_slot.py`; base temp `.tmp/rv/bt`, removed: 0.005 GB, 529 files, 0 links).**
- `tests/fit/test_fit_cal_fits.py`, `tests/fit/test_fit_collect.py`, `tests/vlm/test_answer_modes.py` (`-n 2`): `93 passed`.
- Probe `.tmp/rv/test_probe_mode.py` (inverted): `3 passed`. A file holding only `structured_answer` now starts and sends requests on an `unsupported` backend. A file holding only the configured `score_first_token` is still refused with 0 requests sent.
- Caveat: my probe's double answers `SCHEMA_INVALID` in structured mode, so the probe proves the start and not the mapping. The mapping is asserted by the fixer's `test_unsupported_a_file_with_only_the_structured_mode_starts_and_maps_every_row` (`p_present` not None), which passed above.

**Checks of the brief**
1. **F4 fixed.** The rule lives in one function, `vlm/answer_modes.py` `expected_answer_modes`:
   - `unsupported` or no logprobs in the API gives `structured_answer`;
   - `supported` gives the role's mode;
   - `probe` gives either mode;
   - `generate` and `structured_answer` roles keep their own mode.

   Three callers use it: `client._initial_plan`, the S7 start check (`stage.py`, `any(calibration.has(k))` over the expected modes) and `fit/collect.py` (`[0]`). The client builds its adapters with `get_adapter(provider)` (`client.py:134`), the same adapter the function reads. `_initial_plan` returns the same plans as before for every branch (re-read). The other `logprobs` checks in `src` (`vlm/settings.py:496`, `profile/rules.py:186,242`) are generate-role and probe validations, not a second copy of the mode rule.
2. **ask_key unchanged.** `ask_key_of` still hashes `_plain(role)` with the configured mode (sweep row 8). Pins taken at 3eb4f45 pass: `test_the_stored_ask_keys_equal_the_ones_pinned_before_the_fix` (supported and unsupported), within the 93.
3. **Collection key change: safe.** A collection file never calibrates, whatever its key (`stage_calibration.py:84`, `self.collect` gives None), so rows keep `raw_p_present` and nothing is pooled. S7 maps a fitted file by the answer's own mode (`stage.py:688-690`). A collection file from 3eb4f45 keyed on `score_first_token` for an `unsupported` backend is now refused at S7 start: fail-closed with a message, and no such file exists in the data root (`vlm_collect_haiku.json` is v0, refused since c2fcdd2).
4. **Sweep and summary.** Rows 3 and 6-9 are re-read and correct. The reworded summary in `fit/vlm.py` ("S7 starts on this file when the role's backend answers in that mode (`vlm.backends.<n>.logprobs`)") matches the start check.

**Findings:** none at P0-P2.
- P3: on a `probe` backend the start check accepts a file holding only one of the two modes. If the stored probe record then says the other mode, every row is `CALIBRATION_MISSING` and goes to review. That is fail-safe and the docs say "either". A stricter check could read the stored probe record. Not blocking.

**not_run:** the full suite; a real-data S7 run; any GPU or paid call.

**Verdict: PASS.**

## AUTO PROGRESS [vlmkinds-c] 2026-11-16T13:06:15+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (.):
  - `## tvlmkinds`
  - `M configs/curation.dev.example.yaml`
  - `M configs/curation.dev.fitted.yaml`
  - `M configs/curation.example.yaml`
  - `M contracts/README.md`
  - `M contracts/schemas/profile.v0.schema.json`
  - `M docs/run-guide.md`
  - `M docs/stages/S7-vlm.md`
  - `M docs/stages/S8-policy.md`
  - `M src/curation/decision/inputs.py`
  - `M src/curation/decision/policy.py`
  - `M src/curation/decision/run.py`
  - `M src/curation/decision/settings.py`
  - `M src/curation/fit/artifacts.py`
  - `M src/curation/fit/cal_inputs.py`
  - `... 31 more lines`
- last changed files: `tasks/active/T-VLMKINDS.md`; `docs/stages/S8-policy.md`; `docs/run-guide.md`; `docs/stages/S7-vlm.md`; `contracts/README.md`; `.tmp/tvlmkinds/count_queue.py`; `.tmp/tvlmkinds/splice_cq.py`; `.tmp/tvlmkinds/cq_main.txt`; `.tmp/tvlmkinds/vk1.yaml`; `tests/vlm/test_s7s_probes.py`
- last assistant text: Writing the full state, results and next steps to the task file now (context nudge).

## Run phase 1 (T-VLMKINDS run; worker Sonnet 5.5; decisions 259, 264, 266; no code change)

**Plan (Step 0 approved by decision 266):**
1. Free S7 rerun on `data/t022b-cal` (profile `.tmp/vkrun/p1.yaml`, cap = the 1870 ledger objects already there, so nothing can be admitted): chunks get `ask_key`; prove 0 requests.
2. Three-scenario route in the same data root (the ledger cannot be copied: `vlm.budget_ledger` is a folder under `data_root`), sources one after another, probes 0.08/0.05, per-kind collection, `max_calls_per_cluster` 2; count the queue by ask_key against stored answers; new paid count must be <= 396.
3. `run_approval_gate.py check`, then the paid smoke: cap = existing ledger objects + 20, S7, STOP.
4. Report 5 answers with verdicts; clean `.tmp/vkrun/`; no commit.
5. Any code defect: stop and report.

**Finding before the run:** ledger objects for the Haiku model folder `26f6cf65acbd6086` = 1870 (stored answers: 1851 ok `structured_answer`, 6 failed, and 50 ok local `score_first_token` rows of another backend). The brief's "cap = answered + 20" read literally (1850 + 20 = 1870) would admit 0 requests, because the cap counts ledger objects (retries and failed attempts included). I use cap = ledger objects + 20 = 1890, which bounds both sent and answered at 20.

### Step 1: free S7 rerun (done, 0 requests)
- **Blocker found and resolved without code:** the first run stopped at S7 start with `CalibrationError: ... 'vlm_calibration.v0' has no request kind in its key (T-VLMKINDS)`: the stored `vlm_collect_haiku.json` is the old v0 file. Wrote a new v1 file next to it (the old one is untouched): `python -m curation.fit collect-artifact --profile .tmp/vkrun/p-collect.yaml --project-root . --run-id vkrun-collect --name vlm_collect_kinds.json` (3 keys). All later profiles name `vlm_collect_kinds.json`.
- **Command:** `python -m curation route --profile .tmp/vkrun/p1.yaml --project-root . --run-id vkrun-s1b` (CPU, `CUDA_VISIBLE_DEVICES=-1`, cap 1870 = the ledger objects already there). Output: `S7 vlm: done: 1862 queued, 0 request(s) sent`; exit 0 (log `runs/vlmkinds-run1/step1.out`).
- **Proof:** the client's counter says 0 sent; ledger files 1927 before and 1927 after (Haiku folder `26f6cf65acbd6086` 1870 before and after); stored answer rows 1907 before and after; the 94 live chunk files hold 1862 rows, every one with a non-empty `ask_key` (`.tmp/vkrun/chk1.py`; 265 chunk files exist on disk, the other 171 are older runs' files, not read).

### Step 2: three-scenario route and count (CPU, no request)
- **Method:** `vlm.budget_ledger` is a folder under `data_root`, so the ledger cannot be anywhere else without a copy; the three sources therefore run one after another in `data/t022b-cal` itself (profiles `.tmp/vkrun/p2-{a,b,c}.yaml`: one source each, `max_calls_per_cluster` 2, probes seed 1, 0.08 / 0.05, `top_candidate`, cap 1870 so nothing can be admitted). Per source: `.tmp/vkrun/s456.py` (S4 dedup, S5 flags, S6 router on CPU, through the stage runners) then `.tmp/vkrun/count_s7.py` (rebuilds the S7 queue with `build_queue`, the ask_key of each request with `ask_key_of`, looks it up in the answer store; labels with the fit's own `vlm_rows`). The original scripts of the pre-count were lost with the worktree, so these are rewrites; they reproduce the pre-count exactly per source.
- **Per source (queue / stored / new, new by kind):** sc-6333676d054a2b1b 1535 / 1332 / **203** (keyword 116, own 49, candidate 38); sc-a5b968921837a27d 1758 / 1527 / **231** (keyword 134, own 59, candidate 38); sc-9915e4ddefdfa4da 1540 / 1344 / **196** (keyword 110, own 62, candidate 24). Equals the pre-count (203 / 231 / 196).
- **NEW PAID COUNT = 396 (union of ask_keys; 630 before sharing). Equals the pre-count, under the 396 limit.** 15 of the 396 give no labelled row. Ledger after the full smoke below: 1890 of the 3000.
- **Labelled rows, pooled by (ask_key, kind), dev | test (all queue rows, stored and new):** own present 357 | 437, own absent 65 | 88, candidate present 46 | 60, candidate absent 342 | 404, keyword present 229 | 40, keyword absent 73 | 44. New requests only: own absent 64 | 87, keyword absent 73 | 44, keyword present 25 | 40, candidate present 4 | 2, candidate absent 13 | 20, own present 10 | 0.
- **Differences to the earlier pre-count tables (stated, not resolved):** the superseded and corrected tables above list own present 368 | 454 and candidate present 53 | 78 for (ii) (other counting script); mine are 357 | 437 and 46 | 60. Paid counts agree; the row tables do not. **Cross-kind keys:** 98 ask_keys are the same question under two kinds in different scenarios (own in one, candidate in another; label and split never disagree: 0 conflicts). `fit/pairs.py:634` `merge_runs` identifies by ask_key alone and keeps the first run's kind, so a fit that merges the three runs in the order a, b, c would count candidate present 22 | 27 (below `ground_truth.min_items_per_class` 30: the candidate kind would be refused) instead of 46 | 60; with this identity the kind counts depend on the run order. Not changed here (no code edit): a PM decision before the fit.
- **Another consequence for the fit (not tested):** S7 chunks are `vlm/0..N` states of one data root, so each source's run replaces the earlier source's chunk states (the answers stay in the store). The fit reads one `vlm_calls` run per data root; the three sources need `fit.vlm_runs` over separate data roots or a rebuild of chunks per source. PM to decide before phase 2.

### Step 3: paid smoke (20 requests, then stop)
- **Gate:** `run_approval_gate.py check --run vlmkinds-run1 --profile .tmp/vkrun/p3-smoke.yaml` printed `REFUSED: no approval manifest vlmkinds-run1.json: record it after the user approved the profile`: the missing-manifest case only (the known T-ROUTERV1 case); continued as the brief allows. No other refusal text.
- **Command:** `python -m curation route --profile .tmp/vkrun/p3-smoke.yaml --project-root . --run-id vkrun-smoke` (source sc-6333676d054a2b1b, concurrency 1, retries max 1, cap 1890 = 1870 + 20). Output: `S7 vlm: not_run: stopped: BUDGET_EXHAUSTED; 50 chunk(s) not run, 20 request(s) sent`; exit 4 (the budget stop the brief wants; log `runs/vlmkinds-run1/smoke.out`).
- **Counts:** answered 20 (status `ok`, scoring mode `structured_answer` for all), failed 0, retried 0 (attempts_sent 1 each, sum 20); Haiku ledger 1870 -> **1890** (all folders 1927 -> 1947: only the 20 new objects). The 20 were all `candidate` requests (the queue asks the candidates before the probe keywords, so the first 20 new ones are all candidates; no keyword or own request was answered in the smoke): 19 labelled gold-absent (construction negatives), 1 unlabelled.
- **Sample of 5 (raw = `raw_p_present`; gold label from the ground-truth key; target for a gold-absent candidate = raw close to 0):**

| # | kind | image | concept asked (keyword) | raw answer (p_a..p_d) -> raw p | mode | gold | verdict |
|---|---|---|---|---|---|---|---|
| 1 | candidate | `Cơm_Tấm/3b6a378aa4c416b86bb8.jpg` | Bánh chưng | 0.93, 0.03, 0.02, 0.02 -> 0.04 | structured_answer | absent | meets target |
| 2 | candidate | `Cơm_Tấm/ef3e4e6096ecda36a658.jpg` | Bún đậu mắm tôm | 0.72, 0.05, 0.15, 0.08 -> 0.23 | structured_answer | absent | partial (highest of the 20, still well below 0.5, a doubtful image) |
| 3 | candidate | `Mai_vàng/359e6416db6dfd10f52b.jpg` | Ấm tích | 0.97, 0.01, 0.01, 0.01 -> 0.02 | structured_answer | absent | meets target |
| 4 | candidate | `Sen/b4cff0c0b270259f6b0b.jpg` | Lăng Chủ tịch Hồ Chí Minh | 0.97, 0.01, 0.01, 0.01 -> 0.02 | structured_answer | absent | meets target |
| 5 | candidate | `Nhà_giàn_DK1_việt_nam_VnExpress/3dc630cc4ac55c8134e6.jpg` | Đồng phục Cảnh sát giao thông Việt Nam | 0.93, 0.03, 0.02, 0.02 -> 0.04 | structured_answer | unlabelled (not in the gold key's tags for this image) | meets target by the raw answer; no label to score |

  Raw p of all 20: 0.02 to 0.23 (median 0.05); none above 0.25; the verdicts are mine from the raw numbers and the labels, not from an image review (assumption: the labels are right).
- **Not answered / not tested:** own and keyword answers (none in the smoke), any positive (gold-present) request, the probes; the other 183 new requests of the source and the 193 of the other two (phase 2).

### Data written, scratch, processes
- Written to `data/t022b-cal`: 426 files, 0.005 GB (S4-S6 states and shards of the three sources, rewritten once each and for source a twice; S7 `vlm/0..` chunks and answer shard for the 20; the new `vlm_collect_kinds.json`; ledger objects). Earlier S4-S6 states of the 14-source route for those three sources were replaced (a later 14-source route recomputes them on CPU). Scratch `.tmp/vkrun/scratch` (0.058 GB, 1370 files, no links) deleted; `.tmp/vkrun/` keeps 1.2 MB of scripts, profiles and reports (cited above). `runs/vlmkinds-run1/` holds the logs. No GPU, no process left (every command ran in the foreground and ended), `.secrets/` not touched, no git write, no commit.

### Noticed, not done
(1) `merge_runs` kind order and the one-data-root chunk replacement above (PM decision before the fit). (2) The pre-count scripts were lost with the worktree; `.tmp/vkrun/count_s7.py` and `pool.py` are rewrites. (3) The brief's "cap = answered + 20" is the ledger object count + 20 (see Finding). (4) The 14-source `vlm_collect_haiku.json` is v0 and is refused by the new S7; `vlm_collect_kinds.json` replaces it for future runs. (5) Phase 2 order: the queue asks candidates first, so a smoke never shows own or keyword answers; consider a cap of 20 on the keyword probes' chunk if the PM wants to see them first.

### Handoff labels (run phase 1)
- **Current status:** steps 1-3 done; stopped at the 20-request cap (1890 ledger objects of 3000); uncommitted.
- **What was already done:** free S7 rerun with `ask_key` (0 requests), v1 collection file, three-source count (396 new, as the pre-count), 20 paid answers (all candidate, all `ok`).
- **What the next agent must do:** PM decides the `merge_runs` kind identity and how the three sources' chunks are kept for the fit; then phase 2 (the remaining 376 new requests, cap 1890 + 376 = 2266 objects; the pre-count says 2246 = 1850 + 396, the extra 20 are existing failed and retried ledger objects) on the same three profiles one after another, with the new count taken from the answer store after each source.
- **What must not be repeated:** do not set the cap to answered + N (it counts ledger objects); do not use the v0 collection file; do not pool rows by ask_key alone when reporting kind counts; do not re-run S4-S6 for the sources needlessly (it rewrites states).

## Run phase 2 (T-VLMKINDS run; worker Sonnet 5.5; decisions 259, 266; no code change)

**Plan (Step 0 approved by decision 266 and the PM's phase-1 read):**
1. Counts before: Haiku ledger objects 1890 (all folders 1947), answered rows from the store; cap = 1890 + 376 = 2266 (one fixed cap for the whole phase, so the three sources together cannot pass 376 new objects).
2. Per source in turn (a sc-6333676d054a2b1b, b sc-a5b968921837a27d, c sc-9915e4ddefdfa4da): S4-S6 on CPU (`.tmp/vkrun/s456.py`), `count_s7.py` for its queue, gate check, `route` with the cap; stop and check counts before the next source.
3. Free S7 rerun per source (cap = ledger objects then, so 0 can be admitted): prove 0 sent, ledger before = after.
4. Sample of 5 across kinds, final totals, clean scratch, no commit.

**Cap decision (PM decision pending user review):** the store holds **1871** ok Haiku answers before this phase (the brief says 1870), so 1871 + 376 = 2247 would pass the decision 259 ceiling of 2246 by one. I set the one fixed cap to 1890 + **375** = **2265** ledger objects (`.tmp/vkrun/p4-{a,b,c}.yaml`, concurrency 1, retries max 1). The consequence is one request of the 396 stays unanswered (see source c).

### Counts before (step 1)
Haiku ledger folder `26f6cf65acbd6086`: 1890 objects (all folders 1947); answers in the store: 1871 ok `structured_answer` (Haiku), 50 ok `score_first_token` (local backend), 6 failed.

### Sources in turn (steps 2-3; each: `.tmp/vkrun/s456.py` S4-S6 on CPU, `count_s7.py`, gate, `python -m curation route --profile .tmp/vkrun/p4-X.yaml ...`; logs `runs/vlmkinds-run1/p2-*.out`)
Gate: `run_approval_gate.py check --run vlmkinds-run1 --profile .tmp/vkrun/p4-{a,b,c}.yaml` printed only `REFUSED: no approval manifest vlmkinds-run1.json ...` each time (the known missing-manifest case); continued.

| Source | queue | stored at start | new at start | S7 line | answered | failed | retried | unanswered left | ledger after |
|---|---|---|---|---|---|---|---|---|---|
| a sc-6333676d054a2b1b | 1535 | 1352 | 183 (own 49, keyword 116, candidate 18) | `done: 1535 queued, 183 request(s) sent`, exit 0 | 183 | 0 | 0 | 0 | 2073 |
| b sc-a5b968921837a27d | 1758 | 1642 | 116 (own 58, keyword 48, candidate 10) | `done: 1758 queued, 116 request(s) sent`, exit 0 | 116 | 0 | 0 | 0 | 2189 |
| c sc-9915e4ddefdfa4da | 1540 | 1463 | 77 (own 53, keyword 18, candidate 6) | `not_run: stopped: BUDGET_EXHAUSTED; 0 chunk(s) not run, 76 request(s) sent`, exit 4 | 76 | 0 | 0 | **1** | 2265 |

183 + 116 + 77 = 376 = the pre-count's 396 minus the 20 of phase 1. Each count matched the stored answers of the earlier sources (shared questions paid once). The stop on source c is the cap working as set (one request over my 375).

### Free S7 rerun per source (step 4; `bash .tmp/vkrun/rerun.sh`, cap 2265 = ledger objects, so nothing can be admitted; logs `p2-free-route-*.out`)
| Source | S7 line | requests sent | Haiku ledger before / after |
|---|---|---|---|
| a | `done: 1535 queued, 0 request(s) sent` | 0 | 2265 / 2265 |
| b | `done: 1758 queued, 0 request(s) sent` | 0 | 2265 / 2265 |
| c | `not_run: stopped: BUDGET_EXHAUSTED; 0 chunk(s) not run, 0 request(s) sent` (the 1 unanswered request is refused by the cap; 0 sent) | 0 | 2265 / 2265 |

So issue B holds for a and b: a free rerun regenerates each source's `vlm_calls` chunks from the store. For c the rerun is complete only after its last request is answered (or the cap is raised by one).

### Answers of this phase by kind and gold label (`.tmp/vkrun/p2_report.py`; 375 of 376 new keys have a chunk row; raw = `raw_p_present`; "wrong side" = raw on the other side of 0.5 than the label)
| kind | gold | n | mean raw | median | min-max | wrong side |
|---|---|---|---|---|---|---|
| own | present | 10 | 0.966 | 0.965 | 0.96-0.98 | 0 |
| own | absent (`own_wrong_folder`, pessimistic) | 151 | 0.099 | 0.020 | 0.01-0.96 | 13 |
| candidate | present | 5 | 0.938 | 0.950 | 0.90-0.96 | 0 |
| candidate | absent (construction) | 14 | 0.434 | 0.200 | 0.02-0.95 | 6 |
| candidate | unlabelled | 14 | 0.657 | 0.850 | 0.10-0.955 | - |
| keyword | present | 64 | 0.960 | 0.960 | 0.92-1.00 | 0 |
| keyword (other-folder probe) | absent (construction) | 67 | 0.339 | 0.040 | 0.02-0.96 | 23 |
| keyword absent (`own_wrong_folder`) | 50 | 0.186 | 0.040 | 0.01-0.95 | 8 |

### Sample of 5 (kinds: own, candidate, probe; gold from the key; verdicts mine from raw numbers and labels, plus one image I opened)
| # | kind | image (under `data/t022b-cal/ground_truth/<scenario>/`) | asked | raw answer p_a..p_d -> raw p | mode | gold | verdict |
|---|---|---|---|---|---|---|---|
| 1 | own | sc-a5b968921837a27d `Bún_Đậu_Mắm_Tôm/db70d9b03d56e4501838.jpg` | Bún đậu mắm tôm | 0.02, 0.01, 0.07, 0.9 -> 0.97 | structured_answer | present (dev) | meets target |
| 2 | own | sc-6333676d054a2b1b `Luc_quan_Mùa_hè/996022960ac292161008.jpg` | Lục quân Việt Nam - Trang phục xuân, hè | 0.02, 0.02, 0.1, 0.86 -> 0.96 | structured_answer | absent (`own_wrong_folder`, pessimistic; test) | misses the label; the label is the pessimistic negative of the pre-count, so the answer may be right (image not opened) |
| 3 | candidate | sc-9915e4ddefdfa4da `Hầu_đồng/2923752a14a7eacbed73.jpg` | Áo bà ba | 0.72, 0.08, 0.12, 0.08 -> 0.20 | structured_answer | absent (construction, dev) | partial (right side of 0.5, but a median raw of 0.2 is high for a clear absent) |
| 4 | keyword probe | sc-a5b968921837a27d `Bản_đồ_Việt_Nam_process/bd75d94c35865c9c3534.jpg` | Biểu tượng Đảng Cộng sản Việt Nam | 0.93, 0.03, 0.02, 0.02 -> 0.04 | structured_answer | absent (construction, test) | meets target |
| 5 | keyword probe | sc-9915e4ddefdfa4da `Luc_quan_Mùa_hè/0e8ce9477d127c818959.jpg` | Sen | 0.02, 0.02, 0.8, 0.16 -> 0.96 | structured_answer | absent (construction, test) | misses the label, but I opened the image: it shows a woman holding lotus flowers, so the answer is right and the gold-absent label is wrong (a mis-sorted image in a uniform folder) |

Reading: present labels are answered high with no exception (79 of 79); the "wrong side" cases are all gold-absent (50 of 282), and the one I checked was a label error, so these counts are an upper bound for the false-accept rate (the construction negative assumes the key names every tag of the image, which a mixed crawl folder breaks). Not checked: the other 49 wrong-side items.

### Final totals (step 6)
- Haiku ledger objects **2265** (all folders 2322); phase 2 used 375 objects, 0 retries, 0 failed.
- Answered Haiku (ok) in the store **2246** (1871 + 375) = the decision 259 ceiling of 2246 reached by the store count; of the 3000 that leaves 754 answers (3000 - 2246) or 735 ledger objects (3000 - 2265).
- New paid requests of decision 266 so far: 20 + 375 = **395 of 396** (1 outstanding on source c, not asked because of the ceiling).

### Data written, scratch, processes
`data/t022b-cal`: 1858 files, 0.015 GB (S4-S6 states and shards rewritten per source, S7 chunks and answer shards, ledger objects). Scratch `.tmp/vkrun/scratch` (recreated by each stage run, no links) deleted; `.tmp/vkrun/` keeps 2 MB of scripts, profiles and reports; logs in `runs/vlmkinds-run1/`. No GPU, no process left running (all foreground), no `.secrets/` access, no git write, no commit.

### Noticed, not done
(1) The last request of source c is unasked; the PM may raise the cap by one if the ceiling basis (1870 vs 1871) allows it. (2) The data root now holds source c's S4-S6 and S7 chunk states (last run of the free reruns); the fit task regenerates each source with a free rerun as decided. (3) Label noise in construction negatives (item 5) is not fixed here. (4) The brief's 1870 answered differs from the store's 1871 ok Haiku rows (one row of unknown origin, not investigated).

### Handoff labels (run phase 2)
- **Current status:** phase 2 done; 395 of 396 collection requests answered, ledger 2265, store 2246 answered; free reruns prove 0 requests for a and b (c needs its last request); uncommitted.
- **What was already done:** three sources routed and paid in turn within the cap, free reruns, sample with an image check.
- **What the next agent must do:** the Issue A code fix (kind identity in `merge_runs`), then the per-kind fit with a free S7 rerun per source (and the PM's decision on the last request of c); decide how to handle construction-negative label noise before trusting false-accept rates.
- **What must not be repeated:** do not raise the cap beyond ledger objects + the decided count; do not rerun S4-S6 for a source unless its chunks are needed; do not treat the 1870 figure as the store's answered count.

## Fit run (worker Sonnet 5.5, run `vlmkinds-fit1`, 2026-11-16; full record `runs/vlmkinds-fit1/fit-run.md`, SHA-256 `7c1b597f5bb4976b6d9cdda3fb3b4b1ce0202d94fe1d6c4f51496f9c1a26b525`, Git-ignored; summary by the PM)

- **S7 reruns into named chunk sets (T-VLMFITID `vlm.stage.chunk_set` = scenario id):**
  - Source a: 0 requests (1535 stored answers reused).
  - Source b: 0 requests (1758 reused).
  - Source c: 1 request, the 396th of decision 266, answered ok, no retry.
  - Ledger 2265 -> 2266; **the store holds 2247 answered Haiku requests of 3000.**
  - The run gate printed only the known missing-manifest refusal.
- **Per-kind fit** (`fit.vlm_runs` = the three sets in one data root). `kept_as_another_kind` = 98 (a 0, b 58, c 40).

  | kind | rows dev / test (present, absent) | map | test ECE | cuts |
  |---|---|---|---|---|
  | own | 357, 65 / 437, 88 | isotonic, left out: test Brier 0.0193 vs raw 0.0189 | 0.024 (unadopted map) | not_run: no own entry; S7 would refuse the artifact |
  | candidate | 46, 342 / 60, 404 | Platt | 0.077 | present unconfirmed: test 26/27 = 0.963 (Wilson [0.817, 0.993]) < 0.99; absent not_run |
  | keyword | 229, 73 / 40, 44 | isotonic | 0.155 | unconfirmed: test 26/29 = 0.897 |

- **Defect found:** `fit/vlm.py` never applies `fit.calibration.ece_max` (0.05). Only `fit/router.py` and `fit/cv.py` read it. Fixed in T-VLMFIT2.
- **R-001 offline check:** an own-only map would put its absent cut at 0.05. It would demote 1 of 437 own present test rows, and 80 of 88 own absent test rows would fall at or below the cut.
- **Label noise:** the 9 wrong-side test negatives are own 5, candidate 1, keyword 3. 5 were opened:
  - 4 are construction-negative label errors: lotus images in `Sen` and `yem`, and army uniforms across the two `Luc_quan_*` folders.
  - 1 is a model error: a hủ tiếu bowl answered as "Phở bò".
  - So the false-accept rates (own 5/88, candidate 1/404, keyword 3/44) are upper bounds.
- **Evidence (data root `data/t022b-cal`):**
  - `vlm_fitted_kinds.json` SHA-256 `7a9b2ec8…ddbd41`.
  - Fit report and result hashes are in the full record.
  - `configs/` is untouched, and nothing is adopted.
- **Written:** 0.036 GB in total (0.0063 GB to the data root; the 0.029 GB scratch is deleted).

### Handoff labels (fit run)
- **Current status:** fit done; no cut adopted; 2247 of 3000 Haiku answered.
- **What was already done:** named-set reruns, the last paid request, the per-kind fit, an image check of 5 wrong-side negatives.
- **What the next agent must do:**
  - After T-VLMFIT2 (`ece_max` in the VLM fit; identity entry when a map does not beat raw) and T-VLMFITP3 merge, run a free refit.
  - Settle the construction-negative labels (user question pending) before trusting false-accept rates.
- **What must not be repeated:** the paid collection of decision 266 is complete (396 of 396); do not send more requests for this fit.
