Updated: 2026-10-28. Source: the user's agent-reuse rules (pasted 2026-10-28), translated to English (decision 500: documents stay English). Project bindings from decision 500 are in section 13.

# Agent orchestration and reuse rules (apply now, to every task from here on)

**Order when this file is first received:**
1. Do section 12 (save the rules to files so they persist).
2. Do section 2 (start-up, CLI checks).
3. Apply all rules from the next task on, in the mode from section 1.

## 0. Why

Each time an old agent is dropped and a new one is created, the new agent reloads the whole system prompt, rules and context and rewrites the prompt cache from scratch. That costs far more usage than giving the next task to the old agent while its cache is still warm.

Goal: **prefer giving tasks to agents whose cache is still within its TTL**, create a new agent only when really needed, and clean up expired agents so they cost no context.

Scope:
- Every agent the orchestrator coordinates: Claude, Codex (CLI `codex`), Antigravity (CLI `agy`), any model.
- Dev agents and QA agents.
- At most **8 running agents at once** (all three platforms together). Idle agents waiting for work do not count. The total number of agents is unlimited.

## 1. Working mode

The current mode is the `CURRENT MODE` line in the `ORCHESTRATION` block of CLAUDE.md and AGENTS.md (section 12). If it is missing, the default is **DELEGATE**.

- **DELEGATE (default):** delegating to agents is allowed; every rule in this file applies.
- **SOLO:** the orchestrator does every task itself, creates no agent and delegates nothing. A running agent may finish its current work; it gets nothing more and is cleaned up per section 4 when it expires.

Changing the mode:
- **Permanent:** only when the user says so clearly (for example "switch to SOLO", "do everything yourself from now on", "delegate to agents again", "back to DELEGATE"). Confirm in one sentence, update the `CURRENT MODE` line in **both CLAUDE.md and AGENTS.md**, tell the user. It applies at once in the current session.
- **One-off:** the user says "do this task yourself" or "delegate this task". Only that task; no file change.
- If it is unclear whether the change is permanent or one-off, ask one question before editing files.
- Only the user changes the mode; the orchestrator never does.

## 2. Start-up (once at the start of every orchestration session)

### 2.1 Check whether each CLI can set the prompt-cache TTL

Run real commands; never guess:
- Claude: `claude --version`. Look in `.claude/settings.json`, `~/.claude/settings.json` and the frontmatter of `.claude/agents/` for `subagentPromptCacheTtl`, `promptCacheTtl`, `experimental.cacheTtl`.
- Codex: `codex --version`, `codex --help`, `codex exec --help`, `codex exec resume --help`. Look at `~/.codex/config.toml`.
- Antigravity: `agy --version`, `agy --help`. Look at `~/.gemini/antigravity-cli/settings.json` (see section 13 for this project).
- Filter output with `| grep -i -E "cache|ttl|retention|delete|remove|session|conversation"` to save tokens.

Rules:
- **If the CLI has a real cache-TTL option** (in `--help` output or official docs): set **dev = 1 hour, QA = 5 minutes**, like Claude.
- **If not:** set nothing. Use the **convention dev = 1 hour, QA = 5 minutes** and track it in the registry.
- **Never invent a setting or flag name.** If unsure, treat it as absent.
- Claude: keep the current configuration (dev 1h, QA 5 min). If the subscription is known to be on usage credits (over the plan limit), treat the Claude dev TTL as **5 minutes**, because the 1h frontmatter setting is then ignored.

### 2.2 Check the resume commands (to give a task to an old agent)

Confirm with `--help` that these still work:
- Claude subagent: `SendMessage` to the agent ID. Claude through the CLI: `claude -p --output-format json` to get `session_id`, then `claude -p --resume <session_id> "..."`.
- Codex: `codex exec --json "..."` to get the session/thread ID, then `codex exec resume <SESSION_ID> "..."`.
- Antigravity: `agy -p "..."` to get the conversation ID, then `agy -p "..." --conversation <ID>`.
- **Always resume by a specific ID.** Never `--last` or `--continue`; they can resume the wrong conversation.
- A platform that cannot resume has TTL = 0 (always a new agent there); note it.

### 2.3 Check how each CLI deletes a conversation or session

Look in `--help` for an official command that deletes a session or conversation by ID. If it exists, record it for section 4; otherwise use the path-based deletion in section 4.

### 2.4 Record the results in the registry

Write `platform_check` in the registry (section 3): version, whether a TTL setting exists, what was set, the resume command, the cleanup method, the check time. No re-check within the same session; a new session checks again in case a CLI was updated.

