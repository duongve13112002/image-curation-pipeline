# T-020d: A4 on a public concept-labelled dataset

## Brief header

- **Goal:** run experiment A4 (SigLIP 2 against Qwen3-VL-Embedding-2B) a second time on a downloaded public dataset labelled by concept, with enough groups for the pre-registered rule to decide (decision 163), the user's gold staying the primary evidence.
- **Done check:** phase 1 (scout): a ranked shortlist in `.tmp/T-020d/scout.md` with every number verified from a primary source; phase 2 (build and run, separate brief): the dataset in the project under the configured data root with a note (URL, revision, licence, SHA-256), the A4 report under `evidence/a4-public/`.
- **Scope:** phase 1 reads the web only; phase 2 scope is set in its own brief.
- **Out of scope:** changing the profile default (SigLIP 2 stays unless the user decides otherwise, decision 158); the user's gold folders (read only).
- **Output:** scout reply under 20 lines; details in `.tmp/T-020d/scout.md`.
- **Step budget:** about 60 tool calls for the scout.
- **Run limit:** scout 60 minutes; no download, no GPU, no paid call.
- **Trivial:** no.

## Task brief

- **Task name:** T-020d, A4 on a public dataset. R-IDs: R-004, R-007, R-008.
- **Responsible role:** scout (phase 1), then dev (phase 2).
- **Task difficulty and assigned model:** scout: Claude Sonnet 5.5, medium effort.
- **Reasoning effort and reason:** `medium`: web research with primary-source verification.
- **Preloaded skills:** `handoff-report`.
- **Current status:** scout brief written.
- **What was already done:** T-020a ran A4 on the gold (no winner; 19 dev groups); T-020b made the main embedding a profile choice and added the pinned split and A4 options; T-020c analyses run 1 on CPU.
- **Expected output:** see the brief header.
- **Constraints and security cautions:** downloads only within decision 162 (at most 30 GB in total, into the project, Git-ignored, read only, recorded in a note); licences recorded, not blocking (decision 4); every number from a primary source (R-008, decision 161); never assume a dataset's size, class count or licence from memory.
- **What must not be repeated:** a guessed dataset statistic.
- **Ignored evidence paths:** None: the scout reads public pages only.

### Research required before code

Listed in the scout brief: the dataset's image count, class count, per-class image counts, class names and descriptions, licence, download size, file format and host (with revision pinning).

### Configuration impact

None for the scout. Phase 2 lists the data root and ground-truth source keys it uses.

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
