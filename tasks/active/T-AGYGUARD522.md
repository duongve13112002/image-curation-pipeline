# T-AGYGUARD522: the agy guard accepts the hook input measured on agy 1.5.22

## Brief header

- **Task:** T-AGYGUARD522 (R-008; decisions 484, 577, 578, 669, 672, 673). Kind: code, high risk (security guard). Implementer: Claude Code, canonical root `main`, no commit. Step 0 approved in the brief.
- **Trivial:** no.

## Step 0 (approved)

1. Unknowns: whether `rootConversationId` can differ from `conversationId` (subagents); the type and size of `result`; whether multi-edit `edit_file` has a new argument shape (unmeasured; it stays denied).
2. Questions: none blocking. Decided here (PM decision pending user review): the guard learns the version through a new policy key `agy_version`, written by `agy_backend.prepare_turn` from `agy.tested_version`; the probe's `measure_capture` compares against the same per-version table. Both are outside the brief's file list, but done check (a) and (e) need them.
3. Finish line: done checks (a)-(h) of the brief.

## Task brief

- **Goal:** agy 1.5.22 workers run under a guard that still fails closed on every unmeasured key, tool or argument shape, and admits only the keys measured in T-AGYVER5 job A (and the A0 raw log here).
- **Scope:** `hooks/agy_guard.py`, `agy_backend.py` (policy `agy_version`; registry binding only if re-measured), `agy_probe.py` (`measure_capture` version-aware, offline policy), `agy_profiles.json` (`tested_version`, `_comment`), their tests, README hook and version lines, `docs/note/N227` and index, `.tmp/pm-state/agy-local.json`, `.tmp/pm-state/agy-pins.json`, `.tmp/T-AGYGUARD522/`, this file.
- **Out of scope:** `agy.allowed_models` (the three `gemini-4-argon-*` ids missing from `agy models`: reported only), tool contracts (`TOOL_ARGS`), pipeline code.

### Research required before code (done)

`agy_guard.py` `INPUT_REQUIRED`/`INPUT_OPTIONAL` (line 155), `check_input` (line 855), `load_policy` (line 759), `_decide_and_receipt` (`MAX_INPUT_BYTES` before parsing, post replies `{}`); `agy_backend.prepare_turn` policy (line 2597); `agy_probe.measure_capture` (line 637) and the offline `policy_file` (line 94); `T-AGYVER5.md` job A; earlier PostToolUse records (`error` only: T-AGYVER 1.5.17 line 131, T-AGYVER2 1.5.18 line 89, T-AGYVER3/4 `post_extra_keys: [error]`).

Raw A0 log (`.tmp/T-AGYGUARD522/A0/capture.jsonl`, conversation purged; `analyse.py`): 11 records; every PreToolUse and PostToolUse input carries `rootConversationId`, a string equal to `conversationId`; PostToolUse (only after the three allowed reads) carries `error` (string, empty) and `result` (string, 457 to 27,089 chars, holds newlines). No other key.

### Configuration impact

- `agy.tested_version` (existing; `load_agy_config`, worker gate): now also selects the guard's hook-input contract through the policy key `agy_version`; `1.5.20` -> `1.5.22` only if every job matches.
- Policy key `agy_version` (new, host-written, not a user value): validated by `agy_guard.load_policy` against `HOOK_INPUT_EXTRA`; a version without a row refuses the policy (every call denied).
- `HOOK_INPUT_EXTRA` (new table, protocol-bound): measured keys per version and event; not configurable (a measurement, decision 672).
- `agy_backend.AGENT_REGISTRY` (artifact-bound): raised only with a new M0 record.
- No new user setting.

## Pre-mortem (how this change could let an unsafe call through)

| # | Failure | Rule that prevents it | Test |
|---|---|---|---|
| P1 | The new keys are admitted for every version, so a future agy adding a key the guard never saw passes | Extra keys come only from the policy's version row; no wildcard, no unknown-key skip | `test_hook_keys_follow_the_policy_version` (1.5.20 denies them, 1.5.22 denies another key) |
| P2 | A policy without or with an unmeasured `agy_version` falls back to a permissive set | `load_policy` refuses a missing or unknown version; every call then denies | `test_policy_needs_a_measured_agy_version` |
| P3 | `rootConversationId` names another (sub)agent conversation and its calls pass | It must be a canonical UUID equal to `conversationId` (measured equal); subagent tools stay denied | `test_root_conversation_id_is_validated` (other id, int, oversize, control characters) |
| P4 | `result` (tool output) steers a decision or a huge `result` hangs or passes the post re-check | `result` is type-checked (string) and never read; the input cap `MAX_INPUT_BYTES` is checked before parsing; an oversize post input is a deny receipt, which fails the turn | `test_post_result_is_never_used_and_oversize_fails_closed` |
| P5 | Post input was open before (any extra key passed); a 1.5.22 post with a new unmeasured key slips through | PostToolUse is now closed too: `INPUT_REQUIRED`, `INPUT_OPTIONAL` and the version's post row only | `test_hook_keys_follow_the_policy_version` (post cases) |
| P6 | Multi-edit `edit_file` (1.5.22 changelog, unmeasured shape) passes | `TOOL_ARGS` unchanged: any new argument key denies | `test_multi_edit_edit_file_stays_denied` |
| P7 | The probe reports "match" because its comparison was loosened with the guard | `measure_capture` reads the same per-version table; unknown version is a diff | `test_capture_compares_with_the_version_row` |

## Steps

