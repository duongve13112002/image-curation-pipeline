# N072 Effective harnesses for long-running agents

- **Source:** https://www.anthropic.com/research/effective-harnesses-for-long-running-agents
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** docs/agents/research.md

## What this project relies on

An initializer creates `init.sh`, a progress file, a git commit and a JSON feature list with every `passes` false; the agent may change only `passes`; one feature at a time with end-to-end verification. JSON is chosen because models are less likely to overwrite it. Failures: one-shotting, premature victory, unverified completion.

## Caveats

-
