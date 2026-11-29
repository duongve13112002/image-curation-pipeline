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

None, docs only; no runtime configuration, schema, profile or literal changes.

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

- Unknowns: decision scope, production prerequisites, pointer and manifest availability, document budget and links.
- Questions: none pending; check the cited records before deciding wording.
- Plan: inspect cited evidence; correct the guide; inspect pointer and manifests; verify links and budget.
- Finish line: all three gaps addressed, evidence recorded, checks reported; docs-only scope preserved.

## Steps

- Step 0: recorded risks and plan; continuing under decision 329.
- Next: inspect the cited sources and live read-only manifest evidence.

- Step 1: checked decisions 357, 462, 548, 613 and 617, the proposal gaps and the run record; corrected accepted status and added the Gate 3 checklist.
- Step 2: read the pointer and both Parquet footers with the project venv and pyarrow; checked links and document budget.

## Evidence and scoped completion

- Requirements: R-001, R-004, R-029, R-040. Source: decision rows in `tasks/DECISIONS_INDEX.md`, `evidence/final-config/proposal.md`, `tasks/active/T-PLANAUDIT-1129.md`, `tasks/active/T-VLMLOCAL.md:150`; all read raw at e54ab3fa. These are project records (documented).
- Pointer `D:/Project_github/image-curation-pipeline/data/t-vlmlocal-haiku/work/exports/latest.json` content:

```json
{"attempt_id": "09efe1e945a54d50b6ce1fbb28b3cbf1", "files": {"exports/vl-hk-route-1/folder_src/manifest.parquet": {"sha256": "ca5379bf5f6a6275336ceb782a5ec01e04654a55a7a1bfbacd9e4e73f86a53f7", "size": 107655}, "exports/vl-hk-route-1/free_src/manifest.parquet": {"sha256": "af788797ada5f99fbc7c766a77a3f986135d497f55b605c4269db565b6a00d10", "size": 3610}, "exports/vl-hk-route-1/report.json": {"sha256": "c1fca1cd951a8a903251e953196076ab10eacb645d40667026194fef7e015f1a", "size": 9482}}, "format": "parquet", "input_digest": "sha256:31ac7c56c9275a27bae597930a0aa3ec77f02f4210d20aaffc18ea768725ff09", "layout": "exports_latest.v1", "manifests": {"folder_src": "exports/vl-hk-route-1/folder_src/manifest.parquet", "free_src": "exports/vl-hk-route-1/free_src/manifest.parquet"}, "report": "exports/vl-hk-route-1/report.json", "run_id": "vl-hk-route-1", "shard": "all", "stage": "export", "stage_hash": "sha256:bb69c8d39f4bc54960a7030039e8c65ec70a89427c16eed31ac026d74148f606"}
```

- `D:/Project_github/image-curation-pipeline/data/t-vlmlocal-haiku/work/exports/vl-hk-route-1/folder_src/manifest.parquet`: 1126 rows; `relative_path`, `remove`, `tags` all present.
- `D:/Project_github/image-curation-pipeline/data/t-vlmlocal-haiku/work/exports/vl-hk-route-1/free_src/manifest.parquet`: 1 row; all three columns present. Total 1127, difference from recorded 1127: 0.
- Guide already names `data_root/exports/latest.json` and its manifest in the outputs table; no smoke root added.
- Validation: project Python `-B .tmp/t-runguide3/manifest_read.py` exited 0; first attempt failed because the script name `inspect.py` shadowed Python's standard module, corrected by renaming. `git diff --check -- docs/run-guide.md` exited 0. Added/touched link paths and anchors checked against existing files and headings.
- `doc_budgets.py` absent; `tools/agent-workflow/doc_budgets.json` lists no budget for either changed file.
- Configuration audit: not applicable, docs only; no operational values, runtime literals, schema or profiles changed; override/refusal tests not applicable.
- not_run: test suites and mutations (docs only); GPU, paid calls, server run, apply execution (not authorized). No source, configuration or test changes.
- Current status: REVIEWING. Already done: guide and evidence checks. Next agent: review and integrate. Do not repeat paid calls or run apply.
- Limits: source proposal still carries historical pending-review labels; guide explicitly identifies them as superseded by decision 357.

## Worker completion

- **Changes:** Updated the accepted configuration wording and Gate 3 checklist in `docs/run-guide.md`; recorded pointer evidence in this task file.
- **Checks:** Both manifest schemas and 1127 total rows verified; touched links resolved; `git diff --check` passed; neither changed file has a configured document budget.
- **Cleanup:** Removed the scratch script and its empty directory; no processes were left running.
- **Remaining:** PM review and integration; production fit, server run and the user's separate apply decision remain outside this docs task.

