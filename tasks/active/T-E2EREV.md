# T-E2EREV: agent review of the 500 held-out monitoring items (Gemini via agy)

Kind: run. R-IDs: R-001, R-007, R-031, R-034; decisions 367, 372, 291, 211 (T-024). Cwd: main checkout, no worktree.
Scope: `runs/e2elarge/` (layer, driver, logs, run-record rows), this file, `data/e2elarge-run/review/`, `.tmp/review-jobs/`, `data/e2elarge-run` stage outputs of `review-import`/`decide`. Never `src/`, `configs/`, `data/e2elarge-cal`, `data/e2elarge`.
Run limit: no GPU, no paid call, no network beyond agy. Gemini calls count against the user's Gemini quota. Step budget about 45 tool calls.
Trivial: no.

## Step 0

1. **Unknowns and failure modes**
   - `review-run` is a profile read-mode (`profile/reads.py:49`) and a row of `docs/execution.md:22`, but `python -m curation` has no such mode (`cli/compose.py` `_CHAINS`: score, route, decide, review-export, review-import, context-export). The only entry is the library function `run_review` (`review/run.py:737`). Plan: a driver `runs/e2elarge/review_run.py` composing the same objects as the `review-export` chain. Finding for the PM, no `src/` change.
   - agy reads files only inside its cwd; the runner makes the cwd the per-attempt job folder holding `sheet.jpg` and `prompt.txt` (`run.py:510-577`), so the image is in scope. Whether agy's file tool shows an image to the model is unknown: the smoke decides.
   - The batch prompt is multi-line JSON with double quotes. `gemini-review.ps1:22-23` refuses such a prompt (PowerShell 5.1 quoting). `{prompt}` is therefore not used: the command passes a one-line instruction naming `{prompt_file}`.
   - The runner reads only the `response` key; it does not check `status` or `denied_actions` of the agy envelope (`run.py:715-734`, `answer.py:88-105`). A denied read followed by a guessed answer would pass schema validation. Mitigation: the smoke compares each reason with the sheet I view myself.
   - A killed agy child: runner stops by recorded PID and creation time; I stop only recorded PIDs.
2. **Questions** (none blocking): (a) `exclude_agents` of the batches may name `gemini`-family agents if the S7 labels came from one; the runner reports `no_eligible_provider` then. Proposed answer: report it, do not edit.
3. **Plan**: (1) layer + driver + gate; (2) smoke one batch (`--max-calls 1`), view sheet, judge items; STOP on failure; (3) remaining batches, concurrency 2, budget 80; (4) `review-import`, `decide --run-id e2e-held2-decide2`, counts and key agreement with Wilson interval; (5) T-024 code-path search; run-record rows, cleanup `.tmp/review-jobs`.
   Finish checks: verdict file per answerable batch (`ls`), import line, S8 line, agreement table, T-024 status, run-record rows.

## Task brief

- Responsible role: run operator. Model: Sonnet 5.5 (claude-sonnet-5-5). Reviewer provider: `gemini-3.8-flash-high` through `agy` (decision 372; Claude family excluded by R-007).
- Ignored evidence paths: `runs/e2elarge/*.log`, `data/e2elarge-run/review/e2e-held2-review/**`, `.tmp/review-jobs/**`.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| How does the runner call a child (cwd, placeholders, stdin)? | `src/curation/review/run.py:489-577` | raw | cwd = job folder with `sheet.<ext>`, `prompt.txt`, `tmp/`; placeholders `{prompt}`, `{prompt_file}`, `{sheet}`, `{model}`, `{effort}`, `{work_dir}` expanded per element; stdin from `prompt.txt` only when `stdin: prompt` | source-verified |
| `.cmd` shim refusal | `run.py:269-284`; `Get-Command agy` | raw | refused only when the resolved executable is `.cmd`/`.bat` and `{prompt}` is used; agy resolves to `C:\Users\ADMIN\AppData\Local\agy\bin\agy.exe` (a real executable) | source-verified |
| `answer_key` | `answer.py:88-105` | raw | with a key the stdout is an envelope object; the key's text must hold exactly one JSON object, prose around it may hold no `{ } [ ]` | source-verified |
| How agy is called live | `tools/agent-workflow/gemini-review.ps1:35-60` | raw | `-p`, `--model`, `--output-format json`, `--print-timeout Nm`, cwd = workspace, `response` key, `status` SUCCESS | source-verified |
| Stage hashes vs `review.agents` | `profile/reads.py:289-295`, `decision/settings.py:145` | raw | `review.agents.*` is read by RV, SJ, KJ only; S8 reads `review.verdict_schema` only | source-verified |

