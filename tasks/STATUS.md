# Implementation Status

Current state only (character budget: [doc_budgets.json](../tools/agent-workflow/doc_budgets.json)). One short row per active, blocked or pending item; no history. Decisions: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). Snapshot: [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). Plan: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

## Current state

- **Phase:** `INIT` (documentation and agent tooling; no pipeline code). Implementation starts only on an explicit user command.
- **Done 2026-11-10:** repository restructured; `AGENTS.md` is the single rule file (`CLAUDE.md` imports it); agent policy moved to `.agents/`; tooling bound through `.agents/project.json` and checked by `setup_project.py` (T-001 closed, T-004 obsolete); models per role for Claude, Codex and Gemini with subscription quota checks; focus and drift rules. Tool suite (Linux container, 2026-11-10): 3,017 passed, 82 skipped (no PowerShell in the container, no runtime package), 10 failed; the same 10 failed before the refactor (baseline 2,914 passed, 14 failed, 1 error) and look environment-specific (Windows path semantics, PID timing, symlinks as root): not investigated.
- **Done 2026-11-10 (later):** the user's answers recorded as decisions 31 to 47 and applied: scale-agnostic design, two input modes, three-column mapping CSV, Parquet or Arrow manifest with a separate apply script, automatic agent review, ground truth from the user's `dataset/` subset, generic GPU rules (VRAM baseline before and after, one or many GPUs, parallel), Parquet or Arrow everywhere, resumable stages, no brute force and no hand-written rules. The agy runner scripts are in `scripts/agy-runner/`.
- **Not run:** no live Claude, Codex or agy worker was started in this layout; the hooks were rendered but not exercised in an interactive session; Codex and agy are not installed in the container that did the refactor.
- **Done 2026-11-10 (spec pass):** [contracts](../contracts/README.md) is now the single data spec (occurrence vs content id, tables, outcome/flag/reason enums, `remove` computed only at export, manifest); [docs/execution.md](../docs/execution.md) defines run modes, shards, stage hash, resume, agent-review hand-off and the apply script; profiles rewritten (named VLM backends bound per role, export/apply/review blocks, no pending-user sentinels); decisions 61 to 74 recorded; finished agents are cleaned up (worktree, junk files, chat history).
- **In progress 2026-11-11 (user away, decision 78):** T-002 (`tools/env_report.py`, review round 1 fixed, delta retest running); T-KW (multi-keyword specs, decisions 79 and 81, reviewed and committed locally); T-003 documentation part (Step 0 approved, being written); T-CI (workflow by manual dispatch on `ubuntu-latest` and `windows-latest`, host tool for the visibility toggle, being built; no `.github/` pushed, no Actions run yet, repository private).
- **Allowed while the user is away:** smoke tests on the dev GPU with the VRAM check before and after (decision 85); model downloads into the project (decision 82). **Not allowed yet:** pipeline code (the exact implementation command has not been sent), paid cloud calls, apply `--execute`.
- **Dev machine baseline (Windows, 2026-11-11):** `tools/agent-workflow/tests` 3103 passed, 4 skipped, 2 failed (`test_pm_invariants.py::test_read_of_the_result_silences_it_until_it_changes`, `test_setup_project.py::test_apply_binds_a_copy_and_is_idempotent`); to fix after the first CI run (decision 77), with `ruff.toml` extending a missing root `pyproject.toml` and `gemini-review.ps1` not creating its results folder.
- **Agent tooling on this machine:** hooks live (`.venv` created); Codex host setup present (quota 94 % of the week used until 2026-11-14); Antigravity read-only jobs work and the `agy-runner` account and `AgyRunner` task exist; the write guard blocks deleting finished Antigravity conversations outside the project root (conflict with decision 73, asked).
- **Ground truth supplied 2026-11-11 (decision 80):** `dataset/real_dataset/`, Git-ignored: 43 concept folders, 936 images (jpg, webp, png), every folder has `info.txt`, 9 folders have several keywords on line 1, 4 folders hold 438 `*.ideogram.json` side files.
- **Known gap:** no known-content hash list exists, so the pipeline has no CSAM hash screening (R-009); reports must say so.

## PM defaults in force, awaiting the user's explicit confirmation

None. The user answered every open proposal on 2026-11-10 (decisions 48 to 60).

## Not questions for the user

Settled by experiments or by the implementing task, never asked: every profile value marked `fit_from_gt`, `fit_from_bench`, `fit_from_pilot`, `pin_required` or `design_required`; the main embedding model, IQA model, prompt form (A to D or Yes/No), thumbnail size, FP8 or BF16, contact-sheet layout, batch sizes. Machine facts (CPU cores, RAM, GPUs, VRAM, Python, pip mode) are measured by T-002. Deployment values (`deploy_required`) are filled in the deployment overlay.

## Questions waiting for the user

Asked in chat 2026-11-11:

1. The exact implementation command and its task list (T-003 code part, T-005 to T-013c, T-013a; T-014 pilot on the dev GPU).
2. A size limit for model downloads on the dev machine; gated models are skipped and reported.
3. Paid cloud calls while the user is away: none unless a number of calls and a provider are given (decision 55).
4. A path to a larger sample of real crawled data for the pilot, if any besides `dataset/real_dataset/`.
5. Whether the write guard may allow deleting finished Antigravity conversations by exact ID (decision 73).

PM proposals pending the user's review: the dev/test split by groups of folders that share a keyword (T-003); when two spellings differ only in case, the manifest uses the most frequent spelling (decision 83).
