# T-013c: agent review stage

Status: Step 0 written, waiting for PM approval. No code edited yet. Worktree `.tmp/worktrees/t013c`, branch `t013c`, from main a78fd54.

## Task brief

- **Task name:** T-013c agent review stage: JSON Schemas `review_batch.v0` and `agent_review.v0`, a runner that sends exported batches to configured agent CLIs within quota, per-batch state and resume, quota stop with `not_run`.
- **Responsible role:** dev (feature).
- **Assigned model and effort:** Sonnet 5.5 (`t013c-dev`); effort as set by the launcher (not changed by me).
- **Preloaded skills:** config-audit, handoff-report (gate rules of AGENTS.md).
- **Current status:** Step 0.
- **What was already done:** read-only research (below). Nothing else.
- **Expected output (R-034, R-007, R-031, R-040, R-009):** per brief. Done check: export -> runner (labelled CLI double) -> import -> S8 rerun on a tiny synthetic run; resume re-sends nothing that has verdicts; a spent budget leaves batches `not_run`; an `exclude_agents` provider never receives its batch; a timed-out child is stopped by PID and recorded; audit rows complete; test sets, ruff, ruff format, mypy, schema drift clean.
- **Scope:** `src/curation/review/` (new modules), `contracts/schemas/review_batch.v0.schema.json` and `agent_review.v0.schema.json`, `review.*` profile keys (`profile/model.py`, `profile/reads.py`, both example profiles, generated `profile.v0.schema.json`, `review/settings.py`), `prompts/` entry for the batch prompt, tests under `tests/review/`, S8 and execution doc lines made stale.
- **Out of scope:** S8 decision logic, export/import semantics (touched only if a schema mismatch forces it), S9, fit mode, CI files, concept-tree batches (`concept-tree/` sub-folders; `numbered()` lists direct children only).
- **Constraints:** no real agent CLI, GPU, network, `.secrets/`, Git writes. Scratch `.tmp/T-013c/`, removed at handoff.
- **What must not be repeated:** nothing yet.
- **Ignored evidence paths:** None (no review of Git-ignored files).

### Research required before code (answers so far)

See `Research evidence` below. Still to do before the first code line, after approval: re-read `Storage.open_writer` / `list_pages` semantics for the state files, `psutil` availability (none in requirements, so I plan stdlib only), and the Windows `.cmd` shim behaviour of `Popen` without a shell (checked with a labelled double only).

### Configuration impact

New profile block `review.agents` (read by the `RX` mode, plus a new `RV` read group so `review-export` and `decide` need none of it; to be confirmed against `reads.py`): `providers` (a non-empty map; each: `agent` verbatim name written into verdicts and compared with `exclude_agents`, `family`, `command` argv template, `stdin` (`prompt` or `none`), `answer` (`stdout` or `stdout_json_key` + `result_key`), `model`, `effort` (verdict column), `timeout_s`, `concurrency`, `call_budget`, `retries`), `prompt_id`, `work_dir` (local path inside the project root), `max_capture_bytes`, `kill_grace_s`. `review.verdict_schema` stays (schema id of the answer). Every `*_s` key is added to `waits.WAIT_KEYS`. Schemas: `profile.v0` regenerated and checked. Examples: `curation.example.yaml` and `curation.dev.example.yaml` get example providers marked "example values, live behaviour not_run, PM decision pending user review". Each value has a non-default override test and a refusal test (audit table below).

## Step 0

### 1. Unknowns and failure modes

- **How CLIs take an image and return JSON** is only partly verified. Verified (source): `cli_worker.py` runs `claude -p ... --output-format stream-json`, stdout to a log file, `stderr=STDOUT`, `stdin` null or a file, `start_new_session` on POSIX, timeout -> `stop_worker` -> `kill_tree` (`taskkill /T /F /PID` on Windows, `killpg` on POSIX, only while the PID still has the recorded creation time), rc -9 after a kill; Codex `codex exec` with the prompt on stdin and `--json` events (`run_codex_turn`); agy `agy -p <prompt> --model <m> --output-format json --print-timeout <n>m` (`gemini-review.ps1`). Not verified: how each CLI is told to read a local image (Read tool with `--add-dir`, Codex `-i`, agy workspace). So the example commands are **assumptions** and the profile carries the command: the runner hard-codes no flag of any CLI (AGENTS.md section 5), and live behaviour is `not_run` until the user runs a pilot (R-040).
- **Windows:** `Popen` without a shell cannot start `.cmd`/`.ps1` shims; resolve with `shutil.which` at load and refuse a missing one with the key named. An orphaned grandchild after a timeout: stop the tree by recorded PID and creation time, never by name.
- **Refusal versus malformed answer** cannot be told apart by words (R-030 forbids keyword rules). Only structure counts: non-zero exit, timeout, no JSON object, or schema-invalid answer = failed attempt. A per-item `refused` exists only as a schema value the agent itself writes.
- **Irreversible writes:** a written `refused`/`unsure` verdict is final for the export (never re-sent), so the runner must never fabricate one for a failed batch.
- **Quota is subscription-based** (PM_POLICY section 1), so the runner cannot read a provider's real quota: the only enforceable bound is the profile's per-provider `call_budget` counted from durable attempt records. A crash after spawn but before the finish record must still count (conservative).
- **Cross-family check (`cross_family_check`)** has no home in the contract: import keeps one verdict per (run, batch, occurrence) and `merged` would let a second judge silently replace the first. See question 2.
- **Chat history/sessions** the CLIs write in their own home are not purged by the runner (decision 73 stays with the orchestrator).
- **Hooks/CI:** new keys hit the configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites and `waits` table test; schema drift check must pass.

### 2. Questions (ranked; each with the answer I will implement unless told otherwise)

