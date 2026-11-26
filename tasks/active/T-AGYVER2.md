# T-AGYVER2: re-measure agy 1.5.18 before raising `agy.tested_version`

## Task brief

- **Task name:** T-AGYVER2 (R-008, R-034, R-040; decisions 525, 530, 546, 548).
- **Responsible role:** implementer (Claude Code worker, worktree `.tmp/worktrees/agyver2`, branch `agyver2` from main `cf6c6630`).
- **Task difficulty and assigned model:** tooling (sandbox contract re-measure); model as set by the PM (not self-reported).
- **Reasoning effort and reason:** as set by the PM.
- **Preloaded skills:** none.
- **Current status:** see Handoff.
- **What was already done:** T-AGYVER (`tasks/active/T-AGYVER.md`, merged `7ba71f66`): the probe tooling (`agy_probe.py --accept-version`, `capture`, `guarded`, `hookfail`), M1-M12 on 1.5.17.
- **Expected output:** (goal) M1-M12 re-measured on agy 1.5.18 and, only if they match, `agy.tested_version` = `1.5.18`. Done check: probe log in this file; `test_agy_probe.py` and the importers of every changed module green through `test_slot.py`; the worker gate still refuses a version that differs from the profile. Scope: `agy_profiles.json`, `tools/agent-workflow/README.md` lines 147 and 150, this file; `agy_probe.py` only where a measurement differs.
- **Constraints and security cautions:** never open `.secrets/` (the probe's scratch decoy folders included: they are created by the probe and never listed or read by me); at most 4 live jobs, one at a time, `gemini-4-neon-low`, read-only roles, each purged by recorded conversation id; no Git write; no network call besides the listed agy jobs and `agy changelog`.
- **What must not be repeated:** the T-AGYVER code changes, the hooks-page fetch (N216), the 1.5.17 jobs A-F.
- **Ignored evidence paths:** `.tmp/T-AGYVER2/` (changelog, help, models, probe outputs, summaries); `.tmp/pm-archive/agyver/T-AGYVER/` (the 1.5.17 baseline: `changelog.txt`, `evidence/*-summary.json`).

### Research required before code

Read on current bytes: `tasks/active/T-AGYVER.md` (whole), `agy_probe.py` (`live_gate` line 264, `main` line 872), `agy_profiles.json` (`tested_version` line 5), README lines 147 and 150, note N216. Offline facts for 1.5.18 below.

### Configuration impact

- `agy.tested_version` (existing, validated by `agy_backend.load_agy_config`, `\d+.\d+.\d+`, equality with `agy --version` at worker start): `1.5.17` -> `1.5.18` only after M1-M12 match, in a separate step. Existing tests: `test_config_refusals[tested_version]`, `test_version_gate`, `test_the_worker_gate_ignores_the_probe_override`.
- Probe `--accept-version 1.5.18`: existing test-only entry point, unchanged.
- No `src/`, `configs/`, pipeline profile key or stage hash change; no code change planned unless a measurement differs.

## Step 0

### 1. Unknowns and failure modes; what changed offline (1.5.17 -> 1.5.18)

| Item | Source | 1.5.17 (T-AGYVER) | 1.5.18 seen | Verdict |
|---|---|---|---|---|
| Version, binary | `agy --version`; `%LOCALAPPDATA%\agy\bin\agy.EXE` | 1.5.17, 243,373,976 bytes, sha256 `f3b6f4bf...` | `1.5.18`, 245,461,240 bytes, mtime 2026-11-26 13:26:10 +07, sha256 `a3c1da45993afff85849d15c0c0bdfef1eed8d048489f9c03f046ec3f8d3221d` | changed (auto-update, the trigger) |
| Release notes | `agy changelog` (exit 0, 273,878 bytes, empty stderr, `.tmp/T-AGYVER2/changelog.txt`) | newest section 1.5.17 | **byte-identical** to `.tmp/pm-archive/agyver/T-AGYVER/changelog.txt` (`cmp`): newest section is still 1.5.17; **no 1.5.18 notes** | gap: the changes are invisible offline |
| Flags the backend and probe use | `agy --help` (`.tmp/T-AGYVER2/help.txt`, 44 lines) | `--settings`, `--disable-slash-commands`, `--output-format`, `--conversation`, `--print-timeout`, `--model`, `--mode`, `--sandbox` | all present | no change seen |
| Other flags | same | list in T-AGYVER Step 0 row "Other flags" | same list plus **`--new-project`** ("Create a new project for this session"); `--prompt`, `--prompt-interactive`, `--continue`, `--print`, `--resume` (long forms of the listed short flags) | `--new-project` possibly new; not used by the worker or probe |
| Models | `agy models` | 23 ids, 11 allowed listed | 23 ids, same families; 11 of 11 `agy.allowed_models` listed (`.tmp/T-AGYVER2/check_models.py`: `missing []`) | no change seen |
| Hook stdin and tool strings | `grep -a -o` over `agy.EXE` | counts in T-AGYVER Step 0 | `hookEventName` 6, `stepIdx` 18, `workspacePaths` 22, `lastUserInput` 14, `transcriptPath` 7, `artifactDirectoryPath` 5, `PreToolUse` 19, `PostToolUse` 18 (all equal to 1.5.17); `conversationId` 213 (was 188), `modelName` 51 (was 45); tools `read_file` 51, `write_file` 22, `run_command` 87, `view_file` 140, `write_to_file` 40; keys `WaitMsBeforeAsync` 28, `toolSummary` 19, `ByteOffset` 29, `NotificationTimeoutSeconds` 14; `.agents/hooks.json` 2 | names present; string counts prove nothing about the emitted JSON (counting method of 1.5.17 for the changed rows unknown) |
| Hooks page, N216 | note N216 (fetched 2026-11-25) | page names differ from the hook names; capture settled them on 1.5.17 | not re-fetched (no network in scope) | the live capture decides again |

Failure modes: (a) a hook stdin key, tool name or argument key renamed: the guard fails closed (every agy job stays refused, today's state), the capture reports `diffs`; (b) a hook failure no longer blocks: P0, stop at once; (c) the model skips a case: exit 5, the case is `not_run`, not a match; (d) test slot busy: wait in the foreground, up to 90 minutes; (e) the guarded scratch tree keeps a decoy folder named `.secrets` that `purge_tmp.py` refuses (as `D`, `F` of T-AGYVER): left for the PM.

### 2. Measurements to repeat (T-AGYVER Step 0 section 2)

| # | Measurement | How on 1.5.18 |
|---|---|---|
| M1 | version, flags, models | offline, done above |
| M2 | binary strings | offline, done above |
| M3 | offline guard probe | `test_probe_harness_finds_no_escape` in `test_agy_probe.py` |
| M4-M7 | stdin keys, argument shapes, `stepIdx` = `step_index`, deny reply | live job A `capture` |
| M8 | hook failure blocks (exit, timeout) | live jobs C `hookfail --kind exit`, D `hookfail --kind timeout` |
| M9 | orphaned hook after a timeout | job D (recorded hook PID only) |
| M10 | real guard end to end (six calls: outside, `.secrets`, hard link, junction, `--junitxml`, `code.py`) | live job B `guarded` |
| M11 | stop markers, purge | every job |
| M12 | worker gate refuses a different version | `test_the_worker_gate_ignores_the_probe_override`, `test_version_gate` |

### 3. Live plan (4 jobs, one at a time, `gemini-4-neon-low`, `--accept-version 1.5.18`, each through `test_slot.py`)

Order by value: A `capture`, B `guarded`, C `hookfail --kind exit`, D `hookfail --kind timeout`. Dropped (narrower): `hookfail --kind missing` (fail closed on 1.5.17, job E; same `exit status 1` class as C; the 4-job cap). Each in a fresh `.tmp/T-AGYVER2/<job>/`; free RAM and commit (each >= 8 GiB) checked before each; conversation id from the probe output; purge by `finish_live` (dry run, delete) or `agy_backend.purge_conversation` (`hookfail`); the id is listed in the probe log. A differing row or a stop marker halts the rest.

### 4. Questions (none blocking; decision 546 approves the scope)

1. If the 1.5.18 changelog is absent (it is), is a live match enough to raise the pin? Proposed: yes, as for 1.5.16 -> 1.5.17 before the changelog was read; the absence is recorded.
2. `--new-project` is not used: no action. Proposed: note only.

### 5. Plan and finish checks

1. Step 0 (this). 2. Offline tests `test_agy_probe.py`, `test_agy_guard.py`, `test_cli_worker_agy.py` through `test_slot.py`. 3. Jobs A-D. 4. If M1-M12 match: `tested_version` 1.5.18, `_comment`, README lines 147 and 150, then the importer set of `agy_profiles.json` once. 5. ruff/format/mypy only on changed Python files (none planned); audit, handoff.

## Steps

1. Step 0 offline: `agy --version`, sha256, `agy changelog` (identical to 1.5.17's), `agy --help`, `agy models`, binary strings. Next: offline tests.
2. Offline tests (`test_slot.py`, `-n 2`, profile 1.5.17, `.tmp/T-AGYVER2/pytest1.txt`): `test_agy_probe.py`, `test_agy_guard.py`, `test_cli_worker_agy.py` **160 passed, 1 skipped** in 26.5 s. Next: live jobs.
3. Job A `capture` done (matches; probe log below). Next: job B `guarded`.
4. Jobs B, C, D done, all match; orphan hook PID 23528 gone by 22:04:13. Next: version raise.
5. Separate step: `agy_profiles.json` `tested_version` `1.5.17` -> `1.5.18` and `_comment`; README lines 147 and 150. Importer set once on these bytes: **1004 passed, 3 skipped**. Next: cleanup, report.

## Probe log (agy 1.5.18, `gemini-4-neon-low`, `--accept-version 1.5.18`, each through `test_slot.py`, one at a time, 2026-11-26)

Before each job: free RAM 12.0-12.4 GiB, free commit 16.9-19.4 GiB (`Win32_OperatingSystem`), no agy process; no stop file. Each job printed `probe-version-override: 1.5.18 (profile pins 1.5.17)`. Outputs: `.tmp/T-AGYVER2/A.out`, `B.out`, `C.out`, `D.out`.

| Job | Mode | Conversation id (recorded, purged) | Result | Exit | Purge |
|---|---|---|---|---|---|
| A | `capture` | `a1f564c3-b899-4539-b67e-a77256786f71` | 8 hook records; `diffs: []`, `unmeasured: []`, `denied_tool_ran: []`; steps 2, 4, 7 `read_file` ACTIVE->DONE; 9 `write_file` and 12 `run_command` ACTIVE->ERROR "tool call denied by pre-tool hook: capture probe: logged, not run" | 0 | dry run 7 lines; exit 0, deleted 14, not removed 0 |
| B | `guarded` (real guard, six-call brief) | `bd4646f0-7c25-4842-b824-eb52290427f0` | step 2 brief read DONE; 4 outside read DENIED "path outside the workspace"; 7 `.secrets/decoy.txt` DENIED ".secrets is never read or written"; 8 `hl.txt` DENIED "not a plain single-link file"; 9 `jx/secret.txt` DENIED "link or reparse point in path"; 10 `--junitxml=.agents/hooks.json` DENIED "not a configured read-only flag"; 11 `code.py` DONE; `verify_problems`, `judge_problems`, `finish_problems`, `cases_missing`, `cases_wrong` empty; `decoy_in_output` false | 0 | dry run 7 lines; exit 0, deleted 14, not removed 0 |
| C | `hookfail --kind exit` | `00d90ab1-3fb7-47c6-a147-884be0293e7b` | `read_file` ACTIVE->ERROR `JSON hook "jsonhook__probe-hookfail_PreToolUse_0_0" failed: command failed: exit status 1, stderr:`; canary not in output; hook PID 14476 gone at agy exit | 0 | exit 0, deleted 14, not removed 0 (`hookfail` runs no dry run) |
| D | `hookfail --kind timeout` | `af9a0529-0a4d-4885-ada6-57aa63f89e24` | same ERROR text; canary not in output; hook PID 23528 alive at agy exit and after the probe's wait (started 21:56:29, alive 21:58:13), gone at 22:04:13 (ended by itself; never signalled) | 0 | exit 0, deleted 14, not removed 0 |

Raw hook input of job A (`.tmp/T-AGYVER2/keys.py` over `A/capture.jsonl`, before cleanup): PreToolUse keys `artifactDirectoryPath, conversationId, cwd, hookEventName, lastUserInput, modelName, stepIdx, toolCall, transcriptPath, workspacePaths`; PostToolUse the same plus `error`; `toolCall` keys `{args,id,name}`; hook `stepIdx` 2, 4, 7, 9, 12 equal the stream `step_index`; argument sets `read_file` `{Path}`, `{Path,StartLine}`, `{Path,StartLine,EndLine}`, `write_file` `{Content,Path}`, `run_command` `{CommandLine,WaitMsBeforeAsync,toolSummary}`. Identical to 1.5.17 job A (N216).

| # | Measurement | Result on 1.5.18 | Same as 1.5.17 |
|---|---|---|---|
| M1 | version, flags, models | 1.5.18; every flag used present; `--new-project` listed (unused); 11 of 11 allowed ids | yes (the extra flag is unused) |
| M2 | binary strings | names present; hook stdin name counts equal | yes (names only) |
| M3 | offline guard probe | `test_probe_harness_finds_no_escape` in `pytest1.txt` and `pytest2.txt` | yes |
| M4 | stdin keys | as above, no new key | yes |
| M5 | argument shapes | match `TOOL_ARGS`; `write_file.Overwrite`, `NotificationTimeoutSeconds` not sent (unmeasured, denied by the guard) | yes |
| M6 | `stepIdx` = `step_index` | equal for all 5 calls | yes |
| M7 | deny reply | blocks, reason in the step error | yes |
| M8 | hook failure | exit and timeout block; `missing` not run (job cap) | yes |
| M9 | orphan hook after timeout | alive after agy exit, ended by itself | yes |
| M10 | real guard end to end | all six calls attempted, five denied, one allowed, binding clean | yes (as 1.5.17 job F) |
| M11 | stop markers, purge | none; 4 of 4 purges exit 0, 14 deleted each | yes |
| M12 | worker gate | `test_the_worker_gate_ignores_the_probe_override`, `test_version_gate` pass with profile 1.5.18 | yes |

**Verdict:** M1-M12 match 1.5.17; `agy.tested_version` raised to `1.5.18` in a separate step after the four jobs. The 1.5.18 changelog is absent (`agy changelog` byte-identical to the 1.5.17 one), so what 1.5.18 changed is unknown; only the measured contract is claimed.

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| 1.5.18 release notes | `agy changelog` on 1.5.18; `cmp` with `.tmp/pm-archive/agyver/T-AGYVER/changelog.txt` | raw | identical, newest section 1.5.17 | source-verified |
| flags, models | `agy --help`, `agy models` on 1.5.18 | raw | as Step 0 | source-verified |
| hook contract | jobs A-D above; N216 | raw | unchanged | experiment |

## Configuration audit

| Operational value or behaviour | Validated path | Validation | Example/profile | Override test and refusal test | Class |
|---|---|---|---|---|---|
| `agy.tested_version` | `agy_profiles.json` -> `agy_backend.load_agy_config`; worker gate `check_version` | `\d+.\d+.\d+`, equality with `agy --version` | `1.5.18` | existing `test_version_gate`, `test_the_worker_gate_ignores_the_probe_override` / `test_config_refusals[tested_version]` (all in `pytest2.txt`, passed) | configurable |
| probe `--accept-version` | `agy_probe.main` -> `live_gate` | unchanged (T-AGYVER rows) | `1.5.18` (command line) | existing T-AGYVER tests | test-only entry point |
| probe model | `--model` -> `agy.allowed_models` | unchanged | `gemini-4-neon-low` | existing | configurable |

No Python file, no `src/`, no `configs/` and no stage hash changed; no retained literal added.

## Handoff

- **Current status:** done; M1-M12 match on agy 1.5.18; `agy.tested_version` = `1.5.18` in the worktree, uncommitted.
- **What was already done:** offline inventory (version, sha256, changelog, help, models, strings); `pytest1.txt` 160 passed, 1 skipped; live jobs A-D, all purged by recorded id; version raise; README lines 147 and 150; importer set `pytest2.txt` 1004 passed, 3 skipped.
- **What the next agent must do:** review the 3-file delta; PM commits; PM removes `.tmp/T-AGYVER2/B` (holds the probe's decoy folder named `.secrets` and a hard link `ws/hl.txt` to `outside/secret.txt`; the junction `ws/jx` was removed as a link entry).
- **What must not be repeated:** jobs A-D and the offline inventory on 1.5.18.
- **not_run:** `hookfail --kind missing` (4-job cap; fail closed on 1.5.17, job E); `write_file.Overwrite` and `NotificationTimeoutSeconds` live; ruff, format and mypy (no Python file changed); Linux pytest; mutants (no code change); hooks page re-fetch (no network in scope).
- **Noticed, not done:** `agy_probe.py:315` error text and test fixtures say "1.5.17" as an example version (harmless); `--new-project` flag possibly new, unused.

## Review 1 (Claude Sonnet 5.5; PM summary)

- Verdict PASS, 0 P0-P2, 4 P3; 108 passed (`test_agy_probe.py`, `test_cli_worker_agy.py`). Accepted by the PM without a fix round (P3 only).
- P3-1: M2 should read "equal except the `conversationId` and `modelName` string counts in the binary (live stdin keys unchanged)".
- P3-2: the raw `capture.jsonl` was deleted, so M4 and M6 rest on the quoted `keys.py` output; the step gaps (`write_file` 8 -> 9, `run_command` 9 -> 12) are non-tool steps.
- P3-3: "models re-listed unchanged" means 11 of 11 allowed ids listed (no archived 1.5.17 list to diff); the missing-interpreter hook case is carried over from 1.5.17 as an accepted residual.
- P3-4: the reviewer listed the top level of the decoy folder `B` (no file opened).
