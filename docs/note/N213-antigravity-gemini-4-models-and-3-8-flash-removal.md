# N213: Antigravity Gemini 4 models and the Gemini 3.8 Flash removal date

- **Source:** https://antigravity.google/docs/models/ (read 2026-11-24 through WebFetch, quoted); `agy models` on the installed CLI 1.5.16 (2026-11-24, output in `.tmp/T-AGYPEER/agy-models.txt`, Git-ignored).
- **Class:** documented (models page); experiment (`agy models` output).
- **Used by:** `.agents/policy/PM_POLICY.md` section 2, `tools/agent-workflow/agy_profiles.json` `agy.allowed_models`, `tools/agent-workflow/gemini-review.ps1` `-Model` default (T-AGYPEER).

## Findings

1. Removal (documented, verbatim): "Gemini 4 Argon, Gemini 3.8 Flash, GPT-OSS-120b, and Claude 4.6 models are leaving on November 30, 2026." The Gemini 3.8 Flash row carries the footnote "Will be removed on November 30, 2026." and the selector badge "Leaving Soon." This matches the lead in N095.
2. Models (documented): Gemini 4 Neon, Gemini 4 Carbon, Gemini 4 Hydrogen, Gemini 4 Argon, Orchestrator; CLI effort levels `low`, `medium`, `high`, `xhigh` (CLI identifier example `gemini-4-neon-xhigh`).
3. Installed identifiers (experiment, `agy models`, agy 1.5.16): `gemini-4-neon-{low,medium,high,xhigh}`, `gemini-4-carbon-{low,medium,high}`, `gemini-4-hydrogen-{low,medium,high,xhigh}`, `gemini-4-argon-{low,medium,high}`, `gemini-pro-orchestrator{,-neon,-argon}`, `gemini-3.8-flash-{low,medium,high}`, `claude-sonnet-4-6`, `claude-opus-4-6-thinking`, `gpt-oss-120b-medium`. Carbon has no `xhigh` on this CLI.
4. Consequence: profiles allow only Neon, Carbon and Hydrogen identifiers (Argon and 3.8 Flash leave on 2026-11-30; the others are other families, decision 478). Re-run `agy models` after every CLI update (decision 60).
