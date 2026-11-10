# Agent organization: research and rebinding

Purpose: explain how agents are organised in this repository, what the research says about making them follow rules, where the copied sibling-project tools and policies still need rebinding, and how to work in `tools/agent-workflow`. Short overview: [agent-workflow.md](agent-workflow.md). Sources are in [docs/note/](note/README.md) (N060 to N079); two Haiku 5.5 research agents produced the findings on 2026-11-09 (decision 6), and the PM did not re-read their pages except where stated.

## 1. How the setup works

| Part | Role | Where |
| --- | --- | --- |
| Rules every agent loads | Language, Step 0, research gate, configuration audit, storage, testing, GPU rules, project requirements | [CLAUDE.md](../CLAUDE.md) and the identical [AGENTS.md](../AGENTS.md) |
| Orchestrator (PM) | Delegates, reuses warm agents, keeps the registry, reads every report | `.agents/ORCHESTRATION.md`, [PM_POLICY](../tasks/PM_POLICY.md), [PM_WORKFLOW_RULES](../tasks/PM_WORKFLOW_RULES.md) |
| Worker, reviewer, scout | Do one task each; no Git writes; Step 0 before changes | brief + [footer](../tasks/AGENT_BRIEF_FOOTER.md) + [template](../tasks/AGENT_TASK_TEMPLATE.md) |
| Skills | Handoff report, configuration audit, GPU live run | `.agents/skills/` |
| State | Current work, snapshot, plan, decisions, lessons | [tasks/](../tasks/STATUS.md) |
| Evidence | One note per external claim | [docs/note/](note/README.md) |
| Tooling | Launcher for persistent Claude CLI workers, guard hooks, measurements | [tools/agent-workflow/](../tools/agent-workflow/README.md) |

Compliance chain: the user's opening prompt ([user-prompts](user-prompts/README.md)) tells the orchestrator which files to read and how to ask; every brief starts with the template header and ends with the verbatim footer (`brief_lint.py` checks it); a worker writes Step 0 and stops; the PM reads the plan; the worker reports with the handoff-report format; reviewers are a different agent.

## 2. Research findings and what they imply here

| Finding | Source | Implication for this repository |
| --- | --- | --- |
| CLAUDE.md is "context, not enforced configuration"; rules that must hold need a hook; prose lines that are still missed belong in a hook | [N060](note/N060-claude-code-memory.md), [N066](note/N066-claude-code-best-practices.md) | Enforce the few hard rules by tool: identical CLAUDE.md and AGENTS.md (T-004), `fit_from_gt` refusal (T-005), brief lint (exists) |
| Claude Code reads AGENTS.md only when no CLAUDE.md exists above the working directory; Codex concatenates root to leaf and drops content past 32 KiB; Gemini CLI defaults to GEMINI.md | [N060](note/N060-claude-code-memory.md), [N068](note/N068-codex-agents-md.md), [N067](note/N067-agents-md.md) | Keep both files identical; this file is about 26K characters, under 32 KiB |
| Target under 200 lines per CLAUDE.md; longer files reduce adherence; imports do not cut cost | [N060](note/N060-claude-code-memory.md) | CLAUDE.md has 150 lines but very long ones; detail already lives in linked files; do not add rules without a recorded failure |
| Subagents start with a fresh context and see nothing of the parent; Explore and Plan subagents load no CLAUDE.md; a per-call `model` overrides a pinned frontmatter model | [N061](note/N061-claude-code-sub-agents.md) | Put the needed rules in every brief; the sibling policy uses `claude -p` workers through `cli_worker.py` instead of the Agent tool |
| Exit code 2 blocks only on PreToolUse, UserPromptSubmit, Stop and a few others, not PostToolUse; `@file` mentions skip PreToolUse; an invalid hook is skipped with a warning | [N062](note/N062-claude-code-hooks.md), [N063](note/N063-claude-code-settings-permissions.md) | Test every hook with a deliberate violation (a hook that never fires looks like a pass); deny `.secrets` with a Read rule |
| `claude -p` loads CLAUDE.md, settings and hooks; `--bare` skips them; settings.json errors skip the file silently in `-p` | [N064](note/N064-claude-code-headless.md), [N063](note/N063-claude-code-settings-permissions.md) | Run `claude doctor` after editing settings; never start workers with `--bare` |
| Multi-agent systems use about 15 times the tokens of chat and are a poor fit for tightly coupled coding; briefs need objective, output format, sources, boundaries | [N071](note/N071-anthropic-multi-agent-research.md), [N070](note/N070-anthropic-building-effective-agents.md) | Keep the sibling rule: PM does small work itself, delegates only for real parallelism, one agent per related batch |
| Long-running work needs a progress file, a feature list the agent may only mark, and one feature at a time | [N072](note/N072-anthropic-long-running-harness.md) | [STATUS](../tasks/STATUS.md) and the plan table play this role; workers never edit PM-owned files (footer rule 2) |
| Models cannot reliably self-correct without external feedback and favour their own output | [N074](note/N074-self-correction-limits.md), [N075](note/N075-self-preference.md) | A reviewer is always a different, fresh agent and must reproduce findings; keep the sibling single-pass review rule |
| Fabricated references and plausible-but-wrong results are a main failure; verify against the source | [N079](note/N079-agent-provenance-failures.md) | R-008 and the note classes; the first research round already contained three wrong numbers ([N080](note/N080-research-report-audit.md)) |
| Spec-driven workflows have no measured benefit in the sources found | [N076](note/N076-spec-kit.md) | Keep the Step 0 plan gate, but track review rejections to see whether it helps |
| Instruction-following degrades with many simultaneous instructions (synthetic test); information in the middle of long input is used worse | [N077](note/N077-ifscale.md), [N078](note/N078-lost-in-the-middle.md) | Evidence is thin for about ten rules; the response is to start with few rules and add one only with a failure on record |

