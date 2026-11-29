# Agent Task and Configuration Audit Template

## Brief header

- **Goal:** one result, finished in one run; a redo loop is the failure.
- **Done check:** a runnable command or checkable item (a passing test, a rendered file, a size, hash or command output), never vague; the worker stops when it passes.
- **Scope:** the files the task may change; one owner per file.
- **Out of scope:** what the worker must not do (side refactors, audits, other stages, optional checks); found issues go under `Noticed, not done`.
- **Output:** the report format and a size cap (for example "report under 15 lines; details in the task file").
- **Step budget:** about how many tool calls the task should take; past it, stop and report (split larger work into phases).
- **Run limit:** time, plus what is not allowed (GPU, network, paid calls).
- **Trivial:** `yes` only for a wording or configuration-value edit; it skips Step 0.

## Step 0 (before any edit)

Unless the header says `Trivial: yes`, write into the task file first:

1. **Unknowns and failure modes:** how this could fail (tools, data, formats, edge cases, rule conflicts, hooks or CI reading the files).
2. **Questions:** at most 5, ranked by impact, each with a proposed answer.
3. **Plan:** what exists, what is missing, the steps, and finish checks mapped to the done check.

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: `.agents/policy/PM_POLICY.md` section 4; a code path, not a link, so the text stays valid when copied into `tasks/active/`). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

After approval, build one step at a time inside scope, with a two-line summary per step under `## Steps` in the task file. Deliver the output, the plan, the check results and `not_run` (what was not done, with the reason).

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:**
- **Responsible role:**
- **Task difficulty and assigned model:** (host, model and `.claude/agents/*.md` definition on Claude Code)
- **Reasoning effort and reason:**
- **Preloaded skills:**
- **Current status:**
- **What was already done:**
- **Expected output:** (goal, done check and scope: brief header)
- **Constraints and security cautions:**
- **What must not be repeated:**
- **Ignored evidence paths:** (required for review and audit briefs) local, Git-ignored files the verdict depends on, such as `configs/**/*.local.yaml`, `runs/` reports and `.tmp/` evidence; write `None` with a reason.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

None, docs only; no runtime behavior or configuration changes.

## Completion report

- **Work completed:** Refreshed `docs/run-guide.md` for R-006, R-011, R-013, R-029, R-031, R-034 and R-040.
- **Result and evidence:** Checkout b09f3873; project Python imports this worktree. Help exited 0 for curation modes score, fit, tree, route, decide, timings, review-export/run/import; profile, embedding_eval, fit collect-artifact/external/combine, ground_truth import-voc/build/review-truth, apply run/undo and run_approval_gate.py. Diff check clean. Guide 40,206 characters; no guide-specific budget and checker absent. All 31 relative link occurrences (24 unique) resolve. An inline Python link check was rejected by the shell hook; independent read-only path checks succeeded.
- **Important changes and reasons:** Fit example now uses a smoke profile; added tree command and text-only role requirements; documented keyword cut and corrected cancellation and apply undo dry-run behavior.
- **Problems, risks and remaining work:** not_run: paid calls, GPU, apply execution, tests and mutants (docs-only scope). No Git writes. Scoped Git status: guide modified, task file untracked. A pre-existing deleted secrets README was reported by Git; it was not inspected or changed.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| CLI syntax | CLI help, checkout b09f3873 | raw | Modes and flags checked as listed above | source-verified |
| Tree, keyword cut and interruption | S7 and S8 stage docs, execution.md, example profile, decisions index 617 | raw | Text-only role, unconfirmed cut, current interruption behavior | documented |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| None; docs only | N/A | N/A | N/A | N/A; no runtime changes | N/A |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:** REVIEWING.
- **What was already done:** Guide refresh and checks.
- **What the next agent must do:** Review the scoped diff and integrate via the PM workflow.
- **What must not be repeated:** No paid calls, GPU jobs or apply execution were authorized.

## Step 0

- Unknowns and failure modes: stale flags, profile keys, broken links, missing interpreter or budget tooling; no live runs are authorized.
- Questions: None blocking; use the checked-out CLI and profiles as authority.
- Plan: (1) compare guide and relevant changes; (2) verify command help and profile keys, update guide; (3) check links and budget and record evidence.
- Finish line: R-006, R-011, R-013, R-029, R-031, R-034 and R-040 guide accurate to checkout, requested tree and keyword status included, checks documented.
- Configuration impact: none, docs only.

## Steps

- Step 0: plan recorded; docs-only lite lane permits continuation.
- Next: inspect guide, changes and available interpreter.
- Step 1: commit subjects show T-023 text-only keys, T-KWHOLD, VLM fit and GPU lifecycle updates; relevant docs, profiles and CLI help checked.
- Step 2: guide refreshed; links and character count checked. Next: PM review.

## Worker completion

- **Changes:** Updated the run guide for tree mode, keyword confirmation, current interruption behavior and apply undo.
- **Checks:** CLI help, 31 relative links, character count and scoped Git diff check completed; results are in the completion report.
- **Cleanup:** No scratch files or services were created; no Git writes.
- **Remaining:** PM review and integration; paid calls, GPU jobs, apply execution and tests were not run under this docs-only brief.

