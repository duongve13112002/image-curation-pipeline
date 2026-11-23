# T-RESID: small residual batch (decision 451; R-004, R-031, R-008; decisions 357, 449)

## Brief header

- **Goal:** items 1-5 built with tests; item 6 reported with proof (no deletion).
- **Done check:** the new tests pass; `tests/profile`, `tests/fit`, `tests/dedup` and the two experiment test files pass; mypy win32 and linux clean; ruff clean.
- **Scope:** `src/curation/profile/{rules,load,problems,enums}.py`, `src/curation/fit/{inputs,evidence,overlay}.py`, `experiments/aesthetic/{head_binding,qjudger_anthropic,qjudger_client}.py`, their tests, `contracts/`, N151. Not edited: the T-030PP list (`cancel`, `teardown`, `timing`, `external`, `exit_record`, `cli/`, `gpu_pass/`, `decode/generation.py`, `dedup/vram.py`, `storage/`).
- **Out of scope:** GPU, live or paid calls, `.secrets/`, deletion, commits.
- **Step budget:** about 90 tool calls (exceeded; see Problems). **Trivial:** no.

## Step 0

1. **Unknowns:** (a) which production keys the hand-copy rule may exempt (three typed start inputs exist today); (b) where item 2, 5 live (`experiments/aesthetic`, not `src/`); (c) item 3 may already be built; (d) which VOC subtree is dead.
2. **Questions (answers taken, user away, decision 78; PM decision pending user review):** Q1 exempt the three keys the fit only reads (`integrity.min_side_px`, `embedding.main_model.chosen`, `router.precision_target`)? Yes: measured typed in `configs/curation.server.proposal.yaml`, no fit module adopts them. Q2 item 3: add a loader check that refuses records without the hash? No: it would refuse the shipped `server.fitted` (record `routerv1-fit-4` has none).
3. **Plan:** read source tasks and code, build 1, 2, 4, 5, verify 3, prove 6, run tests once on final bytes.

## Task brief

- **Task name / role:** T-RESID, implementer. **Model:** Sonnet 5.5 (set by the PM). **Status:** built, partly verified (see Checks).
- **Research required before code:** done: `tasks/active/T-DEVPROV.md` (Q3, P5, P10), `T-P3BATCH5.md` (Q-3), `T-P3BATCH6.md` (F-2), `T-P3BATCH7.md` (F-1), N151, `rules.py` fitted rules, `fit/{artifacts,run,evidence,inputs,overlay}.py`, `head_binding.py`, `qjudger_*.py`.

### Configuration impact

No operational value is new. The new rule reads existing keys (`purpose`, `fitted.keys`, `fit.operating_points`, `embedding.copy_descriptor.model`, `models.<id>`). Retained literals: `FIT_WRITTEN_SENTINELS` (`enums.py`, protocol-bound), `FIT_START_INPUTS` (`enums.py`, protocol-bound; the three keys the fit only reads), `DEDUP_FITTED_PREFIXES` (protocol-bound), `CLAIMS_COLUMN` (protocol-bound). Hash input changes: none (no stage hash, no `config_hash` input; the new record fields are in `fit_result.json` and head files only, not in any stage hash).

## Items

