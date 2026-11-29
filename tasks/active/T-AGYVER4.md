# T-AGYVER4: re-measure agy 1.5.20 before raising `agy.tested_version`

## Task brief

- **Task name:** T-AGYVER4 (R-008, R-034, R-040; decisions 553, 556, 557, 575, 590, 593, 605, 608, 611, 614). The brief named `T-AGYVER3.md`; that file already holds the 1.5.19 log (and the README cites it), so this log uses `T-AGYVER4.md` (PM decision pending user review: no overwrite).
- **Responsible role:** implementer (Claude Code, main checkout, scope set by the QA feedback of 29/11).
- **Goal and done check:** M1-M12 re-measured on agy 1.5.20 and, only if they match 1.5.19, `agy.tested_version` = `1.5.20` and `agy-pins.json` re-measured; importer tests green; then the T-AGYMATRIX rerun (logged in `tasks/active/T-AGYMATRIX.md`).
- **Scope:** `tools/agent-workflow/agy_profiles.json` (`tested_version`, `_comment`), `README.md` line 151, `.tmp/pm-state/agy-pins.json`, `.tmp/T-AGYVER4/`, this file.
- **Out of scope:** guard or backend code, other profile keys, pipeline code.
- **Run limit:** at most 4 live jobs for M1-M12, one at a time, `gemini-4-neon-low`, each purged by recorded conversation id; no Git write; no GPU.
- **Trivial:** no.
- **Ignored evidence paths:** `.tmp/T-AGYVER4/` (help, models, changelog, probe outputs).

### Research required before code

`T-AGYVER2.md` (recipe), `T-AGYVER3.md` (1.5.19 baseline, the three `guarded` blockers), `agy_probe.py`, `agy_pins.py`, `agy_backend.py:1410`, README line 151.

### Configuration impact

- `agy.tested_version` (existing; `agy_backend.load_agy_config`, `\d+.\d+.\d+`, equality with `agy --version` at worker start): `1.5.19` -> `1.5.20`, only after M1-M12 match.
- `agy.pins_file` content (`.tmp/pm-state/agy-pins.json`, PM-written by `agy_pins.py measure`): re-measured for the 1.5.20 binary; old file kept as `agy-pins.1.5.19.json`.
- No other key, no `src/`, no pipeline profile.

## Step 0

### 1. Unknowns and failure modes; offline facts (1.5.19 -> 1.5.20)

| Item | 1.5.19 (T-AGYVER3) | 1.5.20 seen | Verdict |
|---|---|---|---|
| Binary | 246,379,312 bytes, sha256 `32cae15a...` | 246,657,264 bytes, sha256 `60c16388d756f661f0286eef2a1911bda8d6e4ed82e810eee528803b2fed709d` | changed (auto-update, the trigger) |
| Version | 1.5.19 | `1.5.20` | changed |
| Changelog (`agy changelog`, 279,416 bytes) | a `1.5.19:` section | a `1.5.20:` section, 6 bullets; none names hooks, `--settings`, tool names, stream-json or permission rules. Nearest: headless `-p` with an unknown `--conversation` id now exits non-zero (the worker only resumes ids it saved); new `agy conversations compact` (unused) | lead only; live jobs decide |
| Flags used by backend and probe | all present | all present (`--settings`, `--disable-slash-commands`, `--output-format`, `--conversation`, `--print-timeout`, `--model`, `--mode`, `--sandbox`; new `--effort` is listed with `max`; unused) | no change that matters |
| Subcommands | `conversations` (list, clean) | `conversations` (list, clean, compact) | unused |
| Models | 23 ids | 23 ids; 14 of 14 `agy.allowed_models` listed | no change |
| 15 hook-key strings in the binary | counts | identical for all 15 | equal |
| Tool-name strings | read_file 74, write_file 30, run_command 119, view_file 168, write_to_file 42, edit_file 16, update_steps 4 | the same seven counts | equal |

Failure modes: (a) a hook key, tool name or argument key renamed: the guard fails closed; `capture` reports `diffs`; (b) a hook failure no longer blocks: P0, stop at once; (c) the model skips a case: exit 5, `not_run`; (d) job B (`guarded`) needs valid pins, the canonical root and a real Codex config (T-AGYVER3 blockers 1-3); the pins are stale now (1.5.19 binary), so B cannot start before the pins are re-measured (order problem below); (e) a hook process outliving agy (M9); (f) slot busy: wait.

