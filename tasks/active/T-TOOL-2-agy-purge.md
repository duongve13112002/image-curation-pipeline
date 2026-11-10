[NEW TASK: T-TOOL-2] Delete the chat history of finished Antigravity jobs by exact ID (decision 91), without loosening the shell guard.

Kind: feature
R-IDs: R-040
Task file: tasks/active/T-TOOL-2-agy-purge.md
Approach note: .tmp/T-D91/premortem.md
Test sets: not applicable: PM tooling under `tools/agent-workflow`; no pipeline class suite is touched; the tool's own refusal and deletion tests are written by this task

## Brief header

- **Goal:** the orchestrator can delete the stored conversation of a finished Antigravity job it started, by exact conversation ID, with one project Python tool; nothing else outside the project root becomes deletable and the shell guard is unchanged.
- **Done check:** the refusal tests listed below pass; the deletion test passes on a fake store built by the test; a shell delete outside the project root is still refused by `tool_guard` (existing test still green, one new test names an Antigravity store path); the task file has the Configuration impact and the row-by-row Configuration audit; `ruff check` and `ruff format --check` with `tools/agent-workflow/ruff.toml` pass.
- **Scope:** `tools/agent-workflow/` (one new module and its tests, `gemini-review.ps1` and `gemini-launch.ps1` only to record the job, README, `guard_config.py` or the project binding only if a configured value needs a home), `.agents/ORCHESTRATION.md` section 4 step 3 and section 13 (the Antigravity lines only), your task file.
- **Out of scope:** any change to the decision logic of `tool_guard.py`, `shell_targets.py` or any other hook (if you find you need one, stop and report); the Claude and Codex purge code (it already works by exact ID); running the tool against the real store (the PM does that after review, with the IDs it logged); reading, listing or searching the real Antigravity store; any Git write.
- **Output:** report under 15 lines in the ORCHESTRATION 8.4 format; details in the task file under `## Report`.
- **Step budget:** about 45 tool calls. **Run limit:** 90 minutes. CPU only, no network, no paid calls.
- **Trivial:** no, and high-risk (deletion outside the project root). The design below is approved by the PM after a pre-mortem (decision 91, user 2026-11-11: "Tui cho bạn nới hook nha để xóa lịch sử chò truyện với claude code cil antigrvity và codex nha"): write Step 0 (unknowns, at most 5 ranked questions, plan, finish line) under `## Step 0` and continue without waiting; a point that would widen what can be deleted is a question in the report, never a guess.

## Design (PM decision after the pre-mortem; the reasons are in the approach note)

The user allowed loosening the guard; the pre-mortem shows the same goal is reached with less risk by not loosening it: workers and the orchestrator share one shell guard, so any exception there is an exception for every worker. The deletion is done by project Python, like `purge_transcript` in `cli_worker.py` and `purge_session` in `codex_backend.py`.

1. **One tool** (a module under `tools/agent-workflow/` with a command line), which deletes for one conversation ID exactly these artifacts under the Antigravity CLI store: `brain/<id>/` (a tree), `conversations/<id>.db` with its SQLite side files of the same full name, and `presence/<id>.lock`. Verify the layout from the code and documents in this repository (the registry note says: "delete brain/<id>/, conversations/<id>.db, presence/<id>.lock under ~/.gemini/antigravity-cli by exact ID"); you may not list the real store to find out. An artifact that does not exist is reported as absent, not as an error.
2. **The ID** is accepted only as a canonical UUID (parse it, compare with its canonical text, as `purge_transcript` does). No pattern, prefix, wildcard or path separator can reach the file system.
3. **Ownership:** the tool deletes only a conversation recorded for a job of this checkout: the job's result file `.tmp/agy-work/_results/<JobId>.json` holds `conversation_id`, and its `.done` marker says the job finished. The tool takes the job ID (not a free path), reads that record, and refuses when the record is missing, unfinished, unparsable or names another ID than the one given. From now on `gemini-review.ps1` and `gemini-launch.ps1` also append one line per job to a ledger under `.tmp/pm-state/` (job ID, conversation ID, workspace, start and end time, status), and the tool marks a purged job there. State the residual honestly in the README: a record under `.tmp/` is not proof against a process that can write there; the second barrier is that the orchestrator passes job IDs it logged itself.
4. **Containment:** resolve the store root once (the same way the existing purge code finds the Claude and Codex stores; if it can be configured today, it is a validated value, never an environment variable an agent can set); refuse when the root or any of the three parent folders is a link or junction; delete trees without following links (reuse `remove_tree_no_follow`); check each entry immediately before removing it.
5. **Who may run it:** find how `cli_worker.py retire --purge-transcript` is kept from workers today and apply the same rule; a worker session must be refused. Add the refusal test.
6. **Dry run first:** the default prints what would be deleted (full paths) and deletes nothing; deletion needs an explicit flag. Exit codes distinguish done, nothing to do, refused and failed.
7. **Documents:** ORCHESTRATION section 4 step 3 and section 13 name the tool for Antigravity instead of a hand deletion; the README gains the command and its refusals.

## Refusal tests (write these first)

A non-UUID, an upper-case or braced UUID that is not canonical, a prefix of a recorded ID, an ID with a separator or `..`; a job with no result file; a job without its `.done` marker; a result file whose `conversation_id` differs from the requested one or is empty; a store root, `brain`, `conversations` or `presence` that is a link (and a junction on Windows); a link inside `brain/<id>/` pointing outside (the link is removed, its target is untouched); a neighbour conversation whose ID shares a prefix (untouched); a run from a worker session; a run without the deletion flag (nothing deleted). Then the positive test on a fake store, and one property test (Hypothesis, derandomized profile) that no input string other than a recorded canonical UUID causes a removal.

## Rules

- You work in the worktree `.tmp/worktrees/tool2` on branch `tool2`; never edit the main checkout, whose hooks are live. Run only the tests of the files you touch, through `tools/agent-workflow/test_slot.py` with `<main checkout>/.venv/Scripts/python.exe` (the main checkout is the repository root two levels above `.tmp/worktrees/`) and a `--basetemp` under your worktree's `.tmp/`.
- The link test is `fs_links.is_link` (merged with T-TOOL-1): it raises when an entry cannot be inspected. In this tool an entry or a folder that cannot be inspected or listed is a refusal for that conversation, reported with its exact path and a non-zero exit, never "absent" and never a traceback (the open findings F6 to F8 in `tasks/active/T-TOOL-1-review.md` show the class: a listing or inspection error must not read as nothing to delete). Add a test that denies the real listing and one that denies the real inspection.
- Tests build their own store under `tmp_path` and never touch the real home; the tool takes the store root from one function that tests replace.
- Mutation testing: 3 to 10 mutants on the checks of items 2 to 5; list them with killed or survived.
- Research evidence: one row for `uuid.UUID` canonical form and one for removing a junction or link without following it on Windows and Linux in the installed Python (documented or experiment).
- The approach note is advice from a read-only pre-mortem (`<main checkout>/.tmp/T-D91/premortem.md`); where it and this brief differ, the brief wins.

## Step 0

## Configuration impact

## Report