### 2.5 Clean up what the previous session left

Read the registry. Clean up expired agents at once per section 4. Delete every `pending_cleanup` entry that is now eligible.

## 3. Registry: `.agents/registry.json`

Create it if missing. Add `.agents/registry.json` and `.agents/log.md` to `.gitignore`. Do **not** ignore the whole `.agents/` folder, because `ORCHESTRATION.md` lives there. Only the orchestrator reads and writes the registry.

**The registry holds only live agents.** An expired agent is removed from the file completely (section 4); no list of retired agents is kept.

```json
{
  "platform_check": {
    "claude":      {"checked_at": 0, "version": "", "ttl_setting": "", "applied": {"dev": "1h", "qa": "5m"}, "resume": "SendMessage", "cleanup": "", "note": ""},
    "codex":       {"checked_at": 0, "version": "", "ttl_setting": null, "applied": "convention", "resume": "codex exec resume <id>", "cleanup": "", "note": ""},
    "antigravity": {"checked_at": 0, "version": "", "ttl_setting": null, "applied": "convention", "resume": "agy -p --conversation <id>", "cleanup": "", "note": ""}
  },
  "agents": [
    {
      "name": "dev-codex-01",
      "platform": "codex",
      "role": "dev",
      "model": "",
      "handle": "<agentId | session_id | conversation_id>",
      "kind": "subagent | cli",
      "worktree": "<worktree path or null>",
      "branch": "<branch or null>",
      "status": "busy | waiting_qa | ready",
      "ttl_sec": 3600,
      "last_active_at": 0,
      "current_task": "T-12",
      "area": "backend/auth"
    }
  ],
  "tasks": [
    {"id": "T-12", "type": "feature | bugfix | eval", "status": "queued | in_progress | waiting_qa | qa_pass | qa_fail | done", "dev": "dev-codex-01", "qa": "qa-claude-01", "qa_rounds": 0, "worktree": "", "branch": ""}
  ],
  "pending_cleanup": [
    {"worktree": "", "branch": "", "reason": "T-12 not merged", "since": 0}
  ]
}
```

Time rules:
- **Get the current time with `date +%s`.** Never estimate or guess it.
- `last_active_at` = the moment the agent **last returned a result**. Update it every time the agent finishes a turn (task, fix, evaluation). Each activity refreshes the cache, so expiry counts from the last activity, not from creation.
- `elapsed = now - last_active_at`.
- **Safety margin:** a dev agent is expired when `elapsed > ttl_sec - 60`; a QA agent when `elapsed > ttl_sec - 30`.
- Remove a task from `tasks` once it is `done` and its worktree is cleaned up, so the registry stays small.
- Log each decision as one line in `.agents/log.md`, for example `1730000000 ASSIGN T-13 -> dev-codex-01 (reuse, qa_pass, 900/3600s)`. Keep the last 300 lines. Read the log only when investigating.
- Read the registry only when a decision needs it.

## 4. Cleaning up expired agents (remove from the registry and delete leftovers)

Applies to expired agents (with the section 3 margins) and to agents retired because their context is nearly full (section 9). **Never clean up a `busy` agent.**

In order:

**Step 1: remove from the registry.**
- Delete the agent from `agents` and log `<time> CLEANUP <name> (<reason>)`.
- Never call that agent again.
- If the agent has a `waiting_qa` or `qa_fail` task, the task stays in `tasks`. A later fix follows section 5 with a full handoff.

**Step 2: worktree and git branch** (only if the agent had its own worktree).
- **Delete only when every task on that worktree is `done` and its changes are merged or fully handed over.**
- Not yet eligible: put the worktree and branch in `pending_cleanup` with the reason; delete after the task is done.
- Eligible:
  - `git worktree remove <path>`, **never `--force`**;
  - then `git worktree prune`;
  - delete the branch with `git branch -d <branch>`, **never `-D`**.
- If git refuses (uncommitted changes or an unmerged branch): do not force; keep it in `pending_cleanup` and tell the user.
- **Never delete the repository's main worktree or the worktree the orchestrator is using.**

