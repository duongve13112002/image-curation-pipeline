# T-FUP-C: profile, fit, FAISS and download rows of the review follow-up list

Status: Step 0 written, waiting for PM approval. No runtime edit yet. Brief: the PM's `[NEW TASK: T-FUP-C]` message (rows 1 to 5 of `tasks/active/T-FUP-p3-follow-ups.md`, which this task does not edit).

## Task brief

- **Task name:** T-FUP-C. R-IDs: R-004, R-030, R-031, R-037; AGENTS.md sections 5 and 8.
- **Responsible role:** dev worker (code), worktree `.tmp/worktrees/fupc`, branch `fupc` from main 5eb953a.
- **Model and effort:** Sonnet 5.5 (`claude-sonnet-5-5`); effort not set by the brief, none claimed.
- **Preloaded skills:** config-audit.
- **Current status:** Step 0 only: every cause below comes from reading code, nothing run, nothing edited.
- **Expected output:** per row a fix with a test that fails before it, or a closed row with a cited reason; Configuration audit; test sets, ruff, mypy and schema drift clean. Reply under 15 lines.
- **Constraints:** no GPU, no model load, no network, no Git write, nothing under `.secrets/`; scratch `.tmp/T-FUP-C/`, removed before handoff; faiss GPU behaviour is `not_run` (CPU doubles only).
- **Ignored evidence paths:** the review texts live in Git-ignored `.tmp/pm-archive/t011b/r4/review.md` (F1 to F4), `.tmp/pm-archive/t022/r3/retest.md` (N1, N2) and `.tmp/pm-archive/ttags/rtg/review.md` (row 3). Their findings are quoted in the rows below.
- **What must not be repeated:** a retry or a longer sleep as the fix of row 5; importing across test trees.

### Research required before code

| Question | Source | Finding | Class |
| --- | --- | --- | --- |
| What each review finding says and where it points | the three review files above | read whole | documented |
| Does `fit/inputs.py::one_build` really compare a whole-block hash? | `fit/inputs.py:181-195`, `ground_truth/config.py:383` (`config_hash` = hash of the whole `ground_truth` block), `ground_truth/build.py:370` (`seed` on the row is the derived per-scenario seed, not the split seed) | yes; the row has no split identity column | source-verified |
| Does the report get written before the overlay? | `fit/run.py:146-157`, `fit/evidence.py:177` (`clear_owned` removes the old `fit_result.json` and `fit_evidence.md` first), `fit/overlay.py:66-94`, rules `fitted_origin` (`profile/rules.py:507-630`) compares the overlay with the record | yes | source-verified |
| Which `obj()` call sites pass `optional=` or `retired=` | `rg "optional=\|retired=" src`: `profile/model.py` 92, 108, 157, 183, 262, 583, 760 and `profile/records.py:31` | 8 sites | source-verified |
| S4 and `runtime.vram_check` | `profile/reads.py:126` already lists `runtime.vram_check.**` for S2, S3, S4; `dedup/settings.py` holds `gpu_pass: GpuPassSettings` (so `vram_check`, `vram_budget_gb`, `gpus` are already parsed and validated); `dedup/run.py:278` builds the searcher; S2/S3 pattern in `concepts/run.py:274-339`; helpers `gpu_pass/devices.py` (`wait_for_free`, `check_returned`, `NvidiaSmiProbe`) | S4 never calls them | source-verified |
| Real behaviour of `index_cpu_to_gpus_list` on an UNTRAINED index of an unsupported type | none read: `GpuCloner.cpp` / `GpuIndexIVF` at v1.16.0 are not in N156 and there is no network | unknown | assumption (see question 1) |
| Windows behaviour of `os.stat` / `os.replace` racing on one path (row 5 candidate H1) | none read | unknown | assumption, to be reproduced |

## Step 0

### 1. Unknowns and failure modes

