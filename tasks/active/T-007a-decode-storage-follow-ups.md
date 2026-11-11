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

Written 2026-11-11 by the developer (Claude Code, Sonnet 5.5, effort high). Read only so far: no source, test or document is edited. Scratch (`.tmp/T-007a/`, three small probe scripts) is removed before the report; the two probes quoted below are the only evidence kept.

### 0.1 Citations checked (every line of the brief read in the code)

| Brief citation | Result |
|---|---|
| `T-006-T-007-decode-pass.md` lines 449-451 (N1 to N6); `T-005c` Review record N1, N2 | right |
| `analyse.py:282` `except cv2.error: return None` | right; `None` then ends in `NON_IMAGE` at `analyse.py:268` |
| `shard.py:77` `_transient`, used at `:101` (`resume_check`), `:113` (`_holds_undecided_rows`), `:213` (`sweep_orphans`) | right. **Fourth use the brief does not name:** `index.py:91` (`write_index` wraps `resume_check` in `retry_permission_error`), fed by `run.py:217-228` (`wait_s`, `retries`) and `retry.py` (the helper). Same workaround, same item 8 |
| `layer.py:466` public `open_writer` without `_not_owned` | right (`delete` `:452`, `remove_empty_dir` `:458` have it) |
| `test_pool.py:147` 8.0 s start bound | right |
| `listing.py:3`, `S0-integrity.md:25` say depth-first on `posix` | right. `posix.py:222-229` (`_level`) walks in full-key order, `layer.py:106,422` document it |
| `index.read_current_rows` | `index.py:112` |
| `PoolError` text | `pool.py:268`; reached from `_on_death`, which `pool.py:226-229` also calls for a worker the **start limit** killed |

Further stale places found by the sweep (item 7): `S0-integrity.md:21` ("see the layer follow-up in the task report" for `key_refused`); `docs/note/N124-...md:19` ("the stage retries ... follow-up for the storage layer"); `docs/test-plan.md:13` ("retry of a transient PermissionError on a state file"); `docs/execution.md:30` and `contracts/README.md:55` ("a failed or interrupted pass writes no index, so a reader is never given a half-finished listing": untrue for an older index, which is exactly D-N1); `shard.py:78-80` and `retry.py:1-2` ("the layer does not retry its reads": no longer true). Already correct: `execution.md:28`, `contracts/README.md:143`, `storage-backends.md:157,168,170`.

### 0.2 Research evidence

| Question | Source (file:line, installed version) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| How does the Pillow path treat an image above twice the pixel limit? | `analyse.py:122-126` (`except Image.DecompressionBombError` at open) and `:160-166` (at load); `_header_size` `:89-100` lifts the limit, reads only the header | raw | Status `too_large`, `decoder="pillow"`, `format`, `width`, `height` from the header, no features, no thumbnail, `problem` null. It is a hard fact (R-003), never a removal by itself | source-verified |
| How does OpenCV report an image it refuses for size, and can the header be read without decoding? | Probe run in the project `.venv`, `cv2` 5.0.0 (`requirements-cpu.txt:55` pins `opencv-python-headless==5.0.0.93`), `OPENCV_IO_MAX_IMAGE_PIXELS=1000`, 100x100 images of `.pfm .hdr .png .bmp .webp .jp2 .tiff`: **every** `cv2.imdecode` raised `cv2.error` with `code=-215`, `err='pixels <= CV_IO_MAX_IMAGE_PIXELS'`, `func='cv::validateInputImageSize'`, `file=...loadsave.cpp`, `line=79`; the message carries **no width or height**. `IMREAD_REDUCED_*` refuses the same way (size is validated before any reduced decode). No Python call reads a header only (`dir(cv2)`: `imdecode`, `imdecodemulti`, `imdecodeanimation`, `imcount` (file name), `imreadWithMetadata`...). Pillow cannot read the header either: it raised `UnidentifiedImageError` on the `.pfm` and `.hdr` bytes (that is why the file reached the fallback) | raw | Size cannot be learned without decoding for an OpenCV-only format. Header read by project code would mean one hand-written parser per format (out of the spirit of AGENTS.md section 10: no per-format rules) and is not proposed. The refusal itself is structured (`.code`, `.func` attributes, no message matching) | experiment (installed 5.0.0) |
| Which calls does the layer's read retry cover? | `posix.py:174-184` (`_retrying`, on `PermissionError`, Windows only when `retry_permission` is `None`), `:186-196` `read`, `:198-211` `read_range`. `stat` `:213-220` is **not** retried; nor are `list_pages` and `delete`. The input view passes `retry_permission=False` (`layer.py:392`) | raw | Covered: `read`, `read_range` of the data root. Not covered: `stat` | source-verified |
| Does `stat` of a state file fail while `os.replace` swaps it (the only call of the three that the layer does not retry)? | Experiment `.tmp/T-007a/statrace.py` (Windows 11, Python 3.12.10): one thread replaces a 600-byte file in a loop (29,340 `PermissionError` on the replace itself), two threads `os.stat` it (765,109 calls), two threads `open` + `read` it (88,446 calls), 15 s | raw | `os.stat`: **0** errors in 765,109 calls; `open`: 8,955 errors (10.1 %). Confirms `implementation-notes.md:13` (no `stat` failure observed) with a far larger sample | experiment (Windows only; Linux has no sharing violation) |
| Order of shard commit and index write in the pass | `run.py:201-202` (`_write_indexes` only after every consumer joined and `not errors`), `run.py:215-229`; `shard.py:144-211` (the shard state file is written by `ShardWriter.commit`, `shards.py:152`, at the end of the `with`); `index.py:79-98` | raw | Shard commits first, then the index. A kill between the last shard commit and `write_index` leaves the **old** index state file in place; `read_index` (`index.py:101-109`) and `read_current_rows` (`:112-123`) check only that every shard the old index names still has its listed attempt id, so shards added after the old index are invisible and nothing raises | source-verified |
| What does `sweep_orphans` delete (item 3)? | `shards.py:298-374` | raw | Only attempts that the state file of that (stage, shard) does not name, older than `storage.write.orphan_min_age_s` on the store clock, and only once the state file itself is older than that age; temporaries `...<shard>.json.<hex>.tmp`. It never touches another shard id or stage, so sweeping the index shard deletes nothing of the decode shards (decision 107 holds) | source-verified |

### 0.3 Unknowns and failure modes