### Configuration impact

All settings are `review.agents.*` of the layer `runs/e2elarge/held2-review-layer.yaml` (validated by `AgentSettings.from_values`, `agent_settings.py`): provider command, model `gemini-3.8-flash-high` (identity from `gemini-review.ps1:11`), `timeout_s` 660, `concurrency` 2, `call_budget` 80, `retries` 1, `work_dir` `.tmp/review-jobs`, `max_capture_bytes`, `kill_wait_s`, `prompt_id`. No `src/` or `configs/` change, so no new operational literal; the layer is the example-profile row and the validator is the existing one (override and refusal tests exist in `tests/review/test_rvw_run.py`, not rerun: no code change). The driver holds no deployment value: `--max-calls` only lowers a budget.

## Steps

- Step 2 (smoke, batch 1, 2026-11-20 02:06-02:09 UTC): `review_run.py ... --max-calls 1`: answered batch 1, 1 call, 138.6 s, returncode 0, outcome `answered`, schema-valid. Verdicts: 7 keep, 1 reject, 0 unsure. Sheet viewed: reasons name visible details (sandbags, holster, yellow blossoms, rice straw, night skyline), so agy saw the image. Plausible: items 1-6, 8; item 7 doubtful (looks like an áo dài, tagged `Áo bà ba`; the key will decide). Next: remaining 62 batches (background, concurrency 2).
- Step 1: layer, driver, gate written. Gate: `REFUSED: no approval manifest T-E2EREV.json: record it after the user approved the profile`; continuing under decision 367 as the brief says.
- Step 3 (full run, 02:09:36-03:29:48 UTC): 62 more calls, 63 of 63 batches answered, 0 failures, 0 retries, `not_run` and `failed` empty, scratch removed by the runner. Correction to Step 2: item 7 of batch 1 (`Áo bà ba`) agrees with the key; my visual doubt was wrong.
- Step 4: `review-import` 63 files, 500 rows, 9 unsure. `decide --run-id e2e-held2-decide2`: keep 9,806 -> 9,707, reject 0 -> 99, doubt:uncertain 2,091 -> 1,600, verdict applied 491, unresolved 9. Manifest diff: 99 rows flipped `remove` False -> True (all `REVIEW_REJECT`), 191 tag lists changed, 491 `uncertain` flags cleared.
- Step 5: T-024 `not_run` (below). Run-record rows added. `.tmp/review-jobs` removed; no agy process left running.

## Completion report

### Agreement with the key (`label_table.parquet`, held_out; script `runs/e2elarge/review_agreement.py`, table `runs/e2elarge/held2-review-agreement.txt`)

Rule: keep agrees when at least one tag is a truly present keyword (`true_tags` plus `known_present_tags`); reject agrees when none of the item's listed keywords is truly present; unsure and keep-with-no-tags (free-style items, 18) are apart.

| Verdict | n | Agree with key | Wilson 95% |
|---|---|---|---|
| keep with tags | 374 | 278 (0.743) | 0.697-0.785 |
| reject | 99 | 90 (0.909) | 0.836-0.951 |
| keep or reject together | 473 | 368 (0.778) | 0.738-0.813 |
| unsure / keep without tags | 9 / 18 | not scored | |

The keep figure is a lower bound: 96 keeps count as disagreement, and the ones I listed are mostly spelling or granularity differences between the item's keyword and the key's label (`dining table` vs `diningtable`, `burger` vs `hamburger`, `bridge` vs `golden gate bridge`, `Gorilla` vs `gorilla`); a hand-written normalisation would break R-030, so none was applied. A few are real (a skier tagged `бутылка`). Only 236 of the 278 agreeing keeps have every tag in `true_tags`.

**Wrong rejects: 9 of 99 by the tag key** (a listed concept is truly present: batch 4 items 6 and 8, batch 5 item 8, batch 13 item 8, batch 37 item 5 and batch 46 item 8 (both "unusable, motion blur"), batch 48 items 3 and 4). By the key's `expected_outcome` the 99 new removals are: 10 `keep` (correct images removed), 2 `invalid`, 87 unspecified, of which 75 `off_topic` and 12 not off-topic (`runs/e2elarge/held2-review-manifest-diff.txt`).