- Row 1 `vram_check`: an in-process check cannot see the CUDA context of this process go away (it stays until exit), so a real GPU run may report a difference equal to the context size. The profile `tolerance_mb` decides; the first real run can only be done by the user (`gpu-live-run`).
- Row 1 F4: a probe clone of an untrained index may itself be refused by the real library for a factory that is legal after training; I cannot check that here, and a wrong refusal would turn a valid profile into an error.
- Row 2 N1: the scenario row carries no split identity (its `seed` is derived per scenario), so "compare the split identity" needs a new column or another source.
- Row 3: renaming the two `obj()` meta parameters touches 8 call sites; a profile key must not collide with the new names.
- Row 4: `*.local.yaml` is **not** Git-ignored in this repository (`git check-ignore configs/x.local.yaml` exits 1; `.gitignore` has no such rule), so the brief's example is untracked-but-not-ignored today. The class (copying a whole directory) still holds: an ignored file (anything under `models/`, `runs/`, `.secrets/`) is never inside the three copied trees today, but an untracked scratch file, a half-written evidence run or a future ignored pattern would be copied.
- Row 5: the failure was seen once and not reproduced; the cause below is a ranked hypothesis, not proof.
- The brief's `test_evidence_hash_scopes` and `test_json_depth` do not exist in this tree (names occur only in `tools/agent-workflow/brief_lint.py` and its test); I will report them as not found, not as run.

### 2. Questions (ranked, each with my proposed answer; I continue with the proposal unless told otherwise)

1. **F4, late refusal for a factory with no GPU clone.** Proposal: do not add a probe clone of the untrained index (its behaviour on the real library is unverified: N156 never read it, so a probe might refuse legal profiles); instead wrap the `index_cpu_to_gpus_list` failure in a `DedupConfigError` that names the factory and says "after train and add", correct the docstring and the S4 doc sentence ("every refusal that needs no data happens before train/add") to state the exact limit, and add the probe-clone idea to N156 as an open question for the first GPU run. Alternative: probe clone (rejected for now, reason above).
2. **S4 `vram_check` placement.** Proposal: in-process, around the search phase only when `dedup.candidate_search.compute` is `gpu` (both `TorchExact` and `FaissIndex` use the GPU): before = resolve devices (`runtime.gpus`, else all seen) and `wait_for_free` against `runtime.vram_budget_gb`; after = release the searcher, `gc.collect()`, then `check_returned` with `runtime.vram_check.tolerance_mb`; a difference is raised (like S2/S3) and written to the phase counts. Honour `before` and `after_must_match_baseline` as S2/S3 do. No new profile key. The CUDA context of this process counts against `tolerance_mb`, which the user sets at the first real run. Alternative (a spawned child per search, as S2/S3) is a larger change and is not proposed.
3. **N1 fix.** Proposal: drop the `config_hash` comparison from `one_build` and keep `gold_fingerprint`, because `content_splits` already refuses a content on both sides across every scenario read (the leak the comparison guarded), and the row carries no split identity; no schema change. Alternative: add a `split_hash` column to `ground_truth_scenarios` (a contract change that makes every built scenario stale).
4. **N2 fix.** Proposal: in `run_fit`, snapshot the old `fit_evidence.md` and `fit_result.json` before `write_report`; when `write_overlay` raises, put the old bytes back (when no old record existed the new report stays: it is the evidence of the failed fit). Run the overlay's pure clash check first so a header clash never touches the record. Alternative (overlay to a temporary file and check it before replacing the record) needs the loader to read a record beside a temporary path.
5. **Row 4 location of the helper.** Proposal: a new top-level `tests/tracked_copy.py` next to `tests/checkout_guard.py` (every tree already imports that one by bare name from the shared rootdir), with `copy_tracked(repo, target, prefixes)` using `git ls-files --cached --others --exclude-standard -z` as `tools/agent-workflow/tests/conftest.py` does; it fails the test when Git fails (no fallback to a whole-directory copy). Separate question for the PM, not done here: add `*.local.yaml` to `.gitignore`?

### 3. Plan (finish line = the brief's done check)

