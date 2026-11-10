# N101 Claude Code SessionStart hook output and parallel hooks

- **Source:** https://code.claude.com/docs/en/hooks
- **Class:** documented (read by the T-CI implementer through a summarizing fetch, quoted, 2026-11-11)
- **Checked:** 2026-11-11
- **Used in:** tools/agent-workflow/hooks/ci_visibility.py

## What this project relies on

- `systemMessage`: "Warning message shown to the user" (common JSON output field).
- SessionStart: plain-text stdout is added as context; `hookSpecificOutput.additionalContext` reminders appear "at the start of the conversation, before the first prompt". Exit code 2 on SessionStart shows stderr to the user only (the hook never uses it: it always exits 0).
- "When an event fires, its matching hooks run in parallel", and each hook's `timeout` counts from its own start: the network check of `ci_visibility.py` does not delay the other SessionStart hooks.
