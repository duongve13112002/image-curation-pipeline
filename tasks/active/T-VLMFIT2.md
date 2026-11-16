# Agent Task and Configuration Audit Template

## Brief header

- **Goal:** one result, finished in one run; a redo loop is the failure.
- **Done check:** a runnable command or checkable item (a passing test, a rendered file, a size, hash or command output), never vague; the worker stops when it passes.
- **Scope:** the files the task may change; one owner per file.
- **Out of scope:** what the worker must not do (side refactors, audits, other stages, optional checks); found issues go under `Noticed, not done`.
- **Output:** the report format and a size cap (for example "report under 15 lines; details in the task file").
- **Step budget:** about how many tool calls the task should take; past it, stop and report (split larger work into phases).
- **Run limit:** time, plus what is not allowed (GPU, network, paid calls).
- **Trivial:** `yes` only for a wording or configuration-value edit; it skips Step 0.

## Step 0 (before any edit)

Unless the header says `Trivial: yes`, write into the task file first:

1. **Unknowns and failure modes:** how this could fail (tools, data, formats, edge cases, rule conflicts, hooks or CI reading the files).
2. **Questions:** at most 5, ranked by impact, each with a proposed answer.
3. **Plan:** what exists, what is missing, the steps, and finish checks mapped to the done check.

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: [PM_POLICY](../../.agents/policy/PM_POLICY.md) section 4). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

After approval, build one step at a time inside scope, with a two-line summary per step under `## Steps` in the task file. Deliver the output, the plan, the check results and `not_run` (what was not done, with the reason).

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:**
- **Responsible role:**
- **Task difficulty and assigned model:** (host, model and `.claude/agents/*.md` definition on Claude Code)
- **Reasoning effort and reason:**
- **Preloaded skills:**
- **Current status:**
- **What was already done:**
- **Expected output:** (goal, done check and scope: brief header)
- **Constraints and security cautions:**
- **What must not be repeated:**
- **Ignored evidence paths:** (required for review and audit briefs) local, Git-ignored files the verdict depends on, such as `configs/**/*.local.yaml`, `runs/` reports and `.tmp/` evidence; write `None` with a reason.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

Name every affected model/provider/path/device/resource/concurrency/inference/timeout/lifecycle setting and its schema plus profile source. Write `None` only with a concrete reason.

## T-VLMFIT2 brief and Step 0 (filled 2026-11-16, before any edit)

- **Task:** T-VLMFIT2, kind code, R-006, R-004, R-001, R-007 (decisions 259, 264, 266). Role: dev. Model: Sonnet 5.5. Skills: config-audit.
- **Goal:** (1) the VLM fit applies `fit.calibration.ece_max` to every kind; (2) a kind whose map loses to raw gets an identity entry when raw passes the same bound.
- **Done check:** Step 0 approved; both changes built, each with a test that fails on the old code; 3-10 mutants killed or explained; class-sweep and audit tables; pre-mortem; four labels. Test sets, ruff and mypy as in the brief.
- **Scope:** `src/curation/fit/vlm.py`, `contracts/schemas/vlm_calibration.v1.schema.json` (comment only), `docs/rules/VLM_VERIFIER_RULES.md`, `docs/stages/S7-vlm.md`, `docs/implementation-notes.md`, tests under `tests/fit/` and `tests/vlm/`. **Out of scope:** `fit/pairs.py`, `fit/cal_inputs.py`, `vlm/stage.py` (set marker), `decision/inputs.py` (T-VLMFITP3). No GPU, provider call or paid request; no commit.
- **Research required before code:** none external. Internal reading done: `fit/vlm.py`, `fit/router.py:197-234`, `fit/cv.py:272`, `fit/calibration.py:262-338` (`reliability`, `ece_confirms`), `vlm/stage_calibration.py`, `vlm/stage.py:690,758-773`, `fit/artifacts.py:151-166`, the fit run record. Settled points checked: decisions 259, 264, 266 (named in the brief).

### Step 0

**Finding that shapes the design (source-verified):** the collection artifact already writes the identity as an `isotonic` entry with `x=[0,1]`, `y=[0,1]` (`fit/artifacts.py:166`); `np.interp(raw,[0,1],[0,1])` returns raw, and the reader accepts it (`stage_calibration.py:154-172`). It is told apart from a fitted file only by `identity.fit_id` (`collect-identity`, `Calibration.collect`), which a fit never writes.