| Step | Row | Work | Test that fails before the fix |
| --- | --- | --- | --- |
| 1 | 3 | `obj(*, _optional=(), _retired=None, **fields)`; update the 8 call sites; `Obj.__post_init__` refuses a `retired` name that is also a field (and an `optional` name that is not a field, if no current profile violates it) | `obj(retired=integer())` builds a field named `retired`; an `Obj` with a name in both raises |
| 2 | 4 | `tests/tracked_copy.py`; use it in `tests/fit/conftest.py` and `tests/profile/profile_helpers.py` | scratch Git repo with an ignored file and an untracked one: the helper skips the ignored one |
| 3 | 2 | N1 as proposed; N2 as proposed | N1: two scenarios with different `config_hash` and one gold fingerprint and no content on both sides pass; N2: same run id rerun with a header clash leaves the old record byte for byte and the old overlay loadable |
| 4 | 1 | F4 wrap + docs; S4 vram check (`dedup/vram.py` or inside `run.py`), probe injectable as a labelled double; F1 and F2 doc commands and uninstall step in `docs/dependencies-and-environments.md`; F3 a "shard path: assumption" row in N156 and its index entry | vram: baseline taken before the searcher is built, a busy device waits, a device that does not return raises; F4: a clone failure names the factory |
| 5 | 5 | reproduce (probe loop, 4 threads, 2 CPU burner threads, hub delay as in the test, thread exceptions captured), name the cause, fix the code or the test assumption; if it does not reproduce within the budget, report "cause not proven", make the test capture thread exceptions (so the next failure names its cause) and keep the row open | the reproduced failure |
| 6 | all | test sets (separately, `-n 2`, through `test_slot.py`): `tests/fit`, `tests/profile`, `tests/gpu_pass`, `tests/dedup`, the configs sweep `rg -l "configs/" tests`, `test_config_key_effect`, the digest-pin suites; about one mutant per row on a scratch copy; ruff, ruff format, mypy, schema drift quoted | |

## Confirmed cause per row (from the code; rows 1 and 5 partly open)

| Row | Cause | Status |
| --- | --- | --- |
| 1 F1, F2 | `docs/dependencies-and-environments.md` run guide: bare `python`, no uninstall step | confirmed from the review text; file to be read at step 4 |
| 1 F3 | N156 row 4 cites `GpuIndexIVF::copyFrom` for replicate/single; the shard cloner path (`ToGpuClonerMultiple`) is unsourced | confirmed from the review; no network: mark as assumption |
| 1 F4 | `search.py:133-148`: `_gpu_plan` runs before train/add, but `index_cpu_to_gpus_list` is the first call that knows whether a factory has a GPU clone, and it runs after train and add | confirmed from code |
| 1 `vram_check` | `dedup/run.py` never uses `runtime.vram_check`; `reads.py:126` already says S4 reads it, `DedupSettings.gpu_pass.vram_check` is parsed | confirmed from code |
| 2 N1 | `one_build` compares `config_hash`, the hash of the whole `ground_truth` block; a scenario resumes by its per-kind `stage_hash`, so editing one scenario's block gives that scenario a new `config_hash` and the others keep the old one | confirmed from code |
| 2 N2 | `write_report` removes and rewrites `fit_result.json` before `write_overlay`; a refusal (clash raised at `overlay.py:80`, or reload failure at `:92`) leaves the old overlay, which cites the same run id, against a record that is gone or new: `fitted_origin` refuses it at load | confirmed from code |
| 3 | `model.py:39` `obj(optional=..., retired=..., **fields)`: a keyword named `optional` or `retired` is taken as the meta parameter; `spec.py:378` `Obj` has no `__post_init__` | confirmed from code |
| 4 | `tests/fit/conftest.py:34-39` and `tests/profile/profile_helpers.py:251-252` `shutil.copytree` three whole trees of `REPO` | confirmed from code |
| 5 | Not proven. In the test (`test_download.py:877`) every outcome and the single hub request depend on all four threads finishing without an exception; an exception inside a thread is invisible (only a short `outcomes` list). Hypothesis H1 (production, Windows): a waiter's `inspect_file` can hit a transient `OSError` while the owner runs `os.replace(part, dest)` (`artifacts.py:113-120` turns it into kind `unreadable`; `fetch.py:489-492` raises "never overwritten" for any kind but `missing`), so a waiter thread dies. H2: the client read timeout (3 s in `gp_helpers.py:119`, retries 2) against the hub's 0.3 s delay: a timeout under load gives a second request. | open: reproduce first |

## Class sweep (to be completed at the step named)