**Finding (policy, not a code defect):** S8 turns one agent `reject` on a kept-in-doubt monitoring item into `reject` with `REVIEW_REJECT` (decide2: reject 99). A single Gemini verdict therefore removed 10 images the key says to keep (10.1% of the new removals). R-001 says auto-reject only when two independent signals agree; the PM should decide whether a monitoring-sample reject should stay `uncertain` until a second judge agrees (the cross-family second judge has no storage yet, `review/run.py` module docstring).

### T-024 (audit sample of REMOVED rows per reason code): `not_run`
No code path exports it. `export.py` and `monitor.py` draw only the review queue and the monitoring sample of kept-in-doubt rows (strata come from `queue_reason` and `reasons`); T-024 appears only as a row of `tasks/IMPLEMENTATION_PLAN.md:46` and a sentence of `docs/stages/S8-policy.md:62`. Missing: a sampler of `remove=true` rows stratified by reason code, a batch kind or `queue_reason` for them, and its export entry. No code change made.

### Findings and gaps (no `src/` or `configs/` change)
1. `review-run` is in `docs/execution.md:22` and `profile/reads.py:49` but `compose._CHAINS` has no entry, so `python -m curation review-run ...` is refused by `cli/main.py:85-89` (usage error, exit 2; read from source, the command was not run). Workaround used: `runs/e2elarge/review_run.py` calls `run_review` with the objects `compose.py` builds.
2. The layer inherits the example providers (`claude_example`, `codex_example`, `agy_example`, budget 0, nothing sent): the provider block merges, it does not replace. `resolve_executables` still needed `claude` and `codex` on PATH.
3. The runner ignores the agy envelope's `status` and `denied_actions`; a denied sheet read followed by a guessed answer would pass validation. Not observed (reasons name visible details; key agreement above).
4. The agy prompt must be the one-line `{prompt_file}` instruction: the multi-line JSON prompt cannot go through `{prompt}` (quoting, `gemini-review.ps1:22-23`); the `.cmd` refusal does not apply (agy is `C:\Users\ADMIN\AppData\Local\agy\bin\agy.exe`).
5. `review.agents.*` is read by RV, SJ, KJ only (`profile/reads.py:289-295`); S8 reads `review.verdict_schema` only, so no S0-S9 stage hash changed by the layer (S8 recomputed because the verdict table changed).
6. Gate: `run_approval_gate.py check --run T-E2EREV --profile runs/e2elarge/held2-review-layer.yaml` printed `REFUSED: no approval manifest T-E2EREV.json: record it after the user approved the profile`; continued under decision 367 as the brief says.

### Configuration audit
| Value | Config path | Validation | Profile | Override/refusal test | Class |
|---|---|---|---|---|---|
| provider command, model, answer_key, timeout, concurrency, budget, retries, work_dir | `review.agents.*` of `runs/e2elarge/held2-review-layer.yaml` | `AgentSettings.from_values` | the layer | existing `tests/review/test_rvw_run.py`, not rerun (no code change) | configurable |
| `--print-timeout 10m` | inside the layer `command` | none (argument of agy) | the layer | none | configurable (in the command) |
| driver `--max-calls` | command line of `review_run.py` | only lowers a budget | smoke used 1 | none | test-only driver |

`not_run`: pytest (no code change), cross-family second judge (no storage), T-024.

## Handoff
- **Current status:** review of the 500 monitoring items complete: 63 of 63 batches answered by Gemini, imported, S8 rerun as `e2e-held2-decide2`; that run's manifest is the current export.
- **What was already done:** layer, driver, agreement and manifest-diff scripts and logs in `runs/e2elarge/`; run-record section added; scratch removed.
- **What the next agent must do:** the PM decides what a single monitoring-sample `reject` should do (finding above), whether `review-run` gets a CLI mode, and whether T-024 gets a sampler; note 63 Gemini calls against the user's quota.
- **What must not be repeated:** do not rerun `review_run.py` or `review-import` for this run id (all batches have verdicts); do not score keeps with the strict all-tags rule.
