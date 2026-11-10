# N063 Claude Code settings and permissions

- **Source:** https://code.claude.com/docs/en/settings
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it (also https://code.claude.com/docs/en/permissions)
- **Checked:** 2026-11-09
- **Used in:** docs/agents/research.md

## What this project relies on

Precedence: managed, `--settings`, `.claude/settings.local.json`, `.claude/settings.json`, user settings. Project `allow` waits for workspace trust; `deny` applies at once. Rule order: deny, ask, allow. A Bash rule matches command text and is not a security boundary; `.claudeignore` has no effect. `@file` mentions bypass PreToolUse hooks.

## Caveats

A syntax error in settings.json silently skips the file in `-p` runs; run `claude doctor` after edits.
