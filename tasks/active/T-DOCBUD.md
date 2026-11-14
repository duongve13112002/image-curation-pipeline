# T-DOCBUD: bring four live documents within their character budgets

- **Role:** docs worker. **Trivial:** no. **R-IDs:** none (AGENTS.md section 9, standing rule S24).
- **Current status:** Step 0 written, waiting for PM approval. No document edited yet.
- **Measured now (worktree, `wc -m`):** STATUS 50,456/20,000; DECISIONS_INDEX 64,561/35,000; LESSONS_LEARNED 24,844/20,000; PM_POLICY 17,613/17,500 (slightly different from the brief's main `a073ee7` figures; the final report uses the budget tool's own count).
- **What must not be repeated:** nothing done yet.

## Step 0

### 1. Unknowns and failure modes
- Character counting: `wc -m` vs the budget tool may differ (EOL, BOM); the final numbers use the tool the hooks use.
- `decisions_applied.py` parses rows by id and `applied:` marker; a condensed row that loses either breaks the counts (200/200/0/0). Condensed rows keep both.
- `recall.py`, `session_context` and `standing_rules` tests read these files; links from live files to archives must resolve.
- Vietnamese user quotations stay verbatim in the archive, and condensed live lines never shorten a quotation.
- Every "PM decision pending user review" marker stays live.
- With rows 180+ kept whole, DECISIONS_INDEX may not reach 35,000 by condensing only rows 1-179.
- New archive files must use the repository's line endings (`eol_check.py`).

### 2. Questions (proposed answers; I proceed on these unless told otherwise)
1. T-008c contradiction: git log shows T-008c merged (NudeNet v3, CUDA provider), so "built and smoke passed" is the true line and the "not started" line is archived. Proposed: yes.
2. If rows 1-179 condensed is not enough for 35,000, condense further rows from 180 upward (oldest first, still verbatim in the archive) and report the cut-off id. Proposed: yes.
3. PM_POLICY: reword only, about 150 characters, no rule change. Proposed: yes.

### 3. Plan
1. Read the four files, the archive precedents, `doc_budgets.json`, `archive/README.md`, the check tools' `--help`.
2. STATUS: closed or superseded blocks go verbatim to `tasks/archive/status-2026-11-15-fourth-wave.md` with the full original line 18; the live file keeps open, blocked, pending and `not_run` state, a condensed line 18 and one link per moved block.
3. DECISIONS_INDEX: condense rows oldest first to one line ending in "..."; append the full rows in order to `tasks/archive/DECISIONS_INDEX-2026-11-15.md`.
4. LESSONS_LEARNED: narrative of older entries to `tasks/archive/LESSONS_LEARNED-2026-11-15.md`; digest and all prevention rules stay.
5. PM_POLICY: reword about 150 characters.
6. Update `tasks/archive/README.md`.
7. Verify with a script in `.tmp/T-DOCBUD/` (every removed line of each live file appears in its archive file), then the six listed test files through `test_slot.py`, `decisions_applied.py check`, `recall.py build`, `doc_id_unique.py` (if it has a check), `eol_check.py --root .`.

Finish line: four files within budget; the verification script reports zero missing lines; tests and checks pass; before/after counts reported; no Git writes; scratch removed.

## Steps

1. STATUS rewritten (live state, one "PM decisions pending user review" section with every pending item and its original line number); all removed lines in the fourth-wave archive. 2. DECISIONS_INDEX rows 1-190 condensed (cut-off 190; 191-200 whole), full rows archived. 3. LESSONS_LEARNED: 17 oldest entries keep title and Prevention. 4. PM_POLICY: two rewordings (a duplicate sentence on provider unavailability, a repeated command list). 5. `archive/README.md` lists the archives.
Progress: all five steps done within about 35 tool calls; checks run once on the final bytes.

## Handoff

**Characters before -> after** (`session_context.py` method: `len(read_text(utf-8-sig))`; `wc -m` in brackets, which counts differently on this host): STATUS 50,444 -> 12,194 (budget 20,000) [wc 12,194]; DECISIONS_INDEX 63,686 -> 34,681 (35,000) [34,969]; LESSONS_LEARNED 24,841 -> 19,647 (20,000) [19,647]; PM_POLICY 17,606 -> 17,458 (17,500) [17,465]. Before figures are the brief's (main `a073ee7`).

**Verification:** `.tmp/T-DOCBUD/verify.py` checks that each non-empty original line is in the live file or the archive file: 0 missing, except the two intro paragraphs of STATUS and DECISIONS_INDEX where I appended an archive link (intended). Checks: six tool test files 197 passed, 2 skipped (via `test_slot.py`); `decisions_applied.py check` rows 200, applied 200, pending 0, bad 0 (same before and after); `recall.py build` indexed=181; `doc_id_unique.py --root .` 0 duplicates; `eol_check.py --root .` clean.

**T-008c contradiction:** git log (`ffb729a`, merge `82a86cc`) shows it merged with the CUDA smoke passed; the live file keeps that and the "not started" line is archived (original line 41).

**Choices to read:** condensed decision rows keep id, date, first ~70 characters of the decision, first ~30 characters of the Source cell and the full `applied:` marker; the Source cells (including Vietnamese quotes) are shortened live, full in the archive. STATUS: items the user confirmed are archived, not listed live; pending items are condensed in one section, full text in the archive. Decision rows 180-190 had to be condensed too to fit 35,000.

**Not run / noticed:** nothing `not_run` in scope; STATUS content was judged closed or pending by my reading, not re-verified against each task file. I also changed the stale wording of `archive/README.md`. No Git writes.

**Current status:** done, all four files within budget, uncommitted in this worktree.
**What was already done:** the five steps above and the checks.
**What the next agent must do:** the PM reviews STATUS's pending section, then commits; scratch `.tmp/T-DOCBUD/` can be deleted after reading.
**What must not be repeated:** do not condense rows 191-200; do not re-archive the already archived blocks.

## PM acceptance

Independent check by the PM (a script of its own over `git diff -U0` of the four live files, not the worker's `verify.py`): of 245 deleted lines, 241 appear verbatim in the live files or `tasks/archive/`; the other 4 are the two intro lines that gained an archive link and the two reworded PM_POLICY lines. The removed PM_POLICY sentence ("stays unavailable until `usage_snapshot.py` shows its window reset") duplicates section 1 line 10; the second edit only drops a repeated command list. The live STATUS was read in full: every running, blocked, pending-review and `not_run` item is present. Accepted without a separate reviewer (documentation move with a verbatim check; no rule changed).
