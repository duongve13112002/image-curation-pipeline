# T-020c: A4 closing analysis on the stored run-1 arms

## Brief header

- **Goal:** test the stored run-1 A4 arms thoroughly on CPU and write the closing report, so A4 closes with a recorded conclusion (decisions 158, 159).
- **Done check:** `evidence/a4/closing-report.md` exists, cites every number from a re-runnable command on the stored arms, reproduces run 1's pre-registered result exactly (dev -9.9 % [-25.3, 2.9], test -19.5 % [-40.9, -3.7], verdict "no winner") and adds the readings listed in the plan; the A4 entry of `docs/implementation-notes.md` and `docs/note/N154` point to it.
- **Scope:** `evidence/a4/closing-report.md` and its small numbers file, the A4 lines of `docs/implementation-notes.md`, `docs/note/N154`, this task file; a driver script under `.tmp/T-020c/` (not tracked).
- **Out of scope:** any GPU run, any new embedding, any code change under `src/` (a defect found is reported, not fixed), the profile defaults (SigLIP 2 stays, decision 158), editing anything under `runs/a4/` (read only, evidence of run 1).
- **Output:** final reply under 15 lines with the four handoff labels.
- **Step budget:** about 60 tool calls.
- **Run limit:** 90 minutes; CPU only, no network, no paid call.
- **Trivial:** no.

## Task brief

- **Task name:** T-020c, closing analysis of experiment A4 (SigLIP 2 against Qwen3-VL-Embedding-2B). R-IDs: R-004, R-007, R-008.
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** medium analysis; Claude Sonnet 5.5.
- **Reasoning effort and reason:** `high`: statistics on few groups; the pre-registered verdict must not be re-litigated by post-hoc readings.
- **Preloaded skills:** `handoff-report`.
- **Current status:** brief written.
- **What was already done:** T-020a ran A4 once (`evidence/a4/report.md`, `a4_numbers.md`, `a4_result.json`; bulky arms in `runs/a4/arms`, Git-ignored); T-020b added `embedding.bakeoff.primary.siblings` (`count`, `exclude`), `embedding.bakeoff.verdict_on` (`pooled`, `unpinned`) and the pin file `evidence/a4/split_pin_run1.parquet`; its reviewer reproduced run 1 from the stored arms with `compare()`.
- **Expected output:** see the brief header.
- **Constraints and security cautions:** the pre-registered verdict (`count`, pooled) is the decision of record (decision 159); every other reading is labelled exploratory and post hoc; never round or invent a number (R-008); the Git-ignored `runs/a4/a4.base.yaml` still holds the removed `export.tag_separator` and is refused at load: use a corrected copy under `.tmp/T-020c/` and record the SHA-256 of both.
- **What must not be repeated:** a GPU run; changing defaults; treating an exploratory reading as the verdict.
- **Ignored evidence paths:** `runs/a4/` (Git-ignored run-1 tree: arms, profiles, numbers); `dataset/real_dataset/` (Git-ignored gold, read only).

### Research required before code

None external: the analysis reuses project code (`src/curation/embedding_eval/`) and the stored arms; no new library behaviour is relied on beyond what N154 records.

### Configuration impact

None: no runtime code or profile changes; the analysis reads profile copies only.

## Step 0 (2026-11-12, before any run; read only so far: task file, `evidence/a4/report.md`, `src/curation/embedding_eval/{compare,stats,__main__}.py`, `runs/a4` listing, decisions 158 and 159)

### 1. Unknowns and failure modes

- **The run-1 answer key is not on disk.** `RUN_GUIDE.md` step 6 reads `data/shards/d35aa294.../ground_truth/de8474c8...` (`labels_gt.parquet`, `ground_truth_scenarios.parquet`); the T-020a worktree and its `data/` are gone, and a search of `runs/` and `.tmp/` (outside the `pm-bt` test trees) finds neither file. `compare()` needs `split`, `split_group` and the folder per image from it. The arms (`arm.json`/`arm.npz`) and `a4_result.json` (summaries only) do not hold them. Without the key nothing can be re-run (experiment: `find`, `ls`).
- **Rebuilt key may differ.** `python -m curation.ground_truth build` on `dataset/real_dataset` would write a new key; the split must equal run 1's (pin file `evidence/a4/split_pin_run1.parquet` pins the folders). Check: the rebuilt key must reproduce every number in `a4_result.json` (rates, hits, group intervals, difference, verdict), else the analysis stops and says so.
- **The run-1 profile cannot be loaded as is.** `a4.base.yaml` still holds `export.tag_separator` (removed key, refused) and, by grep, has no `embedding.bakeoff.primary.siblings` or `verdict_on` (required, never defaulted, T-020b). The corrected copy under `.tmp/T-020c/` removes the one line and adds `siblings`/`verdict_on`; arm profile copies extend it. SHA-256 of the original (`a0418c68...3848`, equals the stored list) and of every copy go into the report. The arm files `arm.json` carry the run-1 profile hashes, so the copy never changes an arm.
- **Rounding.** `report.md` quotes one decimal; reproduction is checked against the unrounded floats in `a4_result.json`, not the quoted text.
- **Arm choice moves with the metric.** Under `siblings: exclude` the best Qwen arm on dev may differ from `qwen-cased`; the report shows both (arms re-chosen, and arms frozen from run 1). Three Qwen arms against one SigLIP arm favours Qwen on dev (F9).
- **Post-hoc multiplicity.** Readings (2) to (6) are many looks at the same 34 groups; none may change the verdict of record (decision 159). Sensitivity values (seeds, resample counts) are fixed in this plan before any number is seen and all are reported, none picked.
- **Duplicates and pins.** Five byte-identical pairs (one across two concept folders) may sit on different splits; reported as a limit, not corrected. The `unpinned` scope is a reading only, never the verdict.
- **Windows and encoding:** Vietnamese folder names; all files written as UTF-8, forward slashes; Python run with `-B -I`-style isolation, `CUDA_VISIBLE_DEVICES=-1`, scripts as files under `.tmp/T-020c/`.
- **Working tree:** the session's working directory moved from the worktree `.tmp/worktrees/t020c` to the main checkout after my first reads; the task file is identical in both (`cmp`). I write only to the worktree copy until told otherwise.

