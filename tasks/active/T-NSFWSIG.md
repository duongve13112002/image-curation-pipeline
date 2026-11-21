# T-NSFWSIG: the soft NSFW cut is fitted on `nsfw_level` (decisions 409, 412, 416; R-001, R-003, R-004, R-007, R-008, R-009)

## Task brief

- **Task name:** T-NSFWSIG. **Role:** implementer (code). **Model:** Sonnet 5.5, `claude-sonnet-5-5`. Effort: not set by the brief.
- **Current status:** attempt 2 and fix round 1 done: the benchmark `nudenet_suggestive` path is removed, the `soft.nsfw` rule revision is 3, docs and tests are updated (see `## Steps`, `## Fix round 1`). No value is adopted by PM decision (the server cut stays the sentinel until a measured prevalence exists). The refit and the fitted-profile write are out of scope until then. Review: `T-NSFWSIG.review-gemini.md` (FAIL, F1 and F2 closed in fix round 1, awaiting re-review of the delta).
- **Goal / done check / scope:** as in the brief (the soft suggestive cut fitted and applied on `nsfw_level`; CPU refit on the existing ground-truth tables with an evidence report; the value in `configs/curation.server.fitted.yaml`; the explicit two-model reject unchanged).
- **What was already done (by earlier tasks, verified in source):** T-NSFWFIT2 already built the `nsfw_level` cut: profile pair `filters.nsfw.safe_labels` + `filters.nsfw.safe_probability_max` (`profile/model.py:1034-1037`, rule `nsfw_safe_pair` `profile/rules.py:1432`), S5 reads it (`flags/settings.py:266-285`, `flags/filters.py:199-240`, promote-only, a cut-only `reject` is capped to `review`), the fit experiment `soft.nsfw_safe_probability` (`fit/soft_nsfw_sources.py:193`, only for a profile that carries the pair) and its 8-cell grid on the UnsafeBench tables (`runs/nsfwfit/report.md` section 8).
- **What must not be repeated:** a refit under the same run id after a code change without moving a hashed setting (shards resume); a cut on the argmax label or on `1 - p(neutral)` (T-NSFWFIT2).

## Hazard map: every reader and writer of the cut (`git grep nudenet_suggestive`, `nudenet_cuts`, `safe_probability_max`)

| Place | What it does with the signal / cut | Hazard of the change |
|---|---|---|
| `gpu_pass/settings.py:43,53` (`DETECTOR_SIGNALS`) | writes `nudenet_suggestive`, `nudenet_explicit` | none: S2 scoring is out of scope; NudeNet keeps running |
| `flags/filters.py:34` `NSFW_SIGNALS = ("nsfw_level",)`, `:189-260` | S5 reads only `nsfw_level`; `reject_requires_two_models` counts the signals of that tuple that have values | **finding:** S5 does not read any NudeNet row today, so the two-model explicit reject is a rule over a one-element tuple; nothing in S5/S8 reads `nudenet_cuts` (`reads.py:107` lists the key only so the config sweep accepts it). Not changed by this task. |
| `fit/soft_nsfw_sources.py:57` `SIGNAL`, `:167` `_nudenet`, `CUT_KEY` | benchmark fit of `nudenet_cuts.suggestive` on the weakest signal (AUC 0.65; flags 2 of 528 dev positives) | this is the constant decision 409 retires as the soft cut; it is also the only user of `SIGNAL` |
| `fit/soft.py:722-819` `fit_nsfw_nudenet` (silver path, signals `nudenet_suggestive` / `nudenet_explicit`) | teacher-label fit of both NudeNet cuts, evidence only ("S5 does not read these cuts") | decision 409 says "the NSFW soft fit"; whether the silver NudeNet suggestive cut is also dropped is **not stated** |
| `fit/soft_inputs.py:27,185` | `SCORE_SIGNALS`, `scorer_models` keep NudeNet apart from the teacher | stays (explicit cut, model-independence from the teacher) |
| `fit/held_pairs.py:8-138`, `profile/rules.py:1421` | `nudenet_cuts` order rule (suggestive <= explicit) | stays while the key stays |
| `profile/model.py:1031-1037`, `contracts/schemas/profile.v0.schema.json:1277-1287`, `reads.py:107-109` | both keys valid; the pair is optional, absent from the example profile on purpose (an active sentinel makes every dev `score` run `not_run` for NSFW) | a pair in the example or the server template changes every profile hash and the config-key-effect variant |
| `configs/curation.server.proposal.yaml:93` | `nudenet_cuts` sentinels, comment "needs a code change to read nsfw_level" | would carry the pair instead |
| `configs/curation.server.fitted.yaml` + loader `rules.py fitted_origin` | every `fitted.keys` binding is compared with `configs/curation.dev.fitted.yaml` **and** a fit record beside the evidence report | the pair must exist in the dev-fitted overlay with a record, or the server profile fails to load |
| `contracts/README.md:26`, `docs/stages/S5-soft-flags.md`, `docs/stages/G-ground-truth.md`, `docs/implementation-notes.md:571` | name the signals and the pair | docs once, at acceptance |

