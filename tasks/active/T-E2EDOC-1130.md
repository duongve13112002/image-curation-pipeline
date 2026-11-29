# T-E2EDOC-1130: held-out results refresh

## Step 0

- **Unknowns and failure modes:** The final export may no longer identify decide5; manifest flags, outcomes and review queue statuses may overlap. Labels and source occurrences must match. Ignored artifacts may be unavailable.
- **Questions (ranked):** (1) Are counts recoverable for decide5? Proposed: read its own artifacts; otherwise mark unmeasured. (2) Does awaiting agreement overlap keeps? Proposed: verify queue status and explain overlap.
- **Plan:** inspect the run, contract and artifacts; calculate exact counts and shares from read-only inputs; update the two requested page gaps; check links and budget. Finish when counts reconcile to 10,045 and checks are recorded. Docs-only scope preapproved in brief.

## Task brief

- **Task name:** T-E2EDOC-1130; R-001, R-036, R-008; decisions 291, 424, 613.
- **Responsible role:** docs worker; model and effort not explicitly set.
- **Preloaded skills:** handoff-report.
- **Current status:** investigating.
- **What was already done:** existing held-out results recorded.
- **Expected output:** final held-out count table and key definitions; link and budget checks.
- **Constraints and security cautions:** docs, this task and own scratch only; inputs read-only; no GPU, paid calls, execute or Git writes.
- **What must not be repeated:** do not infer counts from memory.
- **Ignored evidence paths:** main checkout `runs/e2elarge/`, `data/e2elarge-run/`.

### Research required before code

Read the results page, final run record, T-E2EREV2 and decision/manifest contracts; inspect final artifacts. No runtime code change.

### Configuration impact

None: documentation only; no runtime behavior, configuration, example or profile changes.

## Steps

- Step 0: scope and failure modes documented; approved by the brief. Next: inspect final artifacts.
- Step 1: final pointer and contracts identify decide5 and overlapping queue statuses. Next: count the four manifests.
- Step 2: counted 10,045 rows, reconciled to report and record. Next: document and check links.
- Step 3: updated the table and key definitions; checked 47 relative links, zero missing or ignored. Page is not budget-listed.

## Completion report

- **Work completed:** updated `docs/e2e-results.md` and this task file; retained the two small requested scripts in `.tmp/e2edoc/` for reproducibility.
- **Result and evidence (artifact analysis):** with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and `PYTHONPATH=<worktree>/src`, ran `D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe -B .tmp/e2edoc/count.py`. Printed: `gold-copy 672`, `mixed-crawl 4810`, `root-files 194`, `web-folders 4369`; `rows 10045`, `kept 9734`, `uncertain_kept 1627`, `review 0`, `removed 311`, `unconfirmed_reject 27`; outcomes `keep 9734`, `duplicate 139`, `reject 72`, `invalid 84`, `non_image 16`. Shares respectively are exact counts divided by 10045. Import origin was this worktree's `src/curation/__init__.py`.
- **Checks:** same environment and interpreter, `-B .tmp/e2edoc/check_links.py`: 47 relative Markdown targets checked, `missing or ignored: 0`; 10,271 page characters, page absent from `tools/agent-workflow/doc_budgets.json`. Scoped Git status: modified `docs/e2e-results.md`, untracked this task file. An unrelated pre-existing deletion of `.secrets/README.md` appears in unscoped status; not touched. No commit.
- **Important changes and reasons:** fractions avoid rounding; the 27 awaiting agreement overlap kept uncertain rows, per the final run record. The review outcome is distinct from the earlier monitoring sample.
- **Problems, risks and remaining work:** no blocker. Limits: counts are historical decide5 evidence; latest pointer can change. `rg` unavailable; PowerShell text search used. An inline Python inspection was blocked by the shell hook; the script approach succeeded.
- **not_run:** pytest, mutants, lint and formatting checks (docs only, no code or configuration changes); config sweep, profile importers, config key effect and digest-pin suites do not apply; GPU, paid calls and `apply --execute` prohibited. No separate reviewer was assigned.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Final run and awaiting agreement | `runs/e2elarge/run-record.md:124-130` in main checkout | raw | decide5; 27 `second_judge`, kept uncertain; 311 removed, 1,627 uncertain | source-verified |
| Count and population | `data/e2elarge-run/exports/latest.json`, decide5 manifest Parquet files and report.json | raw, read-only script | 10,045 rows; counts above; pointer identifies decide5 | experiment |
| Column semantics | `contracts/README.md:169-170,206-208,235-238` | raw | outcome, queue status, uncertain and reason codes | documented |
| Recall keys | `tasks/active/T-E2EREV2.md:34`; `docs/e2e-results.md:26` | raw | expected outcome counts four wrong; tag key calls them correct removals | documented |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| None: documentation only | N/A | N/A | N/A | N/A | N/A |

## Handoff

- **Current status:** complete; ready for PM review.
- **What was already done:** final count table, answer-key clarification, link and budget checks.
- **What the next agent must do:** review and integrate if accepted.
- **What must not be repeated:** do not infer counts from memory or treat the monitoring sample as the review outcome.

## Worker completion

- [x] **Changes:** updated the held-out results table and recall-key explanation; recorded evidence in this task file.
- [x] **Checks:** artifact counts reconciled; relative links reported zero missing or ignored; page is not budget-listed.
- [x] **Cleanup:** no processes started; two small requested scratch scripts retained for reproducibility.
- [x] **Remaining:** PM review and integration; no commit made. Unrelated pre-existing `.secrets/README.md` deletion was not touched.
