# T-CLIPFIT

## Decode recovery Step 0 (R-004, R-031; decisions 737, 738)

- Unknowns: a per-unit timeout, persistent index state, or both may explain the failure. The original fit-4 profile must be checked before choosing a profile override. The canonical store must preserve committed shards and labels.
- Questions: none pending for CPU diagnosis within the approved scope.
- Plan: compare the two failure reports, inspect the configured unit boundary and historical settings, and reproduce the faulty publication on CPU. Apply the smallest supported fix, run the scoped checks, and complete the full decode in the existing store. Finish when every source index is committed and the PM has an exact continuation command.

### Decode recovery research and configuration impact

| Question | Source read | Finding | Class |
|---|---|---|---|
| What timed out? | PM's two `.tmp/pm-runs/clipfit-full*.out`, second decode JSON, `decode/run.py`, `storage/pool.py` | The retry reused all 72 shards. The full sweep and index loop is one write-map item at index 0. `inf` is the enclosing map cutoff after the item already returned past its own fixed deadline. | experiment and source-verified |
| Can the fit-4 timeout be restored? | Reconstructed `.tmp/T-CLIPFIT/historical.json`, with the fit-4 evidence hash already reproduced | Its effective `storage` block has no `map_timeout_s`. | experiment |
| How should a timeout apply? | `docs/execution.md` (Teardown clocks), `storage/layer.py`, `storage/pool.py`, `decode/index.py` | Map timeouts bound individual jobs. The pool already owns writer deadlines, cancellation and leases. An index commits and resumes independently by source and listing. | documented and source-verified |

- `curation.profile.model` validates `storage.map_timeout_s` (positive seconds) and `storage.write.parallel_writes` (positive worker count). Keep the effective full and smoke values (1.7 seconds and 4 workers). Put one fresh-shard sweep or one source/listing index write and sweep in each existing pool unit.
- `storage.write.orphan_min_age_s`, `runtime.resume` and `runtime.teardown_timeout_s` keep their existing validation, profiles and effect. Index and shard keys, state and attempt identity, roots and model settings are unaffected. Workers return results under the existing lease, and the coordinator updates the report only after both maps settle. A failure can leave committed indexes for normal resume.
- Must-fix (R-031): an all-shards-skipped pass can still time out every time if it repeats the same oversized publication unit. Preserve the writer fence and sweep-after-attempt on the index path. Audit other write-map callers for the same batching error.

### Decode recovery progress and evidence

