# N064 Claude Code headless mode and CLI reference

- **Source:** https://code.claude.com/docs/en/headless
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it (also https://code.claude.com/docs/en/cli-reference)
- **Checked:** 2026-11-09
- **Used in:** tools/agent-workflow/cli_worker.py

## What this project relies on

`claude -p` loads CLAUDE.md, settings and hooks like an interactive session; `--bare` skips them. Flags include `--output-format`, `--resume`, `--allowedTools`, `--tools`, `--settings`, `--append-system-prompt`, `--permission-mode`, `--max-turns`, `--worktree`. Calls needing approval are denied in print mode unless a hook or prompt tool approves.

## Caveats

`--allowedTools` pre-approves; only `--tools` restricts the tool set.
