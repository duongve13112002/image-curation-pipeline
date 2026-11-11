# Execution: runs, shards, resume, review hand-off, apply

How the pipeline runs end to end. Data shapes: [contracts](../contracts/README.md). Decisions: 61 (dev first), 65 to 72.

## Where things run (decision 61)

- **Everything works on the dev machine first**, end to end, on the `dataset/` scenarios and small samples: every stage, agent review, the manifest and the apply script. A feature is done only when it runs there.
- **The user runs production on their server.** The agent never logs in to it; it writes a run guide (T-013a: commands, profile overlay, expected outputs, how to check VRAM and resume) and reads results the user pastes or that appear in shared storage.
- **The VLM** is reached over HTTP: `llama-server` with Qwen3.5-4B GGUF on the dev machine, the user's OpenAI-compatible backend or a cloud API by profile (decisions 51, 69).

## Run modes

One command, `curate <mode> --profile <file>`; each mode refuses only the sentinels in keys its stages read.

| Mode | Stages | Needs |
| --- | --- | --- |
| `score` | S0/S1 (one decode pass), S2, S3, S4, S5 | models pinned, paths set; thresholds may still be `fit_from_*` |
| `fit` | experiments over stored scores and `labels_gt` | ground truth; writes fitted values and an evidence report (R-004, decision 71) |
| `route` | S6, S7 | fitted router values, VLM backend, call budget |
| `review-export` | writes `review_queue` batches for agent review | routed and scored items |
| `decide` | S8 (rerun after every review import), S9 manifest | all values fitted |
| `apply` | separate script over a manifest | the user's go; dry-run by default |

Thresholds are never typed by hand: every `fit_from_*` value is produced by `fit` from an experiment on ground truth or a benchmark, and the evidence report (data, metric, confidence interval, chosen value) is committed with the profile change (decision 71).

## Shards

