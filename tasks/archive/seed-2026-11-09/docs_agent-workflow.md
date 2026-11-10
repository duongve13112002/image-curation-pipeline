# Agent workflow (overview)

Short guide for new agents and developers. Rules: [CLAUDE.md](../CLAUDE.md). Research and rebinding inventory: [agent-organization-research.md](agent-organization-research.md). Tool table: [tools/agent-workflow/README.md](../tools/agent-workflow/README.md).

## Roles

- **PM / orchestrator:** the agent you chat with (mode DELEGATE by default; only the user changes it). Plans, writes briefs, delegates, reads every report, updates `tasks/STATUS.md`, commits.
- **Worker (dev, QA, reviewer, scout):** one task per brief; works only inside the brief's scope; never commits; stops after Step 0 until the plan is approved (read-only roles continue).
- **Research agents:** Haiku 5.5 (decision 6). Their reports are leads; verify numbers against the primary source before they enter `docs/note/`.

## Start of a session

Read CLAUDE.md, `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/PM_POLICY.md`, `tasks/PM_WORKFLOW_RULES.md` and `.agents/ORCHESTRATION.md`; do the CLI checks of ORCHESTRATION section 2 with real commands. The user's Vietnamese opening prompts do this: [user-prompts](user-prompts/README.md).

## Life of a task

1. The PM writes a brief: header, research questions, configuration impact, footer ([template](../tasks/AGENT_TASK_TEMPLATE.md), [footer](../tasks/AGENT_BRIEF_FOOTER.md)); `brief_lint.py` checks it.
2. The worker writes Step 0 (unknowns, at most 5 ranked questions, a plan with a checkable finish line) and stops; the PM answers.
3. The worker builds step by step, then reports: work completed, evidence with `not_run`, research evidence table, configuration audit, handoff ([skill](../.agents/skills/handoff-report/SKILL.md)).
4. A different, fresh agent reviews once; the PM deduplicates findings; the worker fixes the full list in one round (three counted fix rounds at most, then one question to the user).
5. The PM integrates, updates docs once, records decisions in `tasks/DECISIONS_INDEX.md` and `STATUS.md`.

## When the user is away

Never block on a question: take the conservative reversible choice, log it in `tasks/STATUS.md` as "PM decision pending user review", ask in chat and continue with independent work.

## Tools

Workers run as `claude -p` sessions through `tools/agent-workflow/cli_worker.py` (`start`, `send`, `status`, `retire`), with guard hooks and a test-slot limiter. None of it was run in this repository yet and its files still name the sibling project; do T-001 first. Commands and setup: [agent-organization-research.md section 3](agent-organization-research.md#3-working-in-toolsagent-workflow).

## Hard rules

Never: start implementation without an explicit user command; invent numbers or APIs; touch `.secrets/`; run Git writes as a worker; edit PM-owned files (`STATUS`, `PROJECT_CONTEXT`, `IMPLEMENTATION_PLAN`, `DECISIONS_INDEX`) unless the brief names the file and the edit.