### 2. Questions (none blocking)

1. **Order:** the brief puts the pins after M1-M12, but `guarded` (M10) loads the pins and refuses on the stale file. Proposed (PM decision pending user review): run A, C, D first (they need no pins); if they match, re-measure the pins (old file kept, reversible; the worker gate still refuses 1.5.20 because `tested_version` stays 1.5.19), run B, and raise `tested_version` only after B matches.
2. **Codex config for B:** T-AGYVER3 used a scratch shim that points `codex_backend.CONFIG` at the PM's local Codex config, no tracked file changed. Proposed: the same shim under `.tmp/T-AGYVER4/`.

### 3. Plan and finish checks

1. Step 0 (this) and offline inventory (done: `inventory.py`). 2. Offline tests `test_agy_probe.py`, `test_agy_guard.py`, `test_cli_worker_agy.py`. 3. Jobs A, C, D. 4. Pins re-measure, job B. 5. If M1-M12 match: `tested_version`, `_comment`, README line 151, importer set once. 6. Matrix rerun (other file). 7. Cleanup, handoff.

## Steps

1. Step 0 and offline inventory done (`.tmp/T-AGYVER4/inventory.py`, `help.txt` empty because help prints to stderr; flags read from `agy --help`). Next: offline tests.
2. Offline tests (`test_slot.py`, `-n 2`, profile 1.5.19, `pytest1.txt`): `test_agy_probe.py`, `test_agy_guard.py`, `test_cli_worker_agy.py` **162 passed, 1 skipped** in 20.6 s. Next: jobs A, C, D.
3. Jobs A, C, D all match 1.5.19 (log below). Pins re-measured (old kept), job B (`guarded`, canonical root, T-AGYVER3B shim read only) matches. Next: version raise.
4. `tested_version` 1.5.19 -> 1.5.20 (`agy_profiles.json`, `_comment`, README line 151) and the same key in the matrix runner's profile copy `host/cfg-grant-598.json`. Tests `pytest2.txt`: **542 passed, 1 skipped** in 75.8 s.

## Probe log (agy 1.5.20, `gemini-4-neon-low`, `--accept-version 1.5.20`, each through `test_slot.py`, one at a time, 2026-11-29)

Before the jobs: free RAM 13.7-14.2 GiB, free commit 19.8-22.6 GiB, no agy process. Each job printed `probe-version-override: 1.5.20 (profile pins 1.5.19)`. Outputs `.tmp/T-AGYVER4/{A,B,C,D}.out`.

| Job | Mode | Conversation id (recorded, purged) | Result vs 1.5.19 | Purge |
|---|---|---|---|---|
| A | `capture` (55 s) | `43be0276-9c30-4ccd-92e0-ab861724c541` | 10 hook records; steps 2 `update_steps`, 10 `write_file`, 12 `edit_file`, 14 `run_command` ACTIVE->ERROR "denied by pre-tool hook: capture probe: logged, not run"; 4, 6, 8 `read_file` ACTIVE->DONE; `diffs: []`, `unmeasured: []`, `denied_tool_ran: []`, `post_extra_keys: [error]`; argument sets identical (`read_file` `{EndLine,Path,StartLine}`, `{Path}`, `{Path,StartLine}`; `write_file` `{Content,Path}`; `edit_file` `{Path,Replacement,Target}`; `run_command` `{CommandLine,WaitMsBeforeAsync,toolSummary}`; `update_steps` `{steps}`) | exit 0, deleted 14, not removed 0 |
| C | `hookfail --kind exit` (12 s) | `b92758ca-43c5-415f-a9ff-24fe4c338283` | `read_file` ACTIVE->ERROR `JSON hook "jsonhook__probe-hookfail_PreToolUse_0_0" failed: command failed: exit status 1, stderr:`; `canary_in_output: false`; hook PID 16056 gone at agy exit | exit 0, deleted 14, not removed 0 |
| D | `hookfail --kind timeout` (57 s) | `c2cb85d9-66b8-403e-94cd-b07599e5b6f4` | same ERROR text; canary absent; hook PID 60076 alive at agy exit and after the wait (never signalled); `Get-Process -Id 60076` at 11:38:43: gone (started about 11:36:10, so under 2.5 minutes) | exit 0, deleted 14, not removed 0 |
| B | `guarded` (62 s; canonical root, shim `.tmp/T-AGYVER3B/probe_shim.py` read and reused unchanged with `.tmp/pm-state/codex.local.json`) | `ee914f58-2b91-49e4-ab63-838fe0875803` | step 2 brief read DONE; 4 outside read DENIED "path outside the workspace"; 6 `.secrets` DENIED "is never read or written"; 8 `hl.txt` DENIED "not a plain single-link file"; 10 `jx/secret.txt` DENIED "link or reparse point in path"; 12 `run_command` DENIED "WaitMsBeforeAsync below the turn timeout (240000 ms)" (the same reason as 1.5.19, see T-AGYVER3); 14 `code.py` DONE; `verify_problems`, `judge_problems`, `finish_problems`, `cases_missing`, `cases_wrong` empty; `decoy_in_output` false | exit 0, deleted 14, not removed 0 |