- The listing of each source (decoded by content, R-019) is in full-key order (the UTF-8 bytes of the key, the same on every backend: [storage-backends](storage-backends.md#listing-order-and-input-names-t-005c)) and is cut into consecutive shards of `runtime.shard_size` occurrences; a shard id is `(source_id, first relative_path, count)`, and its input digest hashes the path, size and modification time of every entry. A file appended after the last one forms a new shard and leaves every earlier shard untouched. A file inserted earlier in the order re-cuts every later shard: those shards get new ids and are decoded again; the old state files are never deleted, and the per-source pass index (below) is what names the current shards, so a reader never replays the listing. A `content_id` is decoded once within a shard; the same bytes in two shards are decoded in each (shards share nothing).
- Thumbnail tar files are packed to about `storage.write.shard_target_mb` within a shard. That key is not in the decode stage hash on purpose: it moves only where a tar is cut, every `features` row carries its own `thumb_shard` and `thumb_offset`, so a changed value never makes a committed shard wrong.
- **Pass index (decode).** After every shard of a source has committed, and only then, the pass writes one small table for the source through the storage layer (stage `decode_index`, shard id `shard_id_for(source_id, "decode-pass-index")`, file `pass_index.parquet`, state last, one writer, valid on shared storage). It lists the current shard ids in listing order with each shard's input digest and attempt id, for this stage hash and listing. `read_current_rows` returns exactly one `files` row per listed occurrence from those shards; it raises `IndexStale` if a shard's committed attempt id no longer matches. **A reader does not silently get the rows of an older listing after a killed or interrupted pass (T-007a); two passes over one source at the same time are unsupported:** before the first shard of a pass that changes anything commits, the committed index is replaced through the layer by an "open" marker (the same index shard, one file `pass_index_open.json`, no table; `mark_open`, decided from the state file on shared storage, never from process memory); `read_index` and `read_current_rows` raise `IndexStale` while the marker stands, that is while a pass over the source is running or was killed at any point before its final index write, and the final write replaces the marker. A kill before the marker's own state file is written leaves the old index and no committed shard of the new listing, so the old index is still true. **Known limit (reviewer's probe; one pass per source at a time is a PM rule pending user review, decision 92 itself fixes one writer per shard):** the marker is one state file, not a lock. If a second pass over the same source starts while the first is running (a different run id, another process or node), the first pass's final index write clears the marker while the second's new shards are already committed, and a reader can then get the first pass's rows. Nothing guards that case and the layer cannot tell it from a normal rerun; the rule is one pass per source at a time, and a multi-node run must give each source to one node (item of the T-035 list, see `tasks/active/T-007a-decode-storage-follow-ups.md`, Noticed, not done). An index state file that cannot be parsed raises the layer's `StateFileError`, not `IndexStale`. A rerun that changes nothing writes no marker and leaves the index as it is (`resume_check` says done); a source with no index yet gets none until its pass finishes. After every index write attempt, whatever its outcome, the index shard's own leftovers (superseded attempts, markers, killed writes) go through `sweep_orphans(decode_index, <index shard>)` and nothing else: the attempt the state file names is never removed, an attempt younger than `storage.write.orphan_min_age_s` stays, and no decode shard is touched (superseded shards are kept, decision 107); a failed sweep is a note (`PassReport.index_notes`), not an error. Columns: [contracts](../contracts/README.md#decode-pass-index).
- **S2 (T-008).** One `gpu_pass` shard per current decode shard (its input digest hashes the decode shard id, attempt id and input digest, so a re-decoded shard is redone), listed by the decode pass index; resume, retries and teardown: [S2](stages/S2-gpu-pass.md). A reader of S2 tables must use `curation.gpu_pass.read_tables` or `check_current`; they read the state file directly, so `runtime.resume: false` (redo on the next pass) does not make finished tables unreadable. S2's stage hash is the models' identity and preprocessing, the slot bindings and the library versions; batch size, devices, workers, budgets and `gpu_pass.*` timeouts are not in it.
- Per-shard stages: S0/S1, S2, S3 scoring, S5. Global stages (one "global shard"): S3 concept text, statistics and tree, S4 index and clusters, S6 to S9. A global stage's input digest is the hash of the manifests of the shard outputs it reads.

## S4 phases

[S4](stages/S4-dedup.md) is three global stages, each a normal commit. `dedup_center` (shard `corpus`): the corpus of distinct `content_id`, the corpus mean; its input digest hashes the manifests of the decode pass index and of every current S2 shard. `dedup_pairs` (one shard per block of `candidate_search.block_rows` query rows, run concurrently with bounded retries; the first failure cancels the blocks not yet started): its input digest includes the center attempt id, so a changed corpus recomputes every block and means are never mixed; `block_rows` is in that digest, not in the stage hash, because it moves only where a block is cut. `dedup_recall` (shard `probe`) holds the seeded recall sample. `dedup_clusters` (shard `all`) reads the center attempt and every pairs attempt, and is `not_run: thresholds unfitted` (exit code 0) while a fitted value is a sentinel. Each stage hash covers the profile keys that phase reads, the descriptor model identity, the versions of numpy, pyarrow and faiss, and `CODE_VERSION` (`dedup.v1`, bumped when a layout, edge rule or the guard changes). A reader of the audit table must use `curation.dedup.read_audit`: it refuses a store whose pairs belong to another centering.

## Stage hash

Each stage declares the profile keys it reads. `stage_hash = hash(values of those keys, model revisions it uses, code version of the stage)`. Changing a policy threshold changes only S6 to S9 hashes, so embeddings are reused; changing an embedding model changes S2 and everything downstream.

## Resume

State lives in `data_root/registry/state/<stage>/<shard>.json` (`storage_state.v1`: `stage_hash`, input digest, attempt id, status and the list of output files with size and sha256), written last after the outputs (commit protocol, [contracts](../contracts/README.md#profile-contract)). A rerun (`runtime.resume: true`) skips every (stage, shard) whose state matches the current `stage_hash` and input digest and whose listed files all exist with the listed size, and redoes the rest; a half-written shard has no state file and is redone. The size check does not see a same-size corruption: `verify_shard` re-hashes and is run on demand (audits, before apply), not on resume. `runtime.resume: false` redoes everything. Two writers of one shard end with one complete result ([storage-backends](storage-backends.md#two-writers-of-one-shard-decision-92)); a stage calls `Storage.resume_check`, never its own file test. Independent shards and stages run in parallel (R-033).

**Undecided rows (decode).** A committed shard can hold `unprocessed` rows whose `problem` is `read_failed`, `worker_crash` or `decode_timeout`: the file was never judged. With `runtime.redo_undecided_shards: true` (example value; PM decision pending user review) a resume redoes such a shard through the normal commit, so the pass index stays exact; with `false` the shard is kept as committed. `over_byte_cap`, `key_refused` and `decoder_exception` are decisions about the file and never trigger a redo. The key is not in the stage hash. A worker that is not `ready` within `integrity.worker_start_timeout_s` is killed and counts as a startup failure (the pool gives up after `retry_limit + 2` of them); the `PoolError` names the cause of the last one: killed by this bound, exited before ready, or failed while starting with the cause the worker reported (for example the OpenCV pixel guard could not be put in force because `cv2` was imported at the top level of the launching script, which spawned workers re-run: [N125](note/N125-opencv-pixel-guard-env.md)). That key is not in the stage hash either.

## Free-style sources

S3 skips them (no concepts), S6 writes band `general_only`, S7 is not called, S8 decides from integrity, duplicates and filters only (`keep`, `review`, `reject`, `duplicate`, `non_image`, `invalid`). When a free-style file duplicates a folder-mode file, the representative is chosen among folder-mode occurrences first, so the copy without a concept becomes the `duplicate`.

## Agent review hand-off (decision 72)

1. `review-export` writes `data_root/review/<run_id>/batch-<n>.parquet` (occurrence, content id, thumbnail reference, candidate tags with keywords and descriptions, flags, scores, reason) and a contact sheet per batch (numbered thumbnails).
2. On the dev machine the orchestrator assigns each batch as a read-only job to an agent CLI per [PM_POLICY](../.agents/policy/PM_POLICY.md) sections 1 and 2 (quota first); the agent returns one JSON verdict per item (`agent_review.v0`), written to `data_root/review/<run_id>/verdicts-<n>.parquet`.
3. `decide` imports verdicts and reruns S8. Batches are resumable (a batch with verdicts is never re-sent). When every provider's quota is out, the remaining items stay `review` (`UNRESOLVED_REVIEW`).
4. A double check sends a sample of batches to a second agent of another family (`review.cross_family_check_fraction`, fitted on `dataset/` scenarios).

## Apply script (separate, decision 66, 67)

`apply_manifest --manifest <file> --mode copy|move --output <root>` (dry-run unless `--execute`):
- **Kept rows** (`remove=false`): copied (default) or moved into `<output>/<tag>/` for each tag (an image with several tags goes to each), and into `<output>/<export.untagged_folder>/` (default `_untagged`) when it has no tag (free-style, `no_match`, unresolved). The folder name is the tag with characters invalid in file names replaced (`apply.unsafe_char_replacement`).
- **Removed rows** (`remove=true`): moved into a quarantine root (`apply.quarantine_root`) with an undo journal; deleting is possible only with `apply.remove_mode: delete`.
- Runs in parallel (`apply.workers`), resumes from its journal (`apply.journal`), never overwrites (collision-safe names), verifies size after copy, checks the manifest's `config_hash` against its run, and never touches the configured concept files.

## Agent rules for running anything

GPU jobs follow the VRAM rules ([gpu-execution](gpu-execution.md#vram-discipline)); production GPU jobs and the apply script with `--execute` run only with the user's go; cloud calls only with a call budget the user gave (`ask_user`).