| Row | Sibling | Result so far |
| --- | --- | --- |
| 2 N1 | `GroundTruthSettings.config_hash` (whole block; users: the scenario row, `fit/inputs.py`) | N1 itself |
| 2 N1 | `GroundTruthSettings.stage_hash(kind)` (scoped per scenario) | scoped, no defect seen; recheck at step 3 |
| 2 N1 | `Config.config_hash()` (whole profile: decision rows, fit record) | provenance only, never compared for equality; no defect seen |
| 2 N1 | `fit/run.py` experiment digests (`technical`, `health`, `dedup`) | include the data they read (health also the embedding model); recheck at step 3 |
| 2 N1 | S4 hashes (`dedup/stagehash.py`) | scoped; `runtime.vram_check.**` is listed as an S4 read in `reads.py` but is not in any S4 stage hash input by design (not a result); confirm with `test_config_key_effect` at step 4 |
| 3 | `obj()` keywords that shadow a field name | none of the 8 meta call sites passes a field of that name today; sweep of every `obj(` key against `optional`/`retired` at step 1 |
| 3 | other builders in `profile/model.py` taking `**fields` | none found (`rg "^def .*\*\*"`); recheck at step 1 |
| 4 | tests that copy a whole directory of the repository | `tests/fit/conftest.py:34-39` (3 trees), `tests/profile/profile_helpers.py:251-252` (2 trees); `tests/ground_truth/test_gt_config.py:67` copies a temporary gold folder (not the repository) and `tests/profile/test_canonical_and_cli.py:222-223` copy two named files: not in the class. `tools/agent-workflow/tests` already uses `copy_tracked`. Recheck with `rg "copytree\|copy\(" tests tools` at step 2 |
| 5 | threaded or multi-process download tests | `test_download.py` lines 532/538 (heartbeat test, staleness against the clock, stale_s 3.0), 566, 680, 829, 885 (the flaky one), 796 and 897 (spawned processes), 914 (`hub.max_active > 1` assumes the requests overlap within the 0.25 s delay); each to be judged at step 5 |

## Configuration impact

- **Row 1 S4 vram check:** uses existing keys `runtime.vram_check.{before, after_must_match_baseline, tolerance_mb, wait_timeout_s, poll_s, query_timeout_s}`, `runtime.gpus`, `runtime.vram_budget_gb`, `dedup.candidate_search.compute` (schema, loader and example profiles unchanged; `reads.py` already lists S4). No new key, no new default; `nvidia-smi` is run only on `compute: gpu` and only when `before` or `after_must_match_baseline` is true.
- **Row 1 F4, rows 2, 3, 4, 5:** no operational value; N1 removes a comparison, N2 changes file ordering on failure, row 3 renames code-internal parameters (profile keys and schema output unchanged: the drift check proves it), rows 4 and 5 are tests.
- Retained literals in the changed path to classify at acceptance: `GPU_ID_BYTES`, `GIB`, `FAISS_GPU_LIMIT` (unchanged, classified in the T-011b audit); `MARKER`, `ORIGIN`, `REPORT_MD`, `REPORT_JSON` (protocol-bound, unchanged).

## Configuration audit (planned rows; filled with tests at handoff)

| Value | Path | Validation | Example | Override test and refusal test | Class |
| --- | --- | --- | --- | --- | --- |
| wait for a free GPU before S4 search | `runtime.vram_check.before`, `.wait_timeout_s`, `.poll_s` | existing (`gpu_pass/settings.py`) | base and dev examples | S4 test: busy device waits, `before: false` does not read the probe; refusal: existing settings tests plus S4 timeout refusal | Configurable |
| VRAM returned after S4 search | `runtime.vram_check.after_must_match_baseline`, `.tolerance_mb` | existing | same | S4 test: tolerance accepts a small difference, `false` skips; refusal: a leak beyond tolerance raises | Configurable |
| probe command timeout | `runtime.vram_check.query_timeout_s` | existing | same | S4 test: reaches `NvidiaSmiProbe`; refusal: existing | Configurable |
| devices checked | `runtime.gpus`, `runtime.vram_budget_gb` | existing | same | S4 test: listed ids only; refusal: id the probe does not see | Configurable |

---

# Result (attempt 1, after PM approval of the Step 0 proposals)