1. **Provider -> exclusion mapping (R-007).** `exclude_agents[]` holds verbatim `annotator` strings; import compares them with the verdict's `agent`. Proposal: each provider has `agent` (the exact string written into `verdicts.agent`); the runner never dispatches a batch to a provider whose `agent` is in the batch's `exclude_agents`, and also refuses a provider whose `agent` appears in the list under an optional `annotator_aliases` list (verbatim strings, e.g. an annotator named by model id). A batch no allowed provider can take stays `not_run` with reason `no_eligible_provider`.
2. **Cross-family second judge.** Proposal: not implemented in T-013c (needs a contract decision: where a second verdict lives and what a disagreement does). The runner reports the number of batches with `cross_family_check=true` as `not_run: cross_family_check_pending` and the PM decides the contract. Alternative: write `crosscheck-<n>.parquet` (same columns, never imported) so data is not lost; I will add that only if you approve it, as it invents a file.
3. **State: Storage stage or plain records?** Proposal: **not** a Storage `shard_writer` stage. Truth of "answered" is the existence of `verdicts-<n>.parquet` (the export's own protocol, so export and runner can never disagree); the runner adds atomic attempt records `review/<run_id>/dispatch/attempt-<n>-<k>.json` (written with `open_writer`, before spawn: `started` + provider + config hash; after: PID, creation time, exit code, outcome, bounded stderr tail). Budget = count of attempt records per provider; a `started` record with no outcome counts as spent and its recorded PID is checked (creation time) and stopped on resume if still alive. A Storage stage cannot hold failed/interrupted attempts that must count against quota. Resume key = (run, batch): a batch with a verdict file is skipped; a stale attempt record with another config hash is still counted for budget, never reused as success.
4. **Where the prompt lives.** Proposal: `prompts/review_batch_v0.md` (English, versioned by `prompt_id`, documented in `prompts/README.md`), loaded by id from `review.agents.prompt_id`; the verdict's `prompt_id` column records it. It describes only the task, the numbered sheet, the answer schema and "doubt goes to `unsure`" (R-001); the per-batch part is built from the batch table's structured fields (concept keywords and descriptions verbatim, flags, reason codes as data), no word lists and no CSAM claim (R-009).
5. **Concurrency across providers.** Proposal: one dynamic queue; each provider has its own worker pool of `concurrency` threads and takes the next eligible batch in batch-number order while its budget lasts; providers run simultaneously; an ineligible or budget-spent provider skips ahead, never blocks others. Provider priority = profile order (lower index first when several are free).

### 3. Plan (checks mapped to the done check)

What exists: `export_review` (batch parquet + sheet), `import_verdicts` (refuses orphans, wrong `batch_id`, excluded agent, bad tags; stores `content_id` from the batch), `ReviewSettings`, profile model, `Storage` with `open_writer`/`list_pages`. Missing: schemas, settings for providers, runner, prompt, attempt state, tests.

Design: the agent answers JSON keyed by the **`sheet_index`** printed on the sheet: `{"batch_id": "<n>", "verdicts": [{"sheet_index": 3, "verdict": "keep|reject|unsure|refused", "tags": [..], "reason": "..."}]}`. The runner maps `sheet_index` to the batch row's `occurrence_id`, so the agent never needs paths and cannot name an orphan; `agent`, `model`, `effort`, `prompt_id`, `source=agent`, `reviewed_at` come from the profile and the clock, never from the answer. Validation = JSON Schema `agent_review.v0` plus checks the schema cannot express (all and only the batch's `sheet_index` values, `keep` tags per `check_row` and the run's keywords through `TagBook`), then `verdicts-<n>.parquet` written with `JUDGE_SCHEMA` last, through the same `_put_table` pattern. The runner reuses `check_row` and `JUDGE_SCHEMA`; it does not call `import_verdicts` itself (the CLI hook does, then `decide`).

1. **Schemas (derive, never invent):** `review_batch.v0.schema.json` from `BATCH_SCHEMA` (row object, `exclude_agents`, `concepts[]`...), `agent_review.v0.schema.json` for the answer above; a test builds both from the Arrow schema / `JUDGE_SCHEMA` and fails on drift; `profile.export --check` clean. Finish check: schema tests + drift command.
2. **Settings and profile:** `review.agents.*` in `model.py`, `reads.py`, `settings.py` (frozen `AgentReviewSettings`), both example profiles, `waits.WAIT_KEYS`. Finish check: configs sweep, key-effect, refusal tests.
3. **Process runner (own module, no import of `tools/agent-workflow/`):** spawn argv (no shell), `stdout`/`stderr` to bounded capture, POSIX `start_new_session` + `killpg`, Windows `taskkill /T /F /PID` guarded by recorded creation time; the ~30 lines of kill logic are re-implemented, not shared. Reason for no sharing: `tools/` is workflow tooling (registry, worker sessions, ledgers) outside the shipped package and its CI path; the runtime needs only spawn/capture/timeout/kill-tree, and a shared helper would couple a runtime wheel to an agent-workflow script that also imports registry state. Finish check: timeout test with a labelled sleeping double that spawns a child; both PIDs gone, outcome `timeout` recorded.
4. **Runner and state:** per-provider pools, budget, eligibility, attempt records, resume, `not_run` report (`budget_spent`, `no_eligible_provider`, `cross_family_check_pending`, `failed_after_retries`) with batch numbers; stops every child on any exit path. Finish check: end-to-end test (export on a tiny synthetic run -> double CLI -> import -> S8 rerun), kill-and-resume test, spent-budget test, `exclude_agents` test.
5. **CLI hook and docs:** `review-run` hook beside `review-export` (only if the CLI module for `review-export` exists; else a documented function), lines in `docs/stages/S8-policy.md`, `docs/execution.md`, `contracts/README.md` "Schemas", `prompts/README.md`; implementation notes entry. Hypothesis property test (derandomized `ci`) for the answer validator; 3-10 mutants on a scratch copy; lint exactly as CI.

Not run by design: any real agent CLI, GPU, network, model load. Doubles are labelled test doubles.

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| How are agent CLIs run non-interactively here | `tools/agent-workflow/cli_worker.py` lines 921-959, 1336-1382 | raw | `claude -p` with model/effort/tools flags, output to a log, timeout kill by tree with recorded creation time, rc -9 | source-verified |
| Kill tree by PID | `cli_worker.py` 727-745 | raw | `taskkill /T /F /PID` (Windows), `os.killpg` after `start_new_session` (POSIX), identity check first | source-verified |
| Codex and agy invocation | `cli_worker.py` 1514-1548; `gemini-review.ps1` line 44 | partial (grep) | `codex exec` prompt on stdin; `agy -p ... --model ... --output-format json --print-timeout` | source-verified (not run) |
| Installed CLI versions | `.agents/registry.json` `platform_check` | raw | claude 2.1.322, codex-cli 0.167.0, agy 1.5.4 | documented (PM-recorded) |
| Quota policy | `.agents/policy/PM_POLICY.md` sections 1-2 | raw | subscription windows; use each provider until it runs out; exhausted provider gets no new work, work moves to another family | documented |
| Export contract | `src/curation/review/export.py` | raw | `BATCH_SCHEMA`, `exclude_agents`, `cross_family_check`, `sheet_file`, `verdicts-<n>.parquet` naming, answered batch never re-sent | source-verified |
| Import contract | `src/curation/review/import_.py`, `decision/verdicts.py` | raw | exact `JUDGE_COLUMNS`, orphan/duplicate/batch_id/exclude refusals, `content_id` taken from the batch, one verdict per (run, batch, occurrence) | source-verified |
| JSON Schema library | `requirements-base.txt` (jsonschema 4.26.0, installed) | raw | available for validation; draft 2020-12 files under `contracts/schemas/` | source-verified |
| Settled points | `recall.py search` (4 queries) | summary | no earlier decision on runner state, budgets, prompt location or cross-family storage; open questions above stand | assumption (absence) |

## Configuration audit

Every row: validated in `src/curation/profile/model.py` (spec) and `src/curation/review/agent_settings.py` (loader); example in `configs/curation.example.yaml` (`review.agents`, example values only, live behaviour `not_run`, no secret, key path or account name). Override test = a row of `test_a_non_default_value_is_taken` (`tests/review/test_rvw_agent_settings.py`) plus `tests/profile/test_t013c_profile.py::test_a_non_default_value_loads_and_reaches_the_runner_settings`; refusal test = a row of `test_a_bad_value_is_refused_naming_the_key` / `test_a_missing_value_is_refused_naming_the_key` (and the profile twins). Behaviour of the value in the runner: `tests/review/test_rvw_run.py` as named.

| Operational value or behaviour | Validated configuration path | Validation | Example/profile | Override and refusal test | Class |
|---|---|---|---|---|---|
| Which prompt the agent gets | `review.agents.prompt_id` | plain file-name stem; file `prompts/<id>.md` must exist | `review_batch_v0` | override `prompt_id`; refusals `""`, `../x`, `4`, and `test_a_missing_prompt_or_schema_is_refused` | configurable |
| Where job scratch (prompt file, output files, TMP) lives | `review.agents.work_dir` | project-relative, link-resolved containment, refused outside the root | `.tmp/review-jobs` | override `work_dir`; refusals `""`, `../outside`, `test_a_link_cannot_lead_the_work_directory_out_of_the_project` (skipped here: no symlink privilege) | configurable |
| Bound of the stdout and stderr kept per attempt | `review.agents.max_capture_bytes` | integer >= 1 | example value | override `17`; refusals `0`, `True` | configurable |
| How long a stopped child may take to be gone | `review.agents.kill_wait_s` | number > 0, finite; platform wait limits (`waits.py`) | example value | override `0.25`; refusals `0`, `-1`, `"soon"`, `inf`; profile `test_a_wait_the_platform_cannot_make_is_refused_naming_the_key` | configurable |
| Which agent CLIs exist, and their order = priority | `review.agents.providers` (map, order kept) | at least one, unique `agent` | two example providers | `test_the_profile_order_is_the_priority`; refusals `{}`, `[]`, `agent-b` duplicate | configurable |
| Provider identity written into verdicts and matched against `exclude_agents` | `...providers.<n>.agent` | non-empty text, unique across providers | `claude_example`, `agy_example` | override `renamed`; refusals `""`, duplicate; `test_a_provider_never_gets_a_batch_whose_answer_key_it_wrote` | configurable |
| Other annotator strings of the same agent | `...annotator_aliases` | list of non-empty unique text | `[]` | override `[]`; refusals `"alias"`, `[""]`; `test_an_alias_bars_the_provider_too_and_a_batch_nobody_may_judge_is_not_run` | configurable (residual: exclusion of a whole family holds only while the list is complete) |
| Command template (argv, no shell) | `...command` | non-empty list of non-empty text; only the six known placeholders; the prompt must be delivered exactly once; `{effort}` needs an effort | example commands, placeholders only | override `["x", "{prompt}"]`; refusals `[]`, `["tool", ""]`, `{nonsense}`, `test_effort_placeholder_needs_an_effort_and_the_prompt_must_arrive` | configurable |
| How the prompt is delivered | `...stdin` | enum `prompt` / `none` | `prompt`, `none` | `test_the_stdin_mode_is_taken`, `test_the_prompt_can_come_by_standard_input`; refusal `"pipe"` | configurable |
| Where in stdout the answer is | `...answer_key` | text or null | `result`, `null` | override `None`; `test_the_answer_is_found_in_text_or_in_an_envelope`; type refusal via the spec | configurable |
| Model passed to the CLI and written to verdicts | `...model` | non-empty text | example values | override `m2`; refusal `""` | configurable |
| Effort passed to the CLI and written to verdicts | `...effort` | text or null | `medium`, `null` | override `None`; refusal `3` | configurable |
| Per-call timeout | `...timeout_s` | number > 0, platform wait limits | `600` | override `12.5`; refusals `0`, `-5`; `test_a_timed_out_child_and_its_child_are_stopped_by_pid_and_recorded` | configurable |
| Parallel calls per provider | `...concurrency` | integer >= 1 | `1` | override `1`; refusals `0`, `1.5`; `test_two_providers_run_at_the_same_time` | configurable |
| Per-provider call budget | `...call_budget` | integer >= 0, never defaulted, no sentinel | `0` (the user sets it) | override `0`; refusals `-1`, `"many"`; budget tests in `test_rvw_run.py` | configurable |
| Retries of a batch per provider | `...retries` | integer >= 0 | `1` | override `0`; refusal `-1`; `test_a_failed_answer_is_retried_then_reported_and_no_verdict_is_written` | configurable |
| Schema the answer must satisfy (the import validates with the same one) | `review.verdict_schema` (existing key) | file `contracts/schemas/<name>.schema.json` must exist | `agent_review.v0` | `test_the_verdict_schema_key_names_the_schema_the_runner_validates_with`; refusal `test_a_missing_prompt_or_schema_is_refused` | configurable |

Retained literals in the changed path (classified): `contracts/schemas`, `prompts` directory names (artifact-bound); `dispatch/attempt-<n>-<k>-{started,child,done}.json`, `verdicts-<n>.parquet` names, the `Batch:` marker, the placeholder names, the `TMPDIR`/`TEMP`/`TMP` variable names (protocol-bound); `MAX_CANDIDATES = 64` JSON candidates tried per answer (protocol-bound parser limit); `CANCEL_POLL_S`, `GONE_POLL_S`, `IDENTITY_TOLERANCE_S` (safety-bound, `process.py`); Win32 constants `STILL_ACTIVE`, `PROCESS_QUERY_LIMITED_INFORMATION`, `WINDOWS_EPOCH_OFFSET_100NS` (protocol-bound); the answer verdict values `keep`/`reject`/`unsure`/`refused` (protocol-bound, from `VERDICTS`); fixtures and the CLI double (test-only). No `defect` row. The earlier `TAIL_CHARS` cap and the `family` key were removed (an unused configured field and a hidden cap).

## Steps

PM approved Step 0 (2026-11-12) with answers 1-5 as proposed. Residual recorded (answer 1): family-level exclusion (R-007 "own family") holds only while a provider's `annotator_aliases` list is complete.

- Step 1 (schemas): `contracts/schemas/review_batch.v0.schema.json` generated from `BATCH_SCHEMA` (converter in `tests/review/schema_helpers.py`, drift test `test_rvw_schemas.py`), `agent_review.v0.schema.json` by hand; `profile.v0` regenerated. Next: settings.
- Step 2 (profile): `review.agents.*` in `profile/model.py`, mode `review-run` and stage `RV` in `profile/reads.py`, both `*_s` keys in `profile/waits.py` (`<n>` generalised in `rules.py`, `test_wait_limits.py`), examples in `configs/curation.example.yaml` (budget 0, example commands), `review/agent_settings.py`. Next: process layer.
- Step 3 (process): `review/process.py` (spawn with output in files, sliced wait for cancel, creation-time checked tree kill, `stop_recorded`); no import of `tools/agent-workflow/`. Next: runner.
- Step 4 (runner): `review/answer.py` (find JSON, schema + batch checks, the import's own `_rows_of` before writing), `review/run.py` (one queue in profile order, per-provider concurrency, budget from records, attempt records, resume, report), prompt `prompts/review_batch_v0.md`. Next: tests.
- Step 5 (tests, docs): `tests/review/test_rvw_{run,process,answer,schemas,agent_settings}.py`, `cli_double.py` (labelled double), `tests/profile/test_t013c_profile.py`; docs in S8-policy, execution, contracts README, prompts README, implementation-notes. `ruff check`, `ruff format`, `mypy` clean; `tests/review` 220+ passed. Next: full sets, mutants, audit.
- Step 6 (cleanup after the first mutation round): removed the unused `family` key (model, loader, example, tests; `profile.v0` regenerated), removed `TAIL_CHARS` (the attempt record keeps the whole captured stderr, already bounded by `max_capture_bytes`; key `stderr`), named `GONE_POLL_S`; added `test_a_closed_interrupted_attempt_spends_budget_but_is_not_a_failed_try` (kills M3) and `test_the_verdict_schema_key_names_the_schema_the_runner_validates_with`; fixed `tests/profile/test_wait_limits.py` (`concrete()` now names an existing map entry per prefix, so a `review.agents.providers.<n>.timeout_s` row is tested on a provider that has its other required keys; two failures of the first full profile run).

## Results (2026-11-13; each tree separately, `-n 2`, through `test_slot.py`, short basetemp under `.tmp/T-013c/`)

| Check | Result |
|---|---|
| `ruff check src tests` / `ruff format --check src tests` | All checks passed / 409 files already formatted |
| `python -m mypy` | Success: no issues found in 378 source files |
| `python -B -m curation.profile.export --dir contracts/schemas --check` | exit 0 (no drift) |
| `tests/review` | 221 passed, 1 skipped (the symlink test: no privilege on this machine), on the final bytes |
| `tests/decision` | 146 passed, on the final bytes |
| `tests/concepts` | final-bytes run: 299 passed, 2 failed, 12 errors, all in `test_s3t_stage.py` and all `git ls-files failed` in the tracked-copy fixture under machine load (the same transient as in `tests/profile`); that file rerun alone: 48 passed; the earlier full run before the cleanups: 313 passed |
| `tests/profile` | first full run: 3 failed + 1186 errors, all from `git ls-files` failing inside the tracked-copy fixture while other agents' runs loaded the machine (the same file passes alone, 4 passed); second full run: 1635 passed, 2 skipped, 2 failed (`test_wait_limits.py`, my row, fixed); `test_wait_limits.py` rerun 104 passed. The whole tree was not rerun after that fix (30 minutes under load); `not_run` for the unchanged remainder |
| `tests/ground_truth` | 247 passed, 1 skipped (the first 35 failures + 20 errors were `StorageKeyError`: Windows paths over 259 characters from a long basetemp) |
| Digest-pin, `test_json_depth`, `test_evidence_hash_scopes` suites | not found at this commit: `not_run` |
| Real agent CLI, live command, GPU, network | `not_run` by design (labelled double only) |

Mutants (3-10 allowed; applied one at a time to a scratch copy, `tests/review` run with `-x`): M0 sanity import error, M1 `exclude_agents` check removed, M2 budget off by one, M3 `interrupted` counted as a failed try, M4 identity (creation-time) check dropped, M5 sheet-coverage check dropped, M6 non-zero exit accepted, M7 recorded child not stopped, M8 work-dir containment dropped, M9 envelope text ignored: all killed (M3 only after the new test; before it survived because no test loaded an already closed `interrupted` record). The first driver run was void (pytest read the worktree's `pyproject.toml` and tested unmutated code); fixed by copying `pyproject.toml` into the scratch copy and adding the sanity mutant.

Residuals: (1) family-level exclusion (R-007) relies on a provider's `annotator_aliases` being complete; (2) one runner per run at a time is assumed (no lock file); (3) a crash between spawning a child and writing its `child` record leaves an `unrecorded` child that cannot be stopped by PID (the attempt still counts against the budget); (4) the CLIs keep their own session files in the user home, outside this runner's control.

Noticed, not done: (a) the cross-family second judge has no storage in the contract; a decision is needed whether a `crosscheck-<n>.parquet` (or extra `verdicts` rows with an `agent` of another family) is the target; until then such batches are reported `not_run: cross_family_check_pending`. (b) `pyproject.toml`: `"tests/review"` added to `mypy_path` (outside the stated scope, one line). (c) No command-line entry point for mode `review-run` exists yet; `run_review` is a library call. (d) `tests/review/schema_helpers.py` (test-only converter) is kept and used; the shell guard did not allow deleting it. (e) The PM-named suites above are absent at this commit.

### Fix round 1 (QA of 2026-11-13, review `.tmp/r013c/review.md`, findings F1-F4) — done, one attempt

Root causes and class sweep (S31):
- F1 (process ownership): `gone` described the direct child only and nothing held descendants. Class: every place that stops or reports on a runner-started process. Fix: one ownership scope per call (`process.Container`): Windows job object kill-on-close, created suspended, assigned, resumed (`src/curation/review/winjob.py`, all Win32 code in that module under `sys.platform == "win32"` so `mypy --platform linux` passes); POSIX own session + `killpg` sweep before the root is reaped (`waitid(WNOWAIT)` keeps the group id reserved) and a live-member check through `/proc` (zombies ignored). `run_child` ends and checks the scope after EVERY call (normal exit too); `ChildResult.gone` = root reaped and scope empty; `tree_stopped` = something still ran at the end and was killed. Residuals in note N170 (POSIX launcher that dies abruptly; descendant that `setsid()`s or a Windows WMI/service start; stated, not detectable). On POSIX `stop_recorded` answers `orphans` (root gone, group members left, cannot be shown to be ours) and the runner refuses to go on.
- F2 (answers): `pick` took the first schema-valid object among every `{` in the text and `json.loads` collapses duplicate keys. Fix: `answer.one_object` = span from first `{` to last `}` must decode as ONE object (strict decoder: duplicate keys refused, NaN refused); an output that is a JSON array is refused; two objects -> `ambiguous_answer`; truncated/open -> `malformed_json`; duplicate -> `duplicate_key`; `MAX_CANDIDATES` removed.
- F3 (failed teardown): kill helper result ignored and unbounded, done record written with `gone: false`, slot freed, retry. Fix: in-run kill has no helper on Windows (job) and checks emptiness; `kill_tree(pid, created, timeout_s)` bounds and checks `taskkill`; `_attempt` returns `UNSTOPPED` BEFORE judging when `not result.gone` (records stay open, job folder kept); dispatch keeps the slot taken, blocks the provider and the batch for this run, reports `RunReport.unstopped` and `failed[n] = teardown_failed` / `not_run: provider_stopped`; next run recovers by identity (`stop_recorded`).
- F4 (placeholders): sequential `str.replace` -> one `re.sub` pass over each original element (`run._TOKEN`).
Fixes (files): `src/curation/review/process.py` (ownership scope, `kill_tree` bounded and checked, `stop_recorded` with `orphans`), new `winjob.py` (Windows job object), `answer.py` (`one_object`, `extract`, `pick`), `run.py` (`expand_command`, `UNSTOPPED`, `blocked`/`stuck`, `RunReport.unstopped`, codes `teardown_failed`/`provider_stopped`); tests `test_rvw_process.py` (15 incl. the six Windows lifecycle tests that call `taskkill /T` from runtime code, kept), `test_rvw_run.py`, `test_rvw_answer.py`, `process_doubles.py` (labelled doubles `Stubborn`, `Refusing`), `cli_double.py` modes `leave`/`truncated`/`two_answers`/`dup_key` (`sleep` bounded 120 s); docs `execution.md`, `implementation-notes.md`, `prompts/README.md`, `S8-policy.md`, note N170 + index row.

Failing on c30bcbd, passing after (scratch probe `.tmp/T-013c/probe_fix1.py`, 6 tests, run against a copy of the c30bcbd sources and against the fixed tree):

| Finding | On c30bcbd | After |
| --- | --- | --- |
| F1 | the background process the CLI left was still alive while `gone` was True | ended; `gone` False if the scope cannot be emptied |
| F2 (truncated, two answers, duplicate key) | `DID NOT RAISE` x3 (each became a verdict) | `malformed_json`, `ambiguous_answer`, `duplicate_key` |
| F3 | two calls of the provider while the first was unstopped (`['double 1','double 1']`) | one call, provider blocked, attempt stays open, `teardown_failed` / `provider_stopped` |
| F4 | literal `{model}` inside the prompt rewritten | kept verbatim |

Mutants (applied one at a time to a scratch copy, the three changed test files, `-x`; the first driver run was void because the scratch interpreter lacked pytest, and one early "kill" was a flaky assertion, see "Found on the way"): M0 sanity import error; M1 duplicate keys accepted; M2 `Extra data` not named ambiguous; M3 array output accepted; M4 placeholders expanded twice; M5 not-gone call judged and closed; M6 provider not blocked after a failed teardown; M7 leftovers not killed after a normal exit; M8 emptiness of the scope not checked; M9 job without kill-on-close; M10 failed kill-helper result counted as success: all 11 killed, each by the test named for it.

Found on the way: `taskkill /T /F` exits 255 for about 12 of 30 just-started venv interpreters although the whole tree is gone afterwards (the launcher shim ends by itself during the walk). `stop_recorded` already ignored the helper's code and judged by the process; the test asserted `kill_tree(...) is True` and flaked, so it now checks that the process is gone; the `kill_tree` docstring and N170 say the exit code is a hint. This also shows why the verify-after-kill step of F3 matters.

Checks on the final bytes (each separately, `-n 2`, through `test_slot.py`, short basetemp): `tests/review` 241 passed, 3 skipped (POSIX-only tests and the symlink test); `tests/decision` 146 passed; `tests/profile/test_t013c_profile.py` + `test_wait_limits.py` + `test_schema_export.py` 596 passed; `tests/profile/test_t012p3_profile.py` (the only other importer of `curation.review`) 35 passed; `ruff check`, `ruff format --check` (411 files), `mypy` (379 files) on the host platform and with `--platform linux --no-incremental`, `profile.export --check` (exit 0). `not_run`: Linux execution of the POSIX paths and tests (CI only); real CLIs and GPU (none involved); the config sweep, `test_config_key_effect` and digest-pin suites (no profile key changed; `test_json_depth` and `test_evidence_hash_scopes` do not exist at this commit).

Audit delta (profile keys unchanged): `review.agents.kill_wait_s` now also bounds the `taskkill` helper and the post-kill emptiness check (still validated, in the example profile, with override and refusal tests). New retained literals: Win32 constants in `winjob.py` (`protocol-bound`), `POLL_S`, `CANCEL_POLL_S` (`safety-bound`, poll cadence of bounded waits), `IDENTITY_TOLERANCE_S` (`safety-bound`), `_TOKEN` placeholder grammar (`protocol-bound`), report codes `UNSTOPPED` / `teardown_failed` / `provider_stopped` (`protocol-bound`), `BOUND_S = 120` in `cli_double.py` (`test-only`). Removed: `MAX_CANDIDATES` (a cap that decided answers), `GONE_POLL_S` (renamed). No `defect` rows.

Residuals: (1) POSIX launcher that dies abruptly leaves the child (and its group) running; the next run finds it by recorded identity and stops it, or refuses with `orphans`; (2) a descendant that `setsid()`s or a Windows WMI/service start escapes the scope and is not detectable (N170); (3) a CLI answer that contains braces in prose now fails the attempt and is retried (cost of "exactly one object"); (4) the Linux paths are untested on this machine.

Noticed, not done: none beyond items (a)-(e) above.

Scratch: `.tmp/T-013c/` removed at handoff; the PM's `cli_worker.py send` processes are not mine.

### Fix round 2 (QA of 2026-11-13 on `80e5025`; reviews `.tmp/r013c/review.md` "Delta re-review" and `.tmp/r013c2/review.md`) — done, one attempt

Root causes and class sweep (S31):
- **F2 (answers, P1).** Root cause: the answer was found by locating a text span (first `{` to LAST `}`), so whatever stood outside the span (an opener, a half second object, an array wrapper after prose) was invisible, and the capture bound cut stdout without telling anyone, so a complete-looking prefix could hide a second answer. Class: every consumer of child output. Swept: `answer.one_object` (the stdout and the envelope text), `process._head` (stdout and stderr), `run._judge` (the only caller of `pick`), the attempt record's `stderr`. The runner's own record files are read with strict `json.loads` but are not agent-controlled. Fix: a JSON decoder (`raw_decode`) reads from the first structural character; that must open an object and the decode must be complete; the text outside the object may hold none of `{ } [ ]` (`ambiguous_answer`), else `malformed_json` / `duplicate_key`; `ChildResult.stdout_truncated` / `stderr_truncated` (`_head` reads one byte more than the bound), `_judge` refuses a truncated stdout (`output_truncated`), and `_wait` ends the call as `output_limit` when stdout passes the bound (write side bounded; stderr is only kept to the bound and flagged, a flood there is stopped by the timeout only: stated residual). Cost: prose with braces or brackets fails the attempt and is retried.
- **F1 (ownership at creation, P2).** Root cause: ownership was a second step after creation (suspend, assign, resume), so a launcher that died between the two left an unowned child; same shape for an interrupt between `Popen` and `adopt`. Class: every process the runner creates. Swept: `run_child` is the only spawner of a CLI (POSIX `_Group.spawn`, Windows `Job.spawn`); the short-lived `taskkill` helper of `stop_recorded` is started with a bounded wait and is not an agent child. Fix: Windows creates the child inside the job in one `CreateProcessW` call (`PROC_THREAD_ATTRIBUTE_JOB_LIST`, exactly three inherited handles), no suspend/assign/resume; the `Container` protocol is now `spawn/alive/kill/close`; everything after the spawn, `own_start` included, runs under the teardown-on-any-exception `try`. POSIX equivalent: the session is created by the child itself between `fork` and `exec` and the group id is the PID known when `Popen` returns, so the group exists from the child's first instruction; what remains is the launcher's own death (stated residual, N170) and CI proves only the group kill, the sweep and the recorded-identity stop, not a launcher's death.
- **S1 (command injection through a shim, P2).** Root cause: dataset text (`{prompt}`) reached the command line of whatever `shutil.which` found, and a `.cmd`/`.bat` runs through `cmd.exe`, which does not read Python's quoting. Class: every value that reaches a command line. Swept: the six placeholders (`prompt` is the only dataset text; `prompt_file`, `sheet`, `work_dir` come from the profile, the run id and fixed suffixes; `model`, `effort` from the profile), the executable, `shell=` (never used), `taskkill` (integer PID). Fix: `resolve_executables` refuses a `.cmd`/`.bat` resolution when the command carries `{prompt}` (give the prompt by `stdin: prompt` or `{prompt_file}`); for a shim every placeholder value with a `cmd.exe` metacharacter makes the try fail (`unsafe_argument`) before anything starts. The example profile keeps `agy_example` with `{prompt}` (example values, live behaviour `not_run`) and now says so in a comment.
- **P3.** Env redirection test added (mutant N9 killed); `_Runner.lock` removed and the stale comment fixed; two runners on one run named as a stated residual (decision 92) in `docs/execution.md` and `docs/implementation-notes.md`, no lock built; `max_capture_bytes` now also bounds the stdout write side (stderr stated). The BOM/prose-before-`[` note is closed by the same F2 rule (a `[` before the first `{` is refused).

Failing on `80e5025`, passing now: scratch copy of the committed sources with the new tests (`.tmp/T-013c/old`): 9 failed (F2: `open_tail`, `array_wrapped`, the longer-than-bound answer, the three new answer-level properties and the envelope case; S1: refusal and unsafe value; flood), and `f1_old_probe.py` (a launcher that dies between creation and assignment): the child was ALIVE after the launcher died (ended by PID); on the new tree `test_a_launcher_that_dies_right_after_the_child_is_created_leaves_no_child` passes. The env test passes on old (a test gap, killed by mutant N9, not a behaviour change).

Mutants (one at a time on a scratch copy, the three test files, `-x`): N0 sanity; N1 child created in another job (killed by the creation-death test); N2 text around the object not checked; N3 array/bracket before the object accepted; N4 truncation not flagged; N5 truncated stdout read as an answer; N6 write side not bounded; N7 shim with `{prompt}` not refused; N8 metacharacter in a shim value not refused; N9 temp folders not redirected: all 10 killed, each by the test named for it. Not provable on Windows: the interrupt test (`own_start` raising `KeyboardInterrupt`) passes without the teardown too, because closing the job ends the child; it protects the POSIX path in CI.

Checks on the final bytes (each separately, `-n 2`, `test_slot.py`, short basetemp): `tests/review` 258 passed, 3 skipped (POSIX-only and the symlink test); `tests/decision` 146 passed; `test_t013c_profile.py` + `test_t012p3_profile.py` (the other importer of `curation.review`) + `test_schema_export.py` 527 passed; `ruff check`, `ruff format --check` (411 files), `eol_check`, `mypy` (379 files) on the host platform and `--platform linux --no-incremental`, `profile.export --check` (exit 0). `test_wait_limits.py` and the config sweep / digest pins were not rerun: no profile key or hashed field changed (the example profile changed in comments only). `not_run`: Linux execution of the POSIX paths and tests (CI only); real CLIs and GPU (none involved); a `.cmd` launched through `cmd.exe` is covered only by the Windows test.

Audit delta (profile keys unchanged): `review.agents.max_capture_bytes` now also bounds the stdout write side and marks truncation (validated, in the example profile, override and refusal tests exist; the new tests use non-default values 100, 1000, 3000, 100000). New retained literals: Win32 constants of `CreateProcessW`/attribute lists in `winjob.py`, `STRUCTURE = "{}[]"` in `answer.py`, `SHELL_SCRIPTS`, `CMD_METACHARACTERS`, `DATA_PLACEHOLDER`, outcome codes `output_limit` / `output_truncated` / `unsafe_argument` (all `protocol-bound`), the poll cadences (`safety-bound`, as before). Removed: the suspended-create/assign/resume constants and `adopt`. No `defect` rows. Note N170 gained the `UpdateProcThreadAttribute` source, the job-list claim (documented; numeric keys assumption checked by experiment) and the experiment rows.

Residuals: (1) a POSIX launcher that dies abruptly leaves the child and, between `Popen` and the `child` record, an unrecorded group (N170); (2) a descendant that `setsid()`s or a Windows WMI/service start escapes (not detectable); (3) a flooded standard error is stopped by the timeout only; (4) Windows older than 10 refuses the job-list attribute: the CLI is not run (`spawn_failed`); (5) two runners on one run (decision 92); (6) prose with brackets or braces around an answer fails the attempt (retried); (7) the live behaviour of `agy_example` with a `.cmd` shim is `not_run` (the profile must then use `stdin: prompt` or `{prompt_file}`).

Noticed, not done: the `Stubborn`-style tests prove failure handling with doubles only; a real kill failure (access denied) cannot be provoked here.

Scratch: `.tmp/T-013c/` removed at handoff; PM-owned `cli_worker.py` processes are not mine.

### Fix round 3 (QA of 2026-11-13 on `575bb38`: Codex F5 P2, Sonnet P3; review `.tmp/r013c/review.md` "## F5") — done, one attempt

Root cause (F5): `Job.spawn` duplicated the three stream handles in one list comprehension and handed the finished list to the cleanup, so a failure of the second or third `DuplicateHandle` left the earlier duplicates open (+1 and +2 handles per failed call). The same shape was present at three more places the sweep found: (a) the handles `CreateProcessW` returned (`hProcess`, `hThread`) were closed only on the straight-line path, so a failure between the creation and the `_WinChild` hand-over leaked them; (b) `_WinChild.close` called `_look` before `CloseHandle`, so a failed look kept the process handle open, and `Job.close` stopped at the first failing child, skipping the rest and (order) the job handle; (c) the scratch folder of a dead call was never removed.

Fix: every native resource is registered for release the moment it is acquired, through one `ExitStack` in `Job.spawn` (`_inheritable` registers each duplicate right after its `DuplicateHandle` succeeds, the attribute list is registered after its initialisation, the `PROCESS_INFORMATION` cleanup is registered BEFORE `CreateProcessW` fills it and closes whatever no `_WinChild` owns); `_WinChild.close` closes in a `finally` and a failed look is suppressed; `Job.close` runs every close through an `ExitStack` (job handle first); `run._recover` removes the scratch folder of a recovered attempt (the folder is kept only while a child may still run).

Class sweep (acquired where -> released where -> failure at every later step):

| Resource | Acquired | Released | Result |
| --- | --- | --- | --- |
| Job object handle | `Job.__init__` (`CreateJobObjectW`) | closed at once when `SetInformationJobObject` fails; else `Job.close` in `run_child`'s `finally` | held; tests `CreateJobObjectW-1`, `SetInformationJobObject-1` |
| Stream duplicates (3) | `Job._inheritable` | `ExitStack` callback registered inside `_inheritable` | **gap fixed (F5)**; tests `DuplicateHandle-1..3` |
| Attribute list (`InitializeProcThreadAttributeList`) | `Job.spawn` | `DeleteProcThreadAttributeList` registered after a successful initialisation; the buffer is Python memory | held; tests `InitializeProcThreadAttributeList-2`, both `UpdateProcThreadAttribute` positions; the delete is a contract call with no handle behind it, so no test can see a missing delete (stated, not provable by handle count) |
| Process and thread handles of the child | `CreateProcessW` | thread handle: `drop_unowned` (registered before the call); process handle: owned by `_WinChild`, closed by `Job.close`, or by `drop_unowned` while no `_WinChild` owns it | **gap fixed**; tests `CreateProcessW-1`, `after_the_process_was_created` (the child itself is ended by the job) |
| Child handle at close | `_WinChild.close` | `finally: CloseHandle`; `Job.close` closes every child through an `ExitStack` | **gap fixed**; test `failed_look` |
| Input and output files | `run_child` `ExitStack` (`enter_context` per `open`) | `ExitStack`, whatever fails later | held; tests `cannot_be_opened`, `cannot_start` (handles on Windows, descriptors on Linux) |
| POSIX session and group | `_Group.spawn` (the child's own session, created by `setsid` in the child) | `_Group.kill` in `_teardown`, also on any exception after the spawn | held, except one stated gap: between `Popen` returning and the store of the group id there is no statement; only an asynchronous exception in the main thread can land there, and the runner's pool runs calls in worker threads that never receive `KeyboardInterrupt`; not fixed, nothing to test |
| `taskkill` helper process | `_taskkill` (`subprocess.run`, bounded, captured pipes closed by `run`) | by `run` | held |
| Output spool files and the job folder | `_attempt` (`mkdir`, files written by the child) | `finally: rmtree` unless `keep_job`; **`_recover` now removes the kept folder** once the recorded child is stopped | **gap fixed**; test `scratch_folder_of_a_recovered_attempt`. A folder that `rmtree(ignore_errors=True)` cannot remove (a file held by a process outside the scope) stays; stated |
| Identity probe handle (`OpenProcess`) | `_windows_start` | `finally: CloseHandle` | held |

Failing on `575bb38`, passing now (scratch copy of the committed sources with the new tests): 5 failed (`DuplicateHandle-2`, `DuplicateHandle-3`, `after_the_process_was_created`, `failed_look`, `scratch_folder_of_a_recovered_attempt`); the other injected positions already held and now guard against regression. Handle counts are compared after a warm-up call, strictly equal after four failed calls (Windows `GetProcessHandleCount`; descriptors in `/proc/self/fd` on Linux for the two platform-neutral tests, which run in CI only).

Mutants (one at a time on a scratch copy, the two test files, `-x`): P0 sanity; P1 stream duplicate not registered (`CreateProcessW-1` and the duplicate positions fail); P2 created-process cleanup not registered; P3 thread handle leaked; P4 process handle leaked when no child owns it; P5 failed look keeps the handle; P6 child handles not closed with the scope; P7 scratch folder of a recovered attempt kept: all 8 killed, each by the test named for it.

Checks on the final bytes: see the Results line appended below. `tests/decision` not run (no module it imports changed; the review package imports it, not the reverse). No profile key changed; no audit row changes (no new setting or literal); `kill_wait_s` and `max_capture_bytes` rows unchanged.

Residuals unchanged from round 2 except: the work folder of a call whose scope could not be ended stays until the next run recovers it (then removed).

Noticed, not done: nothing new.

Results (round 3, final bytes): `ruff check`, `ruff format --check`, `eol_check`, `mypy` (host and `--platform linux`) and the profile schema drift check are clean. `tests/review` + `test_t012p3_profile.py` + `test_t013c_profile.py` through `test_slot.py`, `-n 2`, run once: 357 passed, 3 skipped. `not_run`: Linux fd and process-group paths (CI only), real agent CLIs, GPU.

## Handoff (updated after Fix round 3)

- **Fix round 3:** F5 (stream duplicates leaked on a partial failure) and the class sweep gaps (created-process handles, close ordering, scratch folder of a recovered attempt) fixed in one attempt; delta re-review should cover `winjob.py` (`spawn`, `close`), `run.py` `_recover` and the new tests; Linux paths run in CI only.

- **Fix round 2:** F1 (creation inside the job), F2 (whole-output framing, bounded capture), S1 (shim injection) and the P3 items fixed in one attempt; checks in "Fix round 2" green; delta re-review should cover `winjob.py`, `process.py`, `answer.py`, `run.py` and their tests; Linux paths run in CI only.

- **Fix round 1:** F1-F4 fixed in one attempt, all checks in "Fix round 1" green; delta re-review should cover `process.py`, `winjob.py`, `answer.py`, `run.py` and their tests; Linux paths run in CI only.
- **Current status:** build complete; the runner, schemas, profile keys, prompt, docs and tests are in the worktree, uncommitted (workers never commit).
- **What was already done:** `agent_review.v0` and `review_batch.v0` schemas, `review.agents.*` profile and mode `review-run`, `review/{agent_settings,process,answer,run}.py`, prompt `review_batch_v0`, tests and docs; Configuration audit above; mutants M0-M9 killed.
- **What the next agent must do:** review once (high-risk: process lifecycle), then rerun `tests/profile` in full on the final bytes; decide the cross-family storage contract; add a CLI entry point for `review-run` if wanted.
- **What must not be repeated:** research above; the long-basetemp `ground_truth` run (use a short basetemp); running pytest outside `test_slot.py`.

## AUTO PROGRESS 2026-11-13T03:37:35+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (worktree t013c):
  - `## t013c`
  - `M docs/execution.md`
  - `M docs/implementation-notes.md`
  - `M docs/note/README.md`
  - `M docs/stages/S8-policy.md`
  - `M prompts/README.md`
  - `M src/curation/review/answer.py`
  - `M src/curation/review/process.py`
  - `M src/curation/review/run.py`
  - `M tasks/active/T-013c-agent-review-stage.md`
  - `M tests/review/cli_double.py`
  - `M tests/review/test_rvw_answer.py`
  - `M tests/review/test_rvw_process.py`
  - `M tests/review/test_rvw_run.py`
  - `?? docs/note/N170-process-tree-ownership-job-objects-and-process-groups.md`
  - `... 2 more lines`
- last changed files: `worktree t013c\.tmp\T-013c\mutants.py`; `worktree t013c\tests\review\test_rvw_process.py`; `worktree t013c\docs\stages\S8-policy.md`; `worktree t013c\tasks\active\T-013c-agent-review-stage.md`; `worktree t013c\prompts\README.md`; `worktree t013c\docs\implementation-notes.md`; `worktree t013c\docs\execution.md`; `worktree t013c\.tmp\T-013c\probe_fix1.py`; `worktree t013c\tests\review\test_rvw_run.py`; `worktree t013c\src\curation\review\run.py`
- last assistant text: Updating the docs for the new behaviour (S8 stage doc, execution, implementation notes, prompt README).

## AUTO PROGRESS [t013c-dev] 2026-11-13T05:12:56+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (worktree t013c):
  - `## t013c`
  - `M src/curation/review/run.py`
  - `M src/curation/review/winjob.py`
  - `M tasks/active/T-013c-agent-review-stage.md`
  - `M tests/review/test_rvw_process.py`
  - `M tests/review/test_rvw_run.py`
- last changed files: `worktree t013c\.tmp\T-013c\swap3.py`; `worktree t013c\.tmp\T-013c\round3.txt`; `worktree t013c\.tmp\T-013c\mutants.py`; `worktree t013c\.tmp\T-013c\mkold.py`; `worktree t013c\.tmp\T-013c\insert.py`; `worktree t013c\.tmp\T-013c\new_run_tests2.txt`; `worktree t013c\tests\review\test_rvw_process.py`; `worktree t013c\.tmp\T-013c\append.py`; `worktree t013c\.tmp\T-013c\new_process_tests2.txt`; `worktree t013c\src\curation\review\run.py`
- last assistant text: Starting the F5 fix in 'winjob.py': every native resource is registered for release the moment it is acquired.