1. **D-N1 design.** A reader cannot know the new listing, so staleness must be recorded on shared storage before the first change commits (decision 92: no process-local state may decide it). The marker must be one small commit through the layer, safe if two consumer threads write it (the layer gives "exactly one writer's complete list", `shards.py:5-9`), and must not make a no-change rerun rewrite the index (existing tests assert `indexes == {source: False}`).
2. **D-N2.** Size cannot be learned (table above). The honest outcome is `too_large` with no format and no size, the same shape as a Pillow bomb whose header could not be read (`analyse.py:97-98` returns `None, None, None`). Any other `cv2.error` is today also `non_image`, which is a verdict from an exception.
3. **Item 8.** `stat` is the only uncovered call, and it did not fail in 765,109 tries; `stage-side` `runtime.retry_limit` then stops meaning "state-file reads" and the tests that inject a `PermissionError` at `resume_check` and `sweep_orphans` (`test_pass.py:313-353`) test code that no longer exists.
4. **Item 10.** Existing tests seed state and shard files through the public `store.open_writer` (`test_storage_owned_names.py:38`); the guard breaks that seeding, so it moves to `store.backend.open_writer` (the layer's internal path). `ground_truth/build.py:221` writes under the output root; the F1 fix already refuses an owned output root, to be re-checked in the build, not changed.
5. **CI-slow machines** (item 4): any fixed number of seconds is a margin; the pool already takes a `clock` argument (`pool.py:99`), which makes the test independent of speed.
6. `tests/ground_truth` is not in the two named trees; it is not run (out of scope) and its one `open_writer` call is argued, not tested.

### 0.4 Questions (ranked by impact; defaults are taken unless the PM answers otherwise)

1. **D-N1: how is the stale index made impossible to read silently?** Recommended: **a lazy "open" marker.** Before a non-skipped shard of a source writes, `ShardRunner.run` calls `index.mark_open(store, stage_hash, source_id)`: if a committed, non-open index state exists it commits the same index shard again with one file `pass_index_open.json` (no table); `read_index` raises `IndexStale("a decode pass over this source started and did not finish")` when it sees that file; the final `write_index` replaces it. A pass that changes nothing writes no marker (the index stays byte-identical, `indexes == False`). Cost: one `read_state` per redone shard plus one tiny commit per source per changing pass. Alternatives dropped: (a) marker on every pass (a no-op rerun would make the index unreadable while it runs and always rewrite it); (b) the reader compares against a fresh listing (a second full listing per read, and the reader would need the source root); (c) writing the index first (attempt ids are unknown until the shards commit, and the contract changes).
2. **D-N2: what happens to a `cv2.error` that is not the size refusal?** Recommended: `unprocessed` / `decoder_exception` (not `non_image`, not in `REDO_PROBLEMS`, decision 102: never a removal), the same answer the Pillow path gives to an unexpected plugin error (`analyse.py:133`). Only OpenCV's `None` return stays `non_image`. The size refusal is told apart by the structured field `cv2.error.func == "cv::validateInputImageSize"` (class `artifact-bound`: the pinned 5.0.0.93, evidence in N125); if a future OpenCV renames it the result degrades to `unprocessed`, never to `non_image`. Without this change a size refusal would need either that field or message matching.
3. **Item 8: remove `_transient`, `retry.py` and the index wrapper completely?** Recommended: **yes, all four uses.** Per call: `resume_check` = `read_state` (`stat` uncovered but 0 of 765,109, then `read` `posix.py:194` covered) plus one `stat` per listed file (never replaced, attempt folders are unique); `_holds_undecided_rows` = `open_parquet` -> `open_listed` -> `read_range` `posix.py:209` covered, and it already treats any `OSError` as "redo" (`shard.py:91`); `sweep_orphans` = `read_state` as above, and its failure is reported, never fatal (`shard.py:217`); `write_index`'s `resume_check` as the first. Keeping the helper only for the `stat` would retain code for a failure never observed. The remaining assumption stays recorded in `implementation-notes.md` (Linux has no sharing violation at all).
4. **D-N6: new key or documentation?** Recommended: **documentation only, no new key, no rename.** The documents already say it (`curation.example.yaml:35` "thumbnail AND the working size", `S1-features.md:17`, `contracts/README.md:51`); what is missing is the comment where the key is read (`settings.py:66`, `analyse.py:214`) and one pass-level test that the working-size features follow the key. A second key would add schema, example, audit rows and tests for a filter that experiment A8 treats as one variable, and fitted S1 thresholds (R-004) are calibrated on the pair as it is.
5. **D-N3: sweep or only bound?** Recommended: **sweep** the index shard (`sweep_orphans(INDEX_STAGE, sid)`) after every index write attempt, in a `finally`, guarded like the shard housekeeping (reported in `PassReport.index_notes`, never failing a finished pass). Bound: at the end of pass N the previous attempts are younger than `orphan_min_age_s` and stay; pass N+1 removes them; a write that fails every time leaves at most the one young attempt of the failing run until the next run's sweep. Decode shards are not touched (decision 107).

### 0.5 Plan (each step ends with its own check; one in progress at a time)

| # | Step | Finish check |
|---|---|---|
| 1 | **Item 10 + 11** (`layer.py`, `tests/storage`, `docs/storage-backends.md`): `_not_owned(key, "write")` in `open_writer` (message names the verb; suffix about `sweep_orphans` only for delete/remove); list of every public write or remove call of `Storage` in this file; move the seeding in `test_storage_owned_names.py` to `store.backend.open_writer`; new tests: every `FILE_SPELLINGS` entry refused by `open_writer` with nothing written, link alias refused, `registry2`/`out/registry` still writable; the S-N2 sentence | new tests fail on `main` (no refusal), pass now; `tests/storage` once |
| 2 | **D-N1 + D-N3** (`index.py`, `run.py`, `shard.py`): marker, `IndexStale` in `read_index`, `read_table` instead of own `open_parquet` in both readers (item 9), sweep of the index shard, `PassReport.index_notes` | test: kill window by a labelled injection (`_write_indexes` raises after the last shard commit), a trailing shard added: `read_current_rows` raises `IndexStale` (returns the old rows on `main`), then a resume writes the index and returns all rows; a no-op rerun writes no marker; moved store clock: after the third pass the index shard has one attempt folder and every decode shard attempt is still there |
| 3 | **Item 8** (`shard.py`, `index.py`, `run.py`, delete `retry.py`; rewrite `test_pass.py:313-353`): remove the stage retry; replace the three double tests by (i) a test that a `PermissionError` is no longer retried by the stage (reason: the layer owns it), (ii) a labelled injection **below** the layer (`open` of the state file raises twice, backend forced `retry_permission=True` so the line is the same on Linux) showing the pass still completes | tests pass on Windows; the Linux outcome written below |
| 4 | **D-N2** (`analyse.py`, `docs/note/N125`): size refusal -> `too_large` (`decoder="opencv"`, no format/size), other `cv2.error` -> `unprocessed`/`decoder_exception` | tests with a real `.hdr` or `.pfm` above twice a small `integrity.max_image_pixels` in a real worker (fails on `main`: `non_image`), a non-default limit flipping the result, a raised non-size error giving `unprocessed` (labelled double of `cv2.imdecode`) |
| 5 | **D-N4 + D-N5** (`pool.py`, `test_pool.py`): manual `clock` so the first worker's start bound expires only when the test advances it; `PoolError` names the cause (`exited before becoming ready` / `not ready within integrity.worker_start_timeout_s (N s)`) | both start-failure tests assert the cause text; no wall-clock margin left in the slow-start test |
| 6 | **D-N6 + item 7 + item 9 write-up** (`settings.py`, `analyse.py` comments, `listing.py`, `S0-integrity.md`, `execution.md`, `contracts/README.md`, `N124`, `test-plan.md`, `implementation-notes.md`): corrections listed in 0.1; item 9 table | grep sweeps re-run and pasted; documents agree with the code |
| 7 | Checks, once on the final bytes: `tests/stages` then `tests/storage` (each one `test_slot.py` call, `-n 2`), `ruff check src tests`, `ruff format --check src tests`, `python -m mypy`, schema export `--check`; 5-10 mutants on changed lines in a scratch copy; `.tmp/T-007a` cleaned | the done check (1) to (7) |

**Item 9 (decided now, written up in step 6):** the decode pass already reads data through public calls only (grep: no `_backend`, `stat_path`, `os.*` on storage). The public calls of T-005c that apply: `Storage.read_table` in `index.read_index` and `index.read_current_rows` (removes the `with`/`ParquetFile` code and gives a named `StorageError` on a bad body); **kept** `open_parquet(...).read(columns=["status","problem"])` in `_holds_undecided_rows` because `read_table` reads every column (the projection avoids the wide columns); `list_pages(shallow=True)`, `stat`, `local_root` have no use (the pass lists the whole root in order through `ReadOnlyView.list_pages("")`; `store.settings.posix.replace_retries_backoff_s` goes away with step 3).

**Retained literals in the changed path (class):** `OPEN_FILE = "pass_index_open.json"` and the marker digest text (`protocol-bound`: file names inside a layer shard); `"cv::validateInputImageSize"` (`artifact-bound`: pinned OpenCV 5.0.0.93, N125); `KILL_GRACE_S`, `PARENT_POLL_S` (`safety-bound`, unchanged); `QUEUE_POLL_S` (`safety-bound`, unchanged); the manual clock and virtual 8.0 s in `test_pool.py` (`test-only`).

### 0.6 Configuration impact

No new profile key, so no change to the profile model, example profiles or the exported schema. Keys whose reading changes: `runtime.retry_limit` (no longer read for state files; still read by `reading.py:40` and `pool.py:109`: its override and refusal tests exist, `test_settings.py:51,115`), `storage.posix.replace_retries.*` (read by the layer only; the stage stops reading `replace_retries_backoff_s`), `integrity.max_image_pixels` (now also decides the OpenCV refusal outcome: new non-default override test, refusal test exists), `integrity.worker_start_timeout_s` (appears in the error text; override test `test_pool.py:127`, refusal test exists), `paths.thumb_resample` (documentation only). The full row-by-row Configuration audit goes in the final report.

### 0.7 Pre-mortem

**D-N1: how a reader can still see a stale index.**
- *Kill before the marker commits:* the marker is written before the shard's own `shard_writer` opens, so no shard of this pass has committed; the old index is still exactly true. A kill during the marker's commit leaves the old state file (the commit point is the single atomic state write).
- *Two consumer threads:* each commits its shard only after it has seen an open marker or committed one itself; two markers collapse to one state file (layer rule, decision 92). A reader between them sees the old index with no shard of this pass committed, or the marker.
- *A shard changed and the index lists its old attempt:* `IndexStale` already (attempt id differs); the marker only adds the case "shards added".
- *`runtime.resume: false`:* the marker decision reads the state file directly, not `resume_check`, so it still fires.
- *A listing that shrinks by whole trailing shards, nothing else changing:* no shard is non-skipped, so no marker; the committed shards and the old index agree, and the new index is written at the end of the pass (a kill before it leaves an index that is consistent with every committed shard, because no committed shard is newer). Documented as the boundary: "older listing than the committed shards" means older than a *shard*, not older than the file system.
- *Two processes writing the same source:* outside decision 92 (one writer per shard), `not_run`, as in the T-006 acceptance.
- *The marker itself unreadable (`StateFileError`):* the reader raises it (not silent); the next pass's final write replaces it.

**Item 10: which spelling or call could still reach an owned folder.**
- Spellings: first component compared case-folded (`is_owned_key`, 27 spellings of the T-005c delta retest) and, on posix, by where the key resolves (links and junctions, `fspath.resolve`). The same `_not_owned` is reused, so `open_writer` can never be weaker than `delete`.
- Calls: `Storage.backend` is a public attribute and its `open_writer`/`delete` are unguarded: a caller who reaches for it is outside the layer's contract (the layer's own writers use it). Not fixable without hiding the attribute (a refactor of every layer module); recorded as a known limit in `storage-backends.md`, not hidden.
- Check-then-use race: a link created between the resolve and the open (same limit as `delete`; the data root is the layer's own).
- Windows 8.3 short names: no short name exists on the test volume (known limit F4, unchanged).
- Writes in the sweep list that are by design under owned folders: `shard_writer` (`shards/...`, validated stage and shard ids), `close` (`registry/storage/<run>/`), `store_time` (`registry/clock/`), `Storage.open` probes (`registry/probes/`): all internal, none takes a caller's key.

**Public calls of `Storage` that write or remove (item 10 sweep):** `delete` (guarded), `remove_empty_dir` (guarded), `open_writer` (**to guard**), `shard_writer` (owned names only), `sweep_orphans` (deletes only below the layer's own names), `store_time` (`registry/clock/`), `close(run_id)` (`registry/storage/`), `map_writes` (runs the caller's function: no storage call of its own), `local_root` and `stat_path` (return a path: a caller can write through it; documented "for tests and tools"). Read-only and `ReadOnlyView`: no write call.

### 0.8 Platform lesson: what I will write per test (Linux and Python 3.11 are `proven by next CI run`)

Written line by line in the final report for every added or changed test; the decisions already known:
- Item 10 tests: `_not_owned` and `is_owned_key` have no `os.name` branch; on Linux `registry`/`Registry` are different folders but both are refused (stricter, documented at `layer.py:449-451`); the link test reuses `make_dir_link` (skips when the account cannot create links).
- D-N1 and D-N3 tests: backend-neutral (layer commit protocol); the moved store clock is `monkeypatch` of `store.store_time` (documented seam, `layer.py:248`); no Python-version call.
- Item 8 tests: the layer retries on `os.name == "nt"` only (`posix.py:177`); the test forces `retry_permission=True` on the backend so Windows and Linux take the same path; the tests that assume the stage retries are deleted, not skipped.
- D-N2 tests: `.hdr`/`.pfm` are OpenCV's own codecs (no external library), identical in the headless wheel on Linux; the pixel guard is set per process from the profile before `import cv2` (N125), so the test runs the real worker (`spawn`, the same on both systems).
- D-N4 test: manual clock, so no wall-clock margin on any system; the hang is a sleep the pool kills, as before.
- Existing skipped tests (`test_pass.py:610`, `test_storage_input_keys.py:250,268,301`) assert nothing I change; the Linux-only ones passed in CI window 11.

**Stop here: waiting for the PM to approve the plan (or answer questions 1 to 5).** If the PM is away, the recommended answers stand and are logged as "PM decision pending user review" in the final report.

## Build (2026-11-11, after the PM approved Step 0; answers 1 to 5 as recommended, PM decisions pending user review)

### Steps (two lines each)

1. **Items 10 + 11.** `Storage.open_writer` now calls `_not_owned(key, "write")` (`layer.py`, same guard and spellings as `delete`; the message names the verb and points to `shard_writer`); the seeding of `test_storage_owned_names.py` moved to `store.backend.open_writer`. 5 new test functions (24 cases) in `test_storage_owned_names.py`; `storage-backends.md`: interface row, known limit `Storage.backend`, S-N2 sentence. Next: D-N1.
2. **D-N1 + D-N3 + item 9.** `index.py`: `mark_open`, `OPEN_FILE`, `OPEN_DIGEST`, `is_open_marker`, `sweep_index`; `read_index` raises `IndexStale` on the marker and both readers use `Storage.read_table`; `ShardRunner.run` calls `mark_open` before a non-skipped shard writes; `_write_indexes` sweeps the index shard in a `finally` and records `PassReport.index_notes`. 7 new tests (kill points, two threads, no-op rerun, marker unit, two sweep tests) in `test_index_and_resume.py`.
3. **Item 8.** `_transient`, the `_wait` plumbing, the index wrapper and every import of `retry.py` removed (`write_index` lost `retries`/`wait_s`); the file is now a docstring only because a worker cannot delete a tracked file (the PM deletes it). The three double tests of `test_pass.py` replaced by two real ones plus the adapted sweep test; [N126](../../docs/note/N126-state-file-read-during-replace.md) holds the measurements.
4. **D-N2.** `analyse.py`: `CV_TOO_LARGE`, `CV_UNSUPPORTED`, `CV_SIZE_REFUSAL_FUNC`, `_is_size_refusal`; `_opencv_decode` classes the `cv2.error`; `_fallbacks` returns the `too_large` facts. 5 new tests in `test_facts.py` (real worker, override, plain text, double, pin in a fresh process); N125 updated.
5. **D-N4 + D-N5.** `pool.py`: `_on_death(..., start_limit_hit)` names the cause; `test_pool.py`: `ManualClock` double, both start-failure tests assert the cause.
6. **D-N6 + item 7.** Comments at `settings.py` and `analyse.py`; pass-level test `test_the_thumb_resample_key_also_drives_the_working_size_features_and_the_stage_hash`; wording corrected in the places of the sweep below.
7. **Checks** (below), mutants (below), scratch cleaned.

### Research evidence added during the build

| Question | Source | Finding | Class |
|---|---|---|---|
| Does a size refusal reach the stage as a structured field? | probe of Step 0.2, repeated by the test `test_the_size_refusal_function_name_is_what_the_installed_opencv_reports` (fresh process, installed `cv2` 5.0.0) | `exc.func == "cv::validateInputImageSize"`, `exc.code == -215` | experiment (this build) |
| `pytest` puts `pythonpath = ["src"]` of the nearest `pyproject.toml` before `PYTHONPATH` | my first run of "the tests against main's files" passed against the worktree's sources | a scratch copy needs its own `pyproject.toml` (the mutant and main runs below have it) | experiment |
| Can the sweep of the index shard remove the attempt the index points to, also when two passes of different runs overlap? | `shards.py:333` (the attempt the state file names is skipped), `:335` (an attempt whose newest file is younger than `orphan_min_age_s` stays: a pass in flight), `:339-345` (the state file is read again right before each removal; an attempt committed meanwhile is skipped), `:346-349` (a superseded attempt stays until the state file naming its successor is older than the age); layer tests `tests/storage/test_storage_sweep.py:49` (a commit between the sweep's read and its listing is never swept) and `:148` (a named attempt is never removed however old) | **It cannot**: run B's attempt is young while it is written and, once committed, is the named one that run A's sweep skips after re-reading the state file; what run A removes is only an attempt no state file names and that is older than the age on the store clock. The one residual is a profile that sets `orphan_min_age_s` below the longest gap between two files of one attempt (the layer's documented requirement, `storage-backends.md` Orphan sweep) | source-verified + layer tests |

### Item 9 table (public calls of the layer in `src/curation/decode/**`)

| Place | Own code before | Public call | Decision |
|---|---|---|---|
| `index.read_index`, `index.read_current_rows` | `with store.open_parquet(...) as pf: pf.read()` | `Storage.read_table(state, key)` | **moved** (removes the `with`, gives a named `StorageError` for a bad body; no behaviour change for a good file) |
| `shard.ShardRunner._holds_undecided_rows` | `open_parquet(...).read(columns=["status","problem"])` | `read_table` | **kept**: `read_table` reads every column; the projection avoids the wide ones; its `except (StorageError, OSError, ValueError)` already covers both error families |
| `listing.list_source` | `ReadOnlyView.list_pages("")` | `list_pages(shallow=True)` | not applicable: the pass needs the whole listing in order |
| `reading.py`, `run.resolve_root`, `shard.read_thumbnail` | `view.read_range`, `store.project_root`, `store.open_listed` | `stat`, `local_root` | not applicable (no stat or local path is needed); no private access found: grep of `_backend`, `stat_path`, `os.` on storage objects in `src/curation/decode` is empty |
| `shard.py:74-75`, `run.py:217-218` | `store.settings.posix.replace_retries_backoff_s` | | **removed** with item 8 |

### Item 10: public `Storage` calls that write or remove

`delete` (guarded since T-005c), `remove_empty_dir` (guarded), `open_writer` (**guarded now**), `shard_writer` (writes below `shards/` and `registry/state/` with validated stage and shard ids: the layer's own), `sweep_orphans` (deletes only below the layer's own names), `store_time` (`registry/clock/`), `close(run_id)` (`registry/storage/<run>/`), `Storage.open` (probes under `registry/probes/`), `map_writes` (runs the caller's function: no storage call), `local_root` and `stat_path` (return a path, documented for tests and tools). `ReadOnlyView` has no write call. Known limit, not fixed (PM instruction): `Storage.backend` is public and its `open_writer` and `delete` have no guard. `src/curation/ground_truth/**` is untouched: its `store.open_writer(f"{crawl}/{entry.dest}")` (`build.py:221`) writes below the output root, which the builder already refuses when it is `registry` or `shards` (T-005c F1); `tests/ground_truth` 220 passed, 1 skipped.

### Sweeps (item 7), pasted after the corrections

- `grep -rn -i "depth-first|backend's order|backend's own order" src/curation/decode docs contracts/README.md`: one hit, `docs/implementation-notes.md:39`, my own sentence that says the order is the storage layer's full-key order.
- `grep -rn -i "stage retries|retries its reads|does not retry its reads|layer follow-up|follow-up for the storage" src/curation/decode docs contracts/README.md tests/stages`: no hit after the correction of `S0-integrity.md:31`.
- `grep -rn "retry_permission_error|decode.retry|from .retry|_transient" src tests`: no hit (the file `retry.py` is a docstring only).
- Corrected: `listing.py` docstring, `S0-integrity.md` the `too_large` row (18), 21 (`read_failed`, `key_refused`), 25 (order), 31 (failure modes); `execution.md` (pass index, worker start cause); `contracts/README.md` (index paragraph; the `thumb_resample` sentence was already right); `N124` line 19; `N125`; `test-plan.md` row; `implementation-notes.md` (listing order line, new T-007a block). Already right and unchanged: `execution.md:28`, `contracts/README.md:143`, `storage-backends.md` input-name and read-retry paragraphs.

### New tests that fail on `main` and pass now (done check 1)

Run against main's (`c1f8173`) `layer.py` and `analyse.py` in a scratch copy with its own `pyproject.toml`: **23 failed, 9 passed** of the 32 selected. Item 10 (20 cases): `test_open_writer_refuses_the_owned_folders_in_every_case_spelling[posix|object-*]` (16 cases), `test_open_writer_cannot_overwrite_a_file_through_a_link_into_an_owned_folder[registry|shards]`, `test_open_writer_refusal_names_the_verb_and_the_way_to_write_a_result[posix|object]` fail. Item 2: `test_an_image_only_opencv_reads_above_twice_the_limit_is_too_large_like_the_pillow_path` (gets `non_image`), `test_an_opencv_error_that_is_not_the_size_refusal_is_unprocessed_never_a_verdict`, `test_the_size_refusal_function_name_is_what_the_installed_opencv_reports` fail (the 9 that pass are the unchanged behaviours: the override test, the plain text `non_image`, the old tests). Item 1: the new tests import `mark_open`, `OPEN_DIGEST` (new API), so on `main` the file cannot even be imported; the behaviour is shown by mutants M2 (`mark_open` does nothing, i.e. `main`'s behaviour) and M4, both killed by `test_a_pass_killed_after_the_last_shard_commit_and_before_the_index_write_is_never_read_silently` (the old index is returned without a raise).

### Platform lesson: Linux and Python 3.11, per test (all "proven by next CI run")

Only Windows with Python 3.12.10 was run. Nothing below uses a `sys.version_info` branch or a Python 3.12-only API (`ruff` target and `mypy` use 3.11).

- **`test_storage_owned_names.py` new tests.** `_not_owned` has no `os.name` branch (`layer.py:433`). Linux, case-sensitive file system: `is_owned_key` (`keys.py`) compares the first component case-folded, so `Registry/...` is refused although it is another folder there (documented stricter rule, `layer.py` docstring of `delete`); the "not overwritten" assertion reads the seeded files through `store.backend.read`, which is the same on both. Link test: `make_dir_link` creates a symlink on Linux (a junction or symlink on Windows) and `_not_owned` resolves through it (`fspath.resolve`, `layer.py:437-440`): refused; it skips when the account cannot create links, as before. `test_open_writer_still_writes_names...`: only the first component counts, `out/Shards/a.bin` writes on both. Seeds go through `store.backend.open_writer`, no OS difference. `[object]` cases use moto, unchanged.
- **D-N1 tests (`test_index_and_resume.py`).** Backend-neutral: the layer's commit protocol only. `KeyboardInterrupt` is raised inside `ShardWriter.commit` in a consumer thread and is caught by `except BaseException` (`run.py:174`) on every OS and Python; in the main thread (`_write_indexes` double) it propagates through the `finally` (`run.py:203-208`). The listing is full-key order on Linux too (`posix.py:222-229`), so `d/` lists after `c/` and the old two shards are unchanged (their size and mtime are not touched: `write_tree` only creates new files). The hard-coded `4` in `plan_shards(..., 4)` is the test profile's `runtime.shard_size` (test-only).
- **D-N3 tests.** `store.store_time` is replaced on the instance (`shards.py` calls `store.store_time()`), so ages are computed with the shifted store clock against real mtimes: no OS call; keys use `/` on both OSes, so `attempt_dirs` is the same.
- **Item 8 tests (`test_pass.py`).** The layer retries when `os.name == "nt"` or when `_retry_permission` is forced (`posix.py:177`): the test forces it, so Linux takes the Windows line. `open` is replaced in the module namespace of `posix.py` (`raising=False`; the module calls the bare name at `:190` and `:204`), a state file is any path ending `.json` (`registry/state/decode/<id>.json` on both). The counter `posix.read.retries` is incremented by `call_with_retries` on both. `threading.local` and `monkeypatch` are version-independent. The permission test for `resume_check` asserts `1 <= calls <= prefetch_shards` (2): each of the two consumer threads stops after its first failure. The sweep test: `PermissionError` is an `OSError` (`sweep_index` and the housekeeping catch it) on both.
- **D-N2 tests (`test_facts.py`).** `cv2.imencode(".hdr", float32)` uses OpenCV's own Radiance codec (no external library); Pillow has no Radiance plugin, the test asserts that. A spawned worker sets the limit before `import cv2` (`analyse.py:73-74`; nothing earlier in the worker imports it), the same on Linux. **Risk named:** the value of `cv2.error.func` on the Linux wheel is not measured here; gcc builds print qualified names (`'cv::cvtColor'`) so it should equal the Windows one, and if it does not, `test_the_size_refusal_function_name_is_what_the_installed_opencv_reports` and the `.hdr` test go red on CI (the constant then needs the Linux value; the result in the meantime would be `unprocessed`, never `non_image`). The plain-text case relies on `cv2.imdecode` returning no image without raising on garbage (observed on Windows; Linux: next CI run).
- **D-N4/D-N5 tests (`test_pool.py`).** `ManualClock` starts at 1000.0; the first worker's bound is `1000 + 8.0`; `advance(7.9)` then `advance(0.2)` gives 1008.1 (floating point: at least 1008.0) so the kill happens only after the second advance, on any machine. The 1.2 s `sleep` is a negative check (it can miss a defect, never fail a correct pool). Spawn, `terminate` and the marker file are as in the earlier tests of this file (Linux covered by CI window 11). Message `0.5 s` comes from format `:g`, the same everywhere.
- **D-N6 test.** Only an inequality of BILINEAR and LANCZOS values on a 300x200 PNG downscaled to 48: Pillow's filters differ on both platforms; no frozen value.
- **Skipped tests that assert nothing I changed:** `test_pass.py:610` (Windows cannot create the name; the Linux row `key_refused` does not depend on this task), `test_storage_input_keys.py:250,268,301` and the `nt`-only storage tests (input-view rules untouched). Tests that used the removed stage retry on every OS (`flaky` on `resume_check` and `sweep_orphans`) were replaced, not skipped.

### Mutants (scratch copy `.tmp/T-007a/mut`, never in place; 10 of 10 killed)

M1 `open_writer` without `_not_owned`: killed by `test_open_writer_refuses_the_owned_folders_...`. M2 `mark_open` returns False at once: killed by `test_a_pass_killed_after_the_last_shard_commit_...`. M3 `read_index` ignores the marker: killed by `test_a_reader_notices_a_shard_replaced_...` and the kill-point tests. M4 no `mark_open` call in `ShardRunner.run`: killed by the same kill test. M5 no index sweep: killed by `test_superseded_index_attempts_are_swept_...`. M6 wrong `CV_SIZE_REFUSAL_FUNC`: killed by the `.hdr` worker test. M7 `_is_size_refusal` always True: killed by the double test. M8 other `cv2.error` back to `None` (`non_image`): killed by the double test. M9 start-limit flag removed: killed by `test_a_worker_that_hangs_before_ready_...` (message). M10 marker written even when no index exists (condition changed): killed by `test_the_open_marker_is_written_once_and_never_when_no_index_exists`.

### Checks (each once on the final bytes, Windows 11, Python 3.12.10, through `test_slot.py`)

- `tests/stages -n 2`: **272 passed, 1 skipped** (was 257 + 1 before; the new tests added, 3 double tests replaced).
- `tests/storage -n 2`: **562 passed, 3 skipped**.
- `tests/ground_truth`: **220 passed, 1 skipped** (one process). A first run with `-n 2` gave 34 failed and 20 errors, all `StorageKeyError ... 265 characters, over the Windows limit of 259`: my long `--basetemp` plus xdist's `popen-gwN` folder pushed the builder's paths over the limit; not a product defect and not touched. The serial run is the evidence.
- `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `125 files already formatted`; `python -m mypy`: `Success: no issues found in 115 source files`; `python -m curation.profile.export --dir contracts/schemas --check`: rc 0; `eol_check`: clean.
- Documents edited after those runs: only prose in `S0-integrity.md` (line 31) and this file.

### Configuration audit

No new profile key. Rows for every key whose reading changed and every literal added.

| Operational value or behaviour | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Class |
|---|---|---|---|---|---|
| Pixel limit that also decides the OpenCV refusal outcome | `integrity.max_image_pixels` (`settings.py`) | positive integer, refused when missing (existing) | `configs/curation.example.yaml` | override: `test_the_limit_is_the_profile_value_not_a_constant_for_the_opencv_refusal` (600000 flips `too_large` to `unprocessed`) and `test_settings.py`; refusal: `test_settings.py` | configurable |
| Retry of INPUT reads, worker restarts (no longer state files) | `runtime.retry_limit` | integer >= 0, sentinel refused (existing) | example profile | override `test_settings.py:51`, `test_a_permission_error_that_reaches_the_pass_is_not_retried_by_the_pass` (value 5, not applied to state files); refusal `test_settings.py:115` | configurable |
| Layer retry of a refused state-file read | `storage.posix.replace_retries.{max,backoff_s}` | existing storage validation | example profile | `test_the_layers_read_retry_absorbs_...` (max 3, backoff 0.0, two refusals per read) and `tests/storage/test_storage_read_race.py`, `test_storage_config.py` refusals | configurable |
| Age before the index shard's leftovers are swept | `storage.write.orphan_min_age_s` (read by `sweep_orphans`) | existing (`> 0`) | helper profile 60 s | `test_superseded_index_attempts_are_swept_...` (clock moved past 60 s) and `tests/storage/test_storage_sweep.py`; refusal in `test_storage_config.py` | configurable |
| Start bound named in the `PoolError` | `integrity.worker_start_timeout_s` | positive number (existing) | example profile | `test_a_worker_that_hangs_before_ready_...` (0.5 s) and the slow-start test (8.0 virtual s); refusal `test_settings.py` | configurable |
| One resize filter for thumbnail and working size | `paths.thumb_resample` | name of `PIL.Image.Resampling` (existing) | example profile (comment says both) | `test_the_thumb_resample_key_also_drives_...`, `test_settings.py:39`; refusal `test_settings.py:91-93` | configurable |
| `OPEN_FILE = "pass_index_open.json"`, `OPEN_DIGEST`, marker body | none | n/a | n/a | `test_the_open_marker_is_written_once_...` | protocol-bound (names inside a layer shard) |
| `CV_SIZE_REFUSAL_FUNC = "cv::validateInputImageSize"` | none | pinned against the installed OpenCV | n/a | `test_the_size_refusal_function_name_is_what_the_installed_opencv_reports` | **corrected in round 1 (F6): `artifact-bound`** (a spelling of one OpenCV build, not a protocol); value and pin changed by F1, see the Round 1 audit |
| `CV_TOO_LARGE`, `CV_UNSUPPORTED` markers of `_opencv_decode` | none | internal | n/a | `test_opencv_unsupported_pixel_type_is_unprocessed_not_a_verdict` and the double test | protocol-bound |
| Test literals (shard size 4 in the kill test, clock shift 10,000 s, 7.9 / 0.2 / 1.2 s, 700-px `.hdr`) | none | n/a | n/a | n/a | test-only |
| Removed literals/keys | the stage-side use of `replace_retries_backoff_s` | | | | gone |

### PM decisions pending user review (decision 78)

Answers 1 to 5 of the PM as given. Added by me, all small and reversible: (a) `retry.py` is a docstring-only file because I may not delete tracked files; (b) S-N2 wording is more exact than the brief: the sha256 check protects under `read.cache: scratch`, while `direct` ranged reads are not hashed (only `verify_shard` re-checks them); (c) `PassReport.index_notes` is a new public field and `write_index` lost its `retries` and `wait_s` arguments (only `run.py` called it); (d) `mark_open` writes nothing when no index exists or the index state file cannot be parsed.

### Noticed, not done

- `Storage.backend` is a public attribute whose `open_writer` and `delete` are unguarded (known limit, recorded in `storage-backends.md`).
- ~~`src/curation/decode/retry.py` must be deleted by the PM~~ (done by the PM at `5c96fb1`).
- `tests/ground_truth` with `-n 2` under a long basetemp exceeds the Windows path limit; use one process or a short basetemp (the builder's own limit message is right).
- The worker-side cost of D-N1 is one `read_state` per non-skipped shard (stat plus a small read) and one extra tiny commit per source per changing pass.
- `read_thumbnail` and the index readers have no retry of their own and never had one; they rely on the layer like the stage now does.

## Handoff

- **Current status:** all 11 items built and checked on Windows with Python 3.12; Linux and Python 3.11 are "proven by next CI run" with the reasoning above; the `func` value of the Linux OpenCV wheel is the one named risk. No Git write made; scratch under `.tmp/T-007a` removed except this file.
- **What was already done:** items 1 to 11, tests, mutants 10/10, notes N125 (updated) and N126 (new), documents of the scope.
- **What the next agent must do:** review (two families, one with probes: kill points of D-N1, spellings of item 10, the OpenCV classification); the PM deletes `retry.py`, commits, and reads the next CI run for the Linux lines.
- **What must not be repeated:** the review rounds of T-006 + T-007 and T-005c; a stage-side retry for state files; a message-text match on `cv2.error`; `-n 2` on `tests/ground_truth` with a long basetemp.

## Round 1 (QA feedback on `5c96fb1`: Claude Opus with probes PASS, Gemini static PASS; fix list F1 to F6 in one attempt)

Reviews read first: `.tmp/T-007a-review/review.md` (worktree) and `.tmp/T-007a/gemini-review.md` (main checkout, read only). Written BEFORE any code change of this round.

### Root cause, in my words

My build took one observation on one build (Windows, MSVC, OpenCV 5.0.0) and wrote it as a general fact in three places: the whole `cv2.error.func` string as the identity of the size refusal (the `cv::` qualifier belongs to the compiler's `__FUNCTION__`, not to OpenCV), "this function raises only for the pixel limit" (it also raises for width 0 and for a width above OpenCV's own cap: measured today, below), and "nothing earlier in the worker imports `cv2`" (spawn re-imports the parent's `__main__`, which may). I wrote "gcc builds print qualified names" from memory, without a source; the reviewer's opposite recollection is also a lead until CI runs, which is why the new code accepts both.

Measured again today in the project `.venv` (cv2 5.0.0, Windows, limit 400000 set before import; scratch probe removed):

| File | Result |
|---|---|
| 700x700 BMP (490000 px) | raised, `code=-215`, `err='pixels <= CV_IO_MAX_IMAGE_PIXELS'`, `func='cv::validateInputImageSize'`, `line=79` |
| `PF\n0 100\n-1.0\n` + 1200 zero bytes (width 0) | raised, same `func`, `err='size.width > 0'`, `line=74` |
| Radiance header `-Y 1 +X 2000000` | raised, same `func`, `err='static_cast<size_t>(size.width) <= CV_IO_MAX_IMAGE_WIDTH'`, `line=75` |
| plain text | returned `None`, nothing raised |

### Class sweep (a): outcomes decided from a property of a third-party exception or return value, `src/curation/decode/**`

"Differs" = another platform, compiler or library version. A row is a defect when the differing case yields a verdict instead of `unprocessed`.

| # | Place | Property used | Observed (build) | What may differ | Outcome when it differs |
|---|---|---|---|---|---|
| 1 | `analyse.py` `_is_size_refusal` (`:313-317`) | `cv2.error.func == "cv::validateInputImageSize"` | Windows, MSVC, cv2 5.0.0 | the `cv::` qualifier (compiler: `__FUNCTION__` vs `__func__`, assumption); the function also raises for width 0 and the width cap (table above) | **WRONG** (my claim): a different spelling gives `unprocessed` (safe), but the same function's other assertions give `too_large` (a verdict): F1 + F2. Fix: unqualified tail and the `err` expression |
| 2 | `_opencv_decode` `:304` | `cv2.imdecode` returned `None` means "not recognised": `non_image` | 5.0.0 Windows: plain text, truncated body, width-0 PNG all return `None` | a version that raises (then `unprocessed`: safe) or that returns `None` for a size refusal (then `non_image`: verdict). The pin test requires a raise, so such a build goes red | `non_image` only when `None` is returned; recorded as a limit: a file OpenCV recognises but cannot read also lands here (reviewer F5), wording fixed |
| 3 | `analyse` `:126-139`, `:166-182` | Pillow exception classes at open and at load | Pillow 13.0.0 (N120), Windows; CI window 11 Linux green | class names are stable across platforms; a version could change a class | an unlisted class falls to `except Exception` -> `unprocessed`; listed classes give `corrupt` / `truncated` only after the fallbacks were consulted and by a structural re-load (`_retry_truncated`), never by message. Pillow is pinned and in the stage hash. No change |
| 4 | `analyse` `:144` | `getattr(im, "n_frames", 1)` | GIF, APNG, WEBP, MPO, TIFF define it (Pillow 13.0.0) | a plugin without the attribute | `ok` with the first frame (keeps the image, R-001; not a removal). Platform independent. Noticed, not changed |
| 5 | `features.is_zero_variance` `:215-217` | structure of `Image.getextrema()` (tuple per band or one pair) | documented Pillow behaviour | a version changing the shape | an exception inside `_features` reaches `worker_main`'s catch-all -> `unprocessed` / `decoder_exception`: safe |
| 6 | `analyse._features` `:211`, `features.ai_marks`, `features.to_rgb` ICC | EXIF value type, metadata types, ICC error | Pillow 13.0.0 | types or errors | orientation `None`, no mark, `icc_unusable` with the image kept: never a verdict |
| 7 | `reading.read_and_hash` `:49-51` | `StorageKeyError` -> `key_refused`; `ObjectNotFound`/`StorageError`/`OSError` -> `read_failed` | the layer's own types; the input-name rule is OS-dependent by decisions 108 to 110 | OS error classes | both `unprocessed`; `read_failed` is redone (decisions 104, 106) |
| 8 | `shard._holds_undecided_rows` `:80` | `(StorageError, OSError, ValueError)` for an unreadable table | pyarrow `ArrowInvalid` is a `ValueError` | another pyarrow class | the error propagates: the shard fails loudly, no verdict |
| 9 | `pool.py` worker exit, `EOFError`/`OSError` of the pipe | process death | `multiprocessing` spawn | exit codes differ by OS | any death is attributed to the in-flight file: `worker_crash` / `decode_timeout`, `unprocessed` |
| 10 | `tables.py:92` | `UnicodeEncodeError` for a name that is not UTF-8 | stdlib; Linux only | n/a | backslash escapes, row kept |

Only rows 1 and 2 were wrong or overstated; 3 to 10 hold as written.

### Class sweep (b): third-party settings that take effect at import or first use

| Setting | Set where | Takes effect | Cases |
|---|---|---|---|
| `OPENCV_IO_MAX_IMAGE_PIXELS` | `analyse.configure_process` `:79`, just before `import cv2` | **once, when `cv2` is imported** (N125) | (1) **spawned worker**: a fresh interpreter, BUT `multiprocessing` spawn re-imports the parent's `__main__` as `__mp_main__`; a script that imports `cv2` at module top loads it with OpenCV's default (2^30 px) before `worker_main` runs: the guard is silently absent (F4; my "nothing earlier imports it" was wrong for this case). (2) **parent of a real pool**: `settings.ensure_decoders_available` (`:272`) and `run.library_versions` (`:72`) import `cv2` bare, no variable: harmless there (the parent never decodes) but a later in-process `configure_process` cannot set the limit any more. (3) **inline run** (`InlinePool.__init__` calls `configure_process` in the parent): works only when `cv2` is not loaded yet; the first import wins and a different limit later is not applied. (4) **tests**: some import `cv2` directly; whichever comes first in a pytest process decides |
| `Image.MAX_IMAGE_PIXELS`, `ImageFile.LOAD_TRUNCATED_IMAGES`, `warnings` filter | `configure_process` `:68-70` | at each `Image.open` / `load`, immediately | any import order is fine. `_header_size` and `_retry_truncated` flip the two globals for a moment: safe in a spawned worker (one file at a time), a race between threads of the inline test double only |
| `cv2.setNumThreads(1)` | `configure_process` `:82` | at the call, process-wide | fine in a worker; in the inline double it also changes the parent's OpenCV |
| `pillow_heif.register_heif_opener()` | `configure_process` `:73` | at the call, idempotent | no case |
| numpy / BLAS thread counts | nowhere (grep of `src` finds none) | n/a | the pass uses integer math and small arrays; no setting to get wrong |

Decision for F4: **refuse** where the limit cannot be in force (the pixel limit is a profile value, AGENTS.md section 5); proving it another way is not possible (OpenCV has no setter and no header read; N125). One helper in a new module `src/curation/decode/opencv.py` is the only place that imports `cv2` for the pass: it sets the variable, imports, and records the limit it imported with; `enforce=True` (worker, inline double) raises `OpenCVLimitError` when `cv2` is already loaded and the recorded limit is not the wanted one; `enforce=False` (the parent's availability check and version read) never raises and records the limit when it is the one that imports. How each path keeps working: spawned worker with a clean `__main__`: unchanged; spawned worker whose `__main__` imported `cv2`: refuses with a named cause that the pool shows in its `PoolError`; real-pool parent: `enforce=False`; inline run: first call imports with the limit (as before), later calls with the same limit pass, with another limit refuse; tests: `tests/stages/conftest.py` imports through the helper at start, so a test that imports `cv2` itself later changes nothing.

### Class sweep (c): sentences on Linux, Python 3.11 or overlapping passes in the documents of this task's scope and N124 to N126

| Sentence (file) | Evidence class | Says more than the evidence? |
|---|---|---|
| `execution.md:30`, `contracts/README.md:55`, `index.py` docstring: a reader "never gets the rows of an older listing silently" | source-verified + 37 kill points of one pass (reviewer) | **YES for overlapping passes**: F3 (reviewer's `probe_overlap.py`): run A's final write clears the marker while run B's shard is committed. Also an unparsable index state raises `StateFileError`, not `IndexStale`. Fix: state the limit |
| my Build text: the sweep "cannot" remove the attempt the index points to, also when two passes overlap | source-verified (`shards.py:333-349`) + layer tests | holds for the SWEEP (reviewer point 2); it does not cover the marker (F3). Wording kept for the sweep, scoped in the documents |
| `N125.md:4`, `:28`: "Linux `not_run`; the wheel is built from the same sources; the next CI run executes the pin" | experiment (Windows) + assumption | **YES**: same sources do not give the same `func` string (compiler). Fix: Windows value measured, Linux spelling `assumption` until CI, both accepted |
| `N125.md` first lines: "Over 2x the limit OpenCV raises `cv2.error`" and the T-007a block | experiment | also raised for width 0 and the width cap: fix |
| `S0-integrity.md:14`, `:18`: `non_image` "only" when "no decoder recognised the bytes"; `too_large` "same twice-the-limit rule" | experiment | **YES**: a truncated `.hdr` OpenCV recognises also gives `non_image` (`imdecode` returns `None`); the width cap is not the pixel rule. Fix |
| `S0-integrity.md:21`: a state file refused during a replace "is retried by the storage layer alone" | experiment (Windows) + argued (Linux) | slightly: on Linux the layer's retry is off because no refusal exists (argued). Fix: say Windows |
| `implementation-notes.md:52` (T-006 block, live): OpenCV above twice the limit is `non_image` | stale | **YES** (contradicts the code since T-007a). Fix |
| `implementation-notes.md:12` (T-007a block): "`retry.py` is a docstring-only file for the PM to delete" | stale | the PM deleted it in `5c96fb1`. Fix |
| `implementation-notes.md` T-007a block: D-N1 and D-N2 bullets | | need the F1 to F4 boundaries. Fix |
| `test-plan.md:13` my row: "never silently old, and a resume completes" | source-verified | add "one pass per source at a time" |
| `N126.md:4`: Linux "argued from the semantics of an atomic rename, not measured"; CI "exercises the code path only with the retry forced on" | argued, labelled | no: the class label is on the sentence |
| `N124.md:4`, `:23`: Linux half "proven by the next CI run"; Linux `terminate` semantics unmeasured | planned evidence, labelled `not_run` | no (T-006's own note; CI window 11 is green per the PM, but the note is not mine to rewrite) |
| `storage-backends.md:86`: two processes may run one stage on one shard | layer contract (shard level) | not affected: F3 is a source-level condition above it; the document gets no change here |
| `test-plan.md:24`, `implementation-notes.md:53,83`: Linux and Python 3.11 `not_run` locally | labelled | no |

### Plan (one attempt, in this order; each item has its own test)

1. F1 + F2 + F6: `analyse.py` constants `CV_SIZE_REFUSAL_FUNC = "validateInputImageSize"` (compared with the part after the last `::`), `CV_SIZE_REFUSAL_EXPR = "pixels <= CV_IO_MAX_IMAGE_PIXELS"` (compared with `cv2.error.err`), class `artifact-bound`; unit tests with a stub exception (qualified, unqualified, unrelated function, right function with another `err`, missing attributes), worker tests with the reviewer's two files, the pin test checks tail, `err` and `code` of the installed build.
2. F4: `src/curation/decode/opencv.py`, `configure_process`, `InlinePool`, `library_versions`, `ensure_decoders_available` use it; the worker reports a start failure through the pipe and the `PoolError` shows it; conftest preload; reviewer's reproduction as a subprocess test.
3. F3 + F5: documents only (`execution.md`, `contracts/README.md`, `index.py` docstring, `S0-integrity.md`, `N125`, `implementation-notes.md`, `test-plan.md`); the multi-node list for T-035 does not exist in any document of the scope (`tasks/STATUS.md:21` is PM-owned and holds no list): reported under `Noticed, not done`.
4. Checks once: `tests/stages` (`tests/storage` not touched), `ruff check`, `ruff format --check`, `mypy`, schema export; about 3 mutants in a scratch copy.

### Round 1 result: what changed, per item

| Item | Change |
|---|---|
| F1 | `analyse.py` `_is_size_refusal`: `func` compared after the last `::` with `CV_SIZE_REFUSAL_FUNC = "validateInputImageSize"`. Measured Windows spelling kept in N125; the Linux spelling is class `assumption` until CI; both accepted. |
| F2 | `analyse.py` `CV_SIZE_REFUSAL_EXPR = "pixels <= CV_IO_MAX_IMAGE_PIXELS"` also required (`exc.err`, checked on the installed build); width 0 and width cap refusals give `unprocessed` / `decoder_exception`. |
| F4 | New `src/curation/decode/opencv_guard.py` (the only importer of `cv2` for the pass): `load_opencv(limit, enforce, importer)` records the limit its own import used and raises `OpenCVLimitError` when `enforce=True` and `cv2` was loaded earlier or with another limit. `analyse.configure_process` uses `enforce=True`; `settings.ensure_decoders_available` and `run.library_versions` use `enforce=False`. `pool.py`: `StartFailure` message, `_Worker.start_error`, `_drain_start_failure`; the `PoolError` cause now reads `failed while starting: <type>: <message>` when a worker reported one. Paths: spawned worker of a clean launcher unchanged; worker of a launcher that imported `cv2` refuses (test); real-pool parent never refused; inline run works when OpenCV is unloaded or was loaded by the guard with the same limit; tests: conftest preloads OpenCV through the guard with the default test limit (`stage_helpers.MAX_IMAGE_PIXELS`), and the one test that overrode the limit with the inline double (`test_storage_write_shard_target_cuts_the_thumbnail_archives`, 10,000,000) now runs a real pool. |
| F3 | Documents only: `docs/execution.md` pass-index paragraph (heading sentence and a "Known limit" sentence), `contracts/README.md` decode pass index, `index.py` docstring, `implementation-notes.md` D-N1 bullet, `test-plan.md` row. |
| F5 | `S0-integrity.md` (`non_image` row, `too_large` row, `unprocessed` paragraph's Windows/Linux sentence, method paragraph names the refusal), `N125` (class line, "Chosen", new "one function, three checks" table, new section on an already-loaded OpenCV), `implementation-notes.md` (T-006 `non_image` sentence marked superseded; `retry.py` deleted; D-N2 bullet), `test-plan.md`. |
| F6 | Audit row corrected above; new rows below. |

### Round 1 Configuration audit (additions and changes)

No new profile key. `integrity.max_image_pixels` (existing) now also decides whether the worker may start (refused when OpenCV is already loaded without it): override `test_opencv_guard.py::test_the_first_import_sets_the_limit_and_a_different_limit_later_is_refused` (limit 1000 / 2000 enforced) and the existing `test_the_limit_is_the_profile_value_...` (600000); refusal: `test_settings.py` (existing, positive integer).

| Literal | Where | Class |
|---|---|---|
| `CV_SIZE_REFUSAL_FUNC = "validateInputImageSize"` | `analyse.py` | `artifact-bound` (OpenCV 5.0.0.93, `loadsave.cpp:79`; pinned; Linux spelling `assumption` until CI) |
| `CV_SIZE_REFUSAL_EXPR = "pixels <= CV_IO_MAX_IMAGE_PIXELS"` | `analyse.py` | `artifact-bound` (same build and line; experiment, Windows; same text on Linux is `assumption` until CI) |
| code `-215` | pin test only | `test-only` (not used by the code: the classification uses `func` and `err`) |
| `ENV_VAR = "OPENCV_IO_MAX_IMAGE_PIXELS"` | `opencv_guard.py` | `artifact-bound` (the name OpenCV 5.0.0 reads; N125) |
| `* 2` in `opencv_pixel_limit` | `opencv_guard.py` | `protocol-bound` (Pillow's hard rule, N050; moved from `analyse.py`, one place now, settings and run use it) |
| `"::"` separator | `analyse._is_size_refusal` | `artifact-bound` (C++ scope operator in the compiler's function name) |
| `StartFailure` text format | `pool.py` | `protocol-bound` (internal pipe message between parent and worker; the text is for people) |
| `MAX_IMAGE_PIXELS = 200000`, conftest preload, limits 1000/2000, the PFM and Radiance bytes, 700 px | tests | `test-only` |

### Round 1 tests, with the Linux and Python 3.11 reasoning

| Test | Linux / Python 3.11 |
|---|---|
| `test_facts.py::test_only_the_pixel_count_refusal_of_the_named_function_is_a_size_refusal` (9 cases: both spellings, unrelated function, tail not whole, two other checks, empty/None/missing fields) | Pure Python on a stub exception; no OS or version dependence. |
| `test_the_other_refusals_of_the_size_function_are_unprocessed_through_the_real_opencv` (reviewer's two files, real worker) | Both checks are in OpenCV's source before any OS code; `err` is the same text on every build (assumption, tested by the pin below); worker uses `spawn` on every OS. Runs on Linux CI; 3.11 `multiprocessing` the same. |
| `test_the_size_refusal_fields_are_what_the_installed_opencv_reports` (pin, fresh interpreter) | Accepts both `func` spellings, so a gcc wheel passes if it is unqualified or qualified; goes red for a different function name, a different `err`, a code other than -215, or if one of the three inputs stops raising. First Linux run is the evidence that turns the spelling from `assumption` to experiment. |
| `test_opencv_guard.py` (5 tests, fresh interpreters and a real pool through `cv2_main_child.py`) | The rule is import order plus `multiprocessing` spawn, which re-imports `__main__` as `__mp_main__` in a spawned child (documented Python behaviour, the same on Linux and 3.11). The child script receives `sys.argv` through spawn preparation, so the `early` flag also reaches the worker. Linux and 3.11 `not_run` locally; CI runs them. |
| existing tests touched: `test_storage_write_shard_target_cuts_the_thumbnail_archives` (real pool instead of inline) | Spawned workers on every OS; slower by one worker start, no platform dependence. |

### Round 1 mutants (scratch copy `.tmp/T-007a/mut`, removed)

| Mutant (changed line) | Result |
|---|---|
| compare the whole `func` instead of the tail after `::` | killed: the qualified-spelling parametrised case and the worker `too_large` test |
| drop the `err` condition | killed: the width-0 case of the parametrised test |
| drop `enforce` (never raise) in `load_opencv` | killed: two `test_opencv_guard.py` tests |
| ignore a worker's reported start cause in `_on_death` | killed: `test_a_spawned_worker_whose_launcher_imported_opencv_refuses_...` |

### Round 1 checks (once, after the last edit, Windows 11, Python 3.12.10)

`tests/stages -n 2`: 287 passed, 1 skipped (was 272 + 1); `tests/storage` not run (nothing under `src/curation/storage/**` or its tests touched in this round); `ruff check src tests`: All checks passed; `ruff format --check src tests`: 127 files already formatted; `python -m mypy`: no issues in 116 source files; schema export `--check` (with `PYTHONPATH=src`): rc 0. `not_run`: Linux, Python 3.11, real object store.

### Noticed, not done (round 1)

- **T-035 multi-node list (F3):** no document of this task's scope holds a multi-node checklist for T-035 (`tasks/STATUS.md:21` mentions T-035 and is PM-owned). For the PM to add: "one pass per source at a time: a multi-node run gives each source to one node (`docs/execution.md`, Pass index, known limit)".
- The reviewer's `.hdr` file truncated, which OpenCV recognises but cannot read, is `non_image` (documented in `S0-integrity.md` and N125); a design that tells "recognised but unreadable" apart would need a decoder answer OpenCV does not give.
- `Image.MAX_IMAGE_PIXELS` and `LOAD_TRUNCATED_IMAGES` are flipped for a moment in `_header_size` and `_retry_truncated`: safe in a spawned worker, a race only in the threaded test double.
- A `getattr(im, "n_frames", 1)` without the attribute keeps the first frame as `ok` (recall first; no change).

### Round 1 handoff labels

- **Current status:** all six items done on Windows; checks above green; nothing committed (the PM commits).
- **What was already done:** the build at `5c96fb1` (11 items) and its tests, audit and notes.
- **What the next agent must do:** the PM decides the T-035 list item; a Linux CI run settles the `func` spelling (turn the `assumption` in N125 into an experiment or fix the comparison if the pin goes red).
- **What must not be repeated:** taking one build's observation (here MSVC's `func` spelling) as the general fact; classing a library's own spelling as `protocol-bound`; claiming "never silently" for a case a probe did not cover.

## Review record (PM, 2026-11-11)

- **Review of `5c96fb1`:** Claude Opus high with probes: PASS (37 kill points with a real child process, a two-process race of 4,140 calls, 26 `open_writer` spellings, three mutants killed); findings F1 (plausible P2), F2 to F4 (P3), F5 and F6 (P4). Gemini high, static: PASS, the F1 point as a P3. Texts: `.tmp/T-007a/claude-review.md`, `.tmp/T-007a/gemini-review.md` (PM scratch).
- **Round 1 (`07e11cf`):** F1 to F6 fixed in one attempt; delta retest by the Claude reviewer: PASS (nine bypass attempts on the OpenCV guard in fresh interpreters, two profiles in one process, the earlier files through a real worker; `tests/stages` 287 passed, 1 skipped). Text: `.tmp/T-007a/claude-retest1.md`.
- **Corrected by the PM at acceptance (R1-1, P3):** three sentences attributed "one pass per source at a time" to decision 92; they now call it a PM rule pending user review.
- **Follow-ups, not blocking:** R1-2 (P4) the guard records a new limit when `cv2` is removed from `sys.modules` and imported again (`opencv_guard.py:52`; nothing in the repository does it); R1-3 (P4) no test for the path that delivers a worker's start error (`_drain_start_failure`; the reviewer's mutant survived); R1-4 (P4) `docs/execution.md:30` leaves out that a listing that only loses whole shards keeps the old index when the pass is killed; F3 two passes over one source at the same time (for T-035).
- **`not_run`:** Linux and Python 3.11 (CI window 12; the Linux spelling of the OpenCV function name and of the failed expression are assumptions until then), a real object store.

## CI window 12 (run 42979460476 on `741f477`: one red job, `checks (ubuntu-latest, Python 3.12)`; one storage test)

Log read first (`.tmp/ci-run-12/failed.txt`, main checkout, read only): `tests/storage/test_storage_scratch_races.py:81`, `assert 1100 <= 1000`, 557 passed, 7 skipped, 1 failed. Written BEFORE any change of a test.

### Root cause, in my words

`test_two_staged_files_written_at_once_never_pass_the_limit` samples `cache.used_bytes()` from a watcher thread and asserts the sampled peak is at most the limit. The code guarantees a weaker thing: a growth step is reserved first (`file.truncate`, `scratch.py:331`), the total is checked afterwards (`:332`), and the step is rolled back when the limit is passed (`:334`). A scan inside that window sees the limit plus the steps reserved at that instant: here 1000 + one step of 100. The test asserted a state invariant ("the total is never above the limit at any instant") where the design gives a commit-point invariant ("a step is written only after its check passed, so the bytes written never exceed the limit"). It passed earlier because the window is microseconds wide. The test did not state which of the two it checked.

### Class sweep (a): tests that sample a quantity from another thread or process while it changes

| Test | Asserts | Guaranteed at every instant, or only at commit points? |
|---|---|---|
| `test_storage_scratch_races.py:49` `test_two_staged_files_written_at_once_never_pass_the_limit` | sampled peak of `used_bytes()` <= limit | **WRONG**: only the bytes written are bounded; the scan can see in-flight reservations (1100 on CI). Fixed below |
| `test_storage_scratch_races.py:85` `test_staged_writers_in_separate_processes_never_pass_the_limit` (3 child processes, parent samples `used_bytes()`) | sampled peak <= 1000 | **WRONG, latent** (same defect: three writers can have three steps in flight: 1300). Not seen on CI yet because 3 children serialise on `time.sleep(0.05)` steps. Fixed below. The commit-point assertion of the same test (`outcomes.count("OK") <= 1`) is right and stays |
| `test_storage_pool.py:67` pool never runs more than its size | `running` counter under a lock, incremented inside each task | guaranteed at every instant (the pool has `size` worker threads; the counter is exact under its own lock). Right |
| `test_storage_tables.py:172` `run_peak`, `:206` (parallel reads and writes, same counter pattern) | peak running <= pool size | same as above. Right |
| `test_storage_tables.py:242` `test_prefetch_keeps_prefetch_shards_loads_in_flight...` | `started - consumed` at each yield <= depth + 1 | by construction: `prefetch` (`layer.py:343-360`) keeps `pending <= depth` and one result is in the consumer's hand, so `submitted - consumed <= depth + 1` at every instant; `started <= submitted`. The lower bound (`peak_ahead > 1` for depth 3) is timing based (loader 0.05 s, consumer 0.1 s) and is labelled a negative check: it can miss, it never fails a correct layer by a wide margin. Right |
| `test_storage_read_race.py:105-125` reader loop while a child replaces a state file | each successful read is a complete state and `resume_check` is done | guaranteed at every instant by the atomic replace (N126 experiment: a read is refused, never torn), refusals counted not asserted. Right |
| `test_storage_probe.py:195-205`, `test_storage_object.py:425-436`, `tests/stages/test_pool.py:69-77` (`wait_until`), `test_pass.py:396-430` (two writers) | convergence: wait for a condition, then assert the final state | not samplers of a transient: they assert after the wait or after the join. Right |
| `tests/ground_truth/**` | no watcher, thread, peak or polling loop (grep) | n/a |

### Class sweep (b): reserve first, check afterwards, in `src/curation/storage/scratch.py`

| Place | Reserves | Check and rollback | Transient overshoot a concurrent scan can see | Documented? |
|---|---|---|---|---|
| `reserve_growth` `:325-339` (every `StagedFile.write` step, `:554`) | `file.truncate(current + extra)` | `used_bytes() <= limit`, else `truncate(current)`; second round, then `QuotaError` | limit + the growth step of every writer in flight (at most one step each, because a writer rolls back or passes before its next step) | not (`storage-backends.md:131` says "checks the total afterwards ... rolls the step back" but gives no bound): fixed in this round |
| `_fill` `:475-490` (every cache fill) | `open(part, "xb")` + `truncate(size)`: the **whole file size**, not a step | `used_bytes() <= limit`, else `unlink(part)`; second round, then `QuotaError` | limit + the full size of every fill in flight, which is larger than a step | **no**: the sentence of item 2 covers it too |
| bytes actually written | n/a | `reserve_growth` returns before `seek`/`write`; `_fill` calls `fill(part)` only after its check passed | none: written bytes never exceed the limit (each pass saw total <= limit, and the total includes every earlier pass) | stated by item 2 |

### Class sweep (c): readers of `used_bytes()` / `usage()` in `src/` and whether a transient overshoot makes them act wrongly

`grep` of `src`: `used_bytes()` is read only at `scratch.py:332` and `:483` (the checks above) and `usage()` at `:313` and `:323` (`make_room`); the quota message reads the same `Usage`. No eviction, reporting or admission code outside `scratch.py` reads it.

| Reader | Effect of a transient overshoot (another writer's reservation that a rollback removes a moment later) | Defect or accepted cost |
|---|---|---|
| the check at `:332` / `:483` | a writer sees the other's in-flight reservation, fails its check, rolls back and retries once (`round_ 1`); if the other has rolled back or finished by then it passes. Two writers that both reserve before either checks both roll back and both retry: bounded to two rounds, then `QuotaError` | accepted: this is the designed behaviour; a refused step is loud (`QuotaError` names `storage.scratch.max_gb`), never a wrong byte or a lost result |
| `make_room` `:310-323` (runs before the reservation) | `use.total` may include another writer's transient reservation, so `make_room` may evict one more least-recently-used unheld cache entry than needed, or raise `QuotaError` while the other's step is still in flight although it would have fitted a moment later | accepted cost, not a defect: scratch is a one-node cache and no result depends on it (module docstring; `storage-backends.md` last Scratch bullet), an evicted unheld entry costs one repeated download, and `QuotaError` is a loud, retryable refusal at a limit that is within one step of full. I found no path where the overshoot loses a durable result, writes above the limit, or evicts a held file (`_try_evict` takes the exclusive lock first). Nothing to report to the PM as a defect |

### Plan

1. Rewrite the test at `:49` to assert what the design guarantees: (i) completed bytes (tracked by the writers under a lock after each `write` returns) never above the limit, (ii) sampled total never above the limit + writers x step, (iii) at least one `QuotaError`, (iv) total is zero after both finish; plus a deterministic rollback check: the file of the refused writer has exactly its completed size at the moment of the refusal. Fix the sibling at `:85` to the (ii) bound.
2. `docs/storage-backends.md` Quota bullet: one sentence for the bound.
3. Mutant: delete the rollback `file.truncate(current)` in a scratch copy: the test must fail (and the mutant that drops the post-reservation check must fail too).
4. Checks once: `tests/storage`, `ruff check src tests`, `ruff format --check src tests`, `python -m mypy`.

### CI window 12 result

- **Changes:** `tests/storage/test_storage_scratch_races.py` `test_two_staged_files_written_at_once_never_pass_the_limit` now asserts (i) completed bytes (tracked after each `write` returns) never above the limit, (ii) sampled total at most limit + writers x step, (iii) at least one `QuotaError`, (iv) total zero and staging empty afterwards, and that a refused file holds exactly its passed bytes. New test `test_two_steps_admitted_at_the_same_moment_overshoot_by_the_steps_in_flight_and_are_both_rolled_back` forces the window with two barriers on the cache instance (labelled test seam): both scans see 900 + 2 x 100 = 1100, both steps roll back twice, both writers get `QuotaError`, total returns to 900. Sibling `test_staged_writers_in_separate_processes_never_pass_the_limit`: bound changed to limit + 3 x 100. `docs/storage-backends.md` Quota bullet: one sentence with the bound (who: a concurrent scan from another thread or process; by how much: one step per staged writer in flight, or the whole size of a cache fill in flight; until the rollback; no byte written above the limit; the accepted cost for a neighbour). No change in `src/`.
- **Finding while writing the proof (why a second test):** with the free-running test the rollback path is almost never reached, because a loser is normally refused by `make_room` before it reserves anything. A mutant without the rollback (`file.truncate(current)` removed) and a mutant without the post-reservation check both PASSED the rewritten free-running test and the older `many_small_writes` test (scratch run). So the forced test is what makes (i) and (ii) non-vacuous.
- **Mutants (scratch copy, removed):** (1) no rollback: forced test fails (`[('refused', 100), ('refused', 100)]` vs `0`); (2) no post-reservation check: forced test fails (`[('written', 100), ('written', 100)]`). Both killed.
- **Linux and Python 3.11 reasoning:** the rewritten test and the forced test use threads, `os.stat` of the staged path, `truncate` and `threading.Barrier`: no OS or interpreter dependence; the bound `limit + writers x step` holds on Linux (CI observed 1100 there, inside 1200); on Windows `os.stat(path).st_size` is the real size (the layer already relies on it). The 3-process test keeps its release handshake. `not_run`: Linux and Python 3.11 locally (CI runs them).
- **Sweep (c) conclusion:** accepted cost, no defect found in `src/`, nothing to report to the PM as a defect; the scratch cache evicting one unheld entry too many or refusing once at a limit within one step of full is documented in the same sentence.
- **Checks (once, after the last edit):** `tests/storage -n 2`: 563 passed, 3 skipped; `ruff check src tests`: All checks passed; `ruff format --check src tests`: 127 files already formatted; `python -m mypy`: no issues in 116 source files. `tests/stages` not rerun (nothing under `src/curation/decode` or `tests/stages` touched in this attempt).
- **Labels:** Current status: fixed on Windows, nothing committed. Already done: Round 1 and the CI window 11 work. Next agent: confirm the next Linux CI run is green; nothing else. Must not be repeated: asserting an instantaneous state invariant on a quantity the design only bounds, and trusting a race test whose rollback branch was never shown to run.

## AUTO PROGRESS 2026-11-11T13:28:04+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\decode2-dev):
  - `## decode2-dev`
  - `M tasks/active/T-007a-decode-storage-follow-ups.md`
- last changed files: `D:\Project_github\image-curation-pipeline\.tmp\worktrees\decode2-dev\tasks\active\T-007a-decode-storage-follow-ups.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\decode2-dev\.tmp\T-007a\probe_err.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\decode2-dev\docs\stages\S0-integrity.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\decode2-dev\.tmp\T-007a\onmain.sh`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\decode2-dev\.tmp\T-007a\mutate.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\decode2-dev\.tmp\T-007a\mut.sh`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\decode2-dev\tests\stages\test_pass.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\decode2-dev\docs\implementation-notes.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\decode2-dev\contracts\README.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\decode2-dev\docs\execution.md`
- last assistant text: Writing the class sweep into the task file now, before any code change.
