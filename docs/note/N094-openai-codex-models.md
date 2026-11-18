# N094 OpenAI models and reasoning effort in Codex CLI

- **Source:** https://learn.chatgpt.com/docs/models ; https://developers.openai.com/api/docs/pricing ; https://learn.chatgpt.com/docs/developer-commands?surface=cli ; https://learn.chatgpt.com/docs/changelog
- **Class:** documented (prices re-read verbatim by a second agent; model descriptions from a page summary); the 6.2 rows: documented availability (models page read by the PM 2026-11-18) plus an experiment (each id answered a one-word `codex exec` call, 2026-11-18)
- **Verified by:** Haiku research agent, then a second agent re-read the models and pricing pages (2026-11-10); the 6.2 rows by the PM (2026-11-18)
- **Checked:** 2026-11-18
- **Used in:** .agents/policy/PM_POLICY.md, tools/agent-workflow/codex_profiles.json

## What this project relies on

| Model ID | Input / cached / output per 1M (standard, <=272K) | Positioning (page summary) |
| --- | --- | --- |
| `gpt-6.2-astra` | not read (pricing page not re-read for 6.2) | for demanding work across code, apps or research; Codex app and CLI; default context 272,000 tokens, up to 1M with `model_context_window` |
| `gpt-6.2-sol` | not read (the models page says it costs fewer credits per token than 6.2 Astra at Standard speed) | everyday coding, writing and multi-source work; Codex app and CLI; default context 500,000 tokens, up to 1M |
| `gpt-6-astra` | $10.00 / $1.00 / $50.00 | superseded here by `gpt-6.2-astra` (user, 2026-11-18); still listed |
| `gpt-6.1-sol` | $2.00 / $0.10 / $10.00 | superseded here by `gpt-6.2-sol` (user, 2026-11-18); still listed; 500,000-token context in Codex |
| `gpt-6.1-terra` | $1.00 / $0.05 / $5.00 | fast, efficient; writing, visual understanding, computer use; needs Codex CLI 0.159.0+ |
| `gpt-6-luna` | $0.10 / $0.01 / $0.50 | most efficient; focused, high-volume, repeatable tasks (extraction, classification) |

- Effort levels: Low (CLI; "Light" in the app), Medium, High, Extra High, Max, Ultra (Ultra uses subagents). "Higher effort can improve results for complex tasks, but it takes longer and uses more tokens." Luna supports up to Max, not Ultra.
- Selection: `codex -m <id>`, `codex exec -m <id>`, `/model <id> --reasoning=<level>`, profiles with `--profile`. The launcher here passes model and `model_reasoning_effort` through `codex_profiles.json` roles; effort `ultra` is refused by `codex_backend.py`.
- The page names no default model ("uses a recommended model").
- The model ids `gpt-6.2-sol` and `gpt-6.2-astra` are not printed on the models page (it uses display names); they were confirmed by an accepted `codex exec --model <id>` call each (2026-11-18).

## Caveats

- No primary benchmark page was readable (openai.com returned 403); third-party Terminal-Bench and SWE-bench figures are not used here.
- Config key names in `config.toml` were not confirmed from the config reference (404).
- 6.2 prices were not read; no cost claim about them is made.