Status: built; no Git write, no commit. Scratch `.tmp/T-FUP-C/` (removed at handoff except this file). `tests/gpu_pass/test_zz_scratch_repeat.py` is an EMPTY leftover of the row-5 repro: the shell guard refused its deletion (outside `.tmp/`); the PM must delete it (untracked).

## Steps

- Step 1 (row 3): `obj(*, _optional, _retired, **fields)` (underscore meta names; no profile key starts with one); 8 call sites updated; `Obj.__post_init__` refuses a retired name that is also a field and an optional name that is no field (no current profile violated either: import is clean). `tests/profile/test_obj_builder.py` (9 tests).
- Step 2 (row 4): `tests/tracked_copy.py` (`copy_tracked(repo, target, prefixes)`, `git ls-files --cached --others --exclude-standard`); `tests/fit/conftest.py` and `tests/profile/profile_helpers.py` use it. `tests/profile/test_tracked_copy.py` (4 tests, scratch Git repo with an ignored pattern, an ignored directory, an untracked and a deleted file).
- Step 3 (row 2): N1 `one_build` compares `gold_fingerprint` only; N2 `run_fit` runs `check_overlay` (pure clash check) first, snapshots the old `fit_evidence.md`/`fit_result.json`, and puts them back when `write_overlay` raises (`write_atomic`, formerly private `_atomic`).
- Step 4 (row 1): F4 wrap in `DedupConfigError`; S4 `vram_check` (`dedup/vram.py`, `run.py` `_search` + `vram_guard`, counts under `pairs.counts["vram"]`); F1/F2 `docs/dependencies-and-environments.md`; F3 and the F4 open question as N156 rows 9 and 10; S4 doc sentence; N150 sentence on `config_hash`.
- Step 5 (row 5): reproduced, cause found, fixed in `gpu_pass/fetch.py` (below).
- Step 6: test sets, mutants, lint (below).

## Confirmed cause per row (final)

| Row | Cause (confirmed) | Fix | Test that fails before |
| --- | --- | --- | --- |
| 1 F1, F2 | run guide used bare `python` and had no uninstall step | `PY=.venv/bin/python`, `PYTHONNOUSERSITE=1`, `pip uninstall -y faiss-cpu faiss-gpu` before the install | doc only (no test) |
| 1 F3 | N156 row 4 covers `copyFrom` (single GPU, replicate); the shard cloner path was not read | N156 row 9 "Assumption" (no network: `GpuCloner.cpp` not read) | doc only |
| 1 F4 | the clone is the first call that knows a factory has no GPU implementation and runs after train and add | the failure becomes a `DedupConfigError` naming the factory and "after the corpus was trained and added"; docstring, S4 doc and N156 row 10 state the limit (no probe clone, PM answer 1) | `test_t011b_a_factory_with_no_gpu_clone_is_refused_after_train_and_add_naming_the_factory` (mutant M7 killed) |
| 1 `vram_check` | S4 never used `runtime.vram_check` although `reads.py` lists it for S4 | `vram_guard` around the search phase, `compute: gpu` and `before: true` only | `tests/dedup/test_tfupc_vram_check.py` (14 tests; M4, M5 killed) |
| 2 N1 | `one_build` compared the whole-block `config_hash`; the scenario row has no split identity | compare `gold_fingerprint` only; the guard it stood for is `content_splits` | `test_a_different_config_hash_alone_is_no_reason_to_refuse` and (PM condition) `test_scenarios_of_two_configs_that_split_one_content_both_ways_are_still_refused` (2 kinds; M2 killed) |
| 2 N2 | `write_report` removed and rewrote the record before `write_overlay`; a refused overlay was restored but the record was not | `check_overlay` first; old record bytes restored on any exception; a record that did not exist stays | `test_a_refused_rerun_of_the_same_run_id_leaves_the_record_and_the_overlay_loadable`, `test_an_overlay_that_does_not_load_back_restores_the_old_record_too` (M3 killed), `test_a_failed_first_run_keeps_its_report_as_evidence_of_the_failure` |
| 3 | `obj()` meta parameters named like profile keys; `Obj` without `__post_init__` | see Step 1 | `test_a_profile_key_may_carry_any_plain_name_including_the_old_meta_names` (6 names), the two refusal tests (M1 killed) |
| 4 | whole-directory `copytree` of three trees | `copy_tracked` | `test_only_the_files_git_lists_are_copied_and_an_ignored_file_never_is`, `test_git_failing_fails_the_test_...` (M8 killed). Note: `*.local.yaml` is not Git-ignored in this repo (`git check-ignore` rc 1); the test uses its own scratch repo and an ignore rule |
| 5 | **Windows race, production code.** A waiter's `inspect_file` met the owner's `os.replace(part, dest)`: `PermissionError`, kind `unreadable`; `fetch_file` raised "never overwritten" for any kind but `missing`, so the waiter thread died (outcomes list one short). Reproduced: 2 of 120 repeats of the test body with 16 CPU burners and `-n 2` (captured thread traceback, quoted: `ArtifactError: models.siglip2-so400m.files['weights.bin']: the file cannot be read (PermissionError); the file is never overwritten, remove it to download again`, raised at `fetch.py:490`; the log file itself was deleted by my own later `rm` before the rerun); with the fix 0 of 120 under the same load. H2 (read timeout) was not seen | `unreadable` is judged only under the claim: a waiter treats it like a missing file (claim held by another: it waits and looks again through the existing poll and deadline); the claim holder re-inspects alone and refuses an unreadable or wrong file as before. No retry added, no sleep changed | `test_a_file_that_is_unreadable_for_a_moment_while_another_owner_installs_it_is_waited_for` (labelled double of the Windows moment; M6 killed), `test_a_file_that_stays_unreadable_with_no_other_owner_is_refused_and_leaves_no_claim`; the original test now collects thread exceptions and asserts none |