S23 reading: `nsfw_level` is the wire name of the S2 head (`gpu_pass.heads.nsfw_level`, contract `scores`), so it is protocol-bound; what is a *choice* is which signal drives the soft cut, and the profile already encodes that choice (pair present = `nsfw_level` cut on `safe_labels`; `nudenet_cuts` = evidence only). No new profile key is needed for the signal.

## Step 0

### 1. Unknowns and failure modes

- **Blocker A (data):** the refit needs the S0/S1/S2 tables of the benchmark run (`data/nsfwfit/`, 1.3 GB, "stays for reruns" per `tasks/active/T-NSFWFIT.md:126`). **It no longer exists**: not in the repository `data/`, not under `runs/` (`runs/nsfwfit/out*/` hold only `fit_evidence.md` and `fit_result.json`), not in any worktree. A refit without GPU inference or those tables is impossible; re-creating them is a decode + S2 GPU job on the dev machine of about 9 min (T-NSFWFIT: 6,207 images in 7.6 min), which this brief forbids.
- **Blocker B (product semantics):** the fitted cut is dominated by the assumed NSFW prevalence (T-NSFWFIT2 grid: 1.35e-4 to 0.12 across prevalence 0.01-0.30 and target 0.95-0.99; `unconfirmed` at 0.10 / 0.95), and decision 224 keeps the prevalence a sentinel until measured on a crawl sample. Writing one value into the server profile therefore needs the user's or PM's choice of prevalence and precision target; I must not pick it.
- Failure modes if built anyway: a pair in the server fitted profile without a matching dev-fitted overlay value and fit record fails to load (`fitted_origin`); an active sentinel in the example profile makes dev runs `not_run`; always running `soft.nsfw_safe_probability` adds a result to every fit report and changes report/shard hashes of profiles without the pair (T-NSFWFIT2 kept them byte-identical on purpose).

### 2. Questions (ranked)

1. **Data:** may a GPU job rebuild the benchmark tables (decode + S2 `nsfw_level` + NudeNet, about 9 min, dev machine, `gpu-live-run` procedure), or is there a backup of `data/nsfwfit/`? Proposed: rebuild, as a separate authorized job (it is not CPU-only).
2. **Cell:** which (prevalence, precision target) writes the server value? Proposed (R-001, recall first, smallest flag set, S5 only promotes): the grid cell the user's dev target 0.99 with the lowest measured prevalence, `1.351e-4` (flags 26/26 on test, recall 0.19), recorded as a *start value* with the prevalence stated as an assumption; or keep the sentinel until a crawl prevalence is measured.
3. **Silver NudeNet cut:** does decision 409 also retire the teacher-label `fit_nsfw_nudenet` suggestive cut (`soft.py:722`)? Proposed: keep it as evidence (explicit cut is needed), drop only the benchmark `SIGNAL` path.

### 3. Plan (after the answers)

1. `soft_nsfw_sources.py`: remove `SIGNAL`/`_nudenet` (benchmark), make `soft.nsfw_safe_probability` the NSFW benchmark cut experiment; for a profile without the pair return a `not_run` with the reason, never a silent absence; keep `Cut`/`_fit_cut`. Update `fit/run.py` consumers, `SOFT_NAMES`, report text.
2. Server templates: carry the pair (sentinel in `curation.server.proposal.yaml`; fitted value + `fitted.keys`/`records` in `curation.server.fitted.yaml` and the same value in `curation.dev.fitted.yaml`).
3. Refit (CPU, existing tables) with the chosen cell; evidence report under `evidence/nsfwfit/` with value, metric, data identity (`manifest-unsafebench.json` hash, split sizes, the prevalence assumption, R-008 classes).
4. Tests: fit reads `nsfw_level` (and no longer `nudenet_suggestive`); non-default override and refusal for the pair; explicit reject still needs both models (existing `tests/flags`); sweeps `tests/profile/*`, pin suites listed in the brief; 3-5 mutants; ruff, ruff format, mypy win32 + linux.
5. Docs: contracts, S5/G stage docs, `docs/implementation-notes.md`.

