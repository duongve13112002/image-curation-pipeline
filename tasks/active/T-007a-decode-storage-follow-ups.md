[NEW TASK: T-007a] Close the follow-ups that the reviews of the decode pass (T-006 + T-007) and of the storage follow-up (T-005c) left open, before the model stages are built on both. Step 0 first, then STOP until the PM approves the plan.

Kind: code
R-IDs: R-001, R-003, R-030, R-031, R-040
Task file: tasks/active/T-007a-decode-storage-follow-ups.md
Approach note: none: the items are cited with file:line in the review records of `tasks/active/T-006-T-007-decode-pass.md` (N1 to N6, lines 449 to 451) and `tasks/active/T-005c-storage-follow-up.md` (section `Review record`, N1 and N2), read by the PM and repeated below; verify each line in the code before you plan (a wrong citation is a Step 0 finding)
Test sets: not applicable: the seed project's class sets do not exist in this repository; run `tests/stages` and `tests/storage`, each once after the last edit, in separate pytest calls through `test_slot.py`

## Brief header

- **Goal:** the decode pass (`src/curation/decode/`) and the storage layer (`src/curation/storage/`) carry no known P3 defect and no stale wording, and the decode pass relies on the layer's own guarantees instead of stage-side workarounds.
- **Items (verify each, then fix all):**
  1. **D-N1 (P3, R-031):** a pass killed after the last shard commit and before the pass-index write, when the change only added trailing shards, leaves a reader (`index.read_current_rows`) that returns the old rows without raising. Required: a reader can never silently return rows of an older listing than the committed shards; either the stale state is detected (`IndexStale`) or the write order makes it impossible. Test: the kill window reproduced with a labelled failure injection, then a read and a resume.
  2. **D-N2 (P3, R-003):** a readable image above twice `integrity.max_image_pixels` in a format only OpenCV reads becomes `non_image` (`analyse.py:282`, caught `cv2.error`). Required: the same outcome as the Pillow path gives an image of the same size (say in Step 0 what that outcome is, with the line); never `non_image` for a file that is an image. If the size cannot be learned without decoding, say how you learn it (header read) and its cost.
  3. **D-N3 (P4):** the index stage is never swept; one superseded attempt is kept per run for a file that fails every time. Decision 107 says superseded shards are not deleted yet: do not delete shards; bound or sweep only the index stage's own leftovers, or record why not.
  4. **D-N4 (P4):** `tests/stages/test_pool.py:147` needs a normal worker start within 8 s; make it independent of the machine's speed (CI runners are slower than the dev machine).
  5. **D-N5 (P4):** the `PoolError` message says the workers exited when the start limit killed them; the message names the real cause.
  6. **D-N6 (P4):** `paths.thumb_resample` also drives the working-size resize; either the key's documentation and name in the docs say so, or the working resize gets its own validated key (Step 0 question with your recommendation; a new key needs the full Configuration audit row).
  7. **Stale wording:** `src/curation/decode/listing.py:3` and `docs/stages/S0-integrity.md:25` still describe a depth-first order on `posix`; since T-005c every backend lists in full-key order. Sweep `src/curation/decode/**`, `docs/**` and `contracts/README.md` for every sentence about listing order, input-name refusal (decisions 108 to 110) and read retries, and correct each.
  8. **Stage-side retry:** `ShardRunner._transient` (`src/curation/decode/shard.py:77`, used at `:101`, `:113`, `:213`) was a workaround for the Windows replace race that the layer now absorbs (T-005c G3). Remove it if the layer's retry covers each of the three calls (prove it per call with the layer's line), else keep it for the uncovered call only and say why.
  9. **Use of the layer's public calls:** list every place where `src/curation/decode/**` could now use a public call added by T-005c (`Storage.list_pages` with `shallow`, `stat`, `read_table`, `local_root`) instead of its own code, and move it where that removes code or a private access; no behaviour change.
  10. **S-N1 (P3):** the public `Storage.open_writer` (`src/curation/storage/layer.py:466`) has no owned-folder check, so a caller can overwrite a state or shard file. PM default (pending user review, the conservative reading of decision 111): the public `open_writer` refuses the layer's own folders (`registry/`, `shards/`) with the same guard and the same spellings as `delete` (`_not_owned`); the layer's internal writers are unaffected. Sweep every other public call of `Storage` that writes or removes (list them) for the same check.
  11. **S-N2 (P4):** `docs/storage-backends.md` says that the sha256 check in `open_listed` is the guard against silent corruption of a Parquet or Arrow file (flipped bytes can decode without error).