### 2. Questions (ranked by impact, each with my proposal)

1. **Key rebuild (blocks everything).** May I run `python -m curation.ground_truth build` (CPU, no model, no network) with a copy of the run-1 profile, `data_root` and output under `.tmp/T-020c/data/`, then use that key only if it reproduces `a4_result.json` exactly? *Proposal: yes.* The brief says "no pipeline stage run"; this is the one CPU stage the analysis cannot avoid. If you refuse: the analysis cannot be re-run and the closing report can only restate stored numbers (no new readings).
2. **Per-language breakdown (reading 4).** The key has no language column and no rule may supply one. *Proposal: report "not reportable" again, unless you give a per-folder language file (your labels, not a rule).* Instead of language, add two structural, rule-free breakdowns from the key: per concept query form (stored, `concept[form]@1`) and by number of keywords of the folder (1 against 2 to 4, the F8 ceiling effect).
3. **Sensitivity design (reading 5), fixed now.** Seeds: the profile seed and nine others (the integers 1 to 9 as declared, if the profile seed is not among them); resamples: the profile's value, one tenth and ten times. All 30 cells reported as min, max and spread of the two interval ends and of the verdict; no cell chosen. *Proposal: accept.*
4. **Power statement (reading 6).** Observed power is circular. *Proposal:* report the group-bootstrap standard error of the dev difference (interval width over 2 x 1.96), the minimum detectable difference at 80 % power and 5 % two-sided (about 2.8 x SE, normal approximation, labelled assumption), the number of dev groups at which the observed gap would exclude 0 if the SE scales with 1/sqrt(groups) (labelled extrapolation), and the same for test. No simulation of a hypothetical truth.
5. **Where the report is written.** *Proposal:* worktree `t020c` (the branch of this task): `evidence/a4/closing-report.md`, `evidence/a4/closing-numbers.json`, `docs/implementation-notes.md` A4 lines, `docs/note/N154`, this task file; the PM commits. The driver script stays untracked under `.tmp/T-020c/`; its command is quoted in the report so every number re-runs.

### 3. Plan and finish line

1. (a) Corrected profile copies and SHA-256 list; (b) key rebuild per Q1 and exact reproduction of `a4_result.json` for the four arms (finish check F1: every stored rate, hits, interval, difference and verdict equal to the last float digit; dev -9.9 [-25.3, 2.9], test -19.5 [-40.9, -3.7] as rounded in `report.md`; verdict "no winner").
2. One driver script (imports `curation.embedding_eval.compare`, read only, no `src/` change) that writes `closing-numbers.json`: readings (1) `count`/pooled; (2) `exclude`, labelled exploratory, arms re-chosen and arms frozen; (3) per-arm rate with Wilson and `split_group` bootstrap intervals, both splits, all arms and metrics; (4) per query form and per keyword-count breakdown (language per Q2); (5) the Q3 grid; (6) the Q4 power figures. Also the `unpinned` reading, labelled.
3. Write `closing-report.md`: tables from the JSON, each number with its command; a conclusion paragraph that says what the data supports (every point estimate favours SigLIP; verdict of record "no winner") and what it does not (no proof of a gap, nothing per language, nothing beyond 34 groups); evidence classes per claim (experiment, assumption); defects found are listed, not fixed.
4. Update the A4 lines of `docs/implementation-notes.md` and `docs/note/N154` to point to the report; clean `.tmp/T-020c/` except small cited reports. No process is left running (none started so far).

Finish line = the done check of the header: report exists, F1 passes, readings 1 to 6 present with the Q2 outcome stated, pointers added, `not_run` listed (language if no file; any GPU work).

## Steps

