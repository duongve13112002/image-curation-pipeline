# Implementation Status

Current state only (character budget: [doc_budgets.json](../tools/agent-workflow/doc_budgets.json)). One short row per active, blocked or pending item; no history. Decisions: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). Snapshot: [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). Plan: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

## Current state

- **Phase:** `INIT` (documentation and agent tooling; no pipeline code). Implementation starts only on an explicit user command.
- **Done 2026-11-10:** repository restructured; `AGENTS.md` is the single rule file (`CLAUDE.md` imports it); agent policy moved to `.agents/`; tooling bound through `.agents/project.json` and checked by `setup_project.py` (T-001 closed, T-004 obsolete); models per role for Claude, Codex and Gemini with subscription quota checks; focus and drift rules. Tool suite (Linux container, 2026-11-10): 3,017 passed, 82 skipped (no PowerShell in the container, no runtime package), 10 failed; the same 10 failed before the refactor (baseline 2,914 passed, 14 failed, 1 error) and look environment-specific (Windows path semantics, PID timing, symlinks as root): not investigated.
- **Done 2026-11-10 (later):** the user's answers recorded as decisions 31 to 47 and applied: scale-agnostic design, two input modes, three-column mapping CSV, Parquet or Arrow manifest with a separate apply script, automatic agent review, ground truth from the user's `dataset/` subset, generic GPU rules (VRAM baseline before and after, one or many GPUs, parallel), Parquet or Arrow everywhere, resumable stages, no brute force and no hand-written rules. The agy runner scripts are in `scripts/agy-runner/`.
- **Not run:** no live Claude, Codex or agy worker was started in this layout; the hooks were rendered but not exercised in an interactive session; Codex and agy are not installed in the container that did the refactor.
- **Done 2026-11-10 (spec pass):** [contracts](../contracts/README.md) is now the single data spec (occurrence vs content id, tables, outcome/flag/reason enums, `remove` computed only at export, manifest); [docs/execution.md](../docs/execution.md) defines run modes, shards, stage hash, resume, agent-review hand-off and the apply script; profiles rewritten (named VLM backends bound per role, export/apply/review blocks, no pending-user sentinels); decisions 61 to 74 recorded; finished agents are cleaned up (worktree, junk files, chat history).
- **Next:** T-002 (a read-only environment script, run by the agent on the dev machine and by the user on the server; starts when the user approves its Step 0); T-003 (ground-truth scenarios) once `dataset/` is supplied.
- **T-CI (GitHub Actions, decisions 75-77): not started.** No `.github/` exists. The toggle runs from the dev machine with the user's `gh` login (public, push, watch the run, private in a `finally` step) confirmed by the user (decision 80).
- **Ground truth supplied 2026-11-11 (decision 80):** `dataset/real_dataset/`, Git-ignored: 43 concept folders, 936 images (jpg, webp, png), every folder has `info.txt`, 9 folders have several keywords on line 1, 4 folders hold 438 `*.ideogram.json` side files. T-003 waits for its Step 0 approval.
- **Known gap:** no known-content hash list exists, so the pipeline has no CSAM hash screening (R-009); reports must say so.

## PM defaults in force, awaiting the user's explicit confirmation

None. The user answered every open proposal on 2026-11-10 (decisions 48 to 60).

## Not questions for the user

Settled by experiments or by the implementing task, never asked: every profile value marked `fit_from_gt`, `fit_from_bench`, `fit_from_pilot`, `pin_required` or `design_required`; the main embedding model, IQA model, prompt form (A to D or Yes/No), thumbnail size, FP8 or BF16, contact-sheet layout, batch sizes. Machine facts (CPU cores, RAM, GPUs, VRAM, Python, pip mode) are measured by T-002. Deployment values (`deploy_required`) are filled in the deployment overlay.

## Questions waiting for the user

1. Multi-keyword concepts (decision 79, not applied yet): how keywords map to tags and to verification, asked in chat 2026-11-11.
2. Before any paid cloud call (VLM or teacher), the PM asks for the number of calls allowed and the API key file in `.secrets/` (decision 55).
