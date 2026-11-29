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

None, docs only; no runtime settings or behavior change.

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**


## Step 0

- Unknowns: run populations and stages differ; missing values must not be inferred; ignored run records and links may be unavailable.
- Questions: none; explicitly mark missing evidence.
- Plan: read records chronologically; construct cited results and limitations; verify links, budget and scope. Finish when all three files and checks are complete.

## Steps

- Step 1: Started evidence collection and checked the documentation budget.
- Next: read the requested records and extract source lines.
- Step 2: Summarized historical runs, quality, resume evidence and limitations with source links.
- Next: verify citations, links, scope and budget; record the handoff.
- Step 3: Checked relative paths in the page and handoff; no missing paths. Page is 65 lines; doc budgets contain no entry for it.
- Result: documentation only; no execution, paid calls, GPU or apply execution.

### Final completion report

- **Work completed:** `docs/e2e-results.md`, one link in `tasks/HANDOFF.md`, and this task record. R-001, R-029, R-031, R-040; decisions 548, 574, 599, 617, 618.
- **Result and evidence:** PowerShell `Test-Path -LiteralPath` checked relative links in both documents, no missing paths; `(Get-Content docs/e2e-results.md).Count` returned 65. `doc_budgets.json` has no budget for this page. Source records and audit cited in the page.
- **Important changes and reasons:** Missing run metadata is marked unrecorded; audit verdicts and the two conflicting key definitions are distinguished.
- **Problems, risks and remaining work:** Historical Git-ignored artifacts may have been removed. Git diff stat encountered a permission-denied warning on the pre-existing missing `.secrets/README.md`; no secret was opened. Scope status: handoff modified, page and task untracked.
- **Research evidence:** Project-owned run records only; no external API, algorithm or new claim. Source-verified historical reports are linked in the page.
- **Configuration audit:** Not applicable: docs only; no operational values, runtime literals, schema, profiles or behavior changed. Override and refusal tests not applicable.
- **not_run:** Tests, lint, format, mutation, GPU, paid calls and apply execution: docs-only scope. No Git write.

### Final handoff

- **Current status:** REVIEWING.
- **What was already done:** Results page and handoff link written; relative targets checked.
- **What the next agent must do:** Review citations and accept the documentation.
- **What must not be repeated:** Do not repeat live or paid runs to fill gaps in historical records.

## Worker completion

- **Changes:** Added `docs/e2e-results.md`, linked it from `tasks/HANDOFF.md`, and recorded the task here.
- **Checks:** Relative link targets resolved; page length was 65 lines; no document-specific budget applies.
- **Cleanup:** No scratch files or processes were created by this task.
- **Remaining:** Review the documentation and citations; historical missing counts remain marked as unrecorded.

