# N065 Claude Code skills

- **Source:** https://code.claude.com/docs/en/skills
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** .agents/skills

## What this project relies on

`.claude/skills/<name>/SKILL.md` with frontmatter `description`, `disable-model-invocation`, `allowed-tools`, `model`, `context: fork`. Skills load on demand while CLAUDE.md loads every session.

## Caveats

The three skills in `.agents/skills/` live outside `.claude/skills/`; check how they are loaded before relying on them.