- PM answers 2026-11-12 (decision 161): Q1 yes, Q2 forms + keyword-count breakdowns, Q3 10 seeds x 3 resample counts, Q4 power by group resampling 19..100 (closed form only as a cross-check with a cited primary source), Q5 worktree only.
- Step 1 (key rebuild): the shell may write only below `.tmp/`, so the gold set was copied (read) to `.tmp/T-020c/gold/real_dataset` (1417 files, per-file SHA-256 identical to `dataset/real_dataset`, tree hash `8ba21cdb...f27`); `ground_truth build` with `.tmp/T-020c/profiles/build.yaml` (corrected base, data_root and gold root under `.tmp/T-020c`) gave scenario `sc-d0bc086ce2646b01`, 1374 rows, shard `d35aa294...` (the same ids as run 1). Correction of Step 0: `siblings` and `verdict_on` are inherited from the example profile, so the corrected base only drops `export.tag_separator` (and its empty `export:` block).
- Step 2 (F1, `.tmp/T-020c/repro.py`): rebuilt key: 936 rows, 43 folders, sides equal to the pin file (0 differences); `compare()` on the stored arms: 0 differences in all 438 leaves of the stored `a4_result.json` (252 leaves exist only in the re-run: the T-020b additions group intervals, `keyword-nosib`, `siblings`, `verdict_on`, `pinned_folders`, `reading`); dev -0.0994 [-0.2535, 0.0286], test -0.1954 [-0.4087, -0.0370], no winner. **Key accepted.**
- Step 3: `analysis.py` (readings 1 to 5) done; `power.py` (reading 6, seeds 0 and 1) finished; `render.py`, `instr_grid.py`, `compact.py` built the tables and numbers. Step 4: report and doc pointers written, scratch cleaned (see the completion report). No process of mine is running (the two power jobs ended by themselves).

## Completion report

- **Work completed:** key rebuilt and accepted; run 1 reproduced exactly; readings 1 to 6 run; `evidence/a4/closing-report.md` written; A4 lines of `docs/implementation-notes.md` and `docs/note/N154` point to it. Steps 3 and 4 of the plan are done (power: seeds 0 and 1, R = 1000, B = 1000, G = 19..100 plus 120, 150, 200, 300, 400; instr-pair grid added as a post hoc check after reading 3).
- **Result and evidence:** see the report. F1 (`repro.out`): 0 differences in 438 leaves, rebuilt split = pin file. Verdict of record unchanged: no winner (dev -9.9 [-25.3, 2.9], test -19.5 [-40.9, -3.7]). Exploratory: siblings excluded dev -13.6 [-32.2, 1.4]; 60 seed/resample cells give 0 winners; `qwen-instr` minus `siglip` separates on dev in 7, 8 and 10 of 10 seeds (200, 2000, 20000 resamples), so the verdict depends on the Qwen arm; description-in-query forms indistinguishable; power at 19 groups about 0.25 (0.8 at about 70, `exclude` about 48); language not reportable.
- **Important changes and reasons:** none under `src/`, `runs/a4/` or `configs/`. Corrected profile copy, rebuilt key, scripts and JSON under `.tmp/T-020c/` (untracked). Step 0 correction: `siblings` and `verdict_on` are inherited from the example profile, only `export.tag_separator` was removed. The shell may write only below `.tmp/`, so the gold set was copied to `.tmp/T-020c/gold` (byte-identical, hash recorded) because the gold root must lie inside the project root; copy, key and scratch were deleted after the run.
- **Problems, risks and remaining work:** (1) `evidence/a4/closing-numbers.json` is **not yet in the tracked tree**: the PM must copy `.tmp/T-020c/closing-numbers.compact.json` (SHA-256 `27c4e4e96384f992d185ad05865160d7fed66ef672e7199686a2daba0f0172bf`, 43570 bytes) to it byte for byte (a worker may not write tracked files by shell, and the 17-digit floats must not be retyped). (2) The scripts (`.tmp/T-020c/*.py`) are untracked; the PM may keep them in `evidence/a4/` if a re-run by others is wanted. Re-running needs the gold copy and the key rebuilt (report section 9). (3) The closed-form power cross-check was not run (no network for a primary source). (4) I wrote one Edit by mistake to the main checkout's `docs/note/N154...` and reverted it at once (restored text, `git status` clean there, no commit). (5) Not done by me (PM-owned): `tasks/STATUS.md`, `DECISIONS_INDEX.md` entries.

## Handoff

- **Current status:** analysis done, report and doc pointers written in worktree `t020c`, uncommitted; waiting for the PM to copy the numbers file and commit.
- **What was already done:** key rebuild and exact reproduction of run 1; all six readings; report; `implementation-notes` and N154 pointers; scratch cleaned (gold copy, key, tmp removed; 709 KB of scripts and JSON kept under `.tmp/T-020c/`).
- **What the next agent must do:** the PM copies the compact numbers file, reviews the report once (check section 6 on the arm dependence and section 7 on the assumption that the gap is real), records the closing decision in `DECISIONS_INDEX.md`/`STATUS.md` and commits; then deletes this worktree and branch (decision 73).
- **What must not be repeated:** any GPU run or new embedding; treating an exploratory reading (siblings excluded, `qwen-instr`, power) as the verdict; re-choosing the arm after seeing numbers.
