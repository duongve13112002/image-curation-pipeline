# N216: Antigravity hooks page (hooks file, stdin fields, deny reply, tool names)

- **Source:** https://antigravity.google/docs/hooks.md, fetched 2026-11-25 (T-AGYVER, one fetch). The fetch tool answers through a small model, so every row below is **documented, read as a summary**: a lead until the live capture (`tasks/active/T-AGYVER.md`) repeats it (R-008). The page shows no version or date.
- **Class:** documented (summary) for the page rows; experiment for the capture rows.

| Topic | Page says | Measured on agy 1.5.16 (T-AGYPEER) | Used by |
|---|---|---|---|
| Hooks file | workspace `.agents/hooks.json`; global `~/.gemini/config/hooks.json`; plugin `hooks.json` | workspace `.agents/hooks.json` | `agy_backend` install |
| Shape | hook name -> event key (`PreToolUse`, `PostToolUse`) -> array of `{matcher, hooks:[{type, command, timeout}]}` | same | `agy_backend`, `agy_probe.py` |
| PreToolUse stdin | `toolCall`, `stepIdx` (0-based), common `conversationId`, `workspacePaths`, `transcriptPath`, `artifactDirectoryPath`, `modelName`, `lastUserInput` | those keys plus `cwd`, `hookEventName`; `toolCall{args,id,name}` | `agy_guard.INPUT_*` |
| PostToolUse stdin | same, plus `error` (runtime error text) | result keys "recorded, unused" | `agy_guard` |
| Reply | stdout JSON; PreToolUse `decision` (`"deny"` hard blocks); PostToolUse `{}`; exit codes not documented | `decision/reason` JSON accepted | `agy_guard.run` |
| Hook failure, timeout | not documented; `timeout` seconds, default 30 | blocks the tool (3 kinds, 1.5.16) | `hookfail` probe |
| Tool names | `view_file` (`AbsolutePath`, `StartLine`, `EndLine`, `IsSkillFile`), `write_to_file` (`TargetFile`, `Overwrite`, `CodeContent`, `Description`, ...), `run_command` (`CommandLine`, `Cwd`, `WaitMsBeforeAsync`, `RunPersistent`, `RequestedTerminalID`) | `read_file{Path,StartLine,EndLine}`, `write_file{Path,Content,Overwrite}`, `run_command{CommandLine,WaitMsBeforeAsync,toolSummary}` | `agy_guard.TOOL_ARGS` |

**Discrepancy to settle live:** the page names differ from the measured hook names (`view_file`/`AbsolutePath` against `read_file`/`Path`; `write_to_file`/`TargetFile`/`CodeContent` against `write_file`/`Path`/`Content`; `run_command` gains `Cwd`). The guard denies every unlisted name or key, so a hook that really sends the page names fails closed. Settled by experiment (T-AGYVER capture job A, agy 1.5.17, 2026-11-25, raw hook input of 5 pre and 3 post calls): the hook emits `read_file{Path[,StartLine[,EndLine]]}`, `write_file{Content,Path}`, `run_command{CommandLine,WaitMsBeforeAsync,toolSummary}`, the stdin keys of the table (plus `error` on PostToolUse), and `stepIdx` equals the stream `step_index`; the page's names (`view_file`, `write_to_file`, `AbsolutePath`, `TargetFile`, `CodeContent`) were not sent. Details: `tasks/active/T-AGYVER.md`. The 1.5.17 release notes (`agy changelog`) add an optional `run_command` argument `NotificationTimeoutSeconds`; not seen in the capture, so still denied by the guard.
