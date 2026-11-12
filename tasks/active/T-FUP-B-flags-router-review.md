# T-FUP-B: S5, router and review rows of the review follow-up list

Status: Step 0 written, waiting for PM approval (no runtime edit yet). Brief: the PM's `[NEW TASK: T-FUP-B]` message. R-IDs: R-001, R-002, R-003, R-009, R-011/R-013, R-031, R-034. Worktree `.tmp/worktrees/fupb` (branch `fupb`, from main 5eb953a). Trivial: no. Research evidence for source-read facts: the review reports `.tmp/pm-archive/t008c/r8c/review.md`, `.tmp/pm-archive/t012-s5/r1/retest.md`, `.tmp/pm-archive/t012-s67/r2/review.md` (Retest, "Residual"), `.tmp/T-012/piece3-review-r1.md`, each re-read against the code below.

## Task brief

- **Task name:** T-FUP-B. **Role:** dev (Claude Code, Sonnet 5.5; effort not set by me). **Preloaded skills:** config-audit, handoff-report.
- **Expected output:** rows 1 to 5 of the brief fixed with a test that fails before, or closed with a cited reason; Configuration audit; test sets, ruff, ruff format, mypy quoted.
- **Constraints:** no GPU, no model load, no network, no Git writes, nothing under `.secrets/`; scratch `.tmp/T-FUP-B/`.
- **Ignored evidence paths:** None (no verdict depends on a Git-ignored file; the reviewer reports above live under the main checkout's `.tmp/`).

### Research required before code

- ORT `gpu_mem_limit` of the CUDA provider options (only if Q2 is approved): semantics (arena only, not the context), type, installed version 1.31.1 source or docs; note in `docs/note/` (N158 exists for the CUDA EP).
- Nothing else external: every other row is project code.

## Step 0

### Confirmed root causes (read from the code at 5eb953a; the labels are the reviewers')

| Row | Root cause as the code shows it | Plan | Class sweep (planned) |
| --- | --- | --- | --- |
| 1 F1 | `gpu_pass/settings.py:323` `hash_view` holds `min_nsfw_level`; the only hash test moves `run_on.mode` and the cut together, so deleting the entry survives (reviewer's mutant m1). Cause: the test varies two keys at once. | Add the row that changes only the cut, same mode, and asserts a new hash. | Every key of the nudenet `hash_view`: one test row per key that changes only that key (list each). |
| 1 F2 | `adapters/onnx_detector.py:68-71` comment says torch `lib` only; installed `ort.preload_dlls` (source, `onnxruntime/__init__.py:371-507`, read by the reviewer) also falls to the default DLL path and prints to stdout. The provider check after the session already refuses a wrong DLL. | Comment states the fallback and the stdout print; no code change. I will re-read the installed source before writing the comment (I have not yet). | Other `getattr(ort, ...)` or preload sites: grep. |
| 1 F3 | `docs/stages/S5-soft-flags.md:15` sentence "or NudeNet did not run on the image (gate, head off): uncertain (review)" read literally sends every gated-out image to review. S5 code for the combination is not built (the doc says so); `flags/filters.py` only counts `scored_by` per image. Doc-only, **but it fixes what a gated-out image maps to: Q1.** | Reword after Q1. | Same sentence in `docs/stages/S2-gpu-pass.md`, `contracts/README.md`, `configs/*.yaml` comments, `tasks/` plan text: grep and list; plus the "no `suggestive` class writes no row" case. |
| 1 F4 | `onnx_detector.py:63-72` builds the CUDA provider with `device_id` only; `peak_vram_mb` is None, so `VramBudgetExceeded` cannot fire and `vram_gb` is a declaration (`pack_groups`). Behaviour change: **Q2.** | Per Q2. | Every other adapter that can hold VRAM unseen by torch (grep `peak_vram_mb`). |
| 1 F5 | `profile/rules.py:746` `_vram_zero` and `profile/model.py` (`onnx` optional for every adapter): the stage refuses (`gpu_pass/settings.py:528-552`: `onnx` required by `onnx_detector` and refused by the others; one file; fp32; mean/std; `metric` rule) but `curation validate` accepts; the `_vram_zero` adapter test has no test (mutant m3). | Add profile cross rules mirroring the stage (onnx presence both ways); a test per rule and one for the `_vram_zero` adapter branch; regenerate `contracts/schemas/profile.v0.schema.json` with the project generator. | Every check in `gpu_pass/settings.py` `_model`/`_detector_head`/`_onnx` that the profile does not repeat (the reviewer names `run_on.mode: all` with a non-null cut and a map with no explicit class): table in the task file, each mirrored or closed with a reason (some need cross-block reads: closed if the profile cannot see both blocks). |
| 1 worker | `gpu_pass/run.py:252-270`: the timeout path appends the reason to `last_error`, kills the worker, then the dead-worker path calls `attempt_failed(died, "worker N died with the shard in progress")`, so the shard's failure text hides the timeout. The clock starts at hand-out, so a cold spawned worker's model load counts; `tests/gpu_pass/gp_helpers.py:161` `shard_timeout_s: 60` is tight under load (the failing run took 147 s against 56 to 68 s). | Remember which workers were killed for the timeout and report "held shard longer than `gpu_pass.shard_timeout_s`" as the shard's failure; the spawned-worker test uses a larger test-only `shard_timeout_s` (a test value, not a source constant). Test: a stuck worker double produces the timeout text. | Other places that call `attempt_failed` with a generic text after a deliberate kill (teardown, stop). |
| 2 `_band` | `flags/settings.py:163` `_band` repeats every range check of the profile except `phash_hamming_max < features.phash_bits` (only `profile/rules.py:453` has it), so a caller that builds values directly gets a vacuous band. `from_values` does not read `features.phash_bits`; `reads.py:157` lists S1 and S4 as its readers. | Read `features.phash_bits` in `FlagsSettings.from_values`, pass it to `_band`, refuse equal or larger with the dotted key; add `S5` to the `ReadRule` and the value to the `flags` stage hash (the config-key-effect test requires a read key to reach the hash): **Q3.** | Every other check the profile rule repeats for S5 keys: list. |
| 3 R1 | `vlm/stage.py:502` builds a `vlm_calls` row from a stored answer with the original `attempts_sent`; `contracts/README.md:37` does not say so. | One sentence in the contract (no code change: no consumer sums it). | Other columns copied from the paid attempt into a reused row. |
| 3 R2 | `vlm/stage.py:~615` `wave_size` sums `max_concurrency` over **all** `settings.vlm.backends`, including ones no role uses, so the "one wave = pool width" bound can exceed the pool in use. I will read `VlmClient` to confirm that its pool is per used backend before changing. | Sum over the backends the two roles use; test with an unused backend of a different width. | Other sums over `backends` in `vlm/`. |
| 3 R3 | `AnswerStore.load` stops at the first missing shard number; one owner per data root. Already documented as decision 92 (reviewer: "known, documented"). | **Close with the citation**, no code. | n/a |
| 4 | `review/export.py:300-322`: `concepts` is filled only from the item's route. An item with no route (`unprocessed`, `too_large`: no content, no cluster; also a representative the router left `REPRESENTATIVE_UNROUTED`) gets `concepts = []`; `review/import_.py:82` then sets `tags_required=False`, so a `keep` with no tags is accepted and S8 tags nothing. No image is lost (R-001 holds). | For a folder-mode item with no route, list its **own folder concept**: the concept row of its source whose `folder` equals the item's folder (`relative_path.rpartition("/")[0]`, the value S2 stores as `files.folder` and S3 stores as `concepts.folder`; structure, not a rule), `role: own`, `p_present: null`. Free-style items keep `[]`. A folder with no concept row (not expected) keeps `[]` and is counted in the report as a warning. Tests: unprocessed and too_large folder items export the own concept; a `keep []` is then refused; a free-style item still imports `keep []`. | Every no-route item kind: `unprocessed`, `too_large`, `invalid`-class statuses that cannot reach review (check `_UNDECIDED`), unrouted representative, a free-style item. |
| 5 | The shard id `shard_id_for(REP_STAGE, ALL_SHARD)` is spelled in `flags/run.py:218`, `router/inputs.py:38` (`REP_SHARD`, used at 145 and 209) and `decision/inputs.py:212, 255` (`self._state(REP_STAGE, ALL, ...)`, a different spelling through `ALL`). | `rep_shard_id()` in `flags/tables.py`; the three modules call it; `router/__init__.py` keeps exporting `REP_SHARD` only if a caller needs it. | Every reader of the rep shard id, including `flags/inputs.py` CLUSTERS (a different stage, left) and tests that spell it. |

### Questions (ranked; default if the PM does not answer: the recommendation)

1. **F3, what a gated-out image maps to (product meaning).** Recommend the reviewer's wording: NudeNet absent while the classifier is at explicit: `uncertain` (review); NudeNet absent while the classifier is below explicit (gate skipped it, or the head is off): the classifier alone decides (no explicit flag; a classifier suggestive still gives `nsfw_suggestive`); a missing NudeNet row stays "not run, never not explicit". The doc names `nudenet_suggestive` as absent when the map has no suggestive class. The rule is written in the doc only; S5 code for NudeNet is not built and is not in this task. OK?
2. **F4, `gpu_mem_limit`.** Recommend: pass `gpu_mem_limit = vram_gb` (GiB, as `pack_groups` reads it) in the CUDA provider options, so the declared budget caps the ORT arena; a cap too low makes ORT fail visibly (an error, never a silent fallback). No new profile key; the CUDA context stays outside the cap (documented). Alternative: keep it a declaration and close F4 with the docstring as the reason. Which?
3. **`_band`, hash impact.** Recommend: read `features.phash_bits` in S5, add it to the `flags` stage hash and to the read rule. Cost: the `flags` stage hash changes, so an existing run's S5 reruns once (unreleased tables); digest-pin suites and `test_config_key_effect` need the new key. Alternative: close with the reason "the profile rule is the entry; S5 is reachable only through the loader". Which?
4. **Row 4, which concept to list.** Recommend the item's own folder concept (above), found by folder equality. Alternative (not recommended): list every concept of the source, which invents a candidate set. OK?
5. **Worker timeout test value.** Recommend 300 s in the test helper (test-only), since the production default is a profile value. OK?

### Unknowns and failure modes

- Schema export and profile tests are slow (the T-008c run took 42 min combined): run each tree separately with `-n 2`; regenerate the schema once.
- `tests/nsfw` does not exist; the T-008c tests are `tests/gpu_pass/test_t008c_*.py` and `tests/profile/test_t008c_profile.py`: both run.
- A new profile cross rule can refuse a currently valid example profile or a test fixture: the examples are run through `curation validate` after the change.
- Row 4 changes the batch content for unsent items; batches already exported keep their old rows (the export digest binds only settings), a resumed run would not re-export them: documented as a behaviour note, not migrated.
- The `flags` hash change (Q3) touches digest-pin suites (`test_evidence_hash_scopes`, `test_json_depth`, configs sweep).

### Finish checks mapped to the done check

Per row a test that fails on 5eb953a (run before the fix on the same test file), one mutant per fixed row on a scratch copy; test sets: `tests/flags`, `tests/router`, `tests/review`, `tests/decision`, `tests/vlm -k s7s`, `tests/gpu_pass`, `tests/profile` (each separately, `-n 2`, through `test_slot.py`); `ruff check src tests`, `ruff format --check src tests`, `python -m mypy` quoted.

## Configuration impact (candidate; final after Q1 to Q5)

| Setting | Schema / profile source | Change |
| --- | --- | --- |
| `features.phash_bits` read by S5 (Q3) | `profile/model.py` (exists), `reads.py` row gains `S5`, `flags/settings.py`, `flags/run.py` hash keys | S5 refuses a band at or above the bits; stage hash input |
| `models.<id>.vram_gb` as the ORT arena cap (Q2) | exists (`gpu_pass/settings.py`) | now enforced for `onnx_detector` on `cuda` |
| `models.<id>.onnx` presence by adapter (F5) | `profile/rules.py` (new cross rules), schema regenerated | `curation validate` agrees with the stage |
| `gpu_pass.shard_timeout_s` | exists; test helper value only | none in source; the timeout text changes |
| Review batch `concepts` for a no-route folder item | derived from existing S3 `concepts` | contract text updated |

No new profile key is planned. Retained literals touched: the `/` separator in `rpartition("/")` is the decode table's own storage convention (`protocol-bound`, already used by `decode/tables.py:106`).

## Steps

PM answers (2026-11-12, QA FEEDBACK, PM decisions pending user review): Q1 recommended wording, cite decision 143; Q2 the alternative (`vram_gb` stays a declaration; docstring and S2 doc say the ORT arena is outside the budget check; no `gpu_mem_limit`; a GPU follow-up for the PM); Q3 recommended (S5 reads `features.phash_bits`, read rule and `flags` hash, one S5 rerun accepted); Q4 recommended (own folder concept by folder equality, `role: own`, `p_present: null`; free-style `[]`; no concept row: `[]` and a counted warning); Q5 300 s test-only. R2: confirm the client pool first.

Build order: row 5, row 2, row 4, row 3, row 1. Scratch and logs are under `.tmp/T-FUP-B/` (removed at handoff, small reports kept).

### Row results

| Row | Result | Change | Test that fails on 5eb953a (current tests against HEAD source, `failbefore.sh`) |
| --- | --- | --- | --- |
| 5 `rep_shard_id()` | fixed | `flags/tables.py` helper; `flags/run.py`, `router/inputs.py` (`REP_SHARD`), `decision/inputs.py` (new `_rep_state()`) call it | `test_s6_the_representative_state_is_found_under_the_id_the_writer_commits` (import error before); mutant M6 |
| 2 `_band` | fixed | `FlagsSettings.phash_bits` read from `features.phash_bits` (integer >= 1, refusal names the key); `_band` refuses `phash_hamming_max >= phash_bits`; `phash_bits` in `flags_hash`; `reads.py` row gains `S5` | `test_s5_settings` refusal rows (144 of 144, `features.phash_bits` 0 and text, absent `features`), override rows (64; band 143 accepted), `test_s5_every_key_flags_reads_changes_its_stage_hash[features.phash_bits]`; 7 failures before; mutants M4, M7 |
| 4 no-route folder item | fixed | `review/export.py` `_own_folder_concept` (folder equality on `relative_path.rpartition("/")[0]`, source mode `folder`), `ExportReport.no_folder_concept` and `warnings`; contract text | export: unprocessed and too_large folder items list `("a", 1, own, None)`, `cats` and `birds` own concepts, `misc/` and free-style list none and the counter is 1; import: `keep []` refused, `keep ["Dog"]` tags the item; 7 failures before; mutant M5 |
| 1 F1 | test added | `test_t008c_the_gate_cut_alone_changes_the_stage_hash` (the code was right; the test was missing) | passes before by design; mutant M1 (hash_view without `min_nsfw_level`) KILLED |
| 1 F2 | comment | `onnx_detector.py`: search order of `preload_dlls` read from the installed 1.31.1 source (torch `lib` on Windows, nvidia site-packages, default DLL path; prints to stdout) | n/a (comment) |
| 1 F3 | doc | `docs/stages/S5-soft-flags.md` combination sentence (decision 143): below the gate or head off, the classifier alone decides; classifier at explicit and NudeNet absent is `uncertain`; a map without `suggestive` is "not run" for that level | n/a (doc; S5 code for NudeNet is not built) |
| 1 F4 | closed as a declaration (PM) | `onnx_detector.py` docstring and `docs/stages/S2-gpu-pass.md`: the ORT CUDA arena is outside the VRAM budget check, no `gpu_mem_limit`; GPU follow-up for the PM | n/a |
| 1 F5 | fixed | `profile/rules.py`: `onnx_block_matches_adapter` (both directions, one file, fp32, resize squash or pad, null mean and std) and `nudenet_head_consistent` (explicit class, cut null iff mode all, gate needs the classifier head; only while the head is enabled); `profile.v0.schema.json` regenerated (`x-cross-field-rules`, `--check` exit 0); the `_vram_zero` adapter branch has its own test | 12 profile failures before; mutants M2, M8 KILLED |
| 1 worker | fixed | `gpu_pass/run.py` `drive`: a worker killed for the timeout is remembered (`timed_out`, which also stops the repeated kill) and the shard's failure says "killed: ... ran longer than gpu_pass.shard_timeout_s (N s, model loading included)"; `gp_helpers.py` `shard_timeout_s` 60 to 300 (test-only) | `test_a_hung_worker_is_killed_after_the_shard_timeout...` asserts the text; fails before; mutant M3 KILLED |
| 3 R1 | doc | `contracts/README.md` `vlm_calls.attempts_sent`: a reused row repeats the paid attempts, so a sum over rows double counts; sum `vlm_answers` | n/a |
| 3 R2 | closed, cited reason | `VlmClient` sizes its transport (`client.py:144`) and its thread pool (`client.py:280`) from the sum of `max_concurrency` over all `settings.backends`, the same sum as `wave_size` (`stage.py:617`): "one wave = pool width" holds by construction; summing only the used backends would make a wave smaller than the pool | n/a |
| 3 R3 | closed, cited reason | known and documented (decision 92; the reviewer: "known, documented") | n/a |

### Class sweeps

- F1 (every key of the nudenet `hash_view`): `class_levels` changes the hash alone (existing row); `run_mode` and `min_nsfw_level` are coupled by the validator (mode `all` needs a null cut), so the cut alone is testable only inside the gated mode (new test); the `onnx` provider and `input.size` have their own rows. Nothing else is hashed.
- F2: one `preload_dlls` call site (`onnx_detector.py`); no other `getattr(ort, ...)`.
- F3: the wording appears only in `docs/stages/S5-soft-flags.md` (grep over docs, contracts, configs, plan).
- F4: every other adapter's `peak_vram_mb` is torch-based (`pyiqa_metric`, `siglip2`, `sscd`, `hf_classifier`, `qwen3vl_embedding`, `siglip2_text`); only `onnx_detector` returns None.
- F5 (checks the stage makes that the profile did not repeat): `onnx` presence both ways, one file, fp32, resize/mean/std: mirrored. `run_on` mode against cut, explicit class, gate needs the classifier head: mirrored (enabled head only, as the stage). `vram_gb` zero: existed, now tested on its own. Not mirrored, with the reason: `class_levels` names against the artifact (needs the loaded file, a pass-time check by design); a sentinel cut in gate mode (a template may hold `fit_from_gt`: `test_t008c_the_cut_points_may_stay_unfitted_in_a_template` and the `gated, unfitted` override row accept it; the stage refuses it at run time); `gpu_pass.heads.nudenet.model` in the registry (already a profile key check).
- Worker: the other `attempt_failed` texts carry the worker's own error or exit message; `teardown` terminations are not shard failures.
- `_band`: every other range check of the band was already repeated in `_band`; the width was the only one missing.
- Row 5, readers of the rep shard id: `flags/run.py`, `router/inputs.py` (two reads through `REP_SHARD`), `decision/inputs.py` (two reads, now `_rep_state()`); `flags/inputs.py` reads S4's clusters stage (another stage, left); tests spell it through `shard_id_for` and now also `rep_shard_id()`.
- Row 4 (no-route kinds): `unprocessed`, `too_large` (tested), an unrouted representative (same code path: `routes.get` is None), free-style (none, tested), a folder with no concept row (counted, tested). `non_image`, `invalid` and duplicates are never exported.

### Checks run (on the worktree, `-n 2` through `test_slot.py`, one tree per command)

- Fail-before: flags 7 failed, review 7 failed, router collection error (import), profile 12 failed, spawn 1 failed, all on the HEAD source with the new tests.
- Pass: flags 200, router 164, review 88, decision 146, profile 1562 (+2 skipped; includes the configs sweep, `test_config_key_effect` and the schema export), gpu_pass 506 (+7 skipped), fit 233, dedup 179. `tests/nsfw` does not exist. `test_evidence_hash_scopes` and `test_json_depth` are not in this tree at 5eb953a (only `brief_lint` mentions those names): `not_run`, nothing to run. No digest pin moved: the `flags` stage hash is computed at run time from the profile; the only pins on it are the `test_s5_every_key...` rows, extended by one. `tests/vlm` not run: only `contracts/README.md` text changed there.
- Final rerun on the final bytes (two formatting-only edits came after the first runs): see the Final section below.
- Mutants on a scratch copy (8, the brief asked for about one per fixed row): M1 to M8 all KILLED (M3 and M4 re-run after a pattern fix).

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| Hash width the possible-duplicate band is bounded by | `features.phash_bits` (read by S5 now) | integer >= 1; band hash distance below it | `configs/curation.example.yaml` (144) | override 64 and band 143 accepted; refused: 0, text, absent, band 144 | Configurable |
| `flags` stage hash input | `features.phash_bits` | in `flags_hash` | n/a | `test_s5_every_key_flags_reads_changes_its_stage_hash[features.phash_bits]`; `test_config_key_effect` (profile tree, pass) | Configurable |
| `onnx` block by adapter, one file, fp32, resize, mean/std | `models.<id>.*` | profile cross rule `onnx_block_matches_adapter` (and the stage, unchanged) | both example profiles | accepted: the examples; refused: 8 cases in `test_t008c_profile.py` | artifact-bound (the detector's float32 graph, N157) |
| NudeNet head consistency | `gpu_pass.heads.nudenet.*` | profile cross rule `nudenet_head_consistent` | both examples (`mode: all`, cut null) | accepted: gated 1.5, unfitted; refused: no explicit class, cut with mode all, gated with null cut, gate with the classifier head off | Configurable |
| Worker shard timeout | `gpu_pass.shard_timeout_s` (unchanged) | existing | existing | existing rows in `test_gpu_settings.py`; the test helper value 300 is test-only | test-only |
| Review batch concept of a no-route folder item | derived from S3 `concepts` (no key) | folder equality; free-style none; unknown folder none and counted | n/a | `test_a_folder_item_without_a_route_lists_its_own_folder_concept...`, import test | protocol-bound (`/` of the stored path, as `decode/tables.py`) |
| `vram_gb` of an `onnx_detector` | `models.<id>.vram_gb` (unchanged) | existing; stays a declaration (PM, F4) | existing | existing | Configurable |

No new profile key. No hidden default added.

### Noticed, not done

- F4 follow-up for the PM: an enforced `gpu_mem_limit` for the ORT CUDA arena needs a GPU test.
- `ExportReport.warnings` is filled, but `src` has no caller of `review.export_review` yet (grep; only tests call it), so nothing prints it: the future `review-export` command should; not in scope.
- The S5 code for the NudeNet combination is not built; the doc says so.

### Final (on the final bytes, `.tmp/T-FUP-B/final_summary.txt` and `lint.txt`)

- flags 200 passed, router 164, review 88, decision 146, gpu_pass 506 (+7 skipped), `tests/profile/test_t008c_profile.py` + `test_schema_export.py` 488 passed. The full profile tree (1562 passed, 2 skipped), fit 233 and dedup 179 ran before two formatting-only edits (a comment moved in `flags/settings.py` and `gpu_pass/run.py`); not rerun.
- `ruff check src tests`: `All checks passed!` (exit 0). `ruff format --check src tests`: `392 files already formatted` (exit 0). `python -m mypy`: `Success: no issues found in 365 source files` (exit 0). `python -m curation.profile.export --dir contracts/schemas --check`: exit 0. `eol_check`: clean.
- Scratch removed; kept under `.tmp/T-FUP-B/`: `final_summary.txt`, `lint.txt`, `mutants_out.txt` (M3 and M4 were re-run after a pattern fix, both KILLED), `mutants.py`, `failbefore.sh`, `final.sh`, `env.sh`, `summary.txt`.
- No Git writes, no processes left running (all test runs were foreground or finished background jobs), nothing under `.secrets/`.

## Handoff

- **Current status:** rows 1 to 5 built and green; ready for review. Not committed.
- **What was already done:** all rows with fail-before tests (or cited closes: F2, F3, F4, R1 doc/comment, R2, R3), 8 mutants killed, test sets and lint above.
- **What the next agent must do:** review once; the PM ticks the rows of `T-FUP-p3-follow-ups.md` and records the F4 GPU follow-up; commit.
- **What must not be repeated:** the full profile tree (22 min) and the root-cause reading; `T-FUP-p3-follow-ups.md` untouched.