Finish line: the brief's done check. Not reachable until questions 1 and 2 are answered.

### PM answers (QA FEEDBACK, "PM decision pending user review")

1. No GPU rebuild of `data/nsfwfit/`: no value is adopted, so a refit would only repeat the T-NSFWFIT2 grid.
2. The server's NSFW safe-probability cut stays the sentinel `fit_from_gt` (R-004: a prevalence is a threshold guess; decision 224 for the other soft fits, decision 376 measures the prevalence at Gate 3). **Decision 412 applies once a measured prevalence exists** (refit on `nsfw_level`, then write the value into `configs/curation.server.fitted.yaml` with its evidence report). Nothing is written into the fitted profile now; the refit, the evidence report and the fitted-profile write are out of this attempt.
3. The silver NudeNet suggestive fit (`soft.py` `fit_nsfw_nudenet`) stays as evidence; only the benchmark `SIGNAL = "nudenet_suggestive"` driver is removed, so the NSFW benchmark fit reads `nsfw_level` only.
4. S5 reads only `nsfw_level`, so with `reject_requires_two_models: true` an explicit reject is capped to `review`: documented truthfully and pinned by a test (no model change, S44).

Revised plan: (a) `fit/soft_nsfw_sources.py`: drop `SIGNAL`, `_nudenet`, `CUT_KEY`, `NUDENET`; the cut experiment `soft.nsfw_safe_probability` always runs for the benchmark class, `not_run` with a reason when the profile has no pair; (b) tests of that module; (c) server proposal: the pair as sentinel with the reason; (d) docs and contracts: the one-model state and the sentinel; (e) a cap test if none exists.

## Configuration impact (planned, nothing edited yet)

| Value | Source of truth | Change |
|---|---|---|
| `filters.nsfw.safe_labels`, `filters.nsfw.safe_probability_max` | profile (validated, `fit_from_gt` sentinel allowed) | become the server template pair; fitted value only from the refit |
| the `nsfw_level` signal name | `gpu_pass.heads.nsfw_level` + contract `scores`: protocol-bound | unchanged; the `nudenet_suggestive` benchmark `SIGNAL` constant is removed |
| `filters.nsfw.nudenet_cuts.*` | profile | unchanged (evidence-only keys, the explicit cut) |
| prevalence / precision target | `fit.label_sources.assumed_prevalence.nsfw`, `fit.precision_min.nsfw_suggestive` | unchanged keys; the chosen values are the open question 2 |

Literal classes in the changed path: `nsfw_level`, experiment names, `(0, 1]` range: protocol-bound; the reject-to-review cap: safety-bound; `SIGNAL = "nudenet_suggestive"`: to be removed (would be `defect` as a soft-cut driver).

## Steps (attempt 2, after the PM answers)

- Code: `soft_nsfw_sources.py` lost `SIGNAL`, `_nudenet`, `NUDENET`, `CUT_KEY` and the `tail` plumbing; `soft.nsfw_safe_probability` is always the second benchmark experiment, `not_run` naming `safe_labels` / `safe_probability_max` when the profile has no pair.
- Tests: `test_fit_nsfw_benchmark.py` rewritten without the NudeNet cut tests (settings, level map, disabled/missing, run kept); `test_fit_nsfw_safe_probability.py` gained `test_the_fit_reads_nsfw_level_and_never_the_nudenet_signal` and `test_a_profile_without_the_pair_gets_a_not_run_that_names_the_keys`; `test_s5_filters.py` gained the one-model cap pin (NudeNet rows present, explicit reject still `review`).
- Docs: `G-ground-truth.md`, `S5-soft-flags.md` (one-model state, sentinel, decision 412 trigger), `S2-gpu-pass.md`, `contracts/README.md`, `implementation-notes.md`, `configs/curation.server.proposal.yaml` comment, `evidence/final-config/proposal.md` row 11. Not written: `configs/curation.server.fitted.yaml`, any fitted value (PM answer 2); run guide: no soft-fit list there, the sentence lives in S5 and the proposal comment.
- Checks: 273 + 2344 passed (tests/fit, tests/flags, s8 settings and s5 store, profile sweeps); ruff check/format clean; mypy win32 and linux clean on the 4 changed py files.

## Fix round 1 (review `T-NSFWSIG.review-gemini.md`, FAIL: F1 P2, F2 P3)

Step 0 (fix round of an approved plan): unknowns: other `RULE_REVISIONS` keys reached by the changed code; whether a revision bump breaks a digest-pin test. Plan: audit, bump, add the recompute test, update the status text, rerun the test sets.