- **Scope:** `src/curation/decode/**`, `tests/stages/**`, `src/curation/storage/layer.py` and `tests/storage/**` (items 10 and 11 only), `docs/stages/S0-integrity.md`, `docs/storage-backends.md`, `docs/execution.md`, `contracts/README.md`, `docs/implementation-notes.md`, `docs/note/**` and its index if a claim is added, the profile model, example profiles and exported schema only if a key is added, this task file.
- **Out of scope:** `src/curation/ground_truth/**`, `.github/workflows/`, new stages, an entry point (`python -m curation.decode`), a real object store, Git writes, installs, network.
- **User decisions to honour:** 92 (one writer per shard, stage state on shared storage, no process-local locks or state); 102 (`unprocessed` is never a removal); 104 to 107 (redo of undecided shards, worker start limit key, thumbnail keys, pass index; superseded shards kept); 108 to 111 (input names per platform, non-UTF-8 names listed not read, folder markers skipped, public delete refuses the layer's folders); 112 (no AWS documentation, nothing built on the multipart-date lead). AGENTS.md section 5: no hardcoded deployment choice; every retained literal in the changed path classed.
- **Platform lesson (CI window 10):** Windows with Python 3.12 is the only machine you can run. For every test you add or change, and every test in `tests/stages` and `tests/storage` that is skipped on Windows or asserts behaviour you change, reason the Linux and the Python 3.11 outcome line by line from the runtime code and write it in the task file; no margin tied to one interpreter or one machine's speed.
- **Done check:** (1) items 1, 2, 10 each have a test that fails on `main` and passes after the change; items 3 to 9 and 11 each have a test or a written reason; (2) `tests/stages` and `tests/storage` pass once on Windows through `test_slot.py`; (3) `ruff check src tests`, `ruff format --check src tests`, `python -m mypy`, schema export `--check` clean; (4) Configuration audit rows for every new or changed key and literal; (5) the documents in Scope agree with the code; (6) about 5 to 10 mutants on changed lines in a scratch copy, each killed or explained; (7) Linux and Python 3.11 marked "proven by next CI run" with the reasoning of the platform lesson.
- **Configuration impact (fill in Step 0):** expected: no new key except possibly item 6; name any other with an example value and why it is not a constant.
- **Research required before code:** one row each in a `Research evidence` table with file:line of the installed source: how the Pillow path treats an image above twice the pixel limit; how OpenCV reports the size of an image it refuses (and whether the header can be read without decoding); the layer's read retry (which calls it covers); the order of shard commit and index write in the pass.
- **Risk:** ordinary for items 2 to 9 and 11; items 1 and 10 touch resume and the owned-folder guard, so Step 0 carries a short pre-mortem for both (how a reader can still see a stale index; which spelling or call could still reach an owned folder). Review: two reviewers of different families, one with probes.
- **Output:** Step 0 under `## Step 0` (citations checked, unknowns, at most 5 ranked questions each with your recommended answer, the plan with a checkable finish line, the pre-mortem), then STOP. After approval: the build, then a reply under 20 lines in the ORCHESTRATION 8.4 format; the full report, sweeps, commands and audit rows in this file.
- **Step budget:** Step 0 about 40 tool calls; build about 200. **Run limit:** Step 0 45 minutes. CPU only, no network, no paid calls, no installs.
- **Trivial:** no.

## Rules

- You work in the worktree and branch you are started in (`decode2-dev`); never edit the main checkout. Tests run through `tools/agent-workflow/test_slot.py` with `<main checkout>/.venv/Scripts/python.exe` and a `--basetemp` under your worktree's `.tmp/` (create the parent folder first); one test tree per pytest call; never the whole repository suite.
- Python 3.11 and 3.12, Windows and Linux: nothing newer than 3.11; no OS-specific separators or temp behaviour in shared logic; tests never write outside the project root.
- Edit with the edit tools only (no scratch scripts that rewrite files). No sub-agents. Before the report, remove what you created under `.tmp/` except small cited files.
- Never open, list or search `.secrets/`. The gold set `dataset/real_dataset/` is read only and not needed here.

## Task brief

- **Task name:** T-007a decode and storage follow-ups.
- **Responsible role:** developer.
- **Task difficulty and assigned model:** medium; Claude Code, Sonnet 5.5.
- **Reasoning effort and reason:** high (resume correctness and the owned-folder guard).
- **Current status:** not started. `main` is `c1f8173` (T-006 + T-007 and T-005c merged; CI window 11 green on both systems and both Pythons).
- **What was already done:** the items were found by the reviewers and recorded; nothing is fixed.
- **Constraints and security cautions:** recall first (R-001): no item may turn a readable image into a removal; containment of both roots and the owned-folder guard must not weaken.
- **What must not be repeated:** the review rounds of T-006 + T-007 and T-005c (their findings are fixed and proven; do not reopen them unless an item here touches the same lines, and then say so).

## Step 0

(to be written by the developer)
