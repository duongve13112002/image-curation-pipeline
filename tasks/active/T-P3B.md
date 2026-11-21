# T-P3B: one batch of small P3 fixes (review runner, review import and export, test slot)

R-IDs: R-007, R-029, R-031, R-034; decisions 398, 403, 405. Kind: code. Worktree `.tmp/worktrees/p3b` (branch `p3b` from `f40bfdf`). Trivial: no.

## Task brief

- **Responsible role:** developer (Claude Code, Sonnet 5.5). **Preloaded skills:** config-audit, handoff-report.
- **Expected output:** items 1-6 fixed or documented as residuals, each with a test that fails before the fix. Done check: the named test sets pass, ruff/mypy clean on changed files, pins named.
- **Constraints:** no live or paid call, no GPU, never `.secrets/`, no Git write; scope = the files named in the brief, their tests, example profile, contracts, docs, this file.
- **Ignored evidence paths:** None (no `*.local.yaml` or `runs/` evidence is read).

### Research required before code (answered, see Research evidence)

Verified in the files: `answer.py:88-108` (envelope), `run.py:802-826` (S8 `_judge`), `silver_judge.py:291`, `keyword_judge.py:311` (the other two copies), `process.py` (stderr is captured to the bound and flagged), `gemini-review.ps1:58-62`, `export.py:141-157`, `import_.py:104-181`, `test_slot.py:144-250`, `model.py:440-470`, `profile.v0.schema.json:1805-1850` (generated: `python -m curation.profile.export --dir contracts/schemas --write`).

## Step 0

