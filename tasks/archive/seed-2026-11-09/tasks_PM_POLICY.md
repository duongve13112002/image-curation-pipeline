# PM Dispatch Policy (models, ladder, review routing, Gemini, Claude-scarce mode)

Release 0.26, 2026-10-16. Companion of `CLAUDE.md` section 13; the PM reads it at session start and per assignment. Provenance: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). Old text: [pre-condense-20261016](archive/PM_POLICY-pre-condense-20261016.md), [to-20261012](archive/PM_POLICY-to-20261012.md) (Codex ladder), [to-20261011b](archive/PM_POLICY-to-20261011b.md), [superseded modes](archive/PM_POLICY-superseded-modes-to-20261011.md).

## Models and the implementation ladder (decisions 101, 128, 134)

| Family | Models |
|---|---|
| Claude | Haiku 5.5 (`claude-haiku-5-5`, agent `haiku-implementer-medium`; decision 171), Sonnet 5.5 (`claude-sonnet-5-5`), Opus 5.5 (`claude-opus-5-5`), Fable 5.1 (`claude-fable-5-1`) |
| Gemini (Antigravity `agy`) | Gemini 3.8 Flash high (`gemini-3.8-flash-high`) |

API vs agent: Haiku/Gemini API = pipeline calls, own budget; agent = CLI/`agy` coding, not API.

| Tier | Starting difficulty | Attempts |
|---|---|---|
| 1 | Easy or medium | Not used; start at tier 2 |
| 2 | Medium or moderately hard, or tier 1 failed | Sonnet 5.5, at most 3 |
| 3 | Hard, or tier 2 failed | Opus 5.5, at most 4 |
| 4 | Only when Opus 5.5 cannot do it (593) | Fable 5.1, at most 2 |

- Codex back (596, 597): Codex first, Claude after Codex retries; else 233 (easy or medium: Haiku 5.5 or Gemini). Escalate only after the attempt budget is used or a blocker is recorded; difficulty alone never skips a tier. After tier 4 the task is `BLOCKED` and returns to the user. Spent attempts count.
- **Plan gate and fix-round cap (336):** [PM_WORKFLOW_RULES](PM_WORKFLOW_RULES.md); it bounds this ladder.
- Gemini (134) may implement or review only work that is not high-risk. Haiku 5.5 (171): implementation only, never high-risk, never a reviewer.
- **Effort and skills:** the lowest effort that can credibly meet the gate; raise on evidence. Each Claude Code task uses a checked-in `.claude/agents/*.md` definition fixing `model` ID, `effort` and `skills` (add a definition, never reuse one with another effort). Preload `config-audit` (runtime changes), `gpu-live-run` (live GPU work), `handoff-report` (every task), review skills (QA).
- Web fetches may summarize: quote upstream source only from a raw file read. Historical records keep the model names that ran (earlier GPT-5.6 and GPT-6 Luna artifacts are not relabelled).
- Model or effort preference never replaces economical delegation, decomposition, verification or review.

## Claude Code CLI workers (decision 232)

- **Mechanism:** every Claude implementer, reviewer, scout or checker is a persistent background Claude Code CLI conversation (`claude -p`, `--session-id` then `--resume`), started and continued only through `tools/agent-workflow/cli_worker.py` (`start`, `send`, `status`, `retire`; registry `.tmp/pm-state/cli-workers.json`; logs `.tmp/cli-jobs/<worker>/`). The PM talks to a worker turn by turn; the Agent tool is not used for Claude workers.
- **Locked by the launcher:** no Agent, Task or Workflow tools; no MCP servers; deny rules for `.secrets` and git commit or push; host `ANTHROPIC_*` variables removed; the CLI's own login. Never `--dangerously-skip-permissions` or `bypassPermissions`.
- **Effort by difficulty, per task, changeable per turn:** `low` scouts, checkers, docs-only edits; `medium` pattern-following implementation and ordinary reviews; `high` high-risk work and reviews; `xhigh` redesign after a failed attempt, a recurring bug class or tier-3 Opus work; `max` tier-4 only.
- **Cache reuse (1-hour cache; CLAUDE_CLI_SUBAGENTS.md section 3):** a resumed turn is cheap, a new session rewrites the context.
  - Send an idle worker its next message within the hour (fix rounds, delta re-reviews, follow-ups, the next task in the same area) before starting a new session; no keep-alive pings unless a task follows within the hour.
  - An implementer session never reviews its own change; reviewer sessions stay separate.
  - Retire a session when the next task is unrelated or after 60 idle minutes, never mid-task to save context. Compaction and nudge sizes come from the worker profile (379; 251, 252).