Pitfalls to remember (all from N060 to N066): an Edit or Write hook does not stop shell writes; a Bash allow rule is text matching, not a boundary; project `allow` rules wait for workspace trust on a fresh clone; a `CLAUDE.local.md` in the working directory or above stops AGENTS.md being read; unknown subagent frontmatter keys are ignored silently, so smoke-test each definition; `--allowedTools "Bash(git diff*)"` without a space also matches `git diff-index`; `--tools` restricts which tools exist while `--allowedTools` only pre-approves.

## 3. Working in `tools/agent-workflow`

Nothing here was run in this layout (`not_run`). The tools derive the project root from their own location, keep state under `<root>/.tmp/`, and must be run from the canonical checkout (a worktree copy uses its own `.tmp`). Full tool table: [tools README](../tools/agent-workflow/README.md); Claude CLI subagent guide: [CLAUDE_CLI_SUBAGENTS.md](../tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md); Codex: [CODEX_JOBS.md](../tools/agent-workflow/CODEX_JOBS.md).

First-time setup (after T-001):

1. Create `.venv` and confirm the interpreter; the hooks run as `python -B -I <script>` with stdlib only.
2. Copy `tools/agent-workflow/settings.example.json` to `.claude/settings.local.json` (Git-ignored), fill `<PROJECT_ROOT>` and `<VENV_PYTHON>`, then run `claude doctor`.
3. Start a worker: `python -B tools/agent-workflow/cli_worker.py start --name w1 --profile dev-small --model sonnet --effort high --cwd <worktree> --message-file <brief> --label "T-00x"`; continue with `send --name w1 --message-file <msg>`; list with `status`; end with `retire --name w1`.
4. Run tests only through `python -B tools/agent-workflow/test_slot.py -- <interpreter> -m pytest ...` (footer rule 10).
5. Lint a brief before sending: `python -B -I tools/agent-workflow/brief_lint.py --require-footer --brief <brief.md>`.
6. Prove each hook fires with a deliberate violation, then check `.tmp/pm-state/` logs.

Brief rules in short: first lines are `Kind:` (feature, code, review, docs, scout, run, trivial), `R-IDs:` for features, `Task file:`, `Approach note:` for code kinds; the body follows the [template](../tasks/AGENT_TASK_TEMPLATE.md); the footer is appended verbatim. Examples: [T-001](../tasks/T-001-rebinding.md), [T-002](../tasks/T-002-environment-report.md).

## Rebinding inventory

Generated by scanning `tasks/` (policy files), `.agents/` and `tools/` on 2026-11-09 (the files written for this repository are excluded). Task T-001 decides for each row: keep, rebind, remove or ask the user.

