# N212: Antigravity headless `agy -p` inside third-party agents is not supported on consumer plans

- **Source:** https://antigravity.google/docs/faq, entry "Can I use Antigravity CLI headless mode in third-party coding agents or automate account switching?", read 2026-11-24 in the built-in browser.
- **Class:** documented.
- **Claim (paraphrase; one short quote):** headless mode is meant for direct scripting and CI; wrapping `agy` inside third-party coding agents or applications, or automating account rotation, "is not supported under consumer plans".
- **Leads, not verified here:** a peer PM quotes the Antigravity terms (https://antigravity.google/terms, item 6) calling such use a breach that may suspend the account, and a forum case (https://discuss.ai.google.dev/t/199919) of an Ultra account answered 403 after parallel `agy -p` reviews run by Claude Code; the peer reports the documented headless path is a Google AI Studio API key, billing not stated.
- **Effect here:** every `cli_worker.py` or script-driven agy job is such a wrapper. No agy job runs and T-AGYPEER stays on hold until the user decides (`tasks/STATUS.md`).