- Root cause: a fixed 1.7-second storage-write unit included all shard sweeps and all image/reference index operations. The canonical retry had 72 skipped shards covering 13,542 listed entries. The post-failure store had 17 of 28 committed indexes and zero custody records. The pool reports `cutoff inf` after observing a late result when there is no enclosing deadline. The result still misses its item's finite deadline. The store has 11 indexes left to publish by normal resume.
- Fix: independent work units in the configured write pool, one per fresh shard sweep and one per source/listing index. Existing leases and writer fencing cover each unit. An index cleanup still runs after a write attempt. Report updates occur on the coordinator after both maps settle. No profile or state format changed.
- Bug-class audit: `git grep -n -F 'map_writes(' -- src/curation` found decode, export and the storage wrapper. Export already maps one manifest member per copy and publishes the latest pointer separately. Decode was the only pass batching independent writes into one element. Each index is an atomic artifact with its own resume identity and uses the existing index write and sweep.
- Canonical execution boundary: the worker host hook rejected canonical `workdir` with `host guard refused unexpected/invalid state: ValueError` (`identity` requires the worker's admitted cwd). The explicit sandbox escalation to write the canonical store returned `Rejected("approval request failed")`. The worker made no canonical data or profile changes.
- CPU live: the full input workload succeeded in an isolated store in 131.44 s, writing 72 shards and 14 image plus 14 reference indexes with zero sweep errors. The second decode took 7.56 s, skipped all 72 shards, preserved all attempt IDs and rewrote zero indexes. Both runs used the original input trees read-only, 4 storage writers and the 1.7 s storage bound. The isolated 0.3 s process reservation expired before any shard write, so the reproduction uses the CPU fixture's 5 s teardown setting. All 72 shard IDs and input digests and the decode stage hash `sha256:1806829282f896eb173c7dc6d5f37de2bdf5f44cbb103715fa005df34f5cff16` match the canonical report.
- Live command from the worktree (project environment described in this task): `& $py -B "$canonical/runs/t-clipstral-bakeoff-2026-12-06/drive.py" decode --profile .tmp/T-CLIPFIT/clipstral.decode-repro.yaml --project-root . --run-id clipfit-full-decode-repro --out .tmp/T-CLIPFIT/clipfit-full.decode.isolated.json`. Resume repeats this with `--out .tmp/T-CLIPFIT/clipfit-full.decode.isolated-resume.json`. SHA-256s `24cac3eb593309b78a79e2f2e3f5b6b607c887c99c6614a793df188f4a67dab8` and `b660654206ed006fc8fe69b0755c9844694a7c269bc84306288e56a87409adca`.
- CPU regression: `& $py -B tools/agent-workflow/test_slot.py -- $py -m pytest -p no:cacheprovider -q -n 1 --basetemp .tmp/T-CLIPFIT/b0 tests/stages/test_index_and_resume.py::test_a_resumed_pass_gets_a_write_timeout_per_source_index` passed in 6.88 s. Restoring the original coordinator in the scratch plugin with `-p clipfit_baseline --basetemp .tmp/T-CLIPFIT/bm` made the same test fail in 6.21 s with `unsettled storage-write map at cutoff 114057.746; unresolved indices [0]`.
- Targeted mutations: restoring the old coordinator, skipping fresh-shard sweeping and skipping index sweeping each failed their matching check. The latter two used `CLIPFIT_DECODE_MUTANT=skip-fresh-sweep` with `test_pass.py::test_a_sweep_that_keeps_failing_is_reported_and_never_fails_a_committed_shard` and `CLIPFIT_DECODE_MUTANT=skip-index-sweep` with `test_index_and_resume.py::test_an_index_write_that_fails_every_time_still_gets_its_leftovers_swept`. The scratch plugin imports via `PYTHONPATH` after the worktree source.
- Initial importer run: 457 passed, 1 skipped and 5 failed. Four reached Windows paths of 260–265 characters. The fifth injected a failure into the first index to publish. The image index attempt was already committed in `registry/state/decode_index` while the reference index failed. The tests now inject the failure in the main image index explicitly. The delta run shortens the base temp to `.tmp/cf/b`.
- An earlier overbroad batch pulled in consumers of shared helpers and was interrupted at about 11%. It emitted failure markers before teardown without attributable tracebacks. The direct importer, configuration and pin runs supersede that batch for the assigned scope.

#### Decode recovery completion report

- Direct decode/importer suite: `& $py -B tools/agent-workflow/test_slot.py -- $py -m pytest -p no:cacheprovider -q -rfE -n 1 --tb=short -m 'not gpu_smoke and not real_models' --basetemp .tmp/T-CLIPFIT/bd --deselect tests/stages/test_index_and_resume.py::test_a_resumed_pass_gets_a_write_timeout_per_source_index tests/stages tests/cli/test_curate_resume.py tests/cli/test_decision_chain_wiring.py tests/cli/test_decide_e2e.py tests/cli/test_fix3_structure.py tests/concepts/test_info_tree.py tests/concepts/test_source_roots_runtime.py tests/export/test_s9_adopt.py`. Initial result: 457 passed, 1 skipped and 5 failed in 327.04 s.
- Delta: reran the five failure node IDs from the direct suite plus `test_each_kill_point_between_the_marker_and_the_index_write_is_stale_or_still_true_and_a_resume_completes[before_the_final_index_state_file-final_image_index_commit-True]` with the same test-slot, `-n 1`, `-q -rfE --tb=short` and `--basetemp .tmp/cf/b`. Five passed in 10.87 s and only `test_adoption_after_minimum_size_change` still hit the path limit. That test switched to the stage suite's existing `root` and `inp` fixtures and passed in 3.94 s with `--basetemp .tmp/cf/a`. All five initial failures are resolved. The one platform skip remains. The index sweep mutant was rechecked against the corrected injection with `-p clipfit_baseline --basetemp .tmp/cf/m` and failed as expected, leaving three uncommitted image-index attempts.
- Config sweep, validation and digest pins: `$pins = @(git ls-files 'tests/**/test_*pin*.py')`, then `& $py -B tools/agent-workflow/test_slot.py -- $py -m pytest -p no:cacheprovider -q -rfE -n 1 --tb=short -m 'not gpu_smoke and not real_models' --basetemp .tmp/cf/c .tmp/cf/test_clipfit_configs.py tests/profile/test_examples_and_modes.py tests/storage/test_storage_config.py tests/apply/test_spool_retry.py tests/fit/test_t020b_fitted_binding.py @pins`. Passed 329 in 103.76 s, including all 20 shipped YAML profiles and missing/invalid timeout refusals. The full profile-directory run was interrupted while still in the extra key-effect tests. `test_config_key_effect` completion is `not_run`. This fix leaves the shipped and canonical profile keys unchanged.
- Static checks: `python -B -m ruff check --no-cache src/curation/decode/run.py tests/stages/test_index_and_resume.py tests/stages/test_adopt_minimum_fact.py` returned `All checks passed!`; the corresponding `ruff format --no-cache --check` returned `3 files already formatted`. `git diff --check` passed for the three files. GPU, canonical CPU completion, Linux execution and the whole repository test suite are `not_run`.
- Worktree report and CPU evidence remain under `.tmp/` and the task file. No commit or push. The only runtime file changed is `src/curation/decode/run.py`; the two test files cover the deadline, choose the intended fault-injection target and use the existing portable test roots.

#### Decode recovery configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal checks | Retained-literal class |
|---|---|---|---|---|---|
| Deadline for one sweep or one index | `storage.map_timeout_s` | Positive finite seconds in `curation.profile.model` and `StorageSettings`; each job uses the existing timed map | `configs/curation.dev.example.yaml` and staged `clipstral.yaml`, 1.7 s | `test_a_resumed_pass_gets_a_write_timeout_per_source_index`; `test_decode_write_timeout_refuses_missing_or_invalid_values` | configurable |
| Parallel publication and sweep workers | `storage.write.parallel_writes` | Positive integer in `curation.profile.model` and `StorageSettings`; the existing write pool supplies the worker count | Full staged profile, 4 workers | `test_a_non_default_value_reaches_the_settings`, `test_a_missing_key_is_refused_never_defaulted`, `test_a_wrong_or_unfitted_value_is_refused_with_its_key_path`, and the regression with 1 writer | configurable |

No runtime numeric literals were introduced. The sweep diagnostic format and listing identifiers are existing protocol-bound values. The isolated 5 s reservation allowance and the injected test durations are test-only settings. Stage contents, resume, orphan age and stop deadlines keep their existing identities and validation.

#### PM continuation and handoff

Use the environment and `Invoke-ClipfitStage` and `gpu_preflight` functions in **Canonical-root commands**. The metadata is already staged. Use the patched worktree import path for the canonical CPU resume until the patch is integrated:

```powershell
$env:PYTHONPATH = (Resolve-Path .tmp/worktrees/clipfit/src).Path.Replace('\', '/')
& $py -B $driver decode --profile $full --project-root . --run-id clipfit-full --out "$clip/clipfit-full.decode.recovered.json"
if ($LASTEXITCODE -ne 0) { throw 'clipfit-full decode failed' }
```

After the canonical CPU resume succeeds, use the approved full profile with the existing GPU preflight:

```powershell
gpu_preflight $full clipfit-full
foreach ($stage in 'gpu', 'concepts') { Invoke-ClipfitStage $stage $full clipfit-full }
```

- **Current status:** CPU decode and resume pass in the isolated store. Canonical resume is blocked from this worker by host admission and sandbox escalation.
- **What was already done:** Found and fixed the shared write deadline. Verified the exact canonical shard inputs and 28 individual index commits in the isolated run. No canonical data, profile, GPU stage or Git history was modified.
- **What the next agent must do:** Resume the existing canonical store from the PM checkout with the patched source, then run the two approved stages above after CPU success.
- **What must not be repeated:** Preserve the 72 committed canonical shards and fitted-label records. The oversized write unit does not require stale-state deletion, restaging or a storage timeout increase.

## Step 0 (approved by task command; R-004, R-006, R-007)

- Unknowns: fit input availability and identity, score provenance, pinned gold split, writer ownership and profile bindings may prevent a valid refit.
- Questions: none pending; if required embeddings are missing or mismatched, stop for the PM's GPU pass.
- Plan: inspect fit and evidence provenance and stored identities; reuse matching inputs and run the existing CPU fit writer; preserve SigLIP selections; update evidence, tests and docs; run requested checks. Finish when evidence matches profiles and required checks pass.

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

No runtime or profile values changed: required scored scenarios are missing. A future refit must bind `embedding.main_model.chosen`, `concepts.text_model`, query settings and embedding-bound `router.*` / `concepts.health.*` to Clipstral via `curation.profile.model` and `curation.profile.rules`; storage roots, device and resources must be selected by the PM for the scored scenario runs.

## Steps

- Research: original router fit used 14 gold/construction scenarios, the writer merges only fitted families, and its input loader requires committed S0/S3 tables. Next: locate matching Clipstral scenarios.
- QA follow-up: canonical `data/t022b-cal/ground_truth` contains all 14 exact scenario IDs from the original fit, with 936 image-extension files per scenario (13,104 occurrences). The canonical store also contains 14 ground-truth state records, existing concept-score state records, and both original agent-label runs. My previous statement that the original scenarios were missing was incorrect.
- Remaining: canonical store is read-only for this task; a separate writable store must preserve ground-truth states, labels and input identity before scoring. The pinned split has not been compared with these old scenario labels; bake-off uses two query forms, whereas the current dev example uses `name_and_description` with max pooling.

## Completion report

- **Work completed:** Step 0 and provenance research only; no profile, runtime, evidence or test changes.
- **Result and evidence:** `evidence/fit/routerv1-fit-4/fit_evidence.md` lists 14 scenarios and SigLIP router calibration; `evidence/clipstral-bakeoff-2026-12-06/report.md` records 936 baseline images and 2964 MB peak worker VRAM. The parent project's `data/bake-gt-pinned-2026-12-06/ground_truth` contains `sc-d0bc086ce2646b01` and `sc-2424268605761c3b` only. `runs/t-clipstral-bakeoff-2026-12-06/profiles/bake.base.yaml` disables all construction scenarios, and `bake.clipstral.yaml` uses two query forms. Artifact identity names Clipstral revision `bfdaf7bd6fd65a1c3c5cbb3cecf884ce153751ff`; identity of fit-ready scenario tables is not established.
- **Important changes and reasons:** none; did not copy old fitted values into a Clipstral profile or substitute a different fit population.
- **Problems, risks and remaining work:** the original scenario data is present, correcting the earlier missing-scenario conclusion. A verified writable-store setup and profile are still absent; an executable GPU or fit command cannot safely be asserted until those are prepared and the pinned split checked. Historical Clipstral S2 worker peak was 2964 MB, not a guaranteed peak for 14 scenarios. Decision 737 is absent from this checkout's decisions index. Existing Git status reports a pre-existing deleted `.secrets/README.md`; it was not accessed or changed by this task.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Fit input and writer | `src/curation/fit/__main__.py`, `cal_inputs.py`, `overlay.py` | raw | Requires committed S0/S3 scenario tables; writer preserves other families and their evidence | source-verified |
| Original population | `evidence/fit/routerv1-fit-4/fit_evidence.md` | raw | 14 scenarios and SigLIP scores; baseline alone is not the same fit | experiment |
| Stored Clipstral data | `evidence/clipstral-bakeoff-2026-12-06/report.md`, bake-off profiles and arm identity | raw | 936 baseline images; two query forms; pinned split reused for comparison | experiment |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| None changed | Not applicable | Not applicable | Existing SigLIP fitted profiles untouched | not_run: no change | Not applicable |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:** BLOCKED before GPU work: historical fit-4 run profile is missing and the requested new store has not been prepared.
- **What was already done:** found all 14 original scenarios in canonical `data/t022b-cal`, 936 image files each, original S3 state and label runs; inspected fit writer and model binding.
- **What the next agent must do:** reconstruct and validate the original fit-4 profile chain from the surviving precursor and saved pre-fit overlay, without SigLIP-bound fitted values; prepare the requested writable store with required scenario and agent-label records; then have the PM run S2/S3 and the router fit.
- **What must not be repeated:** do not treat baseline-only bake-off data as the 14-scenario router fit, hand-type fitted values, or run GPU jobs as this worker.

## Decode worker completion

- [x] Changes: gave each decode shard sweep and source index its own storage-write deadline. Added a resume regression and updated the fault-injection and short-path fixtures.
- [x] Checks: isolated CPU decode committed 72 shards and 28 indexes. Its resume reused all 72 shards. Across the scoped runs, 463 decode and importer tests and 329 config and pin checks passed, with one skip. Three mutation checks caught the intended failures. Ruff and `git diff --check` passed.
- [x] Cleanup: all worker command sessions exited. The isolated store and test evidence remain under the worktree `.tmp/` within the brief's deletion scope. No GPU stage ran and no commit was created.
- [x] Remaining: the PM must run the canonical CPU resume with the patch, then continue with the approved GPU and concepts stages. Canonical execution was blocked by the host guard and the sandbox approval request failed.

## QA follow-up checks

- `test_slot.py -- python -m pytest -p no:cacheprovider tests/fit/test_fit_header.py tests/fit/test_t020b_fitted_binding.py -q -n 1`: waited for a test slot; no test result received. Interrupt sent, termination not verified; the PowerShell tool session 19248 may remain active and needs PM attention. No tests claimed passed.
- Interactive PowerShell reported access denied to its history file; no permission retry was attempted. Import origin was confirmed as this worktree's `src/curation/__init__.py`.
- Exact GPU/fit commands are not ready: no validated profile and no writable fit store preserving the old scenario and agent-label records. The old fit's command shape is in `tasks/active/T-ROUTERV1.md`; use both `--keyword-labels t022d-kw-v1-20261114-1` and `--concept-labels t-noise-kw-1` with all 14 IDs after preparation. GPU, CPU fit, mutations and full tests not_run; no profiles changed.

## QA follow-up 2 (R-004, R-007; PM decisions 722, 737)

- PM decision: preserve the original `keyword_components` split and gold fingerprint; do not substitute the A4 split pin.
- Checked: original fit-4 profile `.tmp/T-FIT4/{cell,score,base}.yaml` has been cleaned; `tasks/active/T-FIT4.md` documents its derivation, and `.tmp/T-ROUTERV1/{cell,score,base}-adopt.yaml` plus `.tmp/T-FIT4/pre/curation.dev.fitted.yaml` survive. The original base inherits a SigLIP-fitted overlay; switching only the embedding triggers model-binding refusal. The fit-4 profile itself is the named missing input; exact effective settings have not been reproduced or validated.
- New canonical `data/clipfit-2026-12-06` does not exist. `ground_truth/hooks.py:50` and `fit/cal_inputs.py:132,177` read ground-truth and S3 through the same supplied store; `keyword_agent_labels.py:435` reads the keyword labels there too. The saved scenario and label records are in `data/t022b-cal`; no data was copied, and that store was not written.
- Image counts: 936 image-extension files per scenario, 13,104 occurrences. Unique model evaluations after cache/dedup are not established: `gpu_pass/plan.py:63` plans per source and decode shard, so 936 unique baseline images does not prove 936 total GPU embeddings. Historical bake-off S2 peak 2964 MB (`evidence/clipstral-bakeoff-2026-12-06/report.md`); no GPU job started.
- The GPU command, fit command and requested profile are not ready because the effective historical profile and new fit store were not validated. Tests not_run (no source/profile change, no pytest started). The execution environment now reports no active command sessions; no process was started in this follow-up.

## Continued Step 0 and configuration impact (R-004, R-006, R-007)

- The canonical decisions index records the code-start approval in decision 737 and the selectable Clipstral/SigLIP policy in decision 722. The brief approves preserving the stored keyword-components assignment and gold fingerprint.
- Verify the precursor and saved overlay against the fit-4 commit's own loader and defaults. Validate the new profile under current code. Verify the 14 committed scenario and label records, count content and determine the GPU stages needed. Finish with validated smoke/full profiles and a CPU fit command.
- The profile changes storage paths (StorageSettings), input sources (DecodeSettings and ConceptsSettings), image/text model and query settings (GpuPassSettings and ConceptsSettings), and router/health fit outputs (profile model and rules). Fit settings and the stored split stay tied to the original evidence. Only a writer-generated file may carry the new fitted values.

### Progress

- Restored the fit-4 precursor chain under the profile loader at `e9de689`. The resolved fit hash exactly matches the evidence. The new profile starts from the current Clipstral dev example and removes the old health operating-point entry so the two sentinel values can load.
- Read 14 committed ground-truth scenarios and both imported label runs through the read-only store. Confirmed the fit-4 gold fingerprint and keyword-components assignment, 931 unique source hashes across 13,104 occurrences, and 470 dev / 461 test unique decoded contents. The metadata transfer is 77 files (2,834,218 bytes). The pinned A4 split is excluded by PM direction.

### Canonical-root commands

Run these blocks in the same PowerShell session from `D:\Project_github\image-curation-pipeline`. The local profiles and helper are retained in the task worktree.

```powershell
$clip = '.tmp/worktrees/clipfit/.tmp/T-CLIPFIT'
$py = '.\.venv\Scripts\python.exe'
$driver = 'runs/t-clipstral-bakeoff-2026-12-06/drive.py'
$smoke = "$clip/clipstral.smoke.yaml"
$full = "$clip/clipstral.yaml"
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = (Resolve-Path src).Path.Replace('\', '/')
$env:TEMP = (Resolve-Path "$clip/tmp").Path
$env:TMP = $env:TEMP
$env:CUDA_VISIBLE_DEVICES = $null
$env:HF_HOME = Join-Path $PWD '.cache/clipfit/huggingface'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'

& $py -B -c "import curation, pathlib; assert pathlib.Path(curation.__file__).resolve() == pathlib.Path('src/curation/__init__.py').resolve()"
if ($LASTEXITCODE -ne 0) { throw 'Project interpreter or import origin failed' }
& $py -B "$clip/prepare_records.py" --stage
if ($LASTEXITCODE -ne 0) { throw 'Clipstral metadata staging failed' }

function gpu_preflight([string]$profile, [string]$run) {
    & $py -B tools/agent-workflow/run_approval_gate.py check --run $run --profile $profile
    if ($LASTEXITCODE -ne 0) { throw 'Run approval check failed' }
    nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv
    if ($LASTEXITCODE -ne 0) { throw 'GPU baseline query failed' }
    $peers = nvidia-smi --query-compute-apps=pid,used_memory,name --format=csv,noheader
    if ($LASTEXITCODE -ne 0 -or $peers) { throw "GPU compute processes found or query failed: $peers" }
    & $py -B "$clip/prepare_records.py" --verify-models
    if ($LASTEXITCODE -ne 0) { throw 'Local model artifact verification failed' }
}

function Invoke-ClipfitStage([string]$stage, [string]$profile, [string]$run) {
    & $py -B $driver $stage --profile $profile --project-root . --run-id $run --out "$clip/$run.$stage.json"
    if ($LASTEXITCODE -ne 0) { throw "$run $stage failed" }
}
```

The gate needs a run approval manifest for each exact profile. After approval, the PM records it with `& $py -B tools/agent-workflow/run_approval_gate.py record --run clipfit-smoke --profile $smoke --approved-by '<approval source>'` and the analogous `clipfit-full` / `$full` values. The worker did not record an approval.

```powershell
gpu_preflight $smoke clipfit-smoke
Invoke-ClipfitStage decode $smoke clipfit-smoke
Invoke-ClipfitStage gpu $smoke clipfit-smoke
& $py -B $driver concepts --profile $smoke --project-root . --run-id clipfit-smoke --out "$clip/clipfit-smoke.concepts.json"
if ($LASTEXITCODE -ne 0) { throw 'Clipstral S3 smoke failed' }
```

Check the smoke reports for committed S2 and S3 rows and read sample scores. Record the GPU and compute-app queries again and confirm the preflight baseline before starting the full job. The decoded image workload from the original run was 13,042 S2 feature rows (source/shard-local), for 931 distinct image contents. Budget for the per-shard workload. The measured Clipstral bake-off worker peak was 2964 MB. The current full profile also runs the original S2 heads, so measure this job's peak separately.

```powershell
gpu_preflight $full clipfit-full
Invoke-ClipfitStage decode $full clipfit-full
Invoke-ClipfitStage gpu $full clipfit-full
& $py -B $driver concepts --profile $full --project-root . --run-id clipfit-full --out "$clip/clipfit-full.concepts.json"
if ($LASTEXITCODE -ne 0) { throw 'Full Clipstral S3 failed' }
```

After the full reports show committed S0–S3 and the GPU is back at baseline, run the CPU fit. The fit reads the stored split, so this procedure does not rebuild ground truth.

```powershell
$env:CUDA_VISIBLE_DEVICES = '-1'
$scenarioIds = @(
    'sc-098e622c3ce122e1', 'sc-21878ec1e5808fea', 'sc-6333676d054a2b1b', 'sc-640e47d3d3744bee',
    'sc-87b82fc10f56b235', 'sc-886f6f812b9be676', 'sc-9915e4ddefdfa4da', 'sc-9c6d1c82c4549097',
    'sc-a5b968921837a27d', 'sc-b1665be689982cf0', 'sc-c8f43171d7d7688b', 'sc-c9d9e2cd9a8ffbbd',
    'sc-e7c102b2e78b8b79', 'sc-d0bc086ce2646b01'
)
$scenarioArgs = foreach ($id in $scenarioIds) { '--scenario'; $id }
& $py -B -m curation.fit --profile $full --project-root . --run-id routerv1-clipfit-2026-12-06 --overlay "$clip/clipstral.fitted.yaml" --router --calibration-only --keyword-labels t022d-kw-v1-20261114-1 --concept-labels t-noise-kw-1 @scenarioArgs
```

### Continued research evidence

| Question | Source | Finding | Class |
|---|---|---|---|
| Which hash did fit-4 record? | `src/curation/fit/run.py` and `src/curation/profile/config.py` at `e9de689` | SHA-256 over the loader's canonical configuration. The supplied precursor and saved overlay reproduce it. | source-verified and experiment |
| Which records can be shared? | `src/curation/fit/cal_inputs.py`, `ground_truth/hooks.py`, `storage/state.py` | Fit needs one store for states and tables. Source paths point separately at the existing crawls. A metadata-only copy was loaded successfully in scratch. | source-verified and experiment |
| How many images and model work items? | `crawl_files.parquet` and historical S0 features, `gpu_pass/plan.py` | 931 distinct file hashes, 13,104 occurrences and 13,042 historical per-shard feature rows. | experiment and source-verified |
| What can the GPU peak tell us? | `evidence/clipstral-bakeoff-2026-12-06/report.md` | Clipstral worker peak 2964 MB for the bake-off. | experiment |

### Continued configuration audit

| Operational value | Validated configuration path | Example or profile | Validation and refusal coverage | Literal class |
|---|---|---|---|---|
| Clipstral image/text model and query pairing | `embedding.main_model.chosen`, `concepts.text_model`, `embedding.concept_queries`, `embedding.query_pooling`, `embedding.query_instruction`, `concepts.query_text` | Current dev example through `clipstral.dev.yaml` | Load both score variants and compare all values to the dev example. Existing profile tests cover embedding/text mismatches. | configurable, model revision artifact-bound |
| Full and smoke source membership | `input.sources` including `info_root` | `clipstral.yaml`, `clipstral.smoke.yaml` | Score loader accepts 14 sources / one source. Missing `info_root` was refused. Committed crawl roots verified. | configurable |
| Writable store, scratch path and download policy | `storage.data_root`, `storage.scratch.path`, `model_store.download.enabled` | `clipstral.yaml` | Storage settings constructed, canonical roots checked, copy and metadata reads reproduced in scratch. Existing profile path and config-effect suites requested. | configurable |
| Fit population and split | `ground_truth.split.strategy`, `ground_truth.split.pinned`; fit `--scenario` | `clipstral.yaml`, original committed keys | Loaded every key, required matching fingerprint and strategy, verified one side per content and original import digests. | configurable; recorded fingerprint artifact-bound |
| Router and health fit state | `router.calibrator.kind`, router fitted cuts, `concepts.health.*`, `fit.operating_points` | Base sentinels and the Clipstral local chain | Profile and calibration settings loaded, empty overlay writer region checked. Inherited SigLIP overlay excluded and old fitted profile still selectable. | configurable, sentinels protocol-bound |
| Current mode-required fit input | `fit.vlm_precision_min.candidate` | Value from current dev fit header | Loader refused the inherited `ask_user` sentinel. With the dev example value, fit mode passed. The router-only command does not run a VLM fit. | configurable |

### Continued handoff

- **Current status:** Validated pre-fit profile and run commands. GPU scoring and the actual router fit await the PM runs.
- **What was already done:** Exact historical hash match. Full, smoke and empty writer target validated. The committed metadata transfer was verified in task scratch. The canonical destination remains absent because the approval request for the 2.83 MB canonical write was rejected by the execution environment.
- **What the next agent must do:** Stage the records from the canonical root, use the approved preflight and run the smoke and full S0–S3 blocks. Run the CPU fit with both original agent-label runs and review the writer's evidence.
- **What must not be repeated:** Rebuilding the stored split, copying crawls or writing fitted thresholds by hand.

### Continued completion report

- **Completed:** `.tmp/T-CLIPFIT/clipstral.yaml` (full), `clipstral.smoke.yaml` (baseline), `clipstral.dev.yaml` (pre-fit parent), `clipstral.fitted.yaml` (empty writer target), `prepare_records.py` (metadata staging and offline preflight), and `reconstruct.py` (reproducer). The task report is the only worktree change shown by the scoped Git status.
- **Profile evidence:** `reconstruct.py prepare` followed by `reconstruct.py historical` with `PYTHONPATH` set to the archived `e9de689` source produced `sha256:ae052aa1134eb0e51bb138cb914d58499b61ac2bf6441ed189c32c322a072b9f`. The current loader and settings builders passed `prepare_records.py --validate` with full score/fit hash `sha256:e90e35816d2c975d5482e770e09b0057e27d075dfab74c4066be8052f55dcdb9` and smoke score hash `sha256:c128bb00fa7024c1b196bc2a9f4f619dccd43ad649b36fcd06839e15ccccd425`. The SigLIP fitted profile passed inspection. The loader treats the Clipstral ID as its own family and emitted a warning. Neither original agent-label run uses that family.
- **CPU verification:** `prepare_records.py --check-copy` passed all original fingerprints, label digests, content counts and scratch-store reads. `prepare_records.py --verify-models` passed SHA-256 and byte-size checks for eight image/text model entries. The artifacts were read without running inference.
- **Requested pytest:** `.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- <project interpreter> -m pytest -p no:cacheprovider -q -n 1 --basetemp <worktree>/.tmp/T-CLIPFIT/pytest tests/profile tests/fit/test_probe_confirm_pins.py tests/fit/test_report_pin.py tests/fit/test_noise_other_pins.py tests/ground_truth/test_t020b_pins.py tests/apply/test_spool_retry.py tests/fit/test_t020b_fitted_binding.py`. The exact limiter output was `test_slot: waiting for one of 2 test slots`. Both slots remained occupied. The waiting session was interrupted and confirmed exited. Pytest, including `test_config_key_effect`, and mutations are `not_run`. No runtime module changed.
- **Static checks:** Project `ruff check --no-cache` on both task scripts reported `All checks passed!`. `ruff format --check --no-cache` reported `2 files already formatted`. Scoped `git diff --check` returned 0. No commit was created.
- **Limits and remaining:** Canonical writes were unavailable and the escalation returned `Rejected("approval request failed")`. The canonical destination was confirmed absent. The PM's `--stage` command writes just the verified records. A shell write guard also blocked scratch cleanup, so the reconstruction source archive and scratch proof remain under `.tmp/T-CLIPFIT`. GPU preflight, GPU scoring and CPU fit are `not_run` by the worker. No command session remains active.

## Wiring

- **Step 0 (R-004, R-007; decisions 698, 722, 737, 741, 743):** Check evidence identity, profile inheritance, the exact family lookup and digest pins. The required outcome is five evidence-bound Clipstral values, three remaining router sentinels, and usable explicit SigLIP profiles. No questions pending. The approved wiring scope covers the profile and pin edits.
- **Research and configuration impact:** `profile.rules._fitted` resolves each evidence binding against its sibling `fit_result.json`. `fit.overlay.generated_block` renders the existing and new bindings from their records. `ground_truth.silver.family_of` uses exact keys. The new fit record identifies the S3 scorer by its revision-qualified ID, while profile validation accepts its short ID. Existing schema keys cover the model, fit provenance, router values and family map. The experiment leaves present at 6113/6249 against 0.99 and candidate at 417/435 against 0.975. Both stay at `fit_from_gt`. Candidate-strong remains evidence-only.
- **Implementation:** `curation.dev.fitted.yaml` extends the explicit Clipstral profile. The existing fit renderer combined its five recorded router values with eight still-valid non-router bindings. The historical dev SigLIP overlay is byte-identical at its new path, and A6, held-out and server provenance chains keep that selection. The test fixtures that generate synthetic SigLIP records keep their SigLIP header. The evidence Markdown SHA-256 is `09e76c9338879b3d1b63818c0817784890cadc93ad19da5af63a7261f4101d79`, matching the canonical file.
- **Validation and limits:** The family-map name validator accepts the short `mistral-multimodal-embed-1b` ID and refuses repository and revision-qualified aliases. The qualified ID recorded by this fit retains the existing unmapped fallback. Its two judge identities are Claude and Codex. The old SigLIP health operating point now lives in the SigLIP preset because the profile schema refuses an empty override list. The file referenced by the logistic calibrator setting is in the PM's `data/clipfit-2026-12-06` store and names the same revision-qualified scorer as the fit record. The fit Markdown is byte-identical; the companion fit record has the same JSON data and a terminating LF.

### Wiring configuration audit

| Operational value | Validated configuration path | Profile and coverage | Class |
|---|---|---|---|
| Clipstral/SigLIP selection and query pairing | `embedding.main_model.chosen`, `concepts.text_model`, `embedding.concept_queries`, `embedding.query_pooling`, `embedding.query_instruction`, `concepts.query_text` | Explicit model presets and fitted overlays. `test_example_embedding_selections` checks the selections and `test_clipstral_refuses_siglip_fitted_values` checks the mismatched binding. | configurable |
| Logistic router calibrator | `router.calibrator.kind` | `curation.dev.fitted.yaml`. `test_clipstral_fitted_profile_uses_confirmed_router_values_and_the_scorer_family` compares the generated value to the fit record. `test_a_profile_that_switches_the_main_model_is_refused_naming_both` checks the fitted model constraint. | artifact-bound |
| Calibrator artifact filename | `router.calibrator.artifact` | Same fitted-profile and mismatched-binding coverage as the calibrator kind. The PM's store contains the named artifact. | artifact-bound |
| Absent probability cut | `router.absent_p_max` | `curation.dev.fitted.yaml`. The Clipstral fitted-profile test compares the value to the fit record. Profile validation and config-key-effect coverage exercise the existing router schema. | artifact-bound |
| Absent prototype cut | `router.absent_proto_cos_max` | Same evidence and validation coverage as the absent probability cut. | artifact-bound |
| Keyword-present probability cut | `router.keyword_present_p_min` | Same evidence and validation coverage as the absent probability cut. | artifact-bound |
| Unconfirmed router cuts | `router.present_p_min`, `router.candidate_p_min`, `router.candidate_strong_p_min` | Existing sentinels in the root profile, asserted through the fitted chain. `test_an_unfitted_strong_cut_is_tolerated_by_decide_and_by_nothing_it_does_not_read` covers sentinel handling. | protocol-bound |
| SigLIP health point and its provenance | `concepts.health.coherence_rank_fraction`, `concepts.health.min_coherence`, `fit.operating_points` | `curation.dev.siglip.example.yaml`. `test_the_siglip_dev_example_records_the_users_health_operating_point` and `test_a_bad_operating_point_is_refused` cover the point and refusal. | configurable |
| Mistral family | `ground_truth.silver.families` | `curation.example.yaml`. The Clipstral fitted-profile test checks short-ID lookup, `test_a_scorer_of_the_teachers_family_never_reads_its_labels` checks exclusion, and the config-name validator refused both qualified spellings during the pin run. | configurable |
| SigLIP server provenance | `fitted.production_use.source_overlay` and existing `fitted.records` | `curation.server.fitted.yaml` and its explicit SigLIP selector. `test_the_real_server_fitted_profile_loads_and_matches_the_real_dev_overlay` verifies the source and `test_a_child_of_the_dev_fitted_overlay_cannot_declare_production_use` checks scope refusal. | artifact-bound |

### Wiring checks and handoff

- **CPU profile and pin checks.** `tests/profile tests/fit/test_probe_confirm_pins.py` ran in full, including `test_config_key_effect` and both exhaustive profile validation sweeps. The first pass had 2,635 passes, two skips and two health-point fixture failures. The recheck excluding the two completed sweeps had 2,634 passes, two skips and one fixture failure. The remaining fixture now supplies both values and passed by itself. Final coverage is 2,637 distinct passing cases and two skips.
- **CPU silver, pilot and digest-pin checks.** `tests/ground_truth/test_silver.py tests/embedding_eval/test_aigc_pilot_profiles.py tests/fit/test_devprov_profile.py tests/fit/test_fit_header.py tests/fit/test_e2esrc_release.py tests/fit/test_t020b_fitted_binding.py` plus the other `tests/**/test_*pin*.py` passed 178 cases, skipped one and exposed the SigLIP pilot inheriting the generic dev model. The pilot now extends `curation.dev.siglip.example.yaml` and both pilot tests passed. Final coverage is 179 distinct passing cases and one skip.
- **Commands.** Each pytest selection used `<project .venv python> -B tools/agent-workflow/test_slot.py -- <project .venv python> -m pytest -p no:cacheprovider -q -rfE -n 2 --tb=short --basetemp <absolute worktree .tmp/wc child>`. Ruff lint and formatting passed for the eight edited Python test files. `not_run` covers the full repository suite, mutation tests, model runs, downloads and paid calls.
- **Current status** REVIEWING. Wiring and targeted CPU checks are complete. Changes are uncommitted.
- **What was already done** Bound five Clipstral router values to the PM's fit record, preserved explicit SigLIP profiles and pilot selection, updated pins and docs, and verified the evidence Markdown against the canonical bytes.
- **What the next agent must do** Review and integrate the worktree edits. Use the Clipstral store's `router_calibrator.json` for the Clipstral fitted profile.
- **What must not be repeated** The PM's decode, GPU, S3 and fit runs already produced the evidence. Present, candidate and candidate-strong still require qualifying evidence before adoption.

## Worker completion

- [x] Changes: default dev Clipstral fit, explicit SigLIP selections, Mistral family mapping, evidence, pins, docs and affected fixtures.
- [x] Checks: 2,637 profile and probe-pin passes and 179 other targeted passes across original runs and reruns. Three skips. Ruff and scoped `git diff --check` passed.
- [x] Cleanup: all worker sessions exited. The project purge tool removed all eight test directories, freeing about 2.06 GB. The shell write guard blocked removal of the ignored `.tmp/wc/profile-recheck.xml`.
- [x] Remaining: PM review and Git integration. The current family-map schema accepts the short model ID and leaves the qualified scorer ID on its existing fallback.