## Class sweep (final)

| Row | Sibling | Result |
| --- | --- | --- |
| 2 N1 | `GroundTruthSettings.config_hash` | whole block; its only reader of equality was `one_build` (changed); the column stays as provenance |
| 2 N1 | `GroundTruthSettings.stage_hash(kind)` | scoped per scenario by design; no defect |
| 2 N1 | `Config.config_hash()` (decision rows, fit record) | provenance only, never compared; no defect |
| 2 N1 | fit experiment digests | include the data they read (health also the embedding model); no defect |
| 2 N1 | S4 stage hashes | scoped; `runtime.vram_check.**` is read by S4 (`reads.py`) and the new guard reads it, but it stays out of every stage hash by design (not a result) |
| 2 N2 | other writers that replace a record before the thing citing it | `write_report` only (one call site, `run_fit`); the S3/S4 stages commit state files last through storage |
| 3 | `obj()` keywords shadowing a field | none of the 8 call sites passed a field named `optional`/`retired`; now impossible by construction; `rg "^def .*\*\*"` in `profile/`: `obj` is the only `**fields` builder |
| 3 | other dead entries | `optional` names that are no field: none (checked by import) |
| 4 | tests copying a whole directory of the repository | only the two fixtures fixed; `tests/ground_truth/test_gt_config.py:67` copies a temporary gold folder and `tests/profile/test_canonical_and_cli.py:222-223` copy two named files: not in the class; `tools/agent-workflow/tests` already used `copy_tracked` |
| 5 | threaded or multi-process download tests | 582/588 (two owners, event gates): same race, fixed in code; the 616, 730, 879 single-thread tests are gated by events; 796 and 897 (spawned processes): same race, fixed in code; 939 the flaky one (now collects errors); 972 `max_active > 1` assumes the requests overlap within the 0.25 s hub delay: unchanged, no failure seen, listed under Noticed |

## Checks (project `.venv` of the main checkout, `PYTHONPATH` = worktree `src`, every run through `test_slot.py`, `-n 2`)

