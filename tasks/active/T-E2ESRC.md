# T-E2ESRC: VLM fit refuses to adopt a file S7 refuses; fit overlay release writes a sentinel; calibrator hash note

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

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: `.agents/policy/PM_POLICY.md` section 4; a code path, not a link, so the text stays valid when copied into `tasks/active/`). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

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

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## T-E2ESRC work log (user-approved scope, decisions 365 and 367; filled before code)

### Step 0

- **Unknowns:** (1) which keys an ancestor holds and a release can bring back; (2) whether `fitted.released` can be added to the schema without loosening an accepted profile; (3) what the fit message prints for the router calibrator hash.
- **Questions (defaults taken, user away, decision 78):** (1) defect 2 option A (restore the chain-root value on release): the user's answer is decision 374 (2) (option a), no longer pending. (2) Defect 3 (the wider scope stays `PM decision pending user review`): also withhold the keyword and candidate cuts when the artifact is not adopted: taken (a cut on a calibrated probability means nothing without the map S7 refuses).
- **Plan:** defect 3 in `fit/vlm.py` (`fit_vlm`); defect 2 in `fit/overlay.py` (merge, writer, `read_previous`) plus the `fitted.released` schema field and its rule; defect 6 as docs plus a labelled hash in the router message. Finish line: new tests fail before and pass after, existing suites green, 3-10 mutants killed, ruff/format/mypy/eol clean.

### Root-cause audit

- **Defect 3 (source-verified, `fit/vlm.py:384-436`, `vlm/stage.py:776-791`):** `fit_vlm` computes `blocked` (kinds without an entry) but returns `calibration` as FITTED with `values={VLM_ARTIFACT_KEY: file}` anyway; `write_artifacts` writes only adopted results (`artifacts.py:126`), so the refused file is written and adopted. Class: the check lives at the consumer only. Siblings: `_limits` (own and candidate) and `_keyword` adopt cuts through `fits`, which exist for kinds that have an entry even when another kind lacks one; they depend on the same unadopted file. Other producers of `vlm.stage.calibration_artifact`: none (grep over `src`); `collect.py` writes the collection file, which S7 also checks and is a separate path. Router artifact: `write_artifacts` reads it back through the real reader (`parse_calibrator`), so a refused router file fails the write. VLM file is read back by `load_calibration` but that does not check kinds: that check is S7's. One producer is wrong.
- **Defect 2 (source-verified):** `overlay.merge` release branches only drop the key from this file's generated region (`overlay.py:270-290`); the loader merges the whole `extends` chain (`load.py` `merge_nodes`), and `record_value_problems.checked` exempts a value equal to the inherited one (`rules.py:808-809`), so an ancestor fitted holder's value returns unseen. Readers of fit-adopted keys through the chain: `overlay_view` (`cal_settings.py`, through `load_profile`), `held_vlm_cut`, `shadowed_operating_points`, `record_value_problems`. Operating-point keys are the one deliberate user value in a parent (`held` branch): not restored.
- **Defect 6:** see `## Defect 6 findings` below.

### Pre-mortem (how could this fix adopt a wrong value or refuse a valid profile)

| # | Failure mode | Guard (test) |
|---|---|---|
| F1 | Defect 3 guard misfires when every kind has an entry (a valid fit refused) | all-kinds-covered fit stays byte-identical: artifact, values, status |
| F2 | Candidate or keyword cut still adopted next to an unadopted map | any kind short: no value, no artifact from any VLM result, all `not_run`/non-adopted |
| F3 | Reason text hides which kind or why | message names each kind and its short cells |
| F4 | Restore writes a value for a key the user holds (operating point) | `held` key keeps the user's parent value, nothing written |
| F5 | Restore writes a sentinel for a key an ancestor never fitted (a user default of a middle file) | key not listed in the parent chain's `fitted.keys`: no entry |
| F6 | `read_previous` refuses its own file (round trip) or accepts a hand edit | round trip with released entries; released key also listed in `keys`, or holding a non-root value, refused |
| F7 | Reload check of `write_overlay` fails on a sentinel (compare `Sentinel` with a string) and restores the old file | writer test through real `write_overlay` and `load_profile` |
| F8 | An accepted profile now resolves differently | per-profile resolve diff before and after (`configs/*.yaml`, e2elarge, examples) |
| F9 | Released-only overlay (no kept key) violates `keys` min_items | test: all values released: block still loads |
| F10 | A later refit that adopts the key keeps a stale released entry | adopted key leaves `released` |
| F11 | Child layer cannot set the released key (the e2e `route-layer.yaml` P1 case) | child override of a released key loads |

