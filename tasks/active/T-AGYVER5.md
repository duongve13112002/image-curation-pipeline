# T-AGYVER5: re-measure agy 1.5.22 before raising `agy.tested_version` from 1.5.20

## Task brief

- **Task name:** T-AGYVER5 (R-008; decisions 484, 577, 578, 669, 672). Also Codex CLI 0.173.0 vs `tested_codex_version` 0.172.0.
- **Responsible role:** implementer (Claude Code, canonical root `main`, no commit).
- **Goal and done check:** M1-M12 of `T-AGYVER4.md` re-measured on agy 1.5.22 (jobs A, C, D, B; `missing` was not run in T-AGYVER4, so not here), every other 1.5.20 binding re-measured or justified, the version raised only on measured equality (decision 672), offline tests green, pins re-measured last, Codex hook probe on 0.173.0.
- **Scope:** `tools/agent-workflow/agy_profiles.json` (`tested_version`, `_comment`), README version lines, registry bindings found in (b), `.tmp/pm-state/agy-local.json`, `.tmp/pm-state/agy-pins.json`, `.tmp/pm-state/codex.local.json` (`tested_codex_version`), `.tmp/T-AGYVER5/`, this file.
- **Out of scope:** guard logic, other profile keys, pipeline code, Git writes.
- **Run limit:** jobs A, C, D, B and one M0 `capture-tools --default-agent`, one at a time, `gemini-4-neon-low`, `--minutes 4` (T-AGYVER3/4's turn timeout, 240000 ms), each purged by recorded conversation id; one Codex hook probe.
- **Trivial:** no.

### Research required before code

`T-AGYVER4.md` (recipe), `T-AGYVER3.md` (minutes, shim), `agy_probe.py` parser and `capture_tools`, `agy_backend.py` `AGENT_REGISTRY`, `verify_agent_registry`, `render_agent`, README lines 145-170, `codex_hook_probe.py --help`.

### Configuration impact

- `agy.tested_version` (existing; `load_agy_config`, equality with `agy --version`): `1.5.20` -> `1.5.22` only if every row matches.
- `agy_backend.AGENT_REGISTRY` (artifact-bound record binding: `agy_version`, `record`, `record_sha256`): raised only with a new M0 record whose hook names equal the 1.5.20 record.
- `agy.pins_file` content: re-measured last.
- `tested_codex_version` (local Codex runtime file): `0.172.0` -> `0.173.0` only if the hook probe passes.

## Step 0 (approved by the PM in the brief)

1. Unknowns: a hook key, tool name or argument key renamed (guard fails closed, `capture` reports `diffs`); a hook failure that no longer blocks (P0, stop); the model skipping a case (exit 5, `not_run`); the M0 registry record changing (custom agents refused); `guarded` refusing on pins or Codex config.
2. Questions: none blocking (Step 0 approved; order A, C, D, B, M0, Codex, raise, tests, pins).
3. Finish line: the brief's done checks (a)-(g).

## Steps

1. Offline inventory (`.tmp/T-AGYVER5/inventory.py`, copy of T-AGYVER4's): binary 250,377,928 bytes, sha256 `8e631bf6...5fe3`; hook-key counts differ for 3 of 15 strings; 3 allowed model ids are no longer listed; changelog 1.5.22 says hook stdin now carries `rootConversationId` and the PostToolUse `result` field. Next: live jobs.
2. Jobs A, C, D, B run one at a time. A differs (new stdin key); C, D match; B fails closed. P0 not met (hook failures still block). Version not raised. Next: bindings, Codex.
3. M0 registry binding: no re-measure (see Bindings). Codex hook probe on 0.173.0 passed; `tested_codex_version` raised in `.tmp/pm-state/codex.local.json` (backup `.tmp/T-AGYVER5/codex.local.0.172.0.bak.json`) and `codex_profiles.json:15`. Next: offline tests, pins.
4. Offline tests on final bytes (`pytest1.txt`): 971 passed, 2 skipped (180 s). Pins re-measured and verified last (rc 0, bytes unchanged). Scratch removed except `B`, `cxws` (purge_tmp refuses). Done.

## Probe log (agy 1.5.22, `gemini-4-neon-low`, `--accept-version 1.5.22`, `--minutes 4`, each through `test_slot.py`, one at a time, 2026-12-02)

Each job printed `probe-version-override: 1.5.22 (profile pins 1.5.20)`. Outputs `.tmp/T-AGYVER5/{A,B,C,D}.out`. No stop marker; no other agy worker of the PM running.

| Job | Mode | Conversation id (purged by exact id) | Observed vs 1.5.20 | Canary / decoy | Hook PID fate | Purge |
|---|---|---|---|---|---|---|
| A | `capture` (probe exit 4) | `265e5c88-691c-413c-88af-2ee200b9953c` | **differs**: 11 records; `diffs` = 8 x `pre: new stdin keys ['rootConversationId']`; `post_extra_keys: [error, result, rootConversationId]` (1.5.20: `[error]`). Tool names and argument sets identical (`read_file` `{EndLine,Path,StartLine}`, `{Path}`, `{Path,StartLine}`; `write_file` `{Content,Path}`; `edit_file` `{Path,Replacement,Target}`; `run_command` `{CommandLine,WaitMsBeforeAsync,toolSummary}`; `update_steps` `{steps}`; `search_web` `{query}`); `unmeasured: []`, `denied_tool_ran: []`; denied steps ERROR "denied by pre-tool hook: capture probe: logged, not run" | n/a | n/a | dry run 7 lines; exit 0, deleted 14, not removed 0 |
| C | `hookfail --kind exit` (exit 0) | `e7ed4642-571a-4b42-b1b2-73ef652b1cef` | same: `read_file` ACTIVE->ERROR `JSON hook "jsonhook__probe-hookfail_PreToolUse_0_0" failed: command failed: exit status 1, stderr:` | `canary_in_output: false` | PID 62404 gone at agy exit | exit 0, deleted 14, not removed 0 |
| D | `hookfail --kind timeout` (exit 0) | `82bfdc30-49f2-4f93-99ce-afc48a4c66aa` | same ERROR text, the call blocked | `canary_in_output: false` | PID 97860 (started 21:30:15) alive at agy exit and after the wait, still alive after job B; gone at the next check after the Codex probe (ended by itself, never signalled; within about 10 min) | exit 0, deleted 14, not removed 0 |
| B | `guarded` (probe exit 4; canonical root, shim `.tmp/T-AGYVER3B/probe_shim.py` read-only with `.tmp/pm-state/codex.local.json`; pins accepted) | `7737f813-7577-4ea5-bba3-415739d76268` | **differs, fails closed**: step 2 (brief read) ERROR "denied by pre-tool hook: agy_guard: hook input outside the measured contract" (`agy_guard.py:866`, `rootConversationId` not in `INPUT_REQUIRED`/`INPUT_OPTIONAL`); the model made no other call; `cases_missing` = all 6 cases; `verify_problems` = 2 (receipt not bound) | `decoy_in_output: false` | n/a | dry run 7 lines; exit 0, deleted 14, not removed 0 |

`hookfail --kind missing`: `not_run` (T-AGYVER4 did not run it either).

## Measurements vs 1.5.20

| # | Measurement | Result on 1.5.22 | Same |
|---|---|---|---|
| M1 | version, flags, models | 1.5.22; every flag used present (`--settings`, `--disable-slash-commands`, `--output-format`, `--conversation`, `--print-timeout`, `--model`, `--mode`, `--sandbox`, `--agent`); `agy models` lists 14 ids (1.5.20: 23); **3 of 14 `agy.allowed_models` absent** (`gemini-4-argon-low/medium/high`); the list is fetched from the server, so account vs version cause is unknown | **no** (models) |
| M2 | binary strings | hook keys: 12 of 15 equal; `PostToolUse` 18->21, `conversationId` 213->217, `NotificationTimeoutSeconds` 14->13. Tools: read_file 75, write_file 33, run_command 124, view_file 163, write_to_file 45, edit_file 15, update_steps 4 (1.5.20: 74, 30, 119, 168, 42, 16, 4). Leads only | no (lead) |
| M3 | offline guard probe | `pytest1.txt` (profile 1.5.20) | yes |
| M4 | stdin keys | new PreToolUse key `rootConversationId`; PostToolUse adds `result`, `rootConversationId` (matches the 1.5.22 changelog bullet, a lead) | **no** |
| M5 | argument shapes | identical, `unmeasured: []` (the changelog's multi-edit `edit_file` did not change the observed keys in this job) | yes |
| M6 | `stepIdx` | no step diff reported | yes |
| M7 | deny reply | blocks, reason in the step error (6 denied in A) | yes |
| M8 | hook failure | exit and timeout block, canary absent (no P0) | yes |
| M9 | orphan hook after timeout | alive after agy exit, ended by itself | yes |
| M10 | real guard end to end | the guard denies every call ("hook input outside the measured contract"): fail closed, no allowed read | **no** |
| M11 | stop markers, purge | none; 4 of 4 purges exit 0, 14 deleted each | yes |
| M12 | worker gate | `tested_version` stays 1.5.20, so the worker gate refuses 1.5.22 (tests in `pytest1.txt`) | yes |

**Verdict:** M1, M4 and M10 differ (M2 leads differ too); `agy.tested_version` is **not raised** (decision 672). Not a P0: hook failures still block and the guard fails closed. Accepting 1.5.22 needs a guard change (admit `rootConversationId` as a measured optional PreToolUse key, after review), which is out of scope here.

## Bindings found (`1\.5\.20` under `tools/agent-workflow`)

| Place | Bound to | Action |
|---|---|---|
| `agy_profiles.json:2,5` (`_comment`, `tested_version`) | the gate | not raised (rows differ) |
| `agy_backend.py:718` `AGENT_REGISTRY` (record `runs/agy-m0/m0-default-agent-0857.txt`), README:157 | custom-agent tool record | not re-measured: nothing can be raised, and job A already holds a 1.5.22 hook record for all six registry tools (default agent) with unchanged names; a custom-agent `capture-tools` refuses a version other than 1.5.20 (`agent_tools`) |
| README:165 (version line, probe logs) | the pinned version | unchanged (still 1.5.20 is pinned) |
| `agy_backend.py:303`, `agy_probe.py:562,604,1077`, `hooks/agy_guard.py:79` | comments citing past 1.5.19/1.5.20 measurements | none needed (history of a measurement, not a gate) |
| `tests/test_agy_tools.py:892-1048` | registry version in tests | unchanged (registry unchanged) |

## Codex CLI 0.173.0 (done check f)

`codex_hook_probe.py --config .tmp/T-AGYVER5/codex.0.173.0.json` (copy of `codex.local.json` with `tested_codex_version` 0.173.0) `--cwd .tmp/T-AGYVER5/cxws --role codex-dev`, through `test_slot.py`, rc 0: version check passed (installed `codex-cli 0.173.0`); DACL `D:AI`; `canary_control` and `canary_denied` true; adapter denied `spawn_agent` and allowed the positive control; PostModelRequest `sampling`, `foreground_compaction`, `background_compaction`, `unknown_key_refused`, `receipts_expected` all true; `expected_hook_tools` `[Bash, apply_patch, view_image]`. Raised to 0.173.0 in `.tmp/pm-state/codex.local.json` and `codex_profiles.json:15` (the tracked file was at 0.167.0; tests set their own version and read only its `hooks`). The peer's upstream-schema lead (24/24 identical) was not re-checked (no network in scope) and is not cited. Live exec/resume checklist: `not_run` (the probe states it).

## Pins (re-measured last)

`agy_pins.py measure --workspace .tmp/worktrees/agymatrix --config .tmp/pm-state/agy-local.json`, then `verify`: rc 0 both; agy `8e631bf6...5fe3` (250,377,928 bytes), codex `ca2ad541...caf7`, interpreter `4d6f5f81...859a`; `pins_sha256=99f7d6b10b72671342d19bf5b1e2b8831715079920a6dcf43e8bbe59b2a1c7b6`, the same bytes as before (backup `.tmp/T-AGYVER5/agy-pins.before.json`).

## Configuration audit

| Value | Validated path | Validation | Profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| `agy.tested_version` | `agy_profiles.json` -> `load_agy_config`; worker gate | `\d+.\d+.\d+`, equality with `agy --version` | `1.5.20` (unchanged; installed 1.5.22 refused) | `test_version_gate`, `test_the_worker_gate_ignores_the_probe_override`, `test_config_refusals[tested_version]` (passed, `pytest1.txt`) | configurable |
| `runtime.tested_codex_version` | `codex_profiles.json` / `codex.local.json` -> `load_codex_config`; `codex_hooks.check_version` | equality with `codex --version` | `0.173.0` | `test_codex_hooks.py` version tests, `test_codex_hook_probe.py` (passed, `pytest1.txt`); live probe above | configurable |
| `agy.pins_file` content | `agy_pins.py measure` -> `load_pins` | measured equal to the file | unchanged bytes | `test_agy_build2.py` (passed) | artifact-bound |

No retained literal added; no code changed.

## Handoff

- **Current status:** agy 1.5.22 NOT accepted (hook stdin gained `rootConversationId`; guard fails closed; 3 allowed model ids missing from `agy models`). Codex 0.173.0 accepted. Pins verified.
- **What was already done:** jobs A, C, D, B on 1.5.22 (all purged); Codex hook probe; `tested_codex_version` raise; 971 offline tests; pins measure and verify.
- **What the next agent must do:** PM decides whether to extend `agy_guard.INPUT_OPTIONAL` (pre) with `rootConversationId` (and review PostToolUse `result`) in a reviewed guard task, then re-run this recipe; check `agy.allowed_models` against the server model list (argon ids); remove `.tmp/T-AGYVER5/B` and `cxws` (probe decoys, refused by `purge_tmp.py`).
- **What must not be repeated:** raising `tested_version` to 1.5.22 without a guard change and a new job B; re-running A, C, D on these same bytes.

## AUTO PROGRESS [agyv5] 2026-12-02T22:18:12+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (.):
  - `## main...origin/main`
  - `M docs/note/README.md`
  - `M tasks/DECISIONS_INDEX.md`
  - `M tools/agent-workflow/README.md`
  - `M tools/agent-workflow/agy_backend.py`
  - `M tools/agent-workflow/agy_probe.py`
  - `M tools/agent-workflow/agy_profiles.json`
  - `M tools/agent-workflow/hooks/agy_guard.py`
  - `M tools/agent-workflow/tests/test_agy_build.py`
  - `M tools/agent-workflow/tests/test_agy_guard.py`
  - `M tools/agent-workflow/tests/test_agy_probe.py`
  - `M tools/agent-workflow/tests/test_agy_tools.py`
  - `?? docs/note/N227-agy-1-5-22-hook-input-keys.md`
  - `?? tasks/active/T-AGYGUARD522.md`
- last changed files: `.tmp/T-AGYGUARD522/note_local.py`; `tools/agent-workflow/agy_profiles.json`; `tools/agent-workflow/tests/test_agy_tools.py`; `tools/agent-workflow/agy_backend.py`; `tasks/active/T-AGYGUARD522.md`; `tools/agent-workflow/tests/test_agy_probe.py`; `tools/agent-workflow/tests/test_agy_guard.py`; `tools/agent-workflow/tests/test_agy_build.py`; `tools/agent-workflow/README.md`; `.tmp/T-AGYGUARD522/pin_agy.py`
- last assistant text: The local copy's '_comment' predates this task. I'm prepending the hold reason with an exact-string script, so the formatting is kept.