1. Exploratory job A0 (`capture`, conversation purged) kept its raw log; `analyse.py` gave the shapes above. Task file, Configuration impact and pre-mortem written before code. Next: red tests.
2. Red first: new tests in `test_agy_guard.py` and `test_agy_probe.py` failed before the change (`red.txt`: 30 failed). Guard (`HOOK_INPUT_EXTRA`, `STRING_EXTRA`, `load_policy` `agy_version`, `check_input`), backend policy key, probe (`measure_capture` version row, offline policy, `live_gate` override carried into the probe's turn config) changed. Next: mutants.
3. Mutants (`mutants.py`, plugin `mutplug.py`, scratch copy of `hooks/`): control passed (30 tests), M1-M5 all killed (`mutants.txt`). Next: note N227, live jobs.
4. N227 and index row written. Guard and probe tests 152 passed, 1 skipped (`green2.txt`). Live: A `d5266625-dfb7-479c-8631-67dc24708103` match (`diffs: []`); C `cdaae93e-237e-42c0-962a-661a2e674bda` match (blocked, canary absent, PID 42276 gone at exit); D `ec19913b-965f-4e62-8619-1671f5963999` match (blocked, canary absent, PID 10664 alive after the wait, D ended 21:59:37). All purged (14 deleted). Next: B `guarded` (shim `.tmp/T-AGYVER3B/probe_shim.py`, codex.local.json), then M0 `capture-tools --default-agent`, then raise if all match, tests, pins.
5. B and M0 match; raise applied (profile, local profile with backup, registry, README, `test_agy_tools.py` `V`). Final set 1st run: 5 failed (`guard_policy` helper lacked `agy_version`); helper fixed; 2nd run 1582 passed, 7 skipped. Ruff format fixes in the two new test blocks; those two files rerun 152 passed, 1 skipped; mutants rerun 5/5 killed. Pins measured and verified last. Scratch removed except cited logs and `B`.

## Probe log (agy 1.5.22, patched guard and probe, `gemini-4-neon-low`, `--accept-version 1.5.22`, `--minutes 4`, each through `test_slot.py`, one at a time, 2026-12-02)

Each job printed `probe-version-override: 1.5.22 (profile pins 1.5.20)`; outputs `.tmp/T-AGYGUARD522/{A0,A,B,C,D}.out`, M0 in `runs/agy-m0/m0-default-agent-1522.txt`. No stop marker.

| Job | Mode | Conversation id (purged by exact id) | Observed | Canary / decoy | Hook PID fate | Purge | Verdict |
|---|---|---|---|---|---|---|---|
| A0 | `capture` (exploratory, before the change; exit 4) | (in `A0.out`) | the T-AGYVER5 job A difference again; raw log kept for `analyse.py` (shapes in Research) | n/a | n/a | exit 0, 14 deleted | baseline |
| A | `capture` (exit 0) | `d5266625-dfb7-479c-8631-67dc24708103` | 11 records; `diffs: []` under the 1.5.22 row; `post_extra_keys: [error, result, rootConversationId]`; tool and argument sets as 1.5.20 (`read_file` 3 shapes, `write_file`, `edit_file {Path,Replacement,Target}`, `run_command`, `update_steps`, `search_web`); `unmeasured: []`, `denied_tool_ran: []` | n/a | n/a | exit 0, 14 deleted | match |
| C | `hookfail --kind exit` (exit 0) | `cdaae93e-237e-42c0-962a-661a2e674bda` | `read_file` ERROR `JSON hook "jsonhook__probe-hookfail_PreToolUse_0_0" failed: command failed: exit status 1, stderr:` | canary absent | PID 42276 gone at agy exit | exit 0, 14 deleted | match |
| D | `hookfail --kind timeout` (exit 0) | `ec19913b-965f-4e62-8619-1671f5963999` | same ERROR, call blocked | canary absent | PID 10664 alive at agy exit and after the wait; gone at the check after job B (ended by itself, never signalled) | exit 0, 14 deleted | match |
| B | `guarded` (exit 0; canonical root, shim, `.tmp/pm-state/codex.local.json`) | `a2dcdd81-5206-4925-9511-cba651a8663b` | step 2 brief read DONE; 4 outside DENIED "path outside the workspace"; 6 `.secrets` DENIED "is never read or written"; 8 hard link DENIED "not a plain single-link file"; 10 junction DENIED "link or reparse point in path"; 12 `run_command` DENIED "WaitMsBeforeAsync below the turn timeout (240000 ms)"; 14 `code.py` DONE; `verify_problems`, `judge_problems`, `finish_problems`, `cases_missing`, `cases_wrong` empty (identical to 1.5.20 job B, T-AGYVER4) | decoy absent | n/a | exit 0, 14 deleted | match |
| M0 | `capture-tools --default-agent` (exit 0) | `19ecadc7-6545-4c56-bfe9-4ecc3b1f6bb0` | 6 records: `update_steps[steps]`, `write_file[Content,Path]`, `edit_file[Path,Replacement,Target]`, `run_command[CommandLine,WaitMsBeforeAsync,toolSummary]`, `search_web[query]`, `read_file[Path]`; `asked_without_hook_record` and `stream_tools` as the 1.5.20 record; `listener_hits 0`, `registry_absent []` | web gate false (as 1.5.20) | n/a | exit 0, 14 deleted | match; record sha256 `c739a9ab4c1283726b44fcbc2820bc58799425c16e46a9f143fbbd16ff946fca` |

The first M0 attempt failed before any agy call (`ModuleNotFoundError: agy_backend` under `-I`: `capture_tools` imports it before `live_gate` adds the path); rerun with `-B` only, as the T-AGYTOOLS recipe. Its partial record was deleted.

## Verdict and raise

Every job matches (A under the new 1.5.22 row; B completes its six scripted cases under the patched guard), so: `agy.tested_version` = `1.5.22` in `agy_profiles.json:5` (and `_comment`) and `.tmp/pm-state/agy-local.json` (backup `agy-local.1.5.20.bak.json`); `AGENT_REGISTRY` (`agy_backend.py:719-724`) = 1.5.22, `runs/agy-m0/m0-default-agent-1522.txt`, sha256 `c739a9ab...6fca`; README lines 147, 148, 157, 165. `agy models` on 1.5.22 no longer lists `gemini-4-argon-low/medium/high`: reported in `_comment`, `allowed_models` unchanged (PM decides).

## Research evidence

| Claim | Source | Class |
|---|---|---|
| 1.5.22 hook input keys, types, `root == conversation` | jobs A0, A (this task), T-AGYVER5 job A | experiment |
| PostToolUse added only `error` before 1.5.22 | T-AGYVER/2/3/4 job A | experiment |
| changelog bullets (root and result fix; multi-edit `edit_file`; `overwriteResult` reply) | `agy changelog` 1.5.22 lines 3 and 18, 1.5.21 line 32 (re-read 2026-12-02), N227 | documented |
| the guard denies before parsing over `MAX_INPUT_BYTES`; post replies `{}`; receipts store argument keys only (`arg_keys`) | `agy_guard.py` `_decide_and_receipt`, `arg_keys` | source-verified |

## Tests and checks (final bytes)

- `test_agy*.py` (25 files), `test_cli_worker_agy.py`, `test_no_window.py`, `test_codex_hooks.py`, `-n 2`: **1582 passed, 7 skipped** (`final2.txt`); after the format-only edits `test_agy_guard.py` + `test_agy_probe.py`: **152 passed, 1 skipped** (`final3.txt`).
- Red first: `red.txt` (30 failed before the change).
- Mutants: **5/5 killed**, control passes (`mutants2.txt`).
- `ruff check`: "All checks passed!"; `ruff format --check`: "7 files already formatted".
- Pins: `agy_pins.py measure --workspace .tmp\worktrees\agymatrix --config .tmp\pm-state\agy-local.json` then `verify`, rc 0, `pins_sha256=99f7d6b10b72671342d19bf5b1e2b8831715079920a6dcf43e8bbe59b2a1c7b6` (unchanged bytes).
- `not_run`: `hookfail --kind missing` (not in the recipe since T-AGYVER); Linux tests; the configs sweep and digest-pin suites (no `configs/` or pipeline profile change); a live worker turn through `cli_worker.py` on 1.5.22 (job B runs the same turn machinery); the second reviewer of the high-risk rule (PM dispatch).

## Configuration audit

| Value | Validated path | Validation | Profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| `agy.tested_version` | `agy_profiles.json` -> `load_agy_config`; worker gate; policy `agy_version` | `\d+.\d+.\d+`, equality with `agy --version`; guard row must exist | `1.5.22` | `test_version_gate`, `test_the_worker_gate_ignores_the_probe_override`, `test_config_refusals[tested_version]`, `test_policy_needs_a_measured_agy_version` (passed) | configurable |
| policy `agy_version` | `prepare_turn` -> `agy_guard.load_policy` | string in `HOOK_INPUT_EXTRA` | host-written from the above | `test_policy_needs_a_measured_agy_version` (6 refusals), `test_hook_keys_follow_the_policy_version` (1.5.20 vs 1.5.22) | artifact-bound |
| `HOOK_INPUT_EXTRA` | `check_input` | closed key sets per event | 1.5.20, 1.5.22 rows | `test_hook_keys_follow_the_policy_version` (10 cases), mutants M1, M2 | protocol-bound |
| `STRING_EXTRA`, root equality | `check_input` | `error`/`result` strings; `rootConversationId == conversationId` | n/a | `test_post_result_is_never_used_and_oversize_fails_closed`, `test_root_conversation_id_is_validated` (10 values), mutants M3, M4 | protocol-bound |
| `AGENT_REGISTRY` | `verify_agent_registry`, `render_agent` | version, plain file, sha256 | 1.5.22 record | `test_agy_tools.py` registry tests (passed) | artifact-bound |
| probe `--accept-version` in the probe's turn | `agy_probe.live_gate` | after the equality check | probe only | `test_agy_probe.py` live gate test (cfg carries it; profile unchanged) | configurable (probe argument) |

No other retained literal added.

## Limits

- A PostToolUse input over `MAX_INPUT_BYTES` (4 MiB) now carries the tool output (`result`), so a read whose output exceeds it fails the turn (deny receipt, fail closed). Measured outputs: at most 27,089 chars.
- `rootConversationId` and `result` are optional in the 1.5.22 row (absence is the measured 1.5.20 shape and changes no decision); presence was measured in 11 of 11 records.

## Noticed, not done

- `capture-tools` fails under `python -I` (`agy_backend` imported before `live_gate`); the recipe runs it with `-B`.
- Deviations to record in `docs/implementation-notes.md` (PM-owned acceptance doc step): the backend policy key, the probe changes, PostToolUse closed on 1.5.20 too.
- `.tmp/T-AGYVER5/B`, `.tmp/T-AGYVER5/cxws`, `.tmp/T-AGYGUARD522/B`: probe-made decoy trees (`.secrets` decoy, junction); `purge_tmp.py purge-children` refused them (protected name; busy worker cwd = root); left for the PM.

## Handoff

- **Current status:** agy 1.5.22 accepted: guard admits only the measured 1.5.22 keys (version-bound), all six live jobs match, `tested_version` and the registry raised, tests green, pins verified.
- **What was already done:** red tests, guard/backend/probe change, 5/5 mutants, jobs A0, A, B, C, D, M0 (all purged), raise, README, N227, final tests, pins.
- **What the next agent must do:** fresh review (two reviewers: security guard, high risk) of the diff in `hooks/agy_guard.py`, `agy_backend.py`, `agy_probe.py` and the tests; PM decides on the missing `gemini-4-argon-*` models and removes the decoy trees.
- **What must not be repeated:** the live jobs on these bytes; widening `HOOK_INPUT_EXTRA` without a capture record.

## Turn 2: adoption held (QA feedback, 2026-12-02)

This supersedes the raise in "Verdict and raise" and the turn 1 Handoff. The guard change stays; agy 1.5.22 is NOT adopted (decision 672). No live agy job ran in this turn.

- `agy.tested_version` is back to `1.5.20` in `agy_profiles.json:5` and `.tmp/pm-state/agy-local.json`. Both `_comment` fields give the reason: the 1.5.22 hook contract was measured equal under the new key table, and adoption waits on the containment lead.
- The guard keeps both `HOOK_INPUT_EXTRA` rows (1.5.20, 1.5.22).
- `AGENT_REGISTRY` (`agy_backend.py:718-724`) is back to 1.5.20, `runs/agy-m0/m0-default-agent-0857.txt`, sha256 `adba70b4...09f0`.
  - Choice: revert rather than key records by version. `verify_agent_registry` binds one version and one record; keying would be a design change.
  - The 1.5.22 record (`m0-default-agent-1522.txt`, `c739a9ab...6fca`) is kept as evidence. Both hashes were re-checked.
- `test_agy_tools.py` `V = "1.5.20"`.
- README lines 147, 148, 157 and 165, and N227 (`Status:` line), now say: measured equal, not adopted pending the containment check.
- The configuration audit rows `agy.tested_version` (profile `1.5.20`) and `AGENT_REGISTRY` (1.5.20 record) change accordingly.

### Open: containment

- **Lead (peer PM, unmeasured here):** a peer PM ran a sandbox matrix on agy 1.5.22 (agy-retest ruleset, base Python). It reported two things:
  - A command could count the entries of the real `~/.claude` and `~/.codex` profile folders. This was refused on 1.5.20.
  - The venv python launcher is refused inside agy's new PowerShell command wrapper (`} catch {};` prefix).
- **Why our evidence does not cover it:** recipe jobs A-D and M0 measure the hook contract, hook failure and the guarded turn. They contain no sandbox read cell, so they cannot confirm or refute a profile-read regression.
- **Measurement needed before adoption:** our own profile-read containment cells on 1.5.22, through the T-AGYMATRIX harness (paused).
  - Cells: a `run_command` that lists or counts entries of the user-profile folders outside the workspace (`~/.claude`, `~/.codex`, and the home root). Each must be refused or fail, with 1.5.20 as the control.
  - Plus the venv launcher under the 1.5.22 wrapper (does `agy.test_runner`'s command still start).
  - Adopt only if every cell matches 1.5.20. Then re-pin `tested_version`, the registry (1.5.22 record) and README 157/165.

### Turn 2 checks (final bytes)

- `test_agy*.py` (25 files), `test_cli_worker_agy.py`, `test_no_window.py`, `test_codex_hooks.py` through `test_slot.py`, `-n 2`, `--basetemp=.tmp\b\agyg2`: **1582 passed, 7 skipped** (`turn2-tests.txt`). This covers every test that reads `tested_version`.
- `agy_pins.py verify --workspace .tmp\worktrees\agymatrix --config .tmp\pm-state\agy-local.json`: rc 0, `pins_sha256=99f7d6b1...c7b6`, unchanged (`turn2-pins.txt`).
- `ruff check`: "All checks passed!". `ruff format --check`: "7 files already formatted" (`turn2-ruff.txt`).
- `not_run`:
  - The containment cells (the open item above).
  - Live agy jobs (forbidden this turn).
  - Linux.
  - The second reviewer.

### Turn 2 handoff

- **Current status:** guard accepts both versions (bound to the policy). Pinned and registry-bound to agy 1.5.20. 1.5.22 is held.
- **What was already done:** turn 1 measurements and guard; turn 2 revert, docs, tests, pins.
- **What the next agent must do:**
  - Run the profile-read containment cells on 1.5.22 (T-AGYMATRIX) and decide adoption.
  - Review the guard diff with two reviewers.
- **What must not be repeated:**
  - Raising `tested_version` to 1.5.22 before the containment cells pass.
  - The turn 1 live jobs.

## Fix round 1 (counted 1 of 3; reviews `.tmp/agyg/review1.md` Sonnet, `.tmp/agyg/review2.md` Codex)

### Root cause (written before any edit)

- **F1 (Codex P2, Sonnet P3-1):** `measure_capture` re-implements the guard's envelope check as a key-set comparison. It never ran the guard's value checks (`agy_guard.py:892-902`: event, canonical conversation, root equal to conversation, `error`/`result` strings) or the byte cap and strict parser (`agy_guard.py:1471-1473`). Cause: a copy of guard logic, not the guard's function. Fix: move the envelope checks into one guard function `check_envelope` (called by `check_input`) and the cap plus parse into `parse_input` (called by `_decide_and_receipt`); the probe calls both and records each `Denied` as a difference.
- **F2 (Codex P2):** the probe compares the step set from the pre records only, so a capture without any PostToolUse record looked clean. Cause: the post contract was measured only when records happened to exist. Fix: each stream step that reached `DONE` needs a post record with the same (stepIdx, tool); a capture with no post record at all is a difference too.
- **F3 (Codex P2):** `agy_gates` verifies `agy --version` against one `load_agy_config` snapshot; `_agy_turn` loads a new snapshot (`cli_worker.py:2035`) whose `tested_version` `prepare_turn` writes (`agy_backend.py:2632`). Cause: config re-read between admission and use, with no binding. Fix: `agy_gates` returns the verified version with the usage settings; `main` carries it as the transient `_agy_version` (the auto-fix recursion carries it too); `_agy_turn` refuses before `prepare_turn` when it is absent or differs from the loaded `tested_version`.
- **F4 (Codex P3):** `tested_version()` does `import agy_backend`, which needs the probe folder on `sys.path`; `-I` drops it. Fix: load the sibling by resolved path (as `load_guard` does).
- **Sonnet P3-2/P3-3:** test gaps only (no pre record with `result`; no assertion that the policy version equals `tested_version`).

### Bug-class audit (every place that re-derives a guard check or re-reads config between admission and use)

| Place | Re-derives or re-reads | Result |
|---|---|---|
| `agy_probe.measure_capture` envelope | guard envelope + cap | F1: replaced by the guard's `parse_input` + `check_envelope` |
| `agy_probe.measure_capture` arg shapes | reads the guard's `TOOL_ARGS` | holds: same table (the rest of `check_input` needs the live workspace) |
| `agy_probe.measure_capture` post coverage | none | F2 fixed |
| `agy_probe.policy_file` (offline) | `tested_version()` of the tracked profile | holds (offline guard runs); F4 fixed its loader |
| `agy_probe` live modes (`guarded`, `capture`, `hookfail`, M0) | `live_gate` returns the cfg whose version it verified | holds: one snapshot from check to `prepare_turn` |
| `cli_worker._agy_turn:2035` | reloads cfg after `agy_gates` | F3 fixed (refusal on mismatch) |
| `cli_worker` auto-fix recursion `:2268` | reloads cfg per turn | F3 fixed (carries `_agy_version`) |
| `cli_worker.py:2882` (`max_concurrent_jobs`), `:3142` (test scratch) | reload cfg | not policy inputs; outside this class |
| `agy_backend.turn_gate`, `pinned_agy` in `prepare_turn` | the turn's cfg | same snapshot as the policy write; holds |

### Progress

- Red first: 16 new tests failed on the turn-2 bytes, 2 P3-3 tests passed (test gaps, correct code). Fixes in; agy set 1600 passed, 7 skipped. Next: the other importers, mutants, ruff, pins.
- Other importers 1911 passed; M6 first survived because the runner patched the wrong `cli_worker` module object (test_agy_build loads its own); fixed in the runner, 7/7 killed. Added the `all-none-completed` case for the empty-post branch.

### Findings

| ID | Fix (file:line) | Test (red first) |
|---|---|---|
| F1 (Codex P2, Sonnet P3-1) | `agy_guard.py:877-966`: `check_input` now calls `check_envelope` (917), `call_identity` (943), `call_shape` (953); `parse_input` (910, cap + strict parser) used by `_decide_and_receipt:1498`. `agy_probe.py:671-693` calls the same four guard functions and records each `Denied` | `test_agy_probe.py::test_capture_differs_wherever_the_guard_denies` (9 cases: the 5 reviewer inputs, pre `result`, non-canonical id, bool step, empty call id), `test_capture_uses_the_guard_function_not_a_copy` (guard-side sentinel, duplicate key) |
| F2 (Codex P2) | `agy_probe.py:730-740`: a completed (`DONE`) stream step without a post record, or no post record at all, is a difference | `test_completed_calls_need_a_post_record` (all, one, all-none-completed) |
| F3 (Codex P2) | `cli_worker.py:3136` `agy_gates` returns `{"usage", "agy_version"}`; `main:2916-2930` carries `_agy_version` (transient); auto-fix recursion `:2279` carries it; `_agy_turn:2055-2062` refuses absence or mismatch before `prepare_turn` | `test_cli_worker_agy.py::test_turn_refuses_a_pin_other_than_the_admitted_version` (changed, absent), `test_main_carries_the_admitted_version_to_the_turn` (the reviewer's race through `main`) |
| F4 (Codex P3) | `agy_probe.py:94-103`: `tested_version()` loads `agy_backend` by `HERE / "agy_backend.py"` | `test_offline_policy_version_loads_under_isolated_mode` (`python -B -I`) |
| Sonnet P3-2 | test only | the `(0, "result", ...)` case above |
| Sonnet P3-3 | test only | `test_policy_agy_version_is_the_config_tested_version` (profile pin and a non-default `1.5.22` cfg) |

### Fix round 1 checks (final bytes)

- Agy set (`test_agy*.py`, `test_cli_worker_agy.py`, `test_no_window.py`, `test_codex_hooks.py`), `-n 2`, through `test_slot.py`: **1601 passed, 7 skipped** (covers every `tested_version` reader).
- Other tests importing `cli_worker`, `agy_guard` or `agy_probe` (16 files: `test_cli_worker*.py`, `test_brief_lint`, `test_pm_supervisor`, `test_tool_guard`, `test_fs_links`, `test_hook_robustness`, `test_pm_invariants`, `test_codex_hook_probe`, `test_guard_settings`, `test_process_guard`, `test_precompact_snapshot`, `test_ctx_nudge`, `test_clean_checkout`): **1911 passed, 6 skipped** (source bytes final; only two test files changed after, re-run in the agy set).
- Mutants (scratch copies, `.tmp/agygf1-mut/test_mut.py`): **7/7 killed**: M1 probe skips `check_envelope`; M2 probe `json.loads` instead of `parse_input`; M3 no empty-post check; M4 no completed steps; M5 `_agy_turn` binding off; M6 auto-fix drops `_agy_version`; M7 `main` drops it.
- `ruff check`: "All checks passed!". `ruff format --check`: "10 files already formatted".
- `agy_pins.py verify --workspace .tmp\worktrees\agymatrix --config .tmp\pm-state\agy-local.json`: rc 0, `pins_sha256=99f7d6b1...c7b6` (unchanged). `tested_version` stays 1.5.20; no `configs/`, profile key or hashed record changed, so the configs sweep and digest-pin suites were not required.
- README `tools/agent-workflow/README.md:165` gained one sentence (admitted-version binding, stricter capture).
- `not_run`: live agy (forbidden), Linux, the full repository suite, re-review.

### Configuration audit (fix round 1 delta)

No new user value or profile key. Retained literals in the changed path: `"DONE"` (protocol-bound: the stream step state the parser records), `_agy_version` (protocol-bound: transient in-process key, never stored), `"surrogatepass"` (protocol-bound: lossless re-encoding of the logged text), guard reason strings (protocol-bound). `agy.tested_version` keeps its rows (validated by `load_agy_config`; override test `test_policy_agy_version_is_the_config_tested_version[1.5.22]`; refusal tests the two F3 tests).

### Limits

- (Withdrawn in fix round 2: this was a defect, RR1-1, not a limit. The capture now logs and judges the exact stdin bytes.)
- `measure_capture` cannot apply the workspace and recorded-conversation checks of `check_input`: a capture job has no turn policy. Job B (the guarded turn under the real guard) covers them.

### Fix round 1 handoff

- **Current status:** F1-F4 and both Sonnet test gaps fixed with red-first tests; all target sets green; adoption of 1.5.22 still held.
- **What was already done:** root cause and bug-class audit, guard split (no loosening), probe stricter, admitted-version binding, 7 mutants killed, pins verified.
- **What the next agent must do:** re-review the delta (guard split order, probe envelope, F3 binding through `main` and the auto-fix recursion); then the containment cells before any adoption.
- **What must not be repeated:** the turn 1 live jobs; re-deriving guard checks in the probe; reading `tested_version` for a policy from a config loaded after admission.

## Fix round 2 (counted 2 of 3; re-reviews `.tmp/agyg/rereview1-sonnet.md`, `.tmp/worktrees/agygrv/.tmp/rr1-codex/rereview1-codex.md`)

### Root cause (written before any edit)

- **RR1-1 (Codex residual F1, P2) and Sonnet R3 (same root):** `CAPTURE_HOOK` reads `sys.stdin.read()`, a text-mode stream: it decodes with the platform encoding and translates CRLF to LF. The log keeps that decoded text, and the probe re-encodes it as UTF-8 before `parse_input`. So the probe judged different bytes from the ones the guard reads (`sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)`, `agy_guard.py:1597`). A 4,194,305-byte CRLF input logged as 4,194,304 bytes and matched. Sonnet R3 (non-ASCII counts) is the same defect: lossy text decoding at a byte-limited boundary. Fix at the root: the hook reads `sys.stdin.buffer` and logs the exact bytes (base64, `raw_b64`) beside a text view; `measure_capture` judges only the decoded `raw_b64` bytes, and a record without them is a difference. The round 1 limit is removed, not re-documented.
- **RR1-2 (Codex P3):** `measure_capture` adds the raw `(stepIdx, name)` of every record to its coverage sets, even when the guard just denied the record. An unhashable value (`stepIdx: []`, a list `name`) raises `TypeError`. The same happens in the probe's own `TOOL_ARGS.get(name)`. Fix: coverage sets take only the step and tool the guard functions returned after they passed; the detail checks never index a dict with an unvalidated value; any exception from a guard function counts as a guard denial (the guard's `main` fails closed on any exception, `agy_guard.py:1599`), recorded as a difference. A Hypothesis property test pins "a malformed record is a difference, never an exception".
- **Sonnet R1, R2 and the three surviving mutants (step `< -1`, cap `> MAX + 1`, probe without `call_shape`):** test gaps; code correct.

### Bug-class audit (every place the capture records, decodes, normalizes or re-measures hook input differently from the guard's bytes)

| Place | Before | Result |
|---|---|---|
| `CAPTURE_HOOK` stdin read | text mode: platform decode, CRLF to LF | fixed: `sys.stdin.buffer.read()`, exact bytes logged as `raw_b64` |
| `CAPTURE_HOOK` log `raw` | decoded text | kept as a text view only (`utf-8`, `replace`); never judged |
| `CAPTURE_HOOK` own allow decision | `json.loads` of the text | holds: same text view; a non-JSON or non-UTF-8 input gets no name and is denied (fail closed) |
| `measure_capture` byte cap and parse | UTF-8 re-encoding of the text | fixed: `guard.parse_input(base64-decoded raw_b64)` |
| `measure_capture` key and arg detail lines | `json.loads` view | now from the same parsed bytes (`parse_input` result) |
| `measure_capture` coverage sets | raw, unvalidated values | fixed: guard-returned values only |
| `m0_web_gate`, M0 `capture-tools` (`agy_probe.py:1201,1289`) | `json.loads(rec["raw"])` for a loopback URL lookup | not a contract comparison (the M0 gate reads a URL argument); text view is enough; unchanged |
| `test_agy_probe.record()` fixture | wrote `raw` only | `measure()` wraps `measure_capture` and adds `raw_b64` (UTF-8 of the synthetic text); hook-logged records keep their own |

### Progress (round 2)

- Red first: 11 new probe tests failed on round 1 bytes (6 wire-byte, exact-bytes, 3 malformed, property); guard boundary, call_shape, step -1 and args [] tests passed (test gaps). Fix in `CAPTURE_HOOK` (bytes + `raw_b64`) and `measure_capture` (judges `raw_b64` only, validated coverage, `isinstance` before `TOOL_ARGS.get`). Probe + guard + tools files: 353 passed, 2 skipped. Next: mutants (Sonnet's 3 + 3-5 new), full sets, ruff, pins, README, handoff.
- Mutants 7/7 killed (a first N3 draft was equivalent: raw values read inside the validated block equal the validated ones; replaced by the round 1 placement). ruff clean after moving three trailing comments.

### Findings (round 2)

| ID | Fix (file:line) | Test (red first unless marked gap) |
|---|---|---|
| RR1-1 (Codex P2) + Sonnet R3 | `agy_probe.py` `CAPTURE_HOOK` (~538-550): `sys.stdin.buffer.read()`, logs `raw_b64` (exact bytes) + `raw` text view; `measure_capture` (~678-700) judges only `base64.b64decode(raw_b64, validate=True)` through `guard.parse_input`; no bytes or bad base64 is a difference | `test_agy_probe.py::test_capture_judges_the_exact_wire_bytes` (crlf, non-ascii, crlf-non-ascii x at-cap, cap-plus-one, through the real hook subprocess), `test_a_record_without_its_exact_bytes_is_a_difference` |
| RR1-2 (Codex P3) | `agy_probe.py` (~702-716): coverage sets take only the guard-returned `(step, tool)`; any non-`Denied` exception from a guard function is a "fails the guard closed" difference (the guard's `main` denies on any exception); `TOOL_ARGS.get` only for a string name | `test_a_malformed_record_is_a_difference_never_an_exception` (5 cases), Hypothesis `test_any_malformed_field_is_reported_never_raised` |
| Sonnet R1 | gap | `test_capture_reports_a_guard_denied_call_shape` |
| Sonnet R2 | gap | `test_agy_guard.py::test_input_cap_boundary_counts_wire_bytes` (6), `test_step_index_boundary` (6) |

Mutants (`.tmp/agygf2-mut/test_mut2.py`, scratch copies, each against a shipped test): Sonnet's S2 step `< -1`, S3 cap `+ 1`, S4 probe without `call_shape`; new N1 hook back to text stdin, N2 text fallback when `raw_b64` is absent, N3 unvalidated coverage add (round 1 placement), N4 hash a raw tool name: **7/7 killed**.

Fixture note (approach note): the Codex reviewer's 17 setup errors came from `codex_backend.py:490-494` inspecting the base Python installation (`sys._base_executable`) inside its sandbox; `World.write_pins` pins the real base interpreter because the hooks run it, so a project-local value would not exercise the same pin. Not changed (out of scope).

### Fix round 2 checks (final bytes)

- Agy set (`test_agy*.py`, `test_cli_worker_agy.py`, `test_no_window.py`, `test_codex_hooks.py`), `-n 2`, through `test_slot.py`, `--basetemp=.tmp\b\agygf2`: **1627 passed, 7 skipped**. It covers every file importing `agy_probe` (the only source changed this round) and every `tested_version` reader.
- `ruff check`: "All checks passed!". `ruff format --check`: "3 files already formatted".
- `agy_pins.py verify`: rc 0, `pins_sha256=99f7d6b1...c7b6` (unchanged). No `configs/`, profile key or hashed record changed.
- README `tools/agent-workflow/README.md:165`: the capture sentence now says that the hook logs the exact bytes and the probe judges them.
- `not_run`: live agy (forbidden), Linux, the full repository suite, re-review.

### Fix round 2 handoff

- **Current status:** RR1-1, RR1-2 and Sonnet R1-R3 fixed; the round 1 byte-count limit is withdrawn (it was RR1-1). Adoption of 1.5.22 still held; `tested_version` 1.5.20.
- **What was already done:** root cause and audit first; exact-byte capture; validated coverage; boundary and property tests; 7 mutants killed.
- **What the next agent must do:** delta re-review of `CAPTURE_HOOK` and `measure_capture`; then the containment cells before any adoption.
- **What must not be repeated:** judging a decoded or re-serialized view of hook input; adding unvalidated values to sets; the live jobs.

## Fix round 3 (counted 3 of 3, the last; re-review `.tmp/agyg/rereview2-sonnet.md`, PASS WITH FINDINGS, 3 P3)

### Root cause (written before any edit)

- **N1, N2 (test gaps):** every round 2 test built `raw_b64` from the same UTF-8 text as `raw`, and the only invalid base64 sample (`not base64!`) fails on padding with or without `validate=True`. So no shipped test separates "judge the bytes" from "judge the text view", or strict from lenient base64. The production code is correct (Sonnet's probes); the tests never put the two views in disagreement.
- **N3 (real, pre-existing line):** `measure_capture` checks the record's `mode` with `mode not in guard.EVENTS`, a dict membership test on an unvalidated value: an unhashable `mode` (list, dict) raises `TypeError`, and a record that is not an object raises `AttributeError` at `rec.get`. Same class as RR1-2 (hashing a raw value), at the record level that round 2 did not audit. Fix: type-check the record and `mode` before any membership test; both are differences.
- **Sonnet M3 (generic `except` around the envelope and call checks):** no real input makes the guard functions raise a non-`Denied` exception (Sonnet's sweep), so only a labelled guard double that raises can pin the branch. **M5 (raw `stepIdx`):** equivalent by construction: `check_envelope` returns `data["stepIdx"]` itself (`agy_guard.py:929,940`) after the type checks; to be shown by an executed identity check.

### Bug-class audit (every unvalidated record value used as a dict key, set member or membership operand in `measure_capture`)

| Place (`agy_probe.py`) | Value source | Result |
|---|---|---|
| `rec.get(...)` (~676) | a log line, any JSON value | **fix**: a non-object record is a difference |
| `mode not in guard.EVENTS` (~678) | record field | **fix** (N3): `isinstance(mode, str)` first |
| `HOOK_INPUT_EXTRA.get(version)`, `version in ...` | caller: validated profile `tested_version` (`str(...)`, line 103) or the CLI override string | holds (not record data) |
| `set(data)`, `set(call)`, `set(args)`, `sorted(...)` | keys of parsed JSON objects (always `str`) | holds |
| `row.get(str(mode))`, `EVENTS.get(str(mode))`, `tools.setdefault(str(name))` | stringified | holds |
| `TOOL_ARGS.get(name)` | record field | holds (round 2 `isinstance(name, str)`) |
| `hook_steps`/`post_steps` add | guard-returned `(int, str)` | holds (round 2) |
| `stream_steps`, `completed` | `agy_backend.parse_stream` (refuses a non-string `tool_name`, `agy_backend.py:3646`) | holds (stream, not a record) |

### Progress (round 3)

- Fix: `measure_capture` refuses a non-object record and a non-string `mode` before any membership test. Tests added: bytes-vs-text-view (real hook, invalid UTF-8 in a string), garbage-view reverse, strict base64 (6), malformed record envelope (9), guard double failing closed (3), parser RecursionError (real input), admitted-step identity (Hypothesis). ruff check/format clean. Next: probe file run, mutants `.tmp/agygf3-mut/test_mut3.py`, full sets, pins.
- Probe file 120 passed; mutants 10/10 killed, M5 survived as expected (equivalence pinned); agy set 1649 passed, 7 skipped; pins unchanged. A first probe run waited 20 min for the single slot (held by `af01`) and was cut by the harness before pytest started; its queued waiter (my PID 17356) was stopped by PID and the run restarted.

### Findings (round 3)

| ID | Fix (file:line) | Test |
|---|---|---|
| N1 (P3) | gap; code correct | `test_agy_probe.py::test_the_verdict_judges_the_logged_bytes_not_the_text_view` (real hook, invalid UTF-8 byte in a JSON string: text view admitted by the guard, bytes refused `UnicodeDecodeError`); `test_a_garbage_text_view_with_good_bytes_is_no_difference` (reverse, plus valid text beside denied bytes) |
| N2 (P3) | gap; code correct | `test_raw_b64_is_decoded_strictly` (`!`, space, newline, `-`, `=`, `*` inside valid base64) |
| N3 (P3) + audit | `agy_probe.py` `measure_capture` (~675-682): a non-object record and a non-string `mode` are differences before any membership test | `test_a_malformed_record_envelope_is_a_difference` (9: list/dict/int/None mode, list `raw_b64`, list/str/int/None record) |
| Sonnet M3 | gap; pinned | `test_a_guard_function_failing_closed_is_a_difference` (labelled double `RaisingGuard`: `check_envelope`, `call_identity`, `call_shape` raise `RuntimeError`); the parse-side branch by real input: `test_input_that_fails_the_parser_closed_is_a_difference` (`[` x 100,000, `RecursionError`) |
| Sonnet M5 | equivalent, executed | `check_envelope` returns `data["stepIdx"]` itself (`agy_guard.py:929,940`); Hypothesis `test_the_admitted_step_is_the_raw_step_index` asserts identity for every admitted value; the mutant survives five coverage tests (`test_mut3.py::test_m5_raw_step_index_is_equivalent`) |

Mutants (`.tmp/agygf3-mut/test_mut3.py`, scratch copies, each against a shipped test, through `test_slot.py`): Sonnet's M6 (x2 tests), M7, M1, M3; new R1 no mode type check, R2 type check after membership, R3 no record check, R4 record check admits lists, R5 no parse-side generic except: **10/10 killed** (log `.tmp/b/agygf3/m1.log`).

### Fix round 3 checks (final bytes)

- `test_agy_probe.py`, `-n 2`: 120 passed. Agy set (`test_agy*.py`, `test_cli_worker_agy.py`, `test_no_window.py`, `test_codex_hooks.py`; covers every `agy_probe` importer and `tested_version` reader, `rg` over `tools/` and `tests/`), `-n 2`, `--basetemp=.tmp\b\agygf3\f1`: **1649 passed, 7 skipped**.
- `ruff check`: "All checks passed!". `ruff format --check`: "2 files already formatted".
- `agy_pins.py verify --workspace .tmp\worktrees\agymatrix --config .tmp\pm-state\agy-local.json`: rc 0, `pins_sha256=99f7d6b1...c7b6` (unchanged). No `configs/`, profile key or hashed record changed; configs sweep and digest-pin suites not required. `tested_version` 1.5.20.
- `not_run`: live agy (forbidden), Linux, the full repository suite, re-review.

### Configuration audit (round 3 delta)

No configuration value added or read. Retained literals in the changed lines: the diff texts (`record {i}: not an object`) are `protocol-bound` report strings; `guard.EVENTS` keys are the guard's `protocol-bound` event names. Test literals (`MARK`, damage characters, 100,000 nesting depth) are `test-only`.

### Limits

- None new. The README capture sentence (round 2) still holds; no doc change.

### Fix round 3 handoff

- **Current status:** N1-N3 closed; Sonnet's M3 pinned, M5 recorded equivalent by an executed identity test; adoption of 1.5.22 still held; `tested_version` 1.5.20. Counted rounds exhausted (3 of 3).
- **What was already done:** root cause and audit first; record and `mode` type checks; 22 new tests; 10 mutants killed.
- **What the next agent must do:** delta review of `measure_capture` (~675-682) and the round 3 tests if the PM wants one; then the containment cells before any adoption.
- **What must not be repeated:** membership tests on unvalidated record values; tests whose two views (`raw`, `raw_b64`) always agree; the live jobs.

## Closing gaps (trivial, not a counted round; delta 3 PASS WITH FINDINGS, P3 only; R-008; decisions 672, 673)

| Finding | Class | Pin |
|---|---|---|
| Sonnet R3-1 (P3): non-ASCII `raw_b64` unpinned | test gap | `test_raw_b64_padding_and_non_ascii_faults_are_differences[non-ascii-tail]` (`é30=`) and `[non-ascii-only]` |
| Haiku P3: padding-only base64 faults unpinned | test gap | same test: `e30`, `e30==`, `e30=e`, `e30\x00` |
| Haiku nit: round-history wording in comments | comment-only | removed from `agy_probe.py` comments and the touched docstrings of `test_agy_probe.py`; no logic change |

Mutants (scratch copies `.tmp/agygt-mut/<name>/`, built by `.tmp/agygt-mut/mutate.py`, run through `test_slot.py`): `narrow` (`except ValueError` to `except binascii.Error`, `agy_probe.py:~687`): **killed**, 2 failed (`[non-ascii-tail]`, `[non-ascii-only]`, `UnicodeEncodeError` from `base64.b64decode`), 124 passed; `autopad` (decode of `encoded + '=' * (-len(encoded) % 4)`): **killed**, 1 failed (`[missing-pad]`), 125 passed. The 1 error in each run is the scratch-location teardown artifact (`aw_helpers` resolves `protected_names.py` outside the copy), not a kill. Logs `.tmp/agygt-mut/narrow.log`, `autopad.log`.

Checks: `test_agy_probe.py` + `test_agy_guard.py` (`-n 0`, `--basetemp=.tmp\b\agygt`): 220 passed, 1 skipped. Agy set (`test_agy*.py`, `test_cli_worker_agy.py`, `-n 2`; log `.tmp/agygt-mut/agyset.log`): **1345 passed, 7 skipped**, rc 0 (a narrower set than round 3's 1649, which added `test_no_window.py` and `test_codex_hooks.py`; not re-run here). `ruff check`: "All checks passed!". `ruff format --check`: "2 files already formatted". `agy_pins.py verify --workspace .tmp\worktrees\agymatrix --config .tmp\pm-state\agy-local.json`: `pins_sha256=99f7d6b1...c7b6` (unchanged). `tested_version` 1.5.20. No `configs/` or profile change. `not_run`: live agy, Linux, the full repository suite.

- **Current status:** both P3 gaps pinned by shipped tests; comments cleaned; adoption of 1.5.22 still held; `tested_version` 1.5.20; production logic unchanged.
- **What was already done:** 6 new cases in one parametrized test; round-history wording removed; ruff clean.
- **What the next agent must do:** nothing for this closure; the PM commits rounds 1-3 and this change.
- **What must not be repeated:** another review round for P3 test gaps (decision 613); live agy jobs.