### Configuration impact

No new operational value. Affected: `vlm.stage.calibration_artifact` and the five `decision.vlm_*` / `vlm.keyword_verification.p_min` cuts (adopted or not by `fit_vlm`, validated by the existing profile schema and S7 check; the floor is the existing `ground_truth.min_items_per_class`); the profile schema gains the optional `fitted.released` list (a list of dotted key names written by the fit writer, refused by the loader when it names a key also in `fitted.keys` or no key; `fitted.evidence`, `fitted.keys` and `fitted.records` may be empty: protocol-bound). No model, provider, device, timeout or path setting.

### Steps

1. Defect 3: `fit_vlm` returns six `not_run` results with one reason when any configured kind lacks an entry (`fit/vlm.py`); tests in `test_fit_cal_fits.py`; four existing tests that built a fit from fewer kinds were completed with the missing kinds (`test_vlmfit2_identity.py`, `test_vlmmaptie.py`).
2. Defect 2: `overlay.parent_fitted_values`, `merge(parent_fitted=)`, `Merged.restored`, `Previous.restored`, `fitted.released` (schema, loader rule, `read_previous`, `generated_block`, reload check); `tests/fit/test_e2esrc_release.py` (11 tests).
3. Defect 6: artifact vs file hash documented in `fit/artifacts.py`; the release text labels the hash. Docs: `docs/implementation-notes.md`.

### Defect 6 findings

Source-verified: `router/artifact.py` `body_sha256` is the canonical-body hash; `artifacts.finalize` writes it as the file's `sha256` member and `planned_artifact_hashes` and `info.calibrator_artifacts` carry it; the file's byte hash (scout: `9f5b578e...8857`) is a different number by construction. No code defect; the two forms are documented in the `fit/artifacts.py` docstring and the overlay release text now says "artifact sha256 (the canonical-body hash ...)". The scout's live numbers were read from its plan, not re-run by me (the files are under `data/`, which I did not open).

### Defect 2 option record (decision 374 (2), the user's answer)

Chosen: option A (the writer states the chain-root value on release; decision 374 (2)). Rejected: B (diagnostic only), loader refusal (restore-on-reload-failure would block every release), moving the loader exemption. Cleaner alternative considered: a loader-side reset of `fitted.released` keys to the root value; rejected because the file would then not show the effective value and the sentinel would live in two places.

### Accepted-profile resolution audit (F8)

Read-only probe `.tmp/e2esrc/probe.py` (`parent_fitted_values`) on `runs/e2elarge/overlay.yaml`, `configs/curation.dev.fitted.yaml`, `configs/curation.server.fitted.yaml`: the dev and server fitted files extend a profile with no `fitted` block: nothing restorable, resolution unchanged. The e2e overlay loads its parent chain and lists ten keys a release would restore (the gold dedup, filters, `router.calibrator.kind` and `router.candidate_p_min` cuts); CORRECTED in fix round 1 (review R2): an overlay the pre-fix writer already leaked is NOT healed by the next fit: `merge` restores only keys released in that run or listed in `previous.restored`, and a key the old writer dropped is in neither, so it keeps inheriting the ancestor's value (remediation: `docs/implementation-notes.md`); a fit that releases a key with the new writer writes its sentinel (a layer such as `route-layer.yaml` that states 0.0 still loads). The profile files themselves are not rewritten by this change, so no committed profile resolves differently until a fit rewrites it. Full sweep: see Handoff (tests).

