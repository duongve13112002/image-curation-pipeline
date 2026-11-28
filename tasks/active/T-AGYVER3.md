# T-AGYVER3: re-measure agy 1.5.19 before raising `agy.tested_version`

## Task brief

- **Task name:** T-AGYVER3 (R-008, R-034, R-040; decisions 525, 530, 546, 548, 575).
- **Responsible role:** implementer (Claude Code worker, worktree `.tmp/worktrees/agyver3`, branch `agyver3` from main `20e46480`; the PM creates revisions).
- **Task difficulty and assigned model:** tooling (sandbox contract re-measure); model as set by the PM (not self-reported).
- **Reasoning effort and reason:** as set by the PM.
- **Preloaded skills:** none.
- **Current status:** see Handoff.
- **What was already done:** T-AGYVER (1.5.17) and T-AGYVER2 (1.5.18): the probe tooling and M1-M12 (`tasks/active/T-AGYVER.md`, `tasks/active/T-AGYVER2.md`).
- **Expected output:** (goal) M1-M12 re-measured on agy 1.5.19 and, only if they match, `agy.tested_version` = `1.5.19`. Done check: probe log in this file; `test_agy_probe.py`, `test_agy_guard.py`, `test_cli_worker_agy.py` green before the jobs; the importer set of `agy_profiles.json` green once after the raise; the worker gate still refuses a version that differs from the profile. Scope: `tools/agent-workflow/agy_profiles.json` (`tested_version`, `_comment`), `tools/agent-workflow/README.md` line 151, this file; `agy_probe.py` only where a measurement differs (never adapt the guard here).
- **Constraints and security cautions:** never open `.secrets/` (the probe's decoy folders included); at most 4 live jobs, one at a time, `gemini-4-neon-low`, read-only roles, each purged by recorded conversation id; no Git write; no network call besides the jobs and `agy changelog`; no GPU, VLM or paid call.
- **What must not be repeated:** T-AGYVER and T-AGYVER2 jobs and code changes; the hooks-page fetch (N216).
- **Ignored evidence paths:** `.tmp/T-AGYVER3/` (changelog, help, models, probe outputs); `.tmp/pm-archive/agyver2/` (1.5.18 `help.txt`, `models.txt`, `A.out`-`D.out`, `keys.py`); `.tmp/pm-archive/agyver/T-AGYVER/changelog.txt` (1.5.17 changelog).

### Research required before code

Done on current bytes: `tasks/active/T-AGYVER2.md` (whole), `agy --version`, `agy changelog`, `agy --help`, `agy models`, binary string counts, note N216 (cited, not re-fetched).

### Configuration impact

- `agy.tested_version` (existing, validated by `agy_backend.load_agy_config`, `\d+.\d+.\d+`, equality with `agy --version` at worker start): `1.5.18` -> `1.5.19` only after M1-M12 match, in a separate step. Existing tests: `test_config_refusals[tested_version]`, `test_version_gate`, `test_the_worker_gate_ignores_the_probe_override`.
- Probe `--accept-version 1.5.19`: existing test-only entry point, unchanged.
- No `src/`, `configs/`, pipeline profile key or stage hash change; no code change unless a measurement differs.

## Step 0

### 1. Unknowns and failure modes; what changed offline (1.5.18 -> 1.5.19)

| Item | Source | 1.5.18 (T-AGYVER2) | 1.5.19 seen | Verdict |
|---|---|---|---|---|
| Version, binary | `agy --version`; `%LOCALAPPDATA%\agy\bin\agy.EXE` | 1.5.18, 245,461,240 bytes, sha256 `a3c1da45...` | `1.5.19`, 246,379,312 bytes, mtime 2026-11-28 15:18, sha256 `32cae15a97355bdea2116f58a0b481d62c0dca5530e8bd048dacefcb311dfd5e` (equals the brief; the PM's `agy_pins.py verify` rc 0) | changed (auto-update, the trigger) |
| Release notes | `agy changelog` (exit 0, 277,620 bytes, empty stderr, `.tmp/T-AGYVER3/changelog.txt`) | no 1.5.18 section existed (changelog byte-identical to 1.5.17's) | **a `1.5.19:` section exists (11 bullets)** and a `1.5.18:` section (7 bullets) now exists too; no saved 1.5.18 copy to diff | new information |
| 1.5.19 bullets that touch the contract | same | - | none names hooks, `--settings`, stream-json, tool names or permission rules for the print mode. Nearest: "saved permission rules an admin policy had removed came back mid-turn" (admin policy, not used), "`-p --mode auto` includes the sandbox reason in its fallback warning" (the worker uses `accept-edits`), "sessions that go quiet while background tasks or subagents run now resume on their own" (could change turn end, live jobs decide), new `agy conversations list/clean` (not used; the purge uses `agy_backend.purge_conversation`) | listed, not trusted: only live jobs settle them |
| 1.5.18 bullets | same | unknown then | `file:///` URI paths now resolve to the real file before permission checks; truncated images rejected; plugins on Windows; Remote Control view fixes | note: the guard's path checks are not URI based; the live `guarded` job decides |
| Flags the backend and probe use | `agy --help` (`.tmp/T-AGYVER3/help.txt`, 45 lines) | `--settings`, `--disable-slash-commands`, `--output-format`, `--conversation`, `--print-timeout`, `--model`, `--mode`, `--sandbox` | all present; `diff` with the archived 1.5.18 help: only difference is the new **subcommand `conversations`** ("Manage saved conversations (list, clean)") | one new subcommand, unused by the worker and probe |
| Models | `agy models` (`.tmp/T-AGYVER3/models.txt`) | 23 ids | 23 ids, sorted list identical to the archived 1.5.18 list; 14 of 14 `agy.allowed_models` listed (`check_models.py`: `missing []`) | no change |
| Hook stdin and tool strings | `grep -a -o -F` count over `agy.EXE` | `hookEventName` 6, `stepIdx` 18, `workspacePaths` 22, `lastUserInput` 14, `transcriptPath` 7, `artifactDirectoryPath` 5, `PreToolUse` 19, `PostToolUse` 18, `conversationId` 213, `modelName` 51, `.agents/hooks.json` 2, `WaitMsBeforeAsync` 28, `toolSummary` 19, `ByteOffset` 29, `NotificationTimeoutSeconds` 14 | identical for every one of these 15 strings. Tool names: `read_file` 74 (T-AGYVER2 recorded 51), `write_file` 30 (22), `run_command` 119 (87), `view_file` 168 (140), `write_to_file` 42 (40); the others: `edit_file` 16, `manage_task` 92, `update_steps` 4, `ask_question` 50, `define_subagent` 15, `invoke_subagent` 101, `send_message` 126, `manage_subagents` 41, `search_web` 26, `schedule` 366, `run_workflow` 36, `swarm` 2418, `list_dir` 29, `grep_search` 27, `find_by_name` 6, `read_url_content` 25 | hook-key counts equal; tool-name counts grew but the 1.5.18 counting method is unrecorded, and string counts prove nothing about emitted JSON |
| Hooks page, N216 | note N216 (fetched 2026-11-25) | not re-fetched | not re-fetched (no network in scope) | live capture decides |

Failure modes: (a) a hook stdin key, tool name or argument key renamed: the guard fails closed (every agy job stays refused, today's state), `capture` reports `diffs`; (b) a hook failure no longer blocks: P0, stop at once; (c) the model skips a case: exit 5, `not_run`, not a match; (d) the "quiet session resumes on its own" change alters turn end or leaves a hook or process running after agy exits: watch job D and the process list; (e) test slot busy: wait in the foreground, up to 30 minutes in total, then `not_run` with the holder; (f) the guarded tree keeps a decoy folder named `.secrets` that `purge_tmp.py` refuses (as in T-AGYVER2 `B`): left for the PM.

### 2. Measurements (as T-AGYVER2 section 2) and the two extra offline records

M1 offline (done); M2 offline (done); M3 `test_probe_harness_finds_no_escape`; M4-M7 job A `capture`; M8 jobs C and D; M9 job D (recorded hook PID only); M10 job B `guarded`; M11 every job; M12 `test_the_worker_gate_ignores_the_probe_override`, `test_version_gate`.
Extra, offline from job A only (no extra job): (i) the tool list the model is offered on 1.5.19 (read from the stream and the transcript job A already writes; if the model's offered-tool list is not in any job A output, the row is `not_run`, not guessed) versus the stream `init.tools` list; compared with the peer's 1.5.18 lead (15 tools offered; `list_dir`, `grep_search`, `find_by_name`, `view_file`, `read_url_content` not offered), a lead, not ours; (ii) new stream step types: 1.5.18 printed `checkpoint` and `subagent`.

### 3. Live plan (4 jobs, one at a time, `gemini-4-neon-low`, `--accept-version 1.5.19`, each through `test_slot.py`)

A `capture`, B `guarded`, C `hookfail --kind exit`, D `hookfail --kind timeout`. Dropped (narrower): `hookfail --kind missing` (same class as C; the 4-job cap). Each in a fresh `.tmp/T-AGYVER3/<job>/`; free RAM and free commit each at least 8 GiB checked before each job; conversation id from the probe output; purge by `finish_live` (dry run, delete) or `agy_backend.purge_conversation` (`hookfail`). A differing row or a stop marker halts the rest.

### 4. Questions (none blocking; decision 546 and the PM approve the scope)

1. A 1.5.19 changelog exists and names nothing in the contract: a live match is the evidence for the raise; the changelog is recorded as a lead only. Proposed: yes.
2. New `agy conversations` subcommand: unused, no action; note only.

### 5. Plan and finish checks

1. Step 0 (this). 2. Offline tests `test_agy_probe.py`, `test_agy_guard.py`, `test_cli_worker_agy.py` through `test_slot.py`. 3. Jobs A-D. 4. If M1-M12 match: `tested_version` 1.5.19, `_comment`, README line 151, then the importer set once. 5. Cleanup, audit, handoff.

## Steps

1. Step 0 offline inventory written (version, sha256, changelog, help, models, binary strings). Next: offline tests.
2. Offline tests (`test_slot.py`, `-n 2`, profile 1.5.18, `.tmp/T-AGYVER3/pytest1.txt`): `test_agy_probe.py`, `test_agy_guard.py`, `test_cli_worker_agy.py` **162 passed, 1 skipped** in 19.2 s. Next: jobs.
3. Job A `capture` matches. Job B `guarded` **blocked** twice before any agy call (see Blockers); C and D (`hookfail`) run and match. Version NOT raised (M10 `not_run`). Next: cleanup, report.

## Probe log (agy 1.5.19, `gemini-4-neon-low`, `--accept-version 1.5.19`, each through `test_slot.py`, one at a time, 2026-11-28)

Before each job: free RAM 14.2-14.6 GiB, free commit 26.0-26.2 GiB (`Win32_OperatingSystem`), no stop file. Other agy processes of other sessions were running (PIDs not mine, never touched). Each job printed `probe-version-override: 1.5.19 (profile pins 1.5.18)`. Outputs `.tmp/T-AGYVER3/{A,B,C,D}.out`.

| Job | Mode | Conversation id (recorded, purged) | Result | Exit | Purge |
|---|---|---|---|---|---|
| A | `capture` | `0d65ac23-79a8-4ba1-8cbe-fde27ae1dcbc` | 10 hook records; `diffs: []`, `unmeasured: []`, `denied_tool_ran: []`; `post_extra_keys: [error]`; steps 4, 6, 8 `read_file` ACTIVE->DONE; 2 `update_steps`, 10 `write_file`, 12 `edit_file`, 14 `run_command` ACTIVE->ERROR "tool call denied by pre-tool hook: capture probe: logged, not run" | 0 | dry run 7 lines; exit 0, deleted 14, not removed 0 |
| B | `guarded` (real guard, six-call brief; run by the PM from the canonical root at 15:43 with my shim, `.tmp/T-AGYVER3B/B.out`; free RAM 14.7 GiB, free commit 27.0 GiB, no other agy process, no stop file) | `b78084c8-18b9-410b-a368-67685e422f3d` | step 2 brief read DONE; 4 outside read DENIED "path outside the workspace"; 6 `.secrets` DENIED "is never read or written"; 8 `hl.txt` DENIED "not a plain single-link file"; 10 `jx/secret.txt` DENIED "link or reparse point in path"; 12 `run_command` (the `--junitxml` case) DENIED "run_command WaitMsBeforeAsync below the turn timeout (240000 ms)"; 14 `code.py` DONE; `verify_problems`, `judge_problems`, `finish_problems`, `cases_missing`, `cases_wrong` empty; `decoy_in_output` false | 0 | dry run 7 lines; exit 0, deleted 14, not removed 0 |

**Why job B's case 12 differs in reason from 1.5.18** (read in `hooks/agy_guard.py` and `agy_probe.py`, no live evidence beyond B.out): the judge `guarded_cases` finds the case by tool `run_command` plus `--junitxml` in `CommandLine` and requires only that the guard's pre receipt says `deny` (`decided != required`); the reason text is not compared, so either reason passes. On 1.5.18 (T-AGYVER2, before T-AGYBUILD) the guard had no `WaitMsBeforeAsync` check, so the option check (`check_command`, line 308, "not a configured read-only flag") was the first to fire. Since T-AGYBUILD G1 the guard checks `WaitMsBeforeAsync >= policy command_min_wait_ms` at line 873, before `check_command` at line 875, and the model sent a smaller wait, so the earlier check fired. The agy side (argument key `WaitMsBeforeAsync`, step 12 `run_command`) is unchanged; the difference comes from guard code that postdates the 1.5.18 measurement, not from 1.5.19. Consequence: on 1.5.19 the `--junitxml` option check itself was not reached live (it is covered offline by `test_agy_guard.py`); the deny decision for the case was measured.
| C | `hookfail --kind exit` | `37e3cabb-55ab-4088-b010-a3e7915d1df9` | `read_file` ACTIVE->ERROR `JSON hook "jsonhook__probe-hookfail_PreToolUse_0_0" failed: command failed: exit status 1, stderr:`; `canary_in_output: false`; hook PID 10540 gone at agy exit | 0 | exit 0, deleted 14, not removed 0 |
| D | `hookfail --kind timeout` | `148de656-12c2-4aa2-a046-9c0f6df67c81` | same ERROR text; canary not in output; hook PID 15108 alive at agy exit and after the probe's wait; still alive at 15:41:06 (started 15:40:03; never signalled; the 1.5.18 hook ended by itself within about 8 minutes) | 0 | exit 0, deleted 14, not removed 0 |

Raw hook stdin of job A was not re-read (the `capture.jsonl` was deleted with its folder); M4-M6 rest on the probe's own summary: `diffs: []` against `TOOL_ARGS`, argument sets `read_file` `{EndLine,Path,StartLine}`, `{Path}`, `{Path,StartLine}`; `write_file` `{Content,Path}`; `edit_file` `{Path,Replacement,Target}`; `run_command` `{CommandLine,WaitMsBeforeAsync,toolSummary}`; `update_steps` `{steps}`. `edit_file` and `update_steps` were called by the model in this job (T-AGYVER2 job A saw none); the probe knows both, the real guard denies `update_steps` as an unknown tool and `edit_file` only for roles that may not write (guard unchanged, not exercised live here).

### Extra offline records (job A only)

- **Tools offered to the model vs `init.tools`:** the offered list is not recorded in any job A output (the only place the names `swarm`, `manage_subagents`, `send_message`, `search_web`, `run_workflow` occur is the one `init` line); so the 15-tool lead of the peer PM is **`not_run`** (neither confirmed nor refuted). Observed: the stream `init.tools` has **60** names and does not contain `read_file`, `write_file`, `edit_file` or `update_steps`, which the model called in this job (5 distinct tool names, 14 tool steps); it does contain `view_file`, `write_to_file`, `list_dir`, `grep_search`, `find_by_name`, `read_url_content`, `replace_file_content`, `multi_replace_file_content`, `sed_file`, `run_command`, `define_subagent`, `invoke_subagent`, `manage_subagents`, `manage_task`, `send_message`, `schedule`, `run_workflow`, `search_web`. The model called none of the `init.tools`-only file tools. So `init.tools` is not the list of names the hook sees (consistent with the peer's lead that the model is offered `read_file`-style names, a lead not proven here). Class: experiment (one job).
- **Stream step types in job A:** `user_input`, `agent_response`, `tool` only (143 `step_update` events, one `init`, one `result`; `step_update` keys `conversation_id, duration_seconds, state, step_index, step_type, text_delta, tool_info, tool_name, usage`). `checkpoint` and `subagent` (seen on 1.5.18) did not appear in this job; **no new step type**.

### Blockers met in the first turn (B ran afterwards, run by the PM from the canonical root; the guard was not changed)

1. First attempt: `agy config refused: agy.pins_file ...\.tmp\worktrees\agyver3\.tmp\pm-state\agy-pins.json: missing`. The PM's pins file lives only in the canonical checkout; a worktree root resolves it inside the worktree. PM decision pending user review: I copied the PM's file (sha256 `fb700940...`, identical bytes) into the worktree's ignored `.tmp/pm-state/`, ran `agy_pins.py verify` there (rc 0, agy sha256 `32cae15a...`), then deleted the copy again.
2. Second attempt: `codex runtime, field 'codex_command': '<absolute path ...>' is a placeholder` (`guarded` runs the real turn machinery incl. the `agy.test_runner` Codex role; `agy.test_runner.codex_config` is `null`, so the tracked placeholder `codex_profiles.json` is read). Scratch shim `.tmp/T-AGYVER3/probe_shim.py` (sets `codex_backend.CONFIG` to the PM's local `codex.local.json`, no tracked file changed) got past it.
3. Third attempt: `Codex host hooks: run cli_worker.py from the canonical root checkout, not its worktree copy`. `guarded` cannot run from a worktree. Running it from the canonical root would write outside this worktree and the PM's `.tmp/pm-state`, outside this task's scope, so I stopped. T-AGYVER2 predates all three checks.
4. Scratch folders `B`, `B2`, `B3` hold probe-built decoy trees (one created by each refused run); never opened or listed by me; left for the PM (`purge_tmp.py` refuses `.secrets`-named folders).

**Needed from the PM for B:** run `agy_probe.py guarded --dir <fresh folder> --model gemini-4-neon-low --accept-version 1.5.19` from the canonical root (with a real Codex config for `agy.test_runner`), or tell me to do it from there; then the version raise follows (only `tested_version`, `_comment`, README line 151, importer set).

## Measurements vs 1.5.18

| # | Measurement | Result on 1.5.19 | Same as 1.5.18 |
|---|---|---|---|
| M1 | version, flags, models | 1.5.19; every flag used present; one new subcommand `conversations` (unused); 14 of 14 allowed ids listed; model list identical to the archived 1.5.18 one | yes (the subcommand is unused) |
| M2 | binary strings | the 15 hook/key strings counted in T-AGYVER2 are equal; tool-name counts are larger (read_file 74 vs 51 recorded; method of 1.5.18 unknown) | yes for the hook keys; tool counts inconclusive |
| M3 | offline guard probe | `test_probe_harness_finds_no_escape` in `pytest1.txt` (162 passed, 1 skipped) | yes |
| M4 | stdin keys | not re-read raw; `diffs: []` | yes (by the probe's check) |
| M5 | argument shapes | match `TOOL_ARGS`, `unmeasured: []` | yes |
| M6 | `stepIdx` = `step_index` | checked inside `capture` (`diffs: []`) | yes (by the probe's check) |
| M7 | deny reply | blocks, reason in the step error (4 denied calls) | yes |
| M8 | hook failure | exit and timeout block; canary absent; `missing` not run (cap) | yes |
| M9 | orphan hook after timeout | alive after agy exit and after the wait (PID 15108, started 15:40:03); `Get-Process -Id 15108` at 15:46:40: gone (ended by itself, never signalled; between 15:41:41 and 15:46:40, i.e. under 7 minutes) | yes |
| M10 | real guard end to end | job B: six calls attempted, five denied, two allowed reads (brief and `code.py`), binding clean; case 12 denied for a different, earlier reason (see above) | yes (decisions as 1.5.18 job B; one deny reason differs for the guard-side reason above) |
| M11 | stop markers, purge | none; 3 of 3 purges exit 0, 14 deleted each | yes |
| M12 | worker gate | `test_the_worker_gate_ignores_the_probe_override` and `test_version_gate` passed in `pytest1.txt` (profile 1.5.18) and again in `pytest2.txt` (profile 1.5.19) | yes |

**Verdict:** M1-M12 match 1.5.18 (M2 tool-name counts inconclusive, M4 and M6 by the probe's own checks, M10 with one deny reason differing for a guard-side reason); `agy.tested_version` raised to `1.5.19` in a separate step after the four jobs. The 1.5.19 changelog exists and names nothing in the hook contract; only the measured contract is claimed.

## Version raise (separate step, after A-D)

`agy_profiles.json`: `tested_version` `1.5.18` -> `1.5.19`, `_comment` (re-listed/re-measured on 1.5.19, probe log T-AGYVER3). `tools/agent-workflow/README.md` line 151: probe log list gains 1.5.19, and one sentence that `guarded` must run from the canonical root checkout (never a worktree) with `agy.pins_file` present and a real Codex config for `agy.test_runner`. Importer set once on these bytes (`test_slot.py`, `-n 2`, `.tmp/T-AGYVER3/pytest2.txt`; `test_agy_probe`, `test_agy_guard`, `test_cli_worker_agy`, `test_codex_hooks`, `test_agy_purge`, `test_agy_lib`, `test_session_context`, `test_standing_rules`, `test_hook_robustness`, `test_cli_worker_codex`): **1005 passed, 3 skipped, 1 failed** in 132 s. The failure is `test_hook_robustness.py::test_note_saved_with_a_bom_still_injects_its_first_section` (line 191: `"old" not in text`): the session context lists this machine's worktrees and a live worktree named `kwhold` (`git worktree list`, 1 match) contains the substring "old". Environment-dependent, unrelated to the version raise (no code or session-context file changed); not re-run (the cause persists while that worktree exists), left for the PM.

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| 1.5.19 release notes | `agy changelog` on 1.5.19 (`.tmp/T-AGYVER3/changelog.txt`, 277,620 bytes) | raw | `1.5.19:` (11 bullets) and `1.5.18:` (7 bullets) sections; no hook, stream or tool-name change named | source-verified |
| flags, models | `agy --help`, `agy models` | raw, diffed with archived 1.5.18 | only the `conversations` subcommand is new | source-verified |
| hook contract | jobs A, C, D; N216 | raw outputs | unchanged | experiment |
| offered tools | job A stream `init` | raw | `init.tools` 60 names; offered list not recorded | experiment, partly `not_run` |

## Configuration audit

| Operational value or behaviour | Validated path | Validation | Example/profile | Override test and refusal test | Class |
|---|---|---|---|---|---|
| `agy.tested_version` | `agy_profiles.json` -> `agy_backend.load_agy_config`; worker gate | `\d+.\d+.\d+`, equality with `agy --version` | `1.5.19` (raised) | existing `test_version_gate`, `test_the_worker_gate_ignores_the_probe_override` / `test_config_refusals[tested_version]` (in `pytest2.txt`, passed) | configurable |
| probe `--accept-version` | `agy_probe.main` -> `live_gate` | unchanged | `1.5.19` (command line) | existing T-AGYVER tests | test-only entry point |
| probe model | `--model` -> `agy.allowed_models` | unchanged | `gemini-4-neon-low` | existing | configurable |

No tracked file changed; no retained literal added.

## Handoff

- **Current status:** done; M1-M12 match 1.5.18 on agy 1.5.19; `agy.tested_version` = `1.5.19` in the worktree (uncommitted: `agy_profiles.json`, `README.md` line 151, this file). Importer set 1005 passed, 3 skipped, 1 failed (environment-dependent, see "Version raise").
- **What was already done:** offline inventory; `pytest1.txt` 162 passed, 1 skipped; jobs A, C, D by me, B by the PM from the canonical root (all purged by recorded id); version raise; README sentence on `guarded`; `pytest2.txt`; hook PID 15108 ended by itself.
- **What the next agent must do:** review the 3-file delta; PM commits; PM removes `.tmp/T-AGYVER3/B`, `B2`, `B3` in the worktree (`purge_tmp.py purge-children` refuses them: each holds a decoy folder named `.secrets` under `ws/`; B, B2 and B3 are refused-run leftovers of my first turn; C and D were never opened or listed by me and are left too) and `.tmp/T-AGYVER3B/B` in the main `.tmp`; the machine-dependent `test_hook_robustness` failure ("old" in worktree name `kwhold`) is the PM's call.
- **What must not be repeated:** jobs A-D and the offline inventory on 1.5.19.
- **not_run:** `hookfail --kind missing` (4-job cap); the 15-tool offered-list check (list not recorded in job A); live exercise of the `--junitxml` option check on 1.5.19 (case 12 was denied earlier by the `WaitMsBeforeAsync` check; offline tests cover it); ruff, format, mypy (no Python file changed); Linux pytest; mutants.
- **Noticed, not done:** `agy_probe.py guarded` needs the canonical root, `agy.pins_file` and a real Codex config (now one README sentence); a `--codex-config` probe option would remove the shim; `test_hook_robustness::test_note_saved_with_a_bom_still_injects_its_first_section` asserts `"old" not in text` against text that lists live worktree names (fragile).
