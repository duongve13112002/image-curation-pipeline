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

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**