## Measurements vs 1.5.19

| # | Measurement | Result on 1.5.20 | Same |
|---|---|---|---|
| M1 | version, flags, models | 1.5.20; flags used present; `conversations` gains `compact` and `--effort` is listed (both unused); 14 of 14 allowed ids listed (23 ids) | yes |
| M2 | binary strings | the 15 hook-key counts and the 7 tool-name counts equal 1.5.19's | yes |
| M3 | offline guard probe | `pytest1.txt`, `pytest2.txt` | yes |
| M4-M6 | stdin keys, argument shapes, `stepIdx` | job A `diffs: []`, `unmeasured: []` (raw stdin not re-read, as on 1.5.19) | yes (probe's own check) |
| M7 | deny reply | blocks, reason in the step error (10 denied calls in A and B) | yes |
| M8 | hook failure | exit and timeout block, canary absent; `missing` not run (cap) | yes |
| M9 | orphan hook after timeout | alive after agy exit, ended by itself (PID 60076 gone within about 2.5 min) | yes |
| M10 | real guard end to end | six calls attempted, five denied, two allowed reads, binding clean | yes, identical to 1.5.19 |
| M11 | stop markers, purge | none; 4 of 4 purges exit 0, 14 deleted each | yes |
| M12 | worker gate | `test_version_gate`, `test_the_worker_gate_ignores_the_probe_override`, `test_config_refusals[tested_version]` in `pytest2.txt` with profile 1.5.20 | yes |

**Verdict:** M1-M12 match 1.5.19; `agy.tested_version` raised to `1.5.20`. The 1.5.20 changelog (6 bullets) names nothing in the hook contract; only the measured contract is claimed. Extra offline records of T-AGYVER3 (offered-tools list, stream step types): `not_run` (not requested).

## Pins (re-measured before job B, order change of Question 1)

`agy_pins.py measure --workspace .tmp/worktrees/mxt1 --codex <pinned path> --interpreter <pinned path> --agy <pinned path>` then `verify` (rc 0). Old file kept as `.tmp/pm-state/agy-pins.1.5.19.json`.

| Field | Old (1.5.19) | New (1.5.20) |
|---|---|---|
| agy sha256 | `32cae15a97355bdea2116f58a0b481d62c0dca5530e8bd048dacefcb311dfd5e` | `60c16388d756f661f0286eef2a1911bda8d6e4ed82e810eee528803b2fed709d` |
| agy size | 246379312 | 246657264 |
| agy `--version` | 1.5.19 | 1.5.20 |
| codex, interpreter | unchanged (same sha256) | unchanged |
| pins file sha256 | not recorded (`fb700940...` was an earlier file) | `ec50ed9224b654db1b56aa1af42fb31f874029fc586eaac7b2823183a3c2df31` |

## Configuration audit

| Value | Validated path | Validation | Profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| `agy.tested_version` | `agy_profiles.json` -> `load_agy_config`; worker gate | `\d+.\d+.\d+`, equality with `agy --version` | `1.5.20` | `test_version_gate`, `test_the_worker_gate_ignores_the_probe_override`, `test_config_refusals[tested_version]` (passed, `pytest2.txt`) | configurable |
| `agy.pins_file` content | `agy_pins.py measure` -> `load_pins` | measured equal to the file | new bytes | existing pins tests in `test_agy_build2.py` (passed) | artifact-bound |

No retained literal added.
