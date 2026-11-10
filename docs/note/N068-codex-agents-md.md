# N068 Codex AGENTS.md loading

- **Source:** https://learn.chatgpt.com/docs/agent-configuration/agents-md
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** docs/agents/research.md

## What this project relies on

Codex walks from the git root to the working directory, concatenates files root to leaf, `AGENTS.override.md` wins per directory, and `project_doc_max_bytes` defaults to 32 KiB with content beyond it dropped.

## Caveats

Keep AGENTS.md under 32 KiB if Codex is used.