1. **Unknowns and failure modes.** (a) The two new provider keys change `review.agents.v1` config_hash (recorded in every attempt, no stored-data pin). (b) A stderr phrase longer than `max_capture_bytes` could sit past the cut: unprovable, so it must fail closed. (c) A required new envelope key breaks every profile that has an envelope: only `agy_example` here. (d) Reserved-folder skip must not hide a real stray file in a user-made folder. (e) Item 5 must not change the `None`-agent path or S8's valid rows. (f) `test_slot` limiter is shared by every session: change must stay fail-safe and never loosen the limit.
2. **Questions (each with the answer taken; user away, decision 78).** Q1 Is stderr matching a literal substring or a regex? Taken: case-insensitive literal substring (no regex validity or backtracking hazard; the provider value is the phrase). Q2 What is the choice name for an absent denied key? Taken: `envelope.denied_absent`: `ignore` (absent = nothing denied, today's behaviour) or `fail`; required whenever `denied_key` is set, null when it is null. Example `agy_example` keeps `ignore` (its own script reads an absent `denied_actions` as none, `gemini-review.ps1:60`). PM decision pending user review.
3. **Plan.** (1) `stderr_fail_text` per provider + shared check used by the three runners; (2) `denied_absent`; (3) tests proving a non-zero exit, empty and unparsable stdout fail a `codex exec` attempt (no code change expected), residual documented; (4) skip reserved folders in `verdict_files`; (5) refuse blank agent identity at import with a refusal record; (6) test slot. Finish line: test sets in the brief pass; each new test fails on the unfixed source (checked on a scratch copy).

### Configuration impact

| Value | Schema + profile source | Notes |
|---|---|---|
| `review.agents.providers.<p>.stderr_fail_text` | `profile/model.py` provider spec (nullable text), `profile.v0.schema.json` (regenerated), `curation.example.yaml` every provider, `agent_settings._provider` | null = stderr not checked; required key (a missing key is refused with a hint) |
| `review.agents.providers.<p>.envelope.denied_absent` | same, inside `envelope` | `ignore` or `fail` when `denied_key` is set, null otherwise |
| test-slot PID bound | `WINDOWS_PID_MAX` in `tools/agent-workflow/test_slot.py` | protocol-bound (DWORD) |
| reserved review folders | `curation/review_paths.RESERVED_FOLDERS` | protocol-bound: names the pipeline writes itself |
| Item 5 | no operational value | structure check on an identity column |

## Steps

1. Item 6 (test slot) coded and tested: `_live_locks` + post-create pool check, PID range guards (`WINDOWS_PID_MAX`, `OverflowError`, `pid <= 0`); 4 new tests; 48 passed.
2. Items 1-2 coded: `stderr_fail_text` + `envelope.denied_absent` (model.py, schema regenerated, agent_settings, answer.check_stderr, 3 runners, example profile); items 4-5 coded (`RESERVED_FOLDERS`, `_refuse` + blank-agent refusal). Test sets: `tests/review` + t013c + schema export 1249 passed 3 skipped; 14 other importing sets 490 passed.
3. Before-fix check on `HEAD` source copy: 9 new tests fail there (reserved x3, blank x3, stderr x3). Mutants M1-M9 (src) all killed.
4. PM item 7 (CI 44933629366): `patch_module_sleep` (conftest) replaces the module-local `time` name; 12 global `time.sleep` patches in 4 test files moved to it; new test asserts the global sleep is untouched.
5. Docs done (execution.md step 2, run-guide, contracts/README, example comments). ruff check, ruff format --check and mypy (win32, linux) clean on 16 src/test files; slot mutants S1-S5 killed; item-7 test fails with the old-style global patch (scratch copy). Final runs: `test_test_slot.py` 49 passed; cli_worker/hook files 177 passed. `.tmp/P3B` removed.

## Completion report

- **Item 1 (stderr):** FIXED. `review.agents.providers.<p>.stderr_fail_text` (required; null = not checked; case-insensitive literal text; blank refused). `answer.check_stderr` runs before `pick` in the S8, silver and keyword runners (shared fix: the three `_judge` copies). Codes `stderr_reported`, `stderr_unchecked` (stderr cut at `max_capture_bytes`: a miss proves nothing, fail closed). Example: agy `partial output` (gemini-review.ps1:62), claude and codex null. Tests: `test_rvw_run` (3 + 3 cases), silver, keyword, agent_settings, t013c; fail on `HEAD` source.
- **Item 2 (denied key):** FIXED as an explicit choice. `envelope.denied_absent`: `ignore` | `fail`, required while `denied_key` is set, null otherwise; agy example `ignore` (gemini-review.ps1:60 reads a missing `denied_actions` as none). Tests: `test_rvw_answer`, `test_rvw_agent_settings`, t013c.
- **Item 3 (codex no status):** NO CODE CHANGE needed: non-zero exit (`nonzero_exit`), unparsable (`no_json`) and, new, empty stdout (`no_json`) each fail the attempt (`test_a_failed_answer_is_retried_...` cases `exit1`, `no_json`, `empty`; none writes a verdict). RESIDUAL documented (example comment, execution.md, run-guide): a refusal followed by a well-formed schema-valid answer on exit 0 cannot be told from a normal one; `stderr_fail_text` catches it only when the user names the text.
- **Item 4:** FIXED. `review_paths.RESERVED_FOLDERS`; `verdict_files` skips files below them (`concept-tree/<slug>/`, `dispatch*`); stray files elsewhere and look-alike names (`concept-tree-old`, `Concept-Tree`) are still reported. Tests: 3 + 1 in `test_rvw_import`.
- **Item 5:** FIXED. `_verdict_table` refuses a file with an agent row whose `agent` is blank or whitespace (`family_key` empty), records it in `import-refusals.parquet` (`declared_source` agent) via the shared `_refuse`; `None` agent keeps its existing error; valid rows and S8 unchanged. Tests: 3 blank forms + a valid-import control.
- **Item 6:** FIXED. (a) `_live_locks` + post-create pool check count both layouts, an over-full pool gives the lock back and waits; (b) test that an unreadable old lock (empty, non-integer) counts live and is never deleted; (c) PIDs outside 1..2^32-1 (Windows) and `OverflowError`/`pid <= 0` (POSIX) are "not provably gone", no crash. Residual: with an out-of-range live lock, simultaneous newcomers may all back off and retry (fail-safe, never over the limit).
- **Item 7 (CI 44933629366):** FIXED. RCA: `monkeypatch.setattr(mod.time, "sleep", ...)` patched the process-wide `time` module; on POSIX `Popen.wait(timeout)` polls with `time.sleep`, so `finished_pid()` hit the stop (Windows waits on a handle and hid it). Class audit (S31): 12 global `time.sleep` patches in `test_test_slot.py` (6), `test_cli_worker_live.py` (5), `test_cli_worker_identity.py` (1), `test_hook_robustness.py` (1, precompact fixture), all moved to `conftest.patch_module_sleep` (replaces only that module's `time` name). `tests/profile/test_wait_limits.py:450` patches the global sleep on purpose in profile-load tests with no subprocess wait: outside the class, untouched. No change to `test_slot.py` behaviour for this item. POSIX path proven by reasoning plus `test_stopping_the_wait_of_one_module_leaves_the_process_wide_sleep_alone`, which asserts `time.sleep` is the real function (fails on every platform with the old style: verified on a scratch copy); no Linux run was available.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| What does agy's own script do with stderr and an absent `denied_actions`? | `tools/agent-workflow/gemini-review.ps1:58-62` | raw | fails on status != SUCCESS, on any non-empty `denied_actions` (absent = none) and on stderr matching `partial output` | source-verified |
| Does `codex exec` report status or denials? | `configs/curation.example.yaml` codex entry, T-E2EREV3 finding | raw | stdout is the answer; no field | assumption (no live call) |
| Why does `Popen.wait(timeout)` hit a patched `time.sleep` on POSIX? | CI traceback `.tmp/ci-44933629366-fail.txt` (PM) | summary from the PM | `finished_pid()` -> `child.wait(timeout=60)` | experiment (CI) |

### Configuration audit

| Value | Path | Validation | Example | Override test / refusal test | Class |
|---|---|---|---|---|---|
| stderr text | `review.agents.providers.<p>.stderr_fail_text` | `profile/model.py` nullable text, `agent_settings._stderr_fail_text` (blank, non-text, sentinel, missing refused) | all three example providers state it | `test_rvw_run` stderr cases, `test_stderr_fail_text_is_taken_from_the_profile_and_changes_the_hash` / `test_a_bad_stderr_fail_text_...`, `test_a_missing_stderr_fail_text_is_refused`, t013c | Configurable |
| missing denied key meaning | `...envelope.denied_absent` | enum `ignore`/`fail`; required iff `denied_key` set (`_envelope`) | agy `ignore` | `test_a_missing_denied_key_is_the_providers_explicit_choice`, `test_denied_absent_fail_is_taken_from_the_profile` / four refusal rows, t013c | Configurable |
| envelope check shape | `DENIED_ABSENT_MODES` | two values | n/a | refusal test above | protocol-bound |
| reserved folder names | `review_paths.RESERVED_FOLDERS` | constants | n/a | import tests | protocol-bound |
| PID bound | `test_slot.WINDOWS_PID_MAX` | range check | n/a | `test_a_pid_no_process_can_own_...` | protocol-bound |
| slot pool size | `test-slots/max` (existing) | unchanged | n/a | both-layouts test | configurable (unchanged) |

### Pins

Moved: `review.agents.v1` `AgentSettings.config_hash` (recorded in each attempt record; `_plain` gained `stderr_fail_text` and `envelope.denied_absent`, so every profile's hash changes; no stored table or stage hash reads it). Not moved: S8 settings/stage hash, `agent_reviews` and `audit_reviews` stage hashes (`test_s8_settings`, `test_s8_s5_store` pass; valid rows unchanged), RX/RT.

### Tests and mutants

Passed (through the limiter, `-n 2`): `tests/review` + `test_t013c_profile` + `test_schema_export` 1249 passed, 3 skipped; 14 other importing sets incl. `test_examples_and_modes`, `test_config_key_effect`, `test_s8_settings`, `test_s8_s5_store`, cli/ground_truth sets 490 passed; agent-workflow files 177 passed, then `test_test_slot.py` 49 passed. Mutants (all killed): M1 truncated check off, M2 case-sensitive match, M3 denied_absent flipped, M4 reserved skip off, M5 blank only `""`, M6 denied_absent unvalidated, M7-M9 the stderr call removed in run, silver, keyword; S1 pool check off, S2 legacy not counted, S3 `OverflowError` not caught, S4 Windows range off, S5 unreadable not live. `not_run`: Linux run of the slot tests (no Linux here), live CLI calls, the full suite (not allowed).

## Handoff

- **Current status:** items 1-7 done; nothing committed (PM commits). Changed: `src/curation/{review/{agent_settings,answer,export,import_,run}.py,review_paths.py,profile/model.py,ground_truth/{silver_judge,keyword_judge}.py}`, `contracts/schemas/profile.v0.schema.json` (regenerated), `contracts/README.md`, `configs/curation.example.yaml`, `docs/{execution,run-guide}.md`, `tools/agent-workflow/test_slot.py`, tests under `tests/review`, `tests/profile/test_t013c_profile.py`, `tools/agent-workflow/tests/*` (conftest, test_test_slot, cli_worker_live/identity, hook_robustness).
- **What was already done:** see Steps.
- **What the next agent must do:** PM review and commit; a Linux CI run is the real proof of item 7. PM decisions pending user review: literal case-insensitive substring for `stderr_fail_text`; `denied_absent` required and named `ignore`/`fail`; `stderr_unchecked` fails closed.
- **What must not be repeated:** patching `time.sleep` on the process-wide module in a test that later waits on a subprocess.
- **Noticed, not done:** `silver_judge` and `keyword_judge` each copy the same `_judge` preamble (nonzero, truncated, `pick`); a shared base method would remove the three-way edit.