| Binding | Extent | Largest files | What to do |
| --- | --- | --- | --- |
| Package name `image_correction` | 6 files, 9 matches | `.agents/skills/gpu-live-run/SKILL.md` (3), `tools/agent-workflow/run_approval_gate.py` (2), `tasks/AGENT_BRIEF_FOOTER.md` (1), `tasks/PLATFORM_GPU_RULES.md` (1), `.agents/skills/config-audit/SKILL.md` (1), `tools/agent-workflow/tests/test_tool_guard.py` (1) | Rename or remove; the footer rule 1 asserts this import origin, so every worker would fail it |
| Old repository name | 5 files, 10 matches | `tools/agent-workflow/tests/test_agy_sanitize.py` (4), `tasks/AGENT_BRIEF_FOOTER.md` (2), `tools/agent-workflow/README.md` (2), `tools/agent-workflow/agy_sanitize.py` (1), `tools/agent-workflow/tests/test_audit_extract.py` (1) | Replace with this repository's name or a relative path |
| Absolute path `D:/Project_github` | 4 files, 7 matches | `tasks/AGENT_BRIEF_FOOTER.md` (2), `tools/agent-workflow/README.md` (2), `tools/agent-workflow/tests/test_agy_sanitize.py` (2), `tools/agent-workflow/tests/test_agy_lib.py` (1) | Replace; footer rule 10 builds the test-slot command from it |
| Old batch branch `r3-batch` | 3 files, 3 matches | `tasks/USER_STANDING_RULES.md` (1), `tools/agent-workflow/audit_brief.md` (1), `tools/agent-workflow/memory_hooks.json` (1) | Remove or replace with this repository's branch policy |
| Old release id `R-261` | 3 files, 14 matches | `tools/agent-workflow/tests/test_brief_lint.py` (11), `tools/agent-workflow/README.md` (2), `tasks/USER_STANDING_RULES.md` (1) | Remove; it names the sibling project's GPU gate |
| Old model stack (Qwen3.5, FLUX, SAM, L40S, Vast) | 2 files, 6 matches | `tasks/USER_STANDING_RULES.md` (4), `.agents/skills/gpu-live-run/SKILL.md` (2) | Review: these are the sibling project's runs and budgets |
| Gemini and `agy` runner | 28 files, 230 matches | `tasks/PM_POLICY.md` (43), `.agents/ORCHESTRATION.md` (27), `tools/agent-workflow/tests/test_agy_lib.py` (22), `tools/agent-workflow/tests/test_agy_sanitize.py` (21), `tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md` (15), `tools/agent-workflow/README.md` (13) and 22 more files | Windows-only runner and its rules; keep only if you use Gemini (decision 10) |
| Codex backend | 19 files, 680 matches | `tools/agent-workflow/tests/test_cli_worker_codex.py` (173), `tools/agent-workflow/cli_worker.py` (112), `tools/agent-workflow/codex_backend.py` (112), `tools/agent-workflow/README.md` (74), `tools/agent-workflow/tests/test_codex_hooks.py` (49), `.agents/ORCHESTRATION.md` (30) and 13 more files | Keep only if you use Codex workers |
| Sibling decision numbers | 42 files, 149 matches | `tasks/USER_STANDING_RULES.md` (16), `tools/agent-workflow/tests/test_question_guard.py` (16), `tools/agent-workflow/README.md` (15), `tools/agent-workflow/cli_worker.py` (13), `tasks/PM_POLICY.md` (11), `tasks/PM_WORKFLOW_RULES.md` (10) and 36 more files | Provenance of rules; their stories are not in this repository (not copied) |

Additional bindings not captured by search: footer rule 1 sets `PYTHONPATH` to a worktree `src` that does not exist yet; `run_approval_gate.py` needs `.venv` and `src`; the standing rules S04 to S12 describe the sibling project's runs and budgets; `tools/agent-workflow/doc_budgets.json` lists the documents it checks (`docs/agent-workflow.md` has a 6,000 character budget); the tools expect `.claude/settings.local.json` and `.tmp/pm-state/`, none of which exist yet; `ORCHESTRATION.md` section 13 describes Windows runners (`C:\Users\agy-runner\`, `scripts/agy-runner/*`) that are not in this repository.

Dead links: the copied files link to 14 sibling-project files that were not copied (`tasks/archive/PM_POLICY-*.md`, `tasks/archive/agent-workflow/*`, `tasks/R3_MEM_TASK.md`, `docs/note/R3-agy-failures-20261022.md`, `docs/note/R3-fable-workflow-review.md`, `docs/note/N053-agy-runner-restricted-account.md`) in `tasks/PM_POLICY.md`, `tasks/PM_WORKFLOW_RULES.md`, `tools/agent-workflow/README.md` and `CODEX_JOBS.md`. They are provenance only; T-001 decides whether to drop them. Note id `N053` in `PM_POLICY.md` names a sibling note, not [N053](note/N053-ai-generation-metadata.md) here.