- `tests/fit`: 238 passed. `tests/dedup`: 194 passed. `tests/gpu_pass`: 507 passed, 7 skipped. Configs sweep files run one by one: `tests/vlm/test_vlm_secret.py` 14 passed 1 skipped; `tests/router/test_s6_settings.py` 60 passed; `tests/flags/test_s5_storage_inputs.py` 8 passed; `tests/ground_truth/test_gt_profile.py` 3 passed; `tests/ground_truth/test_t020b_pins.py` (the digest-pin suite) 27 passed. `tests/profile` (includes `test_config_key_effect`): 1563 passed, 2 skipped in 1096 s.
- `test_evidence_hash_scopes` and `test_json_depth`: not found in this tree (only named in `tools/agent-workflow/brief_lint.py`); not run.
- Mutants on scratch copies (import origin asserted): M1 to M8 all KILLED (M1 Obj post-init, M2 N1, M3 N2 restore, M4 no after-check, M5 no wait, M6 unreadable final, M7 F4 wrap, M8 row-4 copytree).
- Lint from the worktree root: `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `398 files already formatted`; `python -m mypy`: `Success: no issues found in 369 source files`; `python -B -m curation.profile.export --dir contracts/schemas --check`: exit 0, no output.

## Research evidence

| Question | Source | Finding | Class |
| --- | --- | --- | --- |
| Which exception does the faiss clone raise for an unsupported index | none read (no network, no GPU build) | the wrap catches `RuntimeError`, the type faiss's own tests in this repo double and N135/N156 row 8 observed for `extract_index_ivf` on Flat/HNSW; the real type on the GPU build is unverified | assumption (`not_run`) |
| What a CUDA process leaves resident | none read | assumed to stay until exit: `tolerance_mb` must absorb it; first real run decides | assumption (`not_run`) |
| Windows `PermissionError` while a reader meets `os.replace` | experiment: 2 of 120 repeats failed with the traceback quoted above (log not kept) | reproduced on this machine | experiment |
| `git ls-files --cached --others --exclude-standard -z -- <prefix>` semantics | `tools/agent-workflow/tests/conftest.py` (same call) and `tests/profile/test_tracked_copy.py` on a scratch repo | lists tracked and untracked-not-ignored, skips ignored | experiment |

## Configuration audit (final)

| Value | Path | Validation | Example | Override test and refusal test | Class |
| --- | --- | --- | --- | --- | --- |
| wait for a free GPU before the S4 search | `runtime.vram_check.before`, `.wait_timeout_s`, `.poll_s` | existing (`gpu_pass/settings.py`) | base and dev examples | override: `test_a_busy_device_is_waited_for_with_the_profile_poll_...` (poll 0.25, timeout 60), `test_without_the_before_check_nothing_is_read_at_all`; refusal: `test_a_device_that_stays_busy_ends_at_the_wait_timeout_...` plus the existing settings refusals (`tests/gpu_pass/test_gpu_settings.py`) | Configurable |
| VRAM returned after the search | `runtime.vram_check.after_must_match_baseline`, `.tolerance_mb` | existing | same | override: `test_a_tolerance_at_the_growth_accepts_it`, `test_without_the_after_check_the_devices_are_not_read_again`; refusal: `test_a_device_that_did_not_return_...`, `test_a_tolerance_below_the_growth_refuses_it` | Configurable |
| probe command timeout | `runtime.vram_check.query_timeout_s` | existing | same | override: `test_the_default_probe_is_nvidia_smi_with_the_profile_query_timeout` (7 reaches the probe); refusal: existing settings test (`<= 0`) | Configurable |
| devices checked and the budget | `runtime.gpus`, `runtime.vram_budget_gb` | existing | same | override: `test_only_the_configured_devices_are_checked`; refusal: `test_a_configured_device_the_probe_does_not_list_is_refused` | Configurable |
| the check only on a GPU search | `dedup.candidate_search.compute` | existing | same | override: the `gpu` runs above; the cpu run `test_a_cpu_search_never_reads_the_devices` | Configurable |
| `GIT_TIMEOUT_S` 120 | `tests/tracked_copy.py` | n/a | n/a | n/a | test-only (safety-bound for a hung `git`) |
| underscore meta names of `obj()` | code-internal, not a profile key | n/a | n/a | `test_the_meta_parameters_still_mark_optional_and_retired_keys` | protocol-bound (builder API) |

No changed key lacks an override row and a refusal row; no new profile key, no new default.

## Noticed, not done

- `tests/gpu_pass/test_download.py` `test_files_of_one_run_are_fetched_concurrently...`: `hub.max_active > 1` assumes the requests start within the 0.25 s hub delay; no failure seen.
- `*.local.yaml` is not Git-ignored (AGENTS.md template text and this brief's row 4 assume it is): PM to decide on a `.gitignore` line.
- The pre-existing S4 `vram_check` placement is in process: a real GPU run will show the CUDA context of the process in the after reading; `tolerance_mb` must cover it (documented in `docs/stages/S4-dedup.md`).
- `docs/execution.md` / `docs/implementation-notes.md` not updated (docs once, at acceptance); text for them is the Result section above.

### Fix 1 (review of `5eb953a..30ba2fa`: R1, R2, both P3, row 2 N2 only)

Step 0: unknowns none (the PM named the files and both fixes). Plan: the overlay restores itself on any exception (`overlay.py`); `run_fit` starts its `try` before `write_report` (`run.py`); one failing-before test per finding; then `tests/fit`, lint, mypy. Finish line: both tests fail on `30ba2fa` and pass now; `tests/fit` green; lint and mypy clean.

- Step 1 (R1): `write_overlay` restores `old` on `BaseException` and still wraps `ProfileError`/`FitError`/`KeyError` in `FitError`.
  Test `test_an_interrupt_during_the_overlay_reload_restores_the_overlay_and_the_record` (`KeyboardInterrupt` in `load_profile`; the second run adopts 0.99, so a new overlay left behind differs from the old one).
- Step 2 (R2): the `try` in `run_fit` now spans `write_report` and `write_overlay`; the except puts the old record bytes back.
  Test `test_a_report_that_fails_after_deleting_the_old_record_gets_the_old_record_back` (double clears the record, then raises `OSError`).
- Failing before: against the `30ba2fa` sources (scratch copy, `-o pythonpath=`, because `pyproject.toml` `pythonpath` otherwise wins) both new tests fail (overlay bytes differ; record file missing); on the fix both pass. Mutants on scratch copies: M1 overlay `except` narrowed back, KILLED (R1 test); M2 record restore inverted, KILLED (3 tests). `tests/fit` 240 passed (`-n 2`, through `test_slot.py`).

Class sweep (every write of `run_fit` from the first deletion to the final reload; pair = overlay + record on disk):

| Step | Failure | Pair after the fix |
|---|---|---|
| `check_overlay` (pure) | `FitError` header clash | untouched, consistent (unchanged) |
| `write_report`: `clear_owned` deletes the old record | any exception, `BaseException` included | old record restored, overlay untouched: consistent (R2) |
| `write_report`: new `fit_evidence.md` / `fit_result.json` (`FitConfigError` at `evidence.py:202`, lock, I/O) | any exception | old record restored: consistent (R2) |
| `write_overlay`: `.part` write or `os.replace` | any exception | overlay not replaced; record restored: consistent |
| `write_overlay`: reload | `ProfileError`/`FitError`/`KeyError` | `FitError`; overlay and record restored (unchanged) |
| `write_overlay`: reload | any other, e.g. `KeyboardInterrupt`, `MemoryError` | overlay restored by the new `except BaseException`, record by `run_fit`: consistent (R1) |
| any step, no old record existed | any exception | the new report stays as the evidence of the failed fit (approved N2 rule) |

Not covered, named: a second interrupt or an I/O error while the restore itself writes; a partial old record (one of the two files) is restored file by file, not completed.
Config audit: no key, hash, schema or literal added or changed (restore paths only); rows unchanged. Noticed, not done: none.

## Handoff

- **Current status:** built and checked on CPU doubles; faiss GPU behaviour, a real S4 VRAM check and the real Windows race beyond the repro are `not_run` or doubled as stated; nothing committed; no process of mine left running (burners stopped, pids in `.tmp/T-FUP-C/burn_pids.txt`).
- **What was already done:** rows 1 to 5 as above.
- **What the next agent must do:** PM deletes `tests/gpu_pass/test_zz_scratch_repeat.py`, reviews, commits; the user's first real GPU run sets `tolerance_mb` and judges the faiss clone and the shard `nprobe` (N156 rows 9, 10).
- **What must not be repeated:** a probe clone of the untrained index; a retry or longer sleep for the download test; importing across test trees; treating `*.local.yaml` as ignored.