| # | Change | Where | Tests |
|---|---|---|---|
| 1 | Production profile refuses a typed value for a key its root holds as `fit_from_gt`/`fit_from_audit` unless bound by `fitted.keys` or `fit.operating_points`; start inputs exempt | `profile/rules.py` rule `fit_value_provenance` (`_fit_value_provenance`), `load.py` `root_fit_sentinels`, `problems.py` `Ctx.root_fit_sentinels`, `enums.py` constants; `contracts/schemas/profile.v0.schema.json` regenerated (+4 lines, rule list) | `tests/profile/test_t_resid_hand_copy.py` (refusal gt and audit, smoke ok, bench ok, one-file ok, fitted-key binding, operating point, 3 start inputs as override, shipped chain loads) |
| 2 | A paid 200 body with empty assistant text (no blocks, empty text block, `tool_use` only) keeps the body in `raw_text` | `experiments/aesthetic/qjudger_anthropic.py` `parse_response`, `qjudger_client.py` `_one_cloud` | `test_a_paid_answer_with_empty_assistant_text_is_counted_kept_and_never_scored` (assertion changed from `""` to the body; that test pinned the residual) |
| 3 | Already built: `info.calibrator_artifacts` is written by `fit/run.py:576` via `artifacts.info_with_hashes` and `combine.py:242`; since a53c836 (2026-11-16). No code change | n/a | existing `test_fit_cal_fits.py:232`, `test_external_cut.py:737` |
| 4 | `dedup_model` (model key, repository, revision, file hashes) in the fit record of `dedup.*` adoptions; loader refuses a mismatched descriptor, older records stay readable | `profile/rules.py` `copy_descriptor_identity`, `_dedup_binding_problem`; `fit/inputs.py`, `fit/evidence.py` | `tests/profile/test_t_resid_dedup_model.py` |
| 5 | Optional `fit_claims_sha256` on aesthetic heads, checked when present | `experiments/aesthetic/head_binding.py` | `test_head_binding.py` (new head carries it; 3 edited claims refused; wrong digest refused; head without it still scores) |
| 6 | Report only | below | n/a |

### Item 3 evidence

`evidence/fit/*/fit_result.json`: 19 records, none holds `info.calibrator_artifacts` (`grep -c`, 0 non-zero). `routerv1-fit-4/fit_result.json` has `router.calibrator` status `fitted` and `router.candidate` `fitted`, and `info` keys `calibration, concept_labels, ...` without `calibrator_artifacts`. A consumer check (refuse a scale-bound key whose record names no hash) would refuse the shipped `configs/curation.server.fitted.yaml` until a refit; not built. Needs: a router refit on frozen features (CPU or GPU use `unmeasured`), a PM decision.

### Item 6: VOC data (nothing deleted)

Measured (`du -sm`): `data/datasets/voc2012/data` 1231 MB (`ground_truth` 820, `shards` 411, `registry` 1, `router_calibrator.json`), `gold` 261 (read by `experiments/e2elarge/corpus.e2elarge.yaml:14` and `corpus.smoke.yaml:15`: **not dead**), `smoke-data` 15. The about 0.4 GB matches `data/datasets/voc2012/data/shards` (411 MB). Proof of no reader: `grep -rIl "voc2012/data"` over `configs src tests experiments tools evidence` returns 0 files; the only references are two run profiles `runs/t-candext-voc/profiles/voc.base.yaml` and `voc.score.yaml` (a rerun of the T-CANDEXT VOC run would read them) and task notes `tasks/active/T-CANDEXT.md:224,235,259,267`. `evidence/fit/t-candext-voc-{ext,comb}` cite run ids, not these paths. So `shards` is unread by current code and configs; it is regenerable only by rerunning T-CANDEXT (cost `unmeasured`). The PM decides.

## Checks