**Step 3: local conversation or session data of the CLI.**
- With an official delete command (section 2.3): use it with the exact ID.
- Without one:
  - Codex: delete exactly the session file containing `SESSION_ID` under `~/.codex/sessions/`.
  - Antigravity: delete exactly `~/.gemini/antigravity-cli/brain/<conversation-id>/`.
  - Claude through the CLI (`claude -p`, its own session): delete exactly `<session_id>.jsonl` in the matching project folder under `~/.claude/projects/`.
  - Claude subagent (Agent tool, part of the orchestrator's session): **never delete by hand**; the transcript belongs to the running orchestrator session and Claude Code cleans it up by its retention period.
- Safe deletion:
  - find the path first, for example `find ~/.codex/sessions -name "*<ID>*"`;
  - delete only when the ID is non-empty and the path contains the **full** ID;
  - never use a wildcard wider than the ID;
  - never delete the orchestrator's own session.

**Step 4: server-side prompt cache.** It cannot and need not be deleted; it expires by itself. Do not try.

**Step 5:** log the cleanup result (what was deleted, what was kept and why).

When to clean up:
- At step 1 of every assignment (sections 5 and 7).
- At session start (section 2.5).
- Whenever a task becomes `done` (check `pending_cleanup`).

## 5. Assigning a task to a DEV (every new task or bug-fix task)

**Step 1: clean up expired agents** per section 4.

**Step 2: filter dev candidates.** A candidate is within its TTL and meets **one** of:
- (A) `status = ready`: QA confirmed PASS on its previous task. Assign at once.
- (B) `status = waiting_qa` **and** `elapsed >= 2/3 x ttl_sec` (dev 1h: >= 2400 s): QA is not done but the agent has waited over 2/3 of its TTL. Give it a new task to keep the cache warm.
- A `waiting_qa` agent with `elapsed < 2/3 x ttl_sec` is **kept**, with no new task, so it is ready to fix bugs if QA finds any.

**Step 3: fit.** The task's difficulty and code area must suit the agent (model, area it holds). Use the difficulty/model criteria already agreed with the user; never change them. Drop unsuitable candidates.

**Step 4: choose among the remaining candidates**, in priority order:
1. The agent holding the same code area or one directly related to the task (least re-reading).
2. The agent with the larger `elapsed` (closer to expiry), to use its cache before it is lost; a newer agent stays usable later.

**Step 5: no candidate:**
- Fewer than 8 `busy` agents: create a new agent.
- 8 `busy` agents: queue the task (`queued`). Rerun this procedure whenever an agent finishes.

**Step 6: assign** with the template in section 8. Update the registry: agent `busy`, task `in_progress`.

## 6. Handling QA results

**QA PASS:** the task becomes `done`. A dev agent in `waiting_qa` becomes `ready`. Check `pending_cleanup` (section 4).

**QA FAIL:** create a bug-fix task (`type = bugfix`) with QA's finding list verbatim.
- The original dev is `waiting_qa` and within its TTL: **send the feedback to that same dev at once** (template 8.2).
- The original dev is `busy` with another task: **do not interrupt**. Queue the bug fix; when that dev finishes and is still within its TTL, give it the fix first, because it still holds the context.
- The original dev was cleaned up (expired): the bug fix follows section 5 like a normal task, with a **full handoff**: the original task description, the worktree/branch and changed files (or the diff), and the QA report.

## 7. Assigning work to QA

QA agents are reused like dev agents, with a 5-minute TTL.

When there is something to evaluate (a task just finished, or a retest after a fix):
1. Clean up expired QA agents per section 4 (30-second margin).
2. Find a QA agent that is `ready` and within its TTL (just finished an evaluation, or idle within its TTL).
3. Prefer giving a **retest to the QA agent that reviewed that task before**; then the oldest item in the queue.
4. No suitable QA agent: create one if fewer than 8 agents are `busy`, otherwise queue.
5. When a QA agent finishes and the evaluation queue still has work, give it the next item at once, before it expires.

## 8. Assignment message templates (always say clearly to the agent)

### 8.1 New task for an existing agent

```
[NEW TASK: T-13]
Previous task (T-12): <QA PASSED | QA is reviewing; any findings will be sent separately>.
T-13 is a NEW task, separate from T-12.
Goal: ...
Context you need: ...
Allowed scope: <files/modules>
Do not: change T-12's work again unless T-13 requires it (if so, give the reason in the report).
Done when: ...
Self-check before reporting: <test/lint/build commands>
Report in the section 8.4 format.
```

### 8.2 QA feedback to a dev

```
[QA FEEDBACK: T-12, round <n>] Verdict: FAIL.
Findings (verbatim from QA):
1. ... (reproduction steps / expected / actual / files)
Fix exactly these findings; do not widen the scope. Self-check, then report in the section 8.4 format.
```

### 8.3 Evaluation for an existing QA agent

```
[EVALUATE: T-13 | RETEST: T-12 round <n>]
Your previous work: <done>. This is a NEW evaluation.
Check: ... | PASS criteria: ... | (Retest: only confirm the findings from the previous round are fixed and nothing new broke in the related area.)
Report: PASS/FAIL + findings (reproduction steps, expected, actual, file, severity).
```

### 8.4 Dev report format (agents must use it)

```
Status: DONE | BLOCKED (reason)
Files changed: ...
Self-checked: <command + result>
Risks / notes for QA: ...
```

## 9. Keeping the cache when reusing (very important)

- **Never change the model, effort or tool set** of a reused agent; that loses the cache. A task that needs another model goes to another agent.
- When resuming, keep the same working directory and the same flags and configuration as at creation.
- Send only **what is new** (new task, new feedback). Never re-paste context the agent already has.
- An agent that reports a nearly full context, or that has been compacted several times, is retired after its current work (section 4); the next task goes to another agent.
- **Related tasks go to one agent (decisions 481, 550).** Tasks in the same code area (same files, modules or feature) go to one dev agent as one batch, with one Step 0, instead of one agent each: it keeps the warm cache and keeps the parts consistent. Limits: the review is always done by a different, fresh agent; split the batch when the agent's context would pass about 150K tokens or the tasks touch unrelated code; a high-risk part gets its own commit inside the batch; independent batches still run in parallel within the busy-worker limit.
- Antigravity: `-p` mode may have a wait limit. Check `--help`; for long tasks raise the timeout so the agent is not cut off mid-task.

## 10. Checklist before every assignment (self-check, not printed)

- [ ] DELEGATE mode (or the user allowed delegation for this task)?
- [ ] Time taken with `date +%s` and `elapsed` computed for every relevant agent?
- [ ] Expired agents cleaned up per section 4 (registry, worktree, local session)?
- [ ] Old agents within their TTL preferred over a new agent?
- [ ] A `waiting_qa` agent under 2/3 of its TTL kept, with no new task?
- [ ] At most 8 running agents?
- [ ] The message says clearly "new task / feedback / retest" and the state of the previous work?
- [ ] Registry updated and one line written to `.agents/log.md`?

## 11. Reporting to the user

After each round of assignments, report in 1-3 lines:
- which task went to which agent;
- **reused or new** (with the reason);
- the number of running agents out of 8;
- which agents were cleaned up, and the reason for any worktree kept.

No long explanations.

## 12. Saving the rules (FIRST when these rules are received)

Goal: the rules survive compaction and new sessions without bloating worker agents' context.

### 12.1 Single source

The whole rule text lives in `.agents/ORCHESTRATION.md` (this file), with the update date on the first line; a new version overwrites it. Never copy the full rules into CLAUDE.md, AGENTS.md, memory or any other file. CLAUDE.md and AGENTS.md hold only the two short blocks below.

### 12.2 The two blocks in BOTH `CLAUDE.md` and `AGENTS.md` at the project root

Never use `@import` to include this file; that would load it into every agent.

Block 1 (orchestrator, carries the mode line) and Block 2 (worker agents) are the `ORCHESTRATION` and `AGENT-WORKER` marker blocks in CLAUDE.md/AGENTS.md; their text there is authoritative.

### 12.3 Writing rules

- Use the `START`/`END` markers. If the markers exist, replace only the text between them; never insert a duplicate or touch the rest of the file.
- The two blocks are **identical** in CLAUDE.md and AGENTS.md; a change in one is made in the other.
- If CLAUDE.md imports AGENTS.md (an `@AGENTS.md` line), still write both, and tell the user the text is loaded twice.
- Never commit these files on your own; the user decides.

### 12.4 Report to the user after writing

- Files written or changed.
- The section 2 CLI results: which platform can set a TTL, which uses the convention, which resume and session-cleanup commands work.
- The current mode (default DELEGATE) and how to change it ("switch to SOLO" / "back to DELEGATE").
- Note: a CLAUDE.md change takes effect after `/clear`, `/compact` or a Claude Code restart; in the current session the rules apply at once.

## 13. Project bindings (decision 500 and earlier standing rules)

- **Claude workers** are CLI sessions started and resumed through `tools/agent-workflow/cli_worker.py` (`start`, `send --name`, `status`, `retire`); the registry `handle` is the worker name. Never the Agent tool (decisions 232/233).
- **Antigravity (500.1):** the orchestrator never reads `C:\Users\agy-runner\` and never edits `~/.gemini`; version checks and conversation cleanup run only through the existing runner scripts (`tools/agent-workflow/gemini-launch.ps1`, `scripts/agy-runner/*`). One `AgyRunner` job at a time; read-only jobs overlap through `tools/agent-workflow/gemini-review.ps1`.
- **Approach scout (582):** before each non-trivial implementation a read-only Gemini job turns the requirement and a code snapshot into a short approach note (order, smallest change, reuse, risks, ambitious option first); the PM filters it and attaches it to the brief as advice the implementer verifies, never a decision or evidence; `brief_lint` refuses a feature or code brief without `Approach note:` (a path or `none: <reason>`). Gemini out (583): a Haiku 5.5 CLI worker (`cli_worker.py`, never the paid API key route, whose calls count against pipeline budgets) writes the note or adds an extra non-gate review pass; gate reviews stay Sonnet. Haiku and Gemini only advise; the implementer may change anything it finds wrong. Haiku spends the Claude weekly limit: keep it short.
- **Claude transcripts (500.2, 501):** delete a worker's `<session_id>.jsonl`, its `<session_id>/` directory and its emptied project folder (never the main project folder; links never followed) with `cli_worker.py retire --name <worker> --purge-transcript` (exact canonical UUID only), as soon as the worker is no longer used (user 2026-10-31); its turn logs in `.tmp/cli-jobs` (the `cache_check.py` input) stay.
- **Files outside `.tmp` (501):** delete only after asking the user, or after a written analysis that the file is garbage (owner, purpose, no reference, not evidence); never `models/`, `.venv*/`, `.secrets/`, `runs/` evidence, ledgers or app data.
- **Platforms:** Gemini (agy) and Codex follow these rules now (reuse a conversation or thread by id inside its TTL; Codex back by decision 596).
- **Antigravity = Claude workers (581, user 2026-11-06):** every rule for calling a Claude worker binds an agy job too: read this file first; a brief with `Kind:`, R-IDs, the user's words, task file and footer, linted before launch (`gemini-launch.ps1`, or its `-LintWaive <reason>`); Step 0 for file-changing jobs; `Root cause:` and `Class sweep:` in fix briefs; explicit scope and a short report; decision 112 findings format; related work batched; reuse before new; one `.agents/log.md` line; it counts in the 8; model and effort stated; no Git writes (the PM records the work); finished conversations cleaned up. Differences: reviews, pre-mortems and digests run read-only and in parallel like Claude workers (`gemini-review.ps1`, user account, one background call per job, result in the reply; probed 3 at once beside a runner job, 2026-11-06); only jobs that write files or run commands use the single `AgyRunner` (`gemini-launch.ps1`, shell reads, file-view tool denied); workspace from `gemini-ws.ps1` (`-Sanitize`), never hand-built; one-line prompt without double quotes; no network, GPU or paid calls; implements only work that is not high-risk.
- **Codex (596, 597):** a full worker through `cli_worker.py start --backend codex` with a `codex-*` profile; facts, limits and update rules: `docs/note/R3-codex-worker-parity.md`. Codex stops at Step 0 unless the brief says plan approved, no Step 0 stop. No new Codex job until the hooks close the tool gap (exceptions so far: user-requested checks, security probes). Claude weekly use from 90%: no new Claude worker; from 95%: PM only. Never delete Codex app data (163); finished project `codex exec` sessions may be deleted by exact ID (127).
- **Limit (500.3):** at most 8 running agents (supersedes 4 CLI workers + 1 Gemini job); every test still runs through `tools/agent-workflow/test_slot.py`. 8 is a ceiling, not a target.
- **Model tiers and review routing:** `tasks/PM_POLICY.md` (Haiku easy, Sonnet medium/moderately hard, Opus hard and whenever needed (592); Fable 5.1 if and only if Opus 5.5 cannot do it (593); reviews Gemini first, Sonnet when Gemini is out; a reviewer never reviews its own work; two reviewers for high-risk work).
- **Workers never commit;** the PM commits and merges. Flow overview for developers: [docs/agent-workflow.md](../docs/agent-workflow.md).
- **PID identity and reboot:** a recorded worker PID counts as alive only with the same process creation time (`cli_worker.py status`; `send --pid-checked` after a manual check). After a reboot: CI visibility, supervisor, `status`/`send`, then relaunch Gemini jobs.
- **Push marker:** the PM push guard blocks `git push` unless `prepush_mark.py` wrote a marker for HEAD, which only a clean `prepush_lint` run does (decision 503).
- **Gemini workspace:** `tools/agent-workflow/gemini-ws.ps1` builds `.tmp/agy-work/<ws>` from a frozen commit; `-Sanitize` runs `agy_sanitize.py` over `notes/*.md` so the runner path lint passes.
- **GPU peers:** other Claude sessions share this machine's GPU: check `nvidia-smi`, post a start and a free message, never kill another session's job.