**Unknowns and failure modes**
1. **The raw ECE of own is not measured.** The run record gives the ECE of the *unadopted isotonic map* (0.0239), not of raw p (raw Brier 0.0189, but raw answers sit at 0.95 for most rows). If raw own ECE is above 0.05, change 2 correctly gives no entry and S7 still refuses `own`: the fix would not unblock the run. I will measure it first, offline and free (the fit's own loader on the stored answers, scratch script under `.tmp/f2/`), before building, and report it.
2. Statistic drift: the router head applies `ece_confirms(reliability(test), s.ece_max, s.confirm)` (`router.py:221-232`), so the `fit.confirm` rule (`point_estimate` vs interval upper end) matters; I reuse both calls unchanged.
3. Identity ECE needs `reliability()` on raw: raw in [0,1] by construction (`stage.py:678-684`); `CalibrationRefused` on degenerate input is already caught and gives no entry.
4. The three kinds with `calibration_kinds` sharing one group: the group's key is one fit, ECE is then over the pooled rows (as the Brier confirm is today); stated, not changed.
5. Overlap with T-VLMFITP3: none in files; `vlm/stage.py:767-773` (the S7 refusal text) is near their set-marker edit, see question 3.

**Questions (ranked), each with the answer I implement unless told otherwise**
1. **Method name (PM choice 3).** Proposed: **no new method name, no schema bump.** The identity entry is an `isotonic` entry `x=[0,1]`, `y=[0,1]` (the collect artifact's form, readable by every existing reader, no old file changes). It is named `identity` in the fit's table row, numbers and reason (`method: identity`). A new name would force a `v2` bump and a retired-v1 refusal that breaks every artifact on disk, for no behavioural gain. The artifact itself stays self-describing through x/y. If you want the name in the file, say so: it is a `v2` with a dual reader.
2. **Which maps fall back to identity.** Brief: when the map does not beat raw. Proposed generalisation: the candidates in order are (a) the fitted map, needing Brier <= raw **and** ECE within `ece_max`; (b) identity, needing ECE within `ece_max`; neither gives no entry. So a map over the bound that still beats raw on Brier (candidate, keyword: raw ECE is surely worse there, but not measured) also tries identity under the one rule, instead of a second rule.
3. **S7 refusal reason.** The artifact has no member for a reason (`additionalProperties: false`), so S7 cannot name one. Proposed: the reason goes into the fit result (`kinds_without_entry` now carries the table reason, the evidence table keeps it) and S7's message (`stage.py:767-773`, text only) gets one clause "the fit's `vlm_calibration_keys` table gives the reason". If you prefer zero edits in `stage.py` while T-VLMFITP3 runs, I drop that clause (one-line follow-up).
4. A kind with an identity entry whose own cuts fail the confirm stays at its sentinel (R-004); nothing is adopted automatically. Unchanged.
5. The two tests of the old code: each new test asserts a fact the old code contradicts (map over bound is in the artifact; map-loses-to-raw kind is absent).

**Plan** (one step in progress; two task-file lines per step)
1. Measure raw ECE per kind on the stored answers (offline, scratch); report the three numbers.
2. `fit/vlm.py` `_fit_key`: raw reliability next to the map's; choose map, else identity, else none, by the router's `ece_confirms` call; `KeyFit.method` carries `identity`; row `reason` says which candidate lost and why; `left_out` and the summary text follow `fit is None`; `blocked` carries the table reason.
3. Tests (tiny labelled fixtures in `tests/fit/`, one S7 read test in `tests/vlm/`): map over `ece_max` refused; identity chosen when map loses to raw and raw passes; no entry when raw also fails; S7 starts on and calibrates through an identity entry; a v1 file with platt/isotonic entries reads unchanged; `ece_max` override flips the choice; `confirm` rule flips it.
4. Docs: VLM_VERIFIER_RULES (calibration rule), S7 doc, implementation notes entry. 5. Mutants (3-10) on a scratch copy, full sets, ruff, ruff format, mypy.

**Class sweep (every VLM calibration decision and every artifact reader)**
| Where (file:line) | What it decides / reads | Learns identity | Learns ECE refusal |
|---|---|---|---|
| `fit/vlm.py:134-144` | map choice (CV Brier, Platt or isotonic) | yes: gets the identity fallback | no (the map is judged after) |
| `fit/vlm.py:145-170` | test p, reliability, ECE reported only | yes: raw reliability added | **yes: the missing check** |
| `fit/vlm.py:179-184` | confirm vs raw (Brier), drops the kind | **yes: the cause of the S7 refusal** | joins with it |
| `fit/vlm.py:123-132` | `small_reason` class floors | no (same for both) | no |
| `fit/vlm.py:93-97` | `KeyFit.entry` | yes: identity serialises as isotonic [0,1] | no |
| `fit/vlm.py:255-264` | no key fitted: `not_run` text | message only | message only |
| `fit/vlm.py:270` | `left_out` = status != "fitted" | yes (identity is an entry) | yes (new refusal text) |
| `fit/vlm.py:272-276` | `blocked` kinds (via `_kind_fit`, :195-211) | no logic; add reason text | add reason text |
| `fit/vlm.py:281-283` | summary "none worse than the raw probability" | text | text |
| `fit/vlm.py:337-355` `_keyword`, `:358-415` `_limits` | cuts per kind through `fit.apply` on the kind's rows | works unchanged (identity is a `KeyFit`); `unconfirmed` stays | an over-bound kind has no entry, so `not_run` with the reason |
| `fit/cal_cuts.py` `precision_cut`/`recall_cut` | cuts on the calibrated scale | no change | no change |
| `vlm/stage_calibration.py:91-173` | parse, `has`, `calibrate` | no change (isotonic [0,1] already valid) | n/a |
| `vlm/stage.py:690-695` | per-row `calibrate`; no entry gives `CALIBRATION_MISSING` | no change | n/a |
| `vlm/stage.py:758-773` | start refusal per kind | no change; one clause in the text (Q3) | n/a |
| `vlm/stage.py:410-429` | stage hash covers the artifact sha | no change | n/a |
| `fit/artifacts.py:115,151-166`; `fit/collect.py:63` | write-back read and collection identity file | no change; the collect file stays told apart by `fit_id` | n/a |
| `fit/router.py:232`, `fit/cv.py:272` | the ECE rule I reuse | reference | reference |
| S8 (`decision/`) | reads `vlm_calls` p, not the artifact (grep of `src/`: no reader of the artifact outside `vlm/` and `fit/`) | no change | n/a |
| `fit/evidence.py` | renders tables generically (status, reason, ECE columns) | none | none |

**Pre-mortem (fails if...)**
- raw own ECE is above 0.05: own stays without an entry (correct refusal, but the PM's premise fails). Mitigation: measured first (plan 1).
- identity chosen on a thin test split (keyword present 40): the bootstrap interval is wide; under `ci_lower` it refuses more, under `point_estimate` it can pass by luck. The rule is the profile's `fit.confirm`, same as the router; the thin margin is reported in the row.
- an identity entry with `y=x` hides a drifted raw scale across models: the key binds mode, model, prompt and image size, so a model change misses the key (S7 refuses), never inherits it.
- a later fit run swaps the entry from a map to identity (the same data, a config change): the artifact sha changes, so the S7 stage hash changes and stored chunks are re-viewed, as for any refit.

**Configuration impact:** no new setting. `fit.calibration.ece_max` (`cal_settings.py:44,149`, validated fraction, example `configs/curation.example.yaml`) and `fit.confirm` become effective for the VLM fit; no model, device, path, timeout or lifecycle value changes. Literals retained in the changed path: `identity` method label and `[0,1]` knots (protocol-bound, the collect artifact's form); `EPS` (existing, configurable-none, numeric tolerance).

**Configuration audit** (filled at handoff; rows planned): `fit.calibration.ece_max` | non-default override test (a stricter and a looser bound flip the kind between entry and none) and refusal test (existing validation tests; add one for a non-fraction); `fit.confirm` | override test (point_estimate vs ci_lower flips identity) | existing refusal.

## Steps

- **Step 1 (raw ECE, free, offline; `.tmp/f2/raw_ece.py`, the fit's loader and `reliability` call on the stored answers of run `vlmkinds-fit1`, test split; `ece_max` 0.05, `confirm` point_estimate, 10 bins):**

| kind | test n | raw ECE [95% interval] | within `ece_max` | raw Brier |
|---|---|---|---|---|
| own | 525 | **0.0345** [0.0239, 0.0446] | **yes** (also by the interval rule) | 0.0189 |
| candidate | 464 | 0.3424 [0.3020, 0.3832] | no | 0.2994 |
| keyword | 84 | 0.1686 [0.0937, 0.2491] | no | 0.1612 |

  Live reading (no refit run): `own` gets an **identity entry** (its map lost to raw on Brier, raw passes). `candidate` (map ECE 0.0772, raw 0.3424) and `keyword` (map 0.1554, raw 0.1686) get **no entry**, so S7 still refuses the artifact for those two kinds; the refusal is now by the bound, with the reason in the fit result. Next: build `fit/vlm.py`.

## Completion report

- **Work completed:** (1) `fit/vlm.py` `_fit_key` applies `fit.calibration.ece_max` by the router head's `ece_confirms(reliability(test), ece_max, confirm)`; (2) a key whose map does not qualify (Brier worse than raw, or ECE over the bound, or no map) takes the identity (isotonic x = y = [0, 1], labelled `identity`) when raw passes the same bound, else no entry; `kinds_without_entry` and the table carry the reason; the cuts of an identity kind are fitted on the raw scale through the unchanged `precision_cut`/`recall_cut`. Docs: VLM_VERIFIER_RULES rule 6, S7 stage doc (fitted-calibration bullet), implementation-notes `T-VLMFIT2`.
- **Result and evidence:** new tests `tests/fit/test_vlmfit2_identity.py` (7 behaviour tests and 6 refusal parameters) and one in `tests/vlm/test_s7s_calibration_and_prompts.py`; the 7 behaviour tests of the new fit file fail on HEAD's `fit/vlm.py` (with the `IDENTITY` name added so the import works): 7 failed. Mutants: 11 run on a scratch copy of `src` (3.5 MB), 11 killed (list below). Test results, ruff and mypy: see "Checks".
- **Important changes and reasons:** the identity is the existing collection-file form, so no schema bump and no reader change (PM answer 1); one ECE rule (answer 2); the reason lives in the fit result (answer 3: `vlm/stage.py` untouched). `test_noise_other_pins` re-pinned for `fit_evidence.md` and `fit_result.json` (summary text only; every table and curve hash identical).
- **Problems, risks and remaining work:** live reading (no refit run): own gets an identity entry (raw ECE 0.0345); candidate and keyword get none (map 0.0772 / 0.1554, raw 0.3424 / 0.1686 against 0.05), so S7 still refuses the artifact for those kinds until a better map or a looser, user-approved `ece_max`. The PM runs the refit. `ece_max` 0.05 is still a design value (R-004).

**Checks** (project `.venv`, `PYTHONPATH` = worktree `src`, `test_slot.py`, `-n 2`, basetemp `.tmp/f2/bt`, CPU):
- `pytest tests/fit tests/vlm tests/decision tests/profile` + the 22 files from `rg -l "configs/" tests`: **4247 passed, 8 skipped** in 1054 s (run before the last cosmetic edits: ruff format, one removed `type: ignore`, the `ece_max` refusal test).
- After those edits: the three touched test files (`test_vlmfit2_identity.py`, `test_s7s_calibration_and_prompts.py`, `test_noise_other_pins.py`): 55 passed.
- `ruff check`: All checks passed! `python -m mypy` (bare, 539 files): Success: no issues found. `ruff format --check`: "1 file would be reformatted, 1132 files already formatted"; the one file is `docs/dependencies-and-environments.md`, unmodified by this task (pre-existing).
- `test_config_key_effect` and the digest pins are inside `tests/profile` and `tests/fit` (passed). `test_evidence_hash_scopes` and `test_json_depth` exist only as names in `tools/agent-workflow/` (`brief_lint.py`), not as tests of this repository's `src`: `not_run` (no such test file under `tests/`). `tests/router` (imports `vlm_calibration` in `test_s6_schemas.py`) is covered by the configs sweep only where it names `configs/`; not run as a directory: `not_run`.
- Not run: GPU, provider, live refit (PM), apply `--execute`.

**Mutants** (scratch copy, `.tmp/f2/mutants.py`; sets: the new fit tests, `test_fit_cal_fits.py`, `test_fit_vlm_kind_identity.py`):
| # | mutant | result |
|---|---|---|
| M0 | HEAD's `fit/vlm.py` + the `IDENTITY` name | killed (7 failed) |
| M1 | map ECE check removed | killed (4) |
| M2 | Brier confirm dropped | killed (1) |
| M3 | identity without the raw ECE check | killed (5) |
| M4 | map bound x100 | killed (4) |
| M5 | identity map y != x | killed (2) |
| M6 | raw check ignores `fit.confirm` | killed (1) |
| M7 | reasons of other groups | killed (1) |
| M8 | Brier comparison flipped | killed (3) |
| M9 | refused raw gets another status | killed (2) |
| M10 | identity row status | killed (2) |

**Class sweep, marked** (line numbers in the changed `fit/vlm.py`; run `rg -n` to refresh)
| Site | Result |
|---|---|
| `_fit_key` map choice (`choose_method`) | changed: a refused choice no longer ends the key; identity can still apply |
| `_fit_key` test p, reliability, ECE | changed: `ece_confirms` on the map and on raw, router's call |
| `_fit_key` confirm vs raw (Brier) | changed: loses to identity, not to "no entry" |
| `_fit_key` `small_reason` floors | unchanged (first, for both) |
| `KeyFit.entry` | unchanged (identity serialises as isotonic [0, 1] by its map type) |
| `fit_vlm` no fit at all (`not_run`) | unchanged (the reasons now include the ECE text) |
| `fit_vlm` `left_out` (status != fitted) | unchanged (identity rows are status `fitted`, `method: identity`) |
| `fit_vlm` `blocked` (`_kind_fit`) | changed: `_group_reasons` appends the fit's reason |
| `fit_vlm` summary text | changed: states `ece_max` and the identity keys |
| `_keyword`, `_limits` (cuts) | unchanged (an identity `KeyFit` is applied like any); tested for own |
| `vlm/stage_calibration.py` parse, `has`, `calibrate` | unchanged; tested with the fit's entry |
| `vlm/stage.py` per-row calibrate, start refusal, stage hash | unchanged (out of scope: T-VLMFITP3) |
| `fit/artifacts.py` collection file, write-back read; `fit/collect.py` | unchanged |
| S8 (`decision/`), `fit/evidence.py` | unchanged (no reader of the artifact; tables render generically; new row columns `raw_test_ece*` only on rows that reached the raw check) |

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| The router's ECE rule | `src/curation/fit/router.py:221-232`, `fit/calibration.py:334-338` (worktree of 1a6bfdc) | raw | `ece_confirms(reliability(test, bins, resamples, seed, interval, confidence), ece_max, confirm)` | source-verified |
| Identity entry form | `fit/artifacts.py:151-166`, `vlm/stage_calibration.py:154-172` | raw | isotonic x = y = [0, 1] is accepted and returns raw (`np.interp`) | source-verified |
| Raw own ECE on the live data | `.tmp/f2/raw_ece.py` on run `vlmkinds-fit1` answers | experiment | 0.0345 [0.0239, 0.0446] against 0.05 | experiment |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| VLM map ECE bound (was ignored) | `fit.calibration.ece_max` (`cal_settings.py:44,149`) | number in (0, 1], required | `configs/curation.example.yaml:663` (`design_required`), test double 0.2 | override: `test_a_map_over_ece_max_is_refused_and_a_looser_bound_accepts_the_same_rows` (bound/2 refuses, default accepts); refusal: `test_the_ece_bound_is_a_validated_fraction_and_a_missing_one_is_refused` (0, -0.1, 1.5, "0.05", None, True) | Configurable |
| Identity needs raw within the same bound | same | same | same | override/refusal: `test_no_entry_when_the_raw_probability_also_fails_the_bound...`, `test_a_map_that_loses_to_raw_gives_way_to_the_identity...` | Configurable |
| Rule of the confirm (point estimate or interval) | `fit.confirm` (existing) | enum, existing validation | example `point_estimate` | override: `test_the_confirm_rule_decides_the_identity_like_the_router_head`; refusal: existing `cal_settings` tests (unchanged) | Configurable |
| `IDENTITY` label, `IDENTITY_MAP` knots [0, 1] | none (format) | the reader's isotonic check | the collection file writes the same | `test_s7s_the_fits_identity_entry_is_an_ordinary_isotonic_entry...` (reads, wrong-form refusals exist in `test_s7s_a_malformed_calibration_is_refused`) | protocol-bound |
| `EPS` Brier tolerance (existing, unchanged line) | none | numeric tolerance | n/a | existing | safety-bound (numeric) |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:** built and tested in the worktree (not committed); the live refit is not run.
- **What was already done:** raw own ECE measured (0.0345); `fit/vlm.py` rule built; 14 new test items; 11 mutants killed; docs (rule 6, S7 doc, implementation notes); pin re-pinned (summary text only).
- **What the next agent must do:** the PM reviews, commits and runs the refit on the stored answers (`vlmkinds-fit1` inputs, free): own should take the identity entry; candidate and keyword will have none, so S7 still refuses until they pass `ece_max` (a better map, or a user decision on the bound; R-004, never typed by an agent). Optional follow-up: the S7 refusal clause pointing at the fit table, after T-VLMFITP3 merges.
- **What must not be repeated:** the raw own ECE measurement; a second ECE rule or a typed bound; a schema bump for the identity.

### Pre-mortem
- A thin test split (keyword present 40) lets `point_estimate` pass an identity by luck: the interval is recorded in the row (`raw_test_ece_lower/upper`); the strict `ci_lower` rule refuses it (tested).
- Own's identity inherits the raw 0.95 clustering: the cuts are then fitted on the raw scale and stay `unconfirmed` or sentinel unless the test confirms; nothing is adopted by this change.
- The key binds mode, model, prompt and image size, so a model or prompt change misses the identity entry (S7 refuses), never inherits it.
- A refit that swaps map for identity changes the artifact sha and so the S7 stage hash (stored chunks are re-viewed, as for any refit).
- S7 still cannot name the reason (artifact has no member): the operator reads the fit's `kinds_without_entry`.

**Noticed, not done (implementer):** (a) the S7 refusal text (`vlm/stage.py:767-773`) could point at the fit's `vlm_calibration_keys` table (PM answer 3: T-VLMFITP3's area); (b) `ruff format --check` flags the pre-existing `docs/dependencies-and-environments.md` (not mine, untouched); (c) `CONSTRUCTION_NOTE`/`KIND_NOTE` do not mention the identity.

## Review (Opus)

Reviewer: Claude Opus 5.5 (independent; did not write the change). Diff `1a6bfdc..0187826`. Read-only; no commit; no GPU, provider or refit.

**Step 0.** Unknowns: whether the old-code spot check really imports the old module (pyproject `pythonpath = ["src"]` overrides `PYTHONPATH`: handled with `-o pythonpath=<scratch src>`, origin confirmed by the ImportError path); whether the pin digests moved for more than text; whether an identity own cut on raw p could pass the test confirm. Questions: none (settled by decisions 264, 266 and the PM answers). Plan: read `_fit_key`/`_limits`/`recall_cut`/S7 reader; run the 3 touched test files; old-vs-new pin report diff; 2+ old-code failures; 3 mutants; findings; clean scratch.

**Pre-mortem (how this change could go wrong).** (a) Adopt a miscalibrated map: a second or typed ECE rule, or ECE read from the wrong reliability (map vs raw). (b) Cut on the wrong scale: an identity row whose artifact carries the losing map while cuts are fitted on raw (or the reverse). (c) Lose own present images: an identity own entry whose raw-scale absent cut is adopted although raw p separates present and absent worse than the map did.

**Checks**
| # | Item | Result | Evidence |
|---|---|---|---|
| 1 | One rule | pass | `fit/vlm.py` `_fit_key` calls `ece_confirms(shown, s.ece_max, s.confirm)` and `ece_confirms(raw_rel, ...)`; `_test_reliability` passes the same 6 settings as `router.py:221-229`; no other bound or literal. |
| 2 | Order per kind, isolation | pass | map (Brier <= raw + EPS, then ECE) -> identity (raw ECE) -> none; each key is fitted alone in `fit_vlm`'s loop; `_group_reasons` only appends text to `blocked`. |
| 3 | Identity form, scale | pass | `IDENTITY_MAP` serialises through `KeyFit.entry` as `isotonic` x=y=[0,1] (accepted by `stage_calibration.py:154-172`; `np.interp` returns raw); no schema change; `_calibrated` applies the same map, so cuts are fitted and applied on raw. Old entries read unchanged (`test_s7s_the_fits_identity_entry...`). |
| 4 | R-001 on the live numbers | pass (no adopted demotion), see F1 | Own identity: the absent cut needs (i) the present cut fitted (`_limits`: else `not_run`, capped below it) and (ii) `recall_cut`'s test confirm (`cal_cuts.py:179`). Record: raw-scale recall cut 0.87 loses 38 of 437 own present test rows = 0.913 < `recall_target` 0.98, so it is `unconfirmed` and the sentinel stays; the present cut is also likely unconfirmed (the 5 own_wrong_folder absents sit at raw 0.95, offline map precision 400/405 = 0.988 < 0.99). No own present row is demoted by an adopted cut; the guard is the existing test confirm, not this change. |
| 5 | Pin digests | pass | Scratch run of `test_soft_and_vlm_fit_report_match_prechange_bytes` on old and new code (`.tmp/rv/diffrep.py`): only `fit_evidence.md` line 129 and `fit_result.json` `/results[5]/reason` differ (the calibration summary sentence); every parquet byte-identical; no JSON key added or removed. |
| 6 | Tests fail on old code | pass | Old `fit/vlm.py` + `IDENTITY`/`IDENTITY_MAP` names: all 7 behaviour tests of `test_vlmfit2_identity.py` fail (6 refusal parameters pass, as expected), and the pin test fails. The implementer's 11 mutants: M0 reproduced (7 failed); M1-M10 not rerun (no redundant verification; their script `.tmp/f2/mutants.py` is not in the tree). |
| - | Touched test files on HEAD | pass | `test_vlmfit2_identity.py`, `test_s7s_calibration_and_prompts.py`, `test_noise_other_pins.py`: 55 passed in 1.94 s (`test_slot.py`, basetemp `.tmp/rv/bt/new`). |

**Reviewer mutants** (scratch copy `.tmp/rv/old/src`, sets: the 3 touched files + `test_fit_cal_fits.py` + `test_fit_vlm_kind_identity.py`; `.tmp/rv/mut.py`)
| # | Mutant | Result |
|---|---|---|
| R1 | identity judged by the map's reliability instead of raw (`ece_confirms(shown or raw_rel, ...)`) | killed (4 failed) |
| R2 | identity row reports the map's ECE | killed (1 failed) |
| R3 | a map over the bound ends the key (no identity fallback) | killed (4 failed) |

**Findings index** (no P0-P2)
| ID | Sev | file:line | Finding | Reproduction | Observed vs expected | Minimal fix |
|---|---|---|---|---|---|---|
| F1 | P3 (design note, PM) | `src/curation/fit/vlm.py` `_fit_key` Brier check (`cal_brier > raw_brier + EPS`) | On the live own key the map loses to raw by Brier 0.0004 and gives way to identity; on raw the own absent cut by the recall rule loses 38 of 437 present test rows, while the offline own map lost 1 of 437. The identity unblocks S7 for own but makes own's absent cut unconfirmable on this data (R-001 holds through the test confirm, but the useful own band is forfeited). | Record `.tmp-fit-run.md` "R-001 check" | identity chosen by the decided rule; the cost (no confirmable own absent cut) is not stated in the handoff | State the cost in the handoff/implementation notes; a rule change (e.g. a Brier tolerance or comparing the cuts' recall) is a PM/user decision, not this task. |
| F2 | P3 | `src/curation/fit/vlm.py` `_group_reasons` | The group is recovered by `rsplit(" | ", 1)` of the display key, and every left-out key of the group (any mode, model or prompt) is appended, so a blocked kind can list reasons of keys of another mode; a group name containing `" | "` would match nothing. Message only; no entry or cut changes. | Read the function | reasons filtered by text parsing | Carry the group (and mode) in the table row, filter on fields. |
| F3 | P3 | `src/curation/fit/vlm.py` `_fit_key` first `try` | If `reliability` of the map's test p raises `CalibrationRefused` after `choose_method` succeeded, the reason says "no map: ..." though a map was fitted. Message only. | Read the code path | "no map" | "the map's test reliability: ..." for that case. |

**Scratch:** `.tmp/rv/` 6.7 MB (0.0067 GB: a 3.5 MB copy of `src` plus basetemps), no links; deleted after this report. No process left running.

**Noticed, not done:** the S7 start-refusal clause pointing at the fit table (implementer's (a)) stays a follow-up.

**Verdict: PASS** (no proven P0-P2).