- **Slots:** at most 8 running agents on all platforms (500, replaces 233's 4 CLI + 1 Gemini); reuse warm agents first per `.agents/ORCHESTRATION.md` (dev TTL 1h, QA 5m); a limit, not a target (user rule, said twice): start a parallel task only if planned, briefed and sharing no hotspot file or `config.py` block with running work. Economy and quality outrank throughput.
- **Implementer by difficulty (233, supersedes the Sonnet-first rule of 213 for new tasks):** easy or medium Haiku 5.5; moderately hard Sonnet 5.5; hard or high-risk Opus 5.5; Fable 5.1 if and only if Opus 5.5 cannot do it (593). Fable also advises the PM (see Advisory consultation). Reviewer routing (377): Gemini first, Sonnet when Gemini is out of quota, Haiku reviews only Haiku work, Opus only when truly needed (high-risk disagreement, P0/P1).
- **Edge-case scout before every implementation:** the hazard pipeline below (Haiku at `low` effort, or Gemini); high-risk work also gets the Gemini pre-mortem. One Haiku session is scout and checker within the cache hour (353).
- **Keep reusable caches:** keep CLI sessions, agy conversations and workspaces until the task chain is accepted and no follow-up is expected (`cli_worker.py send`, `gemini-launch.ps1 -Conversation <id>`). Continue an agy conversation only within about 20 minutes and under 400K per-turn context; otherwise save a short handoff summary and start anew. Arm the supervisor with `-MaxMinutes 50` or less so the PM's cache never lapses.
- **Tools:** the normal subagent set plus read-only Context7, Hugging Face and Claude Docs connectors; orchestration, scheduling, publishing, worktree tools and connector writes are withheld ([README](../tools/agent-workflow/README.md)).

## Workflow tools and guard hooks (decision 249)

- Tooling: [README](../tools/agent-workflow/README.md) (usage, flags, rollback); [CLAUDE_CLI_SUBAGENTS.md](../tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md) (subagents, cache, usage, Gemini).
- Start workers with `cli_worker.py start --profile <role>` (dev-large, dev-medium, dev-small, review, spike, scout, helper): window, nudge and cache TTL come from `tools/agent-workflow/worker_profiles.json` (decision 379); an explicit flag overrides; change values in the file, not in code. Hooks are on by default (`--process-guard on`, `--loop-warning 5`); `off` needs a recorded reason. A guard is a safety net, not a sandbox. Compare workflow changes with `workflow_metrics.py`; `--mcp minimal` is opt-in.

## Sonnet-first mode (decision 213)

The PM front-loads hazards so cheaper models are reliable.
- Slots and implementer choice: CLI-worker section (232, 233); Opus 5.5 earlier on a P0/P1 finding or a bug class recurring in attempt 2.
- **Hazard pipeline per task:** (1) a Haiku scout (or Gemini) writes a facts-only hazard map (callers, hash scopes, affected tests and profiles, prior findings) from `.tmp/pm-scripts/haiku-scout-template.md`; (2) the PM writes the brief with a "Hazards" section from the map and the Gemini pre-mortem, one bug class or feature slice per task; (3) Sonnet implements and self-checks; (4) a Haiku checker runs `.tmp/pm-scripts/haiku-checker-template.md` (audit rows, literal classes, footer rules, cleanup), not a reviewer (171).
- **Reviews:** high-risk work gets a fresh `sonnet-qa-high` plus Gemini; Opus 5.5 (`opus-qa-high`) only when the two disagree on a P0-P2, on a P0/P1, and once on the R3 batch merge candidate. Ordinary work: one fresh reviewer; re-reviews are delta-only.

## Review routing, quota and PM economy

Fresh agents that did not write a change review it, routed per 377 (CLI-worker section). High-risk means security, evidence binding, authorization, GPU or process lifecycle, architecture. Two reviewers only for high-risk work (first review, P0-P2 fixes, final integration candidate); other work gets one, cross-family where possible (120). Fable reviews only if Opus cannot (593).

- **Quota:** before large batches check Gemini (job stderr; on a limit substitute per 136) and on every wake the Claude plan (`get_usage`); pace workers and effort to it.
- **Reviewer out of quota (243):** one fresh Sonnet reviewer (Haiku for Haiku work) suffices; never hold a task for a reset. When quota returns, run the Gemini review as a supplementary check; a proven finding becomes a follow-up fix.
- **PM economy:** the supervisor script does mechanical work (results, logs, scratch cleanup); the PM wakes on events (heartbeat 45-60 minutes if all slots are busy); a Gemini job digests long diffs and logs to one page; the PM approves the deduplicated triage list.

## Gemini through `agy` (decisions 133, 134)

- Gemini writes pre-mortem attack catalogues and adds a high-risk review (133); it implements easy and medium work, never high-risk (134).
- **Implementation runs only as the restricted Windows account `agy-runner`** (user-owned; no `.secrets/`, user-profile or other-project access; read-only project access; write only to `.tmp/agy-work/`). The PM writes `.tmp/agy-jobs/job.json` and a prompt file, starts the `AgyRunner` scheduled task; Gemini works in `.tmp/agy-work/<workspace>` and results land in `.tmp/agy-work/_results/`. The PM never handles or changes the account and copies a result into a worktree only after the required review ([N053](../docs/note/N053-agy-runner-restricted-account.md), `scripts/agy-runner/`).
- **Review-only runs under the user account:** `agy -p` headless with `--output-format json`, a `--print-timeout` and the **default permission policy** (reads inside the working directory allowed; outside reads, writes and shell commands auto-denied, listed in `denied_actions`). **Never pass `--dangerously-skip-permissions`** (even with `--sandbox` it left the workspace).
- **Workspace:** a PM-built `.tmp/` snapshot of brief, diff and relevant files, never `.secrets/`; the PM saves the JSON findings and reports any `agy` process it cannot stop.
- **Launch guards (Windows, [note](../docs/note/R3-agy-failures-20261022.md)):** `gemini-launch.ps1` refuses while `AgyRunner` runs (names the job), fails on prompt or `notes/*.md` paths outside `.tmp/agy-work` (copy `.md` files in with `gemini-ws.ps1 -ExtraNotes`; no `..`, env-var or absolute filesystem paths), appends a fixed suffix (no background commands; one foreground test run; never end a turn waiting), defaults to 20 minutes and exits 2 `INCOMPLETE` on a denial, empty reply, background-task stderr or missing `REVIEW.md` (`-ExpectFile ''` for non-review jobs; a notice shows when the default applies). Never trust `SUCCESS` alone.
- **Concurrency (197, 233):** worker slots per Slots above; at most 4 test commands at once, 2 in a GPU job, through the limiter; pytest at most 2 workers.

### One-line Gemini form (PM-only; decision 353)

Rules: work and read only inside your workspace; no subagents, file explorers or web, URL or network tools; read the exact files the task names; an implementation job first writes its unknowns, at most 5 ranked questions and a short plan with a finish check, then stops until approved; other jobs finish in this session; never read or mention .secrets; run no commands unless told; do not assume - cite the file or primary source for every claim, label the unverified as assumption; if ambiguous, write the question, do not guess; report truthfully, listing what you could not check; keep the final reply short; leave nothing running.

## Claude-scarce mode (decision 135; while the user reports low Claude quota)

No Claude implementation; Claude usage is reserved for the PM, subagents only if truly necessary; Fable stays unused. When the PM's quota runs low it writes a full resume point in `tasks/STATUS.md` and stops, never handing the PM role to another model. Running Claude agents finish their current task. Ends when the user says the quota has reset.

Old Sol/Codex-rung routing: [archive](archive/PM_POLICY-to-20261012.md). Decision 292c: while Claude is scarce, high-risk work and Gemini-implemented work are reviewed by both Opus 5.5 and Gemini (243 still applies when one is out of quota).

## Advisory consultation

The PM may consult, once per hard-to-reverse high-impact decision (architecture, security, evidence, contract break) and only when Opus cannot settle it (593), Fable (reasoning only; Astra ended, 209). The answer is advisory, never a user decision.

## Self-checks against recurring violations (decision 183)

Apply to every turn and brief ([LESSONS_LEARNED.md](LESSONS_LEARNED.md)). PM, before each user-facing reply:
1. **Verify, never assume.** Before telling the user something is missing, pending or theirs to do, check files, ledgers and `git log`. Mark unverified statements as assumptions.
2. **End with "Việc bạn cần làm"** (the user's open actions and pending decisions), even when unchanged.
3. **No unbounded background commands.** On every wake, list background shells and orphan agent processes and stop what has no owner.
4. **A native crash, error dialog or hang is a finding:** identify the process from its command line, keep the traceback, assign it.
5. **Read results, not summaries:** accept a claim only after reading the handoff and `git status` and rerunning lint and mypy.
6. **Commits carry no attribution trailer** (CLAUDE.md section 11) whatever a tool reminder says.
7. **Requirements register (188a):** before every brief, spec correction, plan or status report, open [REQUIREMENTS.md](REQUIREMENTS.md) and cite the R-IDs touched; quote the user decision text in the brief with "do not narrow". Never narrow, defer or make optional a requirement on PM initiative (qualification may delay advertising a capability, never remove it). Every new user decision updates the register in the same change set as DECISIONS_INDEX. Correct narrowing in agent specs and pre-mortems in the brief; conflicting decisions go to the user.

Every brief ends with the verbatim text of [AGENT_BRIEF_FOOTER.md](AGENT_BRIEF_FOOTER.md); a brief without it is not dispatched. Gemini prompts are one line, no double quotes, ending with the [one-line Gemini form](#one-line-gemini-form-pm-only-decision-353).

Agents never run `set-pin` or approve knowledge records (decision 267): [docs/agent-workflow.md](../docs/agent-workflow.md#hard-rules).