## Handoff (T-E2ESRC)

**Result.** Defect 3: fixed (`fit_vlm`: six `not_run` with one reason naming file, kind, why and short cells when any kind lacks an entry; all-kinds case byte-identical). Defect 2: fixed, option A (writer states the chain-root value; new optional `fitted.released`; `overlay.parent_fitted_values`). Defect 6: not a defect; documented (`fit/artifacts.py` docstring, labelled release text, `docs/implementation-notes.md`).

**Tests (real runs, project `.venv`, through `test_slot.py`, `-n 2`).** `tests/fit` + `tests/profile` full: 3612 passed, 3 skipped, 6 failed. The 6 failures were mine and fixed: 5 schema-export drift (`contracts/schemas/profile.v0.schema.json` regenerated with `python -m curation.profile.export --write`) and 1 empty-`evidence` refusal (rule added: empty `evidence`/`keys` refused unless `fitted.released` is set). After the fixes: `tests/profile` + `test_fit_profile`, `test_e2esrc_release`, `test_fit_merge`, `test_refitfix_overlay`: 2421 passed, 2 skipped; final targeted run (cal fits, release, vlmfit2, vlmmaptie, schema export): 688 passed. The rest of `tests/fit` was not re-run after the rules rule was added (only the files above): `not_run`. Fail-before: the new release tests fail against the old `merge` (the effective value is the ancestor's 0.5); the defect 3 tests fail against the old `fit_vlm` (status FITTED). Not run: digest-pin suites (no stage hash, evidence layout or pinned digest input changed; overlay layout changes only for a leaking release), `tests/vlm` (S7 untouched), configs sweep beyond `tests/profile`.

**Mutants (scratch copy `.tmp/e2esrc/mut`, `-o pythonpath` override; the first run was invalid because pytest's `pythonpath = src` loaded the worktree code, all 11 "survived": discarded).** Valid run, 11 mutants: 8 killed; 3 survived: (a) `<` to `<=` in `_short_cells` (boundary): killed by the new `test_a_cell_exactly_at_the_minimum_is_not_short` (not re-run as a mutant); (b) `held == wrote` removed and (c) the `Sentinel` check removed in `parent_fitted_values`: (c) was redundant and is removed from the code; (b) is defensive: a middle file's override of a fitted key makes the parent chain refuse to load, so the unequal case cannot be reached (equivalent in practice).

**Lint.** `ruff check`: All checks passed. `ruff format`: applied, then clean. `mypy` on changed sources: clean; `tests/fit/test_vlmmaptie.py:175` shows 4 `brier_difference` arg-type errors in code I did not change (pre-existing, not touched). `eol_check --fix`: clean.

**Profiles whose resolution changed:** none of the committed files (probe `.tmp/e2esrc/probe.py`: `configs/curation.dev.fitted.yaml` and `configs/curation.server.fitted.yaml` have no fitted parent, nothing restorable; `runs/e2elarge/overlay.yaml` loads and lists ten keys a future release would restore, incl. `router.candidate_p_min`). The schema now allows empty `fitted.evidence`/`keys`/`records` only with `fitted.released`; every other empty list is refused as before (test `test_a_bad_fitted_block_is_refused`). Resolution of an e2e overlay changes only when a fit rewrites it: a released leaking key resolves to its sentinel and a run needing it is refused (R-004); a child layer such as `route-layer.yaml` stating `router.candidate_p_min: 0.0` still loads (test).

**Configuration audit.**

| Behavior | Config path | Validation | Example/profile | Override and refusal test | Class |
|---|---|---|---|---|---|
| VLM file adoption floor | `ground_truth.min_items_per_class` (existing) | existing | `configs/curation.example.yaml` | boundary test (exactly at floor) and short-cell test | configurable |
| `fitted.released` list | written by the fit, never typed | schema `released` (unique strings) + rule (not also in `keys`, names a key, empty `keys` only with it) | `tests/fit/test_e2esrc_release.py` fixtures | `test_a_child_layer_may_state_the_value_of_a_released_key`, `test_a_hand_edited_released_list_is_refused` | protocol-bound |
| restored value | chain root of the profile (its sentinel for a fit-written key); no literal in source | read from the root profile at write time | e2e chain probe | `test_a_released_key_no_longer_resolves...`, canonical-chain test (nothing written) | configurable |

**Noticed, not done.** (1) A middle profile file that overrides a fit-adopted key of an ancestor holder makes `parent_fitted_values` raise (the parent chain refuses to load): explicit, not silent; the e2e chain loads. (2) `docs/execution.md` and `docs/run-guide.md` not edited: they describe the release as "returns to its sentinel", now true for ancestor holders too (one-line check at acceptance; the full account is in `implementation-notes.md`). (3) `docs/note/N151` untouched. (4) two reviewers from other families still needed (high-risk class).

- **Current status:** implemented and tested as above; nothing committed.
- **What was already done:** defects 3, 2, 6; tests; schema regeneration; notes.
- **Review fix round 1 (R1-R5, reviews `.tmp/pm-state/reviews/e2esrcrv.md` and Gemini):**
  - R1 (P2): `rules.py` `_fitted`: with `released` set, a listed key needs a non-empty `evidence` and a `records` list, and `evidence` must be empty when `keys` is empty; without `released` an empty `records` is refused like `evidence` and `keys` (the schema `minItems` it replaced). The conditional is a cross rule, which the profile spec generator cannot express as JSON Schema; the rule text exported in `x-cross-field-rules` (schema regenerated with `python -m curation.profile.export --write`) states it. Class audit: the only `released` exemption in `_fitted` was that block; the other relaxed lists (`keys`, `records` `min_items=0`) are now covered by the same checks; `records: []` beside a fitted key was already refused by `_fitted_records`.
  - R2 (P3): no code change (an overlay inherits what it never fitted, by design); the handoff claim and F8 line corrected above; remediation note in `docs/implementation-notes.md`.
  - R3 (P3): `overlay.parent_fitted_values` reads every holder of the parent chain, a key from the nearest holder that lists it. Class audit: no other function in `overlay.py` or `profile/` reads the parent chain's `fitted` block with a first-holder stop (grep `break`/`sets_fitted`/`get("fitted")`: only `rules._chain_problems`, which counts all holders).
  - R4 (P3): decision 374 (2) cited, pending label dropped for option A (here and in the notes). R5 (nit): docstring and notes say a user value above the holder is replaced by the root sentinel on release.
  - Tests: `tests/fit/test_e2esrc_release.py` (4 refusal tests for R1, 2 two-holder tests for R3). Run through `test_slot.py` (`-n 2`, project `.venv`, scratch under `.tmp/e2esrc/`): `test_e2esrc_release`, `test_fit_merge`, `test_refitfix_overlay`, `test_schema_export`, `test_config_key_effect`, `test_canonical_and_cli`: 670 passed; `test_e2esrc_release` + `test_fit_profile` after the last test edit: 66 passed. Not re-run: the rest of `tests/fit` + `tests/profile` (the reviewer ran them on the previous bytes). ruff check and ruff format --check clean on the 3 code files; mypy `--platform win32` and `--platform linux` on `rules.py` and `overlay.py`: no issues; no CR byte in any changed file.
  - Mutants (scratch copy of `src`, `-o pythonpath`; `test_e2esrc_release` + `test_fit_profile`): 6, all killed: keys-without-evidence refusal removed (first run SURVIVED because the test matched the wrong message; the match is now specific and the mutant is killed), evidence-without-keys removed, records-list requirement removed, `records` exempt from the empty check, farther holder wins (`setdefault` to assignment), first holder only.
- **What the next agent must do:** two reviewers; re-run `tests/fit` once on the final bytes; PM decision on option A and on withholding the keyword and candidate cuts too.
- **What must not be repeated:** mutant runs through pytest need `-o pythonpath=<scratch src>`; never start a second pytest on the same `--basetemp` while one runs.