- **Root cause (S31):** the change altered an experiment's evidence (the experiment set of `soft.nsfw`) without advancing its rule revision, the identity the resume check keys on (`run.py` `_experiment`, stage hash = format, name, revision, settings view). The attempt-2 note even recorded the stale resume as "refit under a new run id" instead of fixing the identity.
- **Audit of every revision key the changed paths reach:** `soft.nsfw` (changed: `soft_nsfw_sources.fit_nsfw_benchmark`, the only code behind the benchmark `nsfw` job) advanced **2 to 3**. The silver `nsfw` job (`fit_nsfw_level_map`, `fit_nsfw_nudenet` in `soft.py`) shares the key and is unchanged, but its shard recomputes once as well: accepted, one key per experiment family. `soft.blur`, `soft.compression`, `soft.watermark` (`soft_sources.py`, untouched), `dedup`, `router`, `technical`, `health`, `external`, `vlm`: not reached, unchanged.
- **F1:** `fit/run.py` `RULE_REVISIONS["soft.nsfw"] = 3` with the history comment; test `test_a_shard_committed_under_the_old_nsfw_revision_is_recomputed_not_resumed` (`tests/fit/test_fit_nsfw_benchmark.py`): a shard written under revision 2 holding a stale `soft.nsfw_nudenet` result is recomputed (not in `resumed`, result names are the level map and the safe probability), then resumes under revision 3; it fails on `281404b` (revision stays 2, the stale shard resumes).
- The attempt-2 sentence in `docs/implementation-notes.md` ("a run directory written before this change resumes its old shard ... refit under a new run id") is now false: replaced (scope: that one sentence, a truth fix of the same task's text).
- **F2:** `Current status` and `## Handoff` rewritten.
- Pins: `RULE_REVISIONS["soft.nsfw"]` 2 to 3 is the only identity change; it moves the `soft.nsfw` stage hash by design.

## Configuration audit (attempt 2)

| Value | Config path | Validation | Example/profile | Override + refusal tests | Class |
|---|---|---|---|---|---|
| soft suggestive cut (pair) | `filters.nsfw.safe_labels`, `filters.nsfw.safe_probability_max` | profile model + rule `nsfw_safe_pair` (T-NSFWFIT2, unchanged) | commented in the example; sentinel on the server (not set, PM answer 2) | existing `test_nsfw_safe_pair_profile.py`; new: pair-less fit `not_run` test | configurable |
| signal the cut reads | the S2 head name `nsfw_level` (`gpu_pass.heads.nsfw_level`) | contract `scores` | n/a | new: fit reads `nsfw_level`, ignores `nudenet_suggestive` | protocol-bound |
| removed `SIGNAL = "nudenet_suggestive"` | none | none | none | the same new test | defect, removed |
| explicit-reject cap | `filters.nsfw.reject_requires_two_models` (unchanged) | existing | existing | existing + new one-model pin | safety-bound |

## Hash and pin effects

None: no setting, digest or schema changed (`SoftSettings.view`, `image_digest`, profile model untouched); the digest-pin suites pass.

- Step 0 research (about 25 tool calls): hazard map above; blockers A and B found; no code edited. PM decision pending user review: stop here (conservative, reversible), ask questions 1-3.

## Handoff

- **Current status:** implemented and fixed after review (attempt 2 + fix round 1); waiting for the delta re-review and the PM's commit. Not blocked.
- **What was already done:** hazard map; the PM answers (no GPU rebuild, sentinel kept, silver NudeNet fit kept, one-model state documented and pinned); the benchmark `nudenet_suggestive` path removed; `RULE_REVISIONS["soft.nsfw"]` 2 to 3 with a recompute test; docs, contracts, proposal comment.
- **What the next agent must do:** re-review the delta of fix round 1 (`fit/run.py` revision, the new resume test, this file). Later, when a measured NSFW prevalence exists (decision 376): refit on `nsfw_level` (needs a new S2 run, `data/nsfwfit/` is gone), write the evidence report, then the fitted value per decision 412.
- **What must not be repeated:** re-searching for `data/nsfwfit/` (searched `data/`, `runs/`, `.tmp/`, all worktrees, depth 6); picking a prevalence cell without the PM; changing an experiment's evidence without advancing its `RULE_REVISIONS` entry.
- **Noticed, not done:** S5 reads no NudeNet row, so `reject_requires_two_models` is a rule over one signal today (the "two-model explicit reject" has no second model in S5); `tasks/active/T-NSFWFIT.md:126` still says `data/nsfwfit/` stays.