- Targeted: `tests/profile/test_t_resid_hand_copy.py tests/profile/test_t_resid_dedup_model.py experiments/aesthetic/test_head_binding.py experiments/aesthetic/test_qjudger_anthropic.py`: 187 passed, 1 skipped, 91 s (the skip is a parametrized case whose claim already holds).
- Wide run 1 (`tests/profile tests/fit tests/dedup -n 2`, test_slot, 960 s): 19 failed, 3959 passed, 3 skipped. All 19 were in `tests/fit`: 18 from my first writer version, which refused a `dedup.*` adoption whose test-double inputs named no descriptor (`FitConfigError`), and 1 the old test that documented the hand-copy limit (now a refusal test, assertion changed on purpose). Fix: the writer writes `dedup_model` when `info.dedup_model` is a mapping, never refuses; `fit/inputs.py` always sets it for the dedup audit. `tests/profile` and `tests/dedup` had no failure.
- Rerun of `tests/fit` + `test_t_resid_hand_copy.py` after the fix (162 s): 1317 passed, 1 skipped, 1 failed (my new writer test: its double named a descriptor the reloaded profile does not have; the loader correctly refused it). Test fixed to use the profile's own descriptor, then `-k copy_descriptor_when_the_inputs`: 2 passed (record with and without `dedup_model` both load back).
- `tests/profile` (incl. `test_config_key_effect`, configs sweep, schema drift) ran in wide run 1 on the bytes before the writer fix; the writer fix does not touch the profile package. `test_evidence_hash_scopes` and the digest-pin suites: not run separately (no stage hash input changed; `tests/fit` and `tests/dedup` passed). `test_json_depth`: not run (no JSON reader changed; `_dedup_binding_problem` reads the already parsed record).
- Experiments: `test_head_binding.py` and `test_qjudger_anthropic.py` ran in the targeted run (187 passed, 1 skipped). The whole `experiments/` tree was not run (`not_run`).
- mypy (`python -m mypy --platform win32`, then `linux`, whole repository, on the final bytes): both `Success: no issues found in 641 source files`.
- ruff check: `All checks passed!` on the 16 changed and new `.py` files; `ruff format --check`: `16 files already formatted`; `eol_check`: clean.
- Mutants (8, scratch copy under `.tmp/tresid/mut`, each through test_slot; log kept as `.tmp/mutants-tresid.log`): M1 purpose guard inverted, M2 start inputs not exempt, M3 operating points not bound, M4 audit sentinel dropped, M5 descriptor compare inverted, M6 older record refused, M7 claims check inverted, M8 empty text keeps no body: 8 of 8 killed. (An earlier harness run reported them all as survived because it read the wrong output line; fixed and rerun; two scratch-setup errors were fixed first. Each run also shows one scratch teardown error: unrelated to the verdict.)

## Validator sets (QA feedback, PM revision `a83fb77`, `HEAD` confirmed `a83fb770`, clean tree)

- `tests/profile` + `tests/fit/test_devprov_profile.py` + `tests/fit/test_fit_profile.py` (`-n 2`, test_slot, `--basetemp .tmp/tresid2/bt`): **2486 passed, 3 skipped, 0 failed**, 688 s. This includes the configs sweep (`test_examples_and_modes.py`, 81 tests), `test_config_key_effect.py` (27 tests), `test_devprov_profile.py` (17 tests, loads the server chain), `test_t_resid_hand_copy.py` (11 tests, loads proposal, fitted and deploy example).
- Changed experiment tests `test_head_binding.py` + `test_qjudger_anthropic.py`: **170 passed, 1 skipped**, 106 s (the skip is a parametrized claim that already holds).
- Direct sweep, `python -m curation.profile <file> --project-root .` on all 13 files (12 under `configs/`, 1 under `configs/overlays/`): 13 of 13 exit 0, so `fit_value_provenance` refuses no shipped profile; nothing to classify and no fix made.
- `tests/fit/test_fit_run.py` writer tests were run before (1317 passed + 2 passed); not rerun here.

## Noticed, not done

- A one-file production profile (no chain root) still types any fitted value (no root to compare); the hand-copy limit remains for it and for forged records.
- The local (`_one_openai`) route keeps `raw_text=None` for a 200 without string content (T-P3BATCH5 PM call).
- `fit_claims_sha256` is not proof against deliberate edits (same file).
- A `dedup.*` record adopted before T-RESID names no descriptor, so the loader does not check it.

## Handoff

- **Current status:** items 1, 2, 4, 5 built; 3 verified as already built; 6 reported. Not committed.
- **What was already done:** see Items and Checks.
- **What the next agent must do:** PM review; log the decisions (exempt list, item 3 no consumer check, `dedup_model` optional on read); decide VOC `shards`.
- **What must not be repeated:** the wide run on the same bytes.
