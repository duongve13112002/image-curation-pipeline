# N227: agy 1.5.21 and 1.5.22 hook input: `rootConversationId`, PostToolUse `result`, multi-edit `edit_file`

Task: T-AGYVER5 (measurement), T-AGYGUARD522 (guard contract). Sources: `agy changelog` of the installed agy 1.5.22 (read 2026-12-02, `.tmp/T-AGYVER5/changelog.txt`, 290,559 bytes, not kept), live `capture` jobs on agy 1.5.22 with `gemini-4-neon-low`.

| # | Claim | Evidence | Class |
|---|---|---|---|
| 1 | 1.5.22 changelog: "Fixed custom `hooks.json` command hooks omitting `rootConversationId` (including inside subagents) and `PostToolUse result` fields from their JSON input payloads." | `agy changelog`, section `1.5.22:` | documented |
| 2 | On 1.5.22 every PreToolUse and PostToolUse input carries `rootConversationId`, a string equal to `conversationId` for the top-level conversation; PostToolUse also carries `error` (a string, empty after a successful read) and `result` (a string, the tool output: 457 to 27,089 chars, with newlines). No other new key. Tool names and argument keys are unchanged against 1.5.20 | T-AGYVER5 job A (`diffs`: 8 x `pre: new stdin keys ['rootConversationId']`, `post_extra_keys: [error, result, rootConversationId]`); T-AGYGUARD522 job A0 raw log, 11 records | experiment (2 jobs, one model) |
| 3 | `rootConversationId` differs from `conversationId` inside a subagent | Claim 1 only ("including inside subagents"); never measured: the guard denies subagent tools | assumption (documented lead) |
| 4 | 1.5.22 changelog: "Improved the built-in `edit_file` tool to apply multiple non-overlapping edits to a file in a single atomic call". The argument shape of a multi-edit call is not in the changelog | `agy changelog`, section `1.5.22:`; job A's single `edit_file` call kept `{Path, Replacement, Target}` | documented (feature); shape unmeasured, so the guard denies any new argument key |
| 5 | 1.5.21 changelog: "Added support for returning `overwriteResult` from `PostToolUse` hooks" (a hook reply field, not an input key) | `agy changelog`, section `1.5.21:` | documented; unused (the guard's PostToolUse reply stays `{}`) |
| 6 | Before 1.5.22, PostToolUse added only `error` | T-AGYVER (1.5.17), T-AGYVER2 (1.5.18), T-AGYVER3 (1.5.19), T-AGYVER4 (1.5.20) job A | experiment |

Status: the 1.5.22 hook contract was measured equal under the guard's 1.5.22 row (T-AGYGUARD522), but 1.5.22 is NOT adopted. `agy.tested_version` stays 1.5.20 until our own profile-read containment cells run on 1.5.22. Reason: a peer PM's containment lead, unmeasured here (T-AGYGUARD522 "Open: containment").

Use: `hooks/agy_guard.py` `HOOK_INPUT_EXTRA` (rows 2 and 6), `STRING_EXTRA`, the `rootConversationId` equality check (rows 2, 3); `agy_probe.measure_capture`.
