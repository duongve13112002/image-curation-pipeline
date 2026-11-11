# Implementation notes

Decisions, deviations, assumptions, tradeoffs, rejected alternatives and risks, with links (AGENTS.md section 9). A proposal here is never an approval.

## 2026-11-11 T-007a decode and storage follow-ups (latest)

All items are **PM decisions pending user review** (decision 78, user away); full report in `tasks/active/T-007a-decode-storage-follow-ups.md`.

- **Stale pass index (D-N1):** a lazy "open" marker replaces the committed index before the first changing shard commits; readers raise `IndexStale` until the final index write. Rejected: a marker on every pass (a no-change rerun would block readers and rewrite the index), a reader-side comparison with a fresh listing, writing the index first (attempt ids are unknown until the shards commit). Boundary: a listing that only shrinks by whole trailing shards changes no shard, so no marker; the old index still agrees with every committed shard. **Known limit (round 1, reviewer's probe):** two passes over one source at the same time are unsupported; the marker is a state file, not a lock, and the first pass's final write clears it while the second's shards are committed (one pass per source at a time: a PM rule pending user review; decision 92 itself fixes one writer per shard). An unparsable index state file raises `StateFileError`, not `IndexStale`.
- **OpenCV above twice the limit (D-N2):** `too_large` with no format and size (OpenCV reports none, Pillow cannot read the header) only when the unqualified function name is `validateInputImageSize` and `err` is `pixels <= CV_IO_MAX_IMAGE_PIXELS`; any other `cv2.error`, including the same function's zero-width and width-cap checks, is `unprocessed` (it was `non_image`). The `cv::` qualifier is the compiler's, the Linux spelling is an assumption until CI (round 1, F1/F2). Rejected: a hand-written header parser per format (AGENTS.md section 10). **OpenCV loaded earlier (F4):** the pass refuses (a worker reports the cause, the `PoolError` names it) instead of running without the pixel guard; one module, `decode/opencv_guard.py`, imports OpenCV. Recorded in [N125](note/N125-opencv-pixel-guard-env.md).
- **Index shard sweep (D-N3):** `sweep_orphans` on the index shard after every write attempt; decode shards untouched (decision 107).
- **Stage-side retry removed (item 8):** the layer retries `read` and `read_range`; `stat` is not retried and did not fail in 765,109 calls ([N126](note/N126-state-file-read-during-replace.md)); that stays an observation on one machine, and Linux has no sharing violation (argued, not measured). `retry.py` was deleted (by the PM at `5c96fb1`; a worker cannot delete tracked files).
- **`paths.thumb_resample` (D-N6):** one key for the thumbnail and the working-size resize, documented in the profile example, S1-features and contracts; no second key (one A8 variable, fitted thresholds depend on the pair).
- **Public `Storage.open_writer` (S-N1):** refuses `registry` and `shards` exactly as `delete` does. Known limit: `Storage.backend` is public and unguarded.
- **`docs/storage-backends.md` (S-N2):** the guard against silent corruption of a Parquet or Arrow file is the size and sha256 check, not the table library; under `read.cache: direct` the ranged reads are not hashed (so only `verify_shard` re-checks them).

## 2026-11-11 T-005c storage follow-up

PM decisions pending user review (answers to the Step 0 of `tasks/active/T-005c-storage-follow-up.md`; evidence and audit there):

- **Input names:** the read-only views accept what their backend holds and keep containment; Windows local input keeps the portability rules (each refusal names its reason); the write side and the data root are unchanged. The relaxed check is wired into `read`, `read_range`, `stat` and the listing prefix of an input backend only; `open_writer`, `delete` and `copy` always use the strict rule.
- **Not valid UTF-8 names:** listed, refused by `read` and `stat` with a reason; a byte-preserving form is a later design task (S0 records such a file instead of dropping it).
- **Listing:** one order (UTF-8 bytes of the full key) on both backends, an iterative posix walk, `shallow` listing, folder markers dropped and counted. Rejected: sorting a whole listing in memory; a callback-style recursive walk (a deep tree exhausts the recursion limit).
- **Public calls:** `Storage.list_pages/stat/delete/remove_empty_dir/local_root`; `delete` and `remove_empty_dir` refuse `registry` and `shards` in every case spelling (`keys.is_owned_key`, case-folded) and, on posix, any key that resolves into them through a link; stricter than needed on a case-sensitive file system (accepted: the layer does not know the file system). The builder's output-root check uses the same helper. The ground-truth builder uses them (no `store.backend` access left).
- **Read retry:** `PermissionError` on a read is retried with `storage.posix.replace_retries` on Windows (measured about 8 % of reads during a replace loop); no new key. `stat` is not retried (no failure observed in about 75,000 calls: an assumption that stays so).
- **Pool:** a failed `map` waits for running tasks and raises the lowest-index failure; a `map` inside a task of its own pool runs inline (the old code deadlocked: pool size 1 with one outer task, size 2 with two; probe in the task file). `prefetch` waits for running loads and closes unreceived results on an early exit.
- **Multipart date (G7):** an unverified lead only (N115, class `assumption`, no source read for this project, the user does not work with AWS, decision 112); no counter, no change to the sweep or its age rule. `contracts/README.md` names `counters.commit.max_gap_ms` and states that a killed process writes no value.
- **Nested `map` (PM decision pending user review):** a `map` called from a task of its own pool runs inline in that worker, because the queued form deadlocked the pool (probe in the task file); correctness first, parallelism stays across files (a scratch fill started from a pool task reads its blocks one after another).
- **Not done:** a real object store, NFS and Linux runs (`not_run`; CI covers Linux).

## 2026-11-11 T-006 + T-007 decode pass

All items are **PM decisions pending user review** unless marked otherwise; Configuration audit, evidence and the follow-ups are in `tasks/active/T-006-T-007-decode-pass.md`.

- **One pass, stage name `decode`.** S0 and S1 share one read, one decode and one state file per shard; code in `src/curation/decode/`. Pure scoring and policy stay out (R-002).
- **Contract additions (answer 1):** `files.status` `unprocessed` (never a removal reason), nullable `files.problem`, `files.decoder`, `files.flags[]`, nullable `features.below_min_side`; enums in [contracts/README.md](../contracts/README.md#tables).
- **Profile keys added:** `paths.thumb_color` (a representation choice compared in experiment A8, not a fitted threshold), `integrity.decode_time_limit_s`, `integrity.max_file_bytes` (resource bounds, refused when missing); QA round 1 adds four more (below).
- **Packages:** numpy, pillow-heif, opencv-python-headless pinned from the dry run; Pillow untouched. **libvips rejected:** no usable Python binding next to the binary wheel ([N122](note/N122-libvips-wheels.md)); `decode_fallbacks: [vips]` is refused, `[opencv]` works. A fallback never overrules a verdict Pillow reached on a file it opened, so it never turns damage into `ok` (QA round 1 also sends an open-time header error to the fallbacks, below).
- **Listing order is the storage layer's full-key order** (answer 5; the backend's own order until T-005c, see T-007a below): an insertion re-cuts every later shard, which is redone; a `content_id` is decoded once within a shard only. Documented in [execution](execution.md#shards).
- **Rejected:** a global content_id lookup across shards (breaks shard independence); a thread pool for decoding (a hung decoder cannot be killed).
- **Risk:** a damaged JPEG whose entropy data is concealed by the decoder loads `ok` ([N120](note/N120-pillow-13-decode-behaviour.md)); `CODE_VERSION` in `src/curation/decode/run.py` must be bumped by hand whenever a change alters an output byte; the thumbnail resampling filter and JPEG subsampling are profile keys since QA round 1 (A8).

### QA round 1 (same task, 2026-11-11)

All items are **PM decisions pending user review**; the sweep, audit rows, mutants and commands are in the task file under `## Round 1`.

- **`zero_variance` is measured on the decoded image in its own mode** (alpha is a band; 16-bit, integer and float raw), before `thumb_color` conversion; on the OpenCV fallback it uses OpenCV's own array.
- **An open-time error also goes to the fallbacks**; the `problem` code `open_failed_fallback_declined` records that one was consulted. No exception message text is read.
- **Pass index** (`decode_index`, one table per source, written last through the storage layer): a reader gets one `files` row per listed occurrence without replaying the listing. Old shard state files are never deleted. Format in [contracts](../contracts/README.md#decode-pass-index).
- **New profile keys:** `integrity.worker_start_timeout_s` (example 60), `runtime.redo_undecided_shards` (example `true`: a resume redoes a committed shard with a `read_failed`, `worker_crash` or `decode_timeout` row; `false` keeps the old behaviour; the key name and example value are the implementer's choice), `paths.thumb_resample` (example `BILINEAR`), `paths.thumb_jpeg_subsampling` (example `4:2:0`). The last two are in the stage hash; the first two are not.
- **Kept as constants, `artifact-bound`:** JPEG `optimize` off and `progressive` off (entropy coding only, pixels identical, tested).
- **Not changed, recorded:** `storage.write.shard_target_mb` stays out of the decode stage hash (rows carry their own thumbnail offsets); a file over twice `max_image_pixels` on the OpenCV path was `non_image` here because `cv2.error` was caught; **superseded by T-007a** (`too_large` for the pixel refusal only, `unprocessed` for any other `cv2.error`; [N125](note/N125-opencv-pixel-guard-env.md)).
- **Not done:** no `curate` command line or `python -m curation.decode` entry (a later task wires the run); Linux and Python 3.11 runs, a real object store and the Linux-only name-refusal test are `not_run` locally.
## 2026-11-11 T-003b ground-truth builder

User answers of the Step 0 review are applied as given. The items below are **PM decisions pending user review**; the Configuration audit and evidence are in `tasks/active/T-003b-ground-truth-builder.md`.

- **Own random source.** The standard `random` module guarantees only `random()` across versions, so the builder uses a SHA-256 counter generator with rejection sampling ([N112](note/N112-python-random-reproducibility.md)). Reproducibility is stated as: copies byte-identical, tables row-identical (Parquet writer metadata differs), transformed files identical per platform and Pillow version.
- **Layout through the storage layer.** Key tables, `steps` and the file list go through `shard_writer`; crawl files through `open_writer` under `<output.root>/<scenario_id>/crawl-<attempt>/`; the state file is last, orphan attempts are swept by age (`storage.write.orphan_min_age_s`). The storage layer is used as is; the builder lists, stats and deletes crawl keys through `store.backend`, because the layer has no public listing call (gap reported, not patched).
- **Fingerprint** is the SHA-256 of listing, sizes and the SHA-256 of every file; `scenario_id` is `sc-` plus 16 hex digits.
- **Answer-leak rules.** Opaque names (20 hex) for every image in a scenario that moves, mixes or adds files; opaque part-folder names (12 hex); the extension stays and is a documented residual leak; metadata is not stripped. Side files and orphan non-images are copied only where the folder stays whole and nothing is renamed (`gold_baseline`, `no_text_file`, `csv_mapping`, `shared_keyword_folders`: my reading of the rule); elsewhere they are omitted and listed in `steps`. No side file is opened. The real set's `.json` files are five kinds (the old "438 `*.ideogram.json`" was wrong).
- **Image versus side file** by a header sniff, not an extension list (R-019, S36).
- **Transforms.** `resize` and `crop` write a lossless PNG because the profile gives them no quality; `reencode` writes the configured format and quality; `resize` takes its filter from the required key `transforms[].resample` (turn 3; no filter is chosen in source); EXIF and ICC are passed explicitly; a mode the format cannot hold falls back to RGB and is recorded. Pillow 13.0.0 is a new dependency ([N113](note/N113-pillow-13-save-behaviour.md)).
- **Selection** is structural: one merge, one split folder and one composite per split side per instance; no typed count.
- **`composed_crawl`** (decision 86, answer 1): one working copy, the profile's listed steps in order, each at most once; the key is recomputed on the final tree. It adds a block to the profile spec, the exported schema and the example profile.
- **`min_items_per_class`** drives a class-size report and the sentinel is refused only by fit hooks; `intervals.*` are validated and hashed here and used by the measuring task.
- **Rejected:** per-scenario crawl as the only pilot input (answer 1 chose the composed scenario); renaming only the moved files (the untouched names would show which moved); `shutil.copy2` (copies times and attributes, follows links by default).
- **Noticed, not done:** `pyproject.toml` mypy `files` and `mypy_path` omit `tests/ground_truth`; `src/curation/profile/reads.py` has no `G` read rule for `input.folder_mode.*`; the S3 stage will need the keyword parser that today lives only in `ground_truth/keywords.py`.

## 2026-11-11 T-005a storage layer

All items below are **PM decisions pending user review** unless marked otherwise; the Configuration audit and evidence are in `tasks/active/T-005a-storage-layer.md`.

- **boto3 for the object store, pyarrow for tables.** pyarrow's `S3FileSystem` cannot be told to ignore `AWS_*` variables, `~/.aws` files and instance metadata, and retries inside it are not counted by the layer ([N108](note/N108-pyarrow-s3-filesystem-limits.md)). boto3 with `session_vars` and explicit credentials is isolated and proven by a decoy test ([N107](note/N107-boto3-botocore-client-behaviour.md)). `moto` is test-only ([N109](note/N109-moto-threaded-server.md)); the real-store path is `not_run`.
- **Key-file format (no document defined one):** a UTF-8 JSON object `{access_key_id, secret_access_key, session_token?}`; unknown fields refused ([storage-backends](storage-backends.md#object-backend)).
- **Six new profile keys, all sentinels in the base example:** `storage.write.parallel_writes` (`fit_from_bench`); `storage.write.orphan_min_age_s`, `storage.posix.replace_retries.{max,backoff_s}`, `storage.scratch.claim_stale_s` (`design_required`, requested by the PM); plus `storage.object.timeouts.{connect_s,read_s}` (`design_required`), **added by the implementer**: without them a request would rely on a botocore default timeout (AGENTS.md section 5). The dev example profile keeps the sentinels because no document or measurement justifies a value.
- **Enums:** `scratch.evict` is `lru`; `key_prefix_spread` is `shard_id` or `none`; `read.cache` is `scratch` or `direct`. `storage.scratch.tier: pvc_rwx` requires `one_writer_per_file: true` (a folder shared between nodes; [N091](note/N091-nfs-close-to-open.md)); the tier is written into the run record.
- **Shard id convention:** a stage derives shard ids with `shard_id_for(*parts)` (32 hex digits, length-prefixed SHA-256); an original `relative_path` is never a key. The attempt directory is 32 random hex digits; `execution.md` still describes a shard as `(source_id, first relative_path, count)`, which is the input of `shard_id_for`.
- **Writes are last-writer-wins, no conditional put** (decision 92). The stale-writer case (an older `stage_hash` finishing last) costs a redo, never a mixed result. Conditional puts are a documented follow-up ([N110](note/N110-s3-conditional-writes.md)).
- **TLS:** `ca_bundle: null` means botocore's certifi bundle, not the OS store; the example comment was corrected. **Checksums:** `when_required`; the sha256 in the state file is the integrity check.
- **Resume = state file plus one size check per file;** same-size corruption is caught only by `verify_shard` (on demand). **Durability:** Windows and NFS directory entries are not made durable ([N111](note/N111-os-replace-fsync-flock.md)).
- **Real-store check:** `tests/storage/test_real_store.py`, skipped unless `CURATION_REAL_STORE_PROFILE` is set; dry-run once on a posix profile, never on a real store, NFS or PVC.
- **Local runs only on Windows 11 / Python 3.12.10.** Linux and Python 3.11 are `not_run` here (CI covers them); the Linux `flock` and directory-fsync branches are therefore untested locally.
- **QA round 2 decisions (PM decision pending user review).**
  - **N1:** one shared resolver `curation/fspath.py` (resolve, `is_under`, `is_nested`, extended-length prefix removed on both sides) replaces five ad-hoc `resolve()` comparisons in storage and profile. A refusal of a real out-of-root link is unchanged.
  - **N3:** the smaller fix, no new profile key: the claim is refreshed only while the part file is written; `claim_stale_s` must be at least twice the longest gap between two writes (documented in the example profile and `storage-backends.md`). A fill that makes no progress for longer than that is repeated by the next owner; the old owner notices through its token and publishes with an exclusive hard link. Rejected: a maximum hold time (a second key to fit).
  - **N2:** `StagedFile.finish()` keeps the handle (and the Linux `flock`) until `discard()`; rejected: a heartbeat on the staged path (more moving parts).
  - **N4:** probe cleanup moves into a `finally`; the leftover of a killed process is documented with the operator action (the smaller change; a sweep of old probe prefixes was not built).
  - **N6:** every run record carries `counters.commit.max_gap_ms` (about 12 lines); the example profile states the `orphan_min_age_s` rule. The longest read of a superseded result is the caller's and is not measured.
- **QA round 1 decisions (PM decision pending user review).**
  - **Sweep (F1, F6):** no state-format change. The state file's own modification time is the supersede time of every unnamed attempt; the clock is the store's. A writer has no heartbeat, so `orphan_min_age_s` must exceed the longest gap inside one attempt and the longest read of an old result (documented in [storage-backends](storage-backends.md#orphan-sweep)). The sweep takes no `now` argument.
  - **Scratch (F2, F3, F8, F9):** claims carry a token and a heartbeat thread of the owner; a taker renames, checks the token and the age, and gives the claim back otherwise. New key `storage.scratch.claim_poll_s` (`design_required`; before, the poll was `claim_stale_s / 16`, a hidden constant). Staged uploads reserve growth before writing. The heartbeat ratio (a third of `claim_stale_s`) is a retained `protocol-bound` constant: it only has to stay below 1 to keep a live claim fresh.
  - **Several processes of one run (F4):** per-process probe prefix and record (a layout change from `registry/storage/<run id>.json`; nothing else read that key).
  - **Client (F5):** every entry of botocore's session-variable table is rewritten, the data loader is limited to the libraries' own data, the retry mode `standard` and `defaults_mode legacy` are explicit `safety-bound` literals, and `SSLKEYLOGFILE` is refused instead of honoured (N107 corrected: the earlier text said the client reads nothing, which held for three entries only).
  - **F10:** every directory the layer creates on posix is synced into its parent; proven by the next CI run on Linux (`not_run` here).
  - **F11 (was "Noticed, not fixed"):** the T-005 loader read a plain float on a role key whose schema type is a string as the float's text (`0.0` became `"0.0"`), so `profile.v0` rejected what the loader accepted. The class is every role scalar whose schema type excludes numbers; the fix returns the typed value so the schema refuses it (`roles.py`, one refusal test per case, three explore-profile seeds of 500 examples found no further leaf). The loader, not the schema, changed.

## 2026-11-11 T-005 profile schema and loader

- **User input and PM answers:** decisions 79, 83, 88, 89, 92; PM answers to Step 0 (overlay keys and `pvc`, `status`, path and URI rules, the explicit project root, the three generated schemas).
- **Decided by the implementer (PM review welcome, none is a user decision):**
  1. YAML is read from the event stream, not `safe_load`: duplicate keys, anchors, aliases, tags and extra documents are refused; a sentinel is recognised only in a plain scalar, and a plain `null`, boolean or number never reads as text ([N103](note/N103-pyyaml-events-and-duplicates.md)).
  2. The schema language (`spec.py`) is one definition for validation and JSON Schema export; the three schema files are generated and checked for drift, `vlm_role.v0` stays hand-written and is referenced.
  3. Which run mode reads which key is a table (`reads.py`) tested against the schema: every leaf has an owner and every row matches a key. The per-stage hash input comes from the same table.
  4. `fit` never refuses `fit_from_*`; the other modes refuse a sentinel in a key their stages read. A role bound to a backend makes that backend's keys read by the role's stage (`scorer` S7, `teacher` G, `relation_labeler` S3).
  5. The config object holds values, origins and file names only; canonical JSON sorts keys and tags sentinels ([N105](note/N105-canonical-json-for-hashing.md)).
  6. Rules across keys (11) live in `rules.py` and are listed in `profile.v0` as `x-cross-field-rules`; JSON Schema cannot express them, so the loader alone enforces them.
- **Pending PM question:** stage documents S1, S3, S4 and S5 apply `integrity.min_side_px`, `concepts.health.*`, `dedup.near_dup.*`, `possible_dup_band`, `max_cluster_size` and the filter thresholds inside `score`, while [execution.md](execution.md#run-modes) says `score` tolerates `fit_from_*` there. The rows follow execution.md (`tolerant_in`) and carry a "PENDING (PM)" text in the refusal message of the other modes.
- **Single-value enums kept, classified `protocol-bound` (QA round 1, F8):** `storage.write.commit` (`manifest_last`, the commit protocol), `storage.capabilities` (`probed_at_start`, [storage-backends](storage-backends.md) section 2: capabilities are probed at start, never assumed) and `ground_truth.gold_source.layout` (`folder`, R-007: the gold set is folders of images, [G](stages/G-ground-truth.md)). Each names a fact of a document, not a deployment choice; a second value needs a new protocol or format, so the key is a version marker and not a setting. Removing a key would also change stage documents this task does not own; PM may decide to drop one.
- **QA round 1 rules (T-005):** a reserved word is refused in every position a stage could read it as data: nested in an opaque value (plain or quoted, as value or map key), quoted on a key that lists sentinels, on a role key `vlm_role.v0` does not annotate with `x-curation-sentinels`. An empty value is never `null`. A relative path never holds a backslash (one rule on both platforms); `extends` and `overlay_of` resolve inside the project root. The parser bounds a plain number at 100 characters, refuses a non-finite one and nests at most 64 levels, so `int()`, `float()` and recursion cannot fail outside a `ProfileError` ([N106](note/N106-hostile-scalars-and-int-limit.md)). `Config.get` raises `KeyError` for a missing path. The exported `profile.v0` carries a derived `$defs.role_template`, so the loader and the schema accept the same role sentinels (this closes the earlier asymmetry). Schema files are written with LF and compared after line-ending normalisation (Windows autocrlf).
- **Known asymmetries and gaps:** `profile.v0` cannot tell a reserved word from text on a string key (`output.schema_id`, `template_kwargs_key`), so only the loader refuses it there; `options_order_check` and `accept_if` appeared in no document and became comments in the example; keys that are type-only for now (`root_level_images`, `other_multi_frame`, `copy_descriptor.input`, `candidate_search.method`, `scoring_fallback`, `unsupported_param_policy`, `image_resample`, `nsfw.level_map`, `contact_sheet.grid`, `gpu_pods`) are validated by their owning stage tasks.
- **Not done:** no stage code, no `curate` command (the storage layer came with T-005a); `python.package` in `.agents/project.json` and the CI wiring are the PM's. `ruff format` was not applied to the new package (a PM one-liner: `ruff format src/curation tests/profile`).

## 2026-11-11 ground-truth scenarios, documentation part

- **User input:** decisions 80 and 81 (the gold set and its all-keywords labels), S36, R-004; PM answers to Step 0 of T-003.
- **PM proposals, pending the user's review (none is approved):**
  1. Answer keys separate `expected_tags`, `known_present_tags` and `unknown_tags`; `expected_outcome` is null unless gold supports one; `forbidden_outcomes` (`reject`, `no_match`) apply only when a moved image's gold keywords intersect the receiving folder's keywords (PM limit on the Step 0 proposal).
  2. Split strategy is a profile value, `keyword_components` (default; no keyword leaks between dev and test) or `per_folder`; thresholds are fitted on dev and confirmed on test, and each reported number states its strategy. Scenario materialisation is a profile value, `copies` (default) or `manifests`.
  3. Scenario set: the seven of `dataset/README.md` plus `gold_baseline`, `composite_receives_single`, `composite_split_by_keyword` and `shared_keyword_folders`; instance counts, fractions and the near-duplicate transforms in the example profile are example values, not thresholds.
  4. `merged_folders` keeps A's `info.txt`, so B's images are known only as showing `K(B)`; a merged folder is labelled `mixed_folder`.
  5. In `composite_split_by_keyword` each part keeps the composite's description verbatim, because no per-keyword description exists and none may be written by rule.
  6. Wilson interval as the default (`normal` selectable); evaluation excludes rows with a hard technical reason from the concept score and reports them.
  7. Agent reviewers are blind to scenarios and keys; a keyword shown only partly or tiny is left out of `tags` (the user's visibility rule from S7).
  8. Prompt contract: `concept_visibility_abcd_v0` keeps its id (no calibration exists) with `keywords` and `sibling_keywords`; new `keyword_visibility_abcd_v0` for the per-keyword form.
- **Tests the code part must add:** the named override and refusal test per key of the `ground_truth` block (owned by [G-ground-truth](stages/G-ground-truth.md#configuration-ground_truth-block-validated-at-load-example-profile) and the test-plan row), including same seed byte-identical output, moves inside one split side, no keyword across sides under `keyword_components`, and `csv_mapping` equals `gold_baseline` decisions.
- **Not done:** no code, no scenario built, nothing under `dataset/` read except listings and `info.txt` as stated in the facts; no threshold.

## 2026-11-11 multi-keyword concepts

- **User input:** decisions 79 and 81 and standing rule S36 ([DECISIONS_INDEX](../tasks/DECISIONS_INDEX.md)). The specs now describe an ordered keyword list per concept; the work is documentation only, no code.
- **Approved (decision 84, 2026-11-11):** an image of a multi-keyword folder that shows none of its keywords goes to review, not reject; an empty keyword piece is dropped and a duplicate (equal after trimming, NFC and case folding) keeps its first occurrence, both reported while the run continues; a keyword containing `export.tag_separator` refuses the run before it starts, with the list; a folder name is never split.
- **Decision 83 (2026-11-11):** letter case does not distinguish keywords. Comparison is Unicode NFC then Unicode case folding (script-independent, not a per-language rule); accents still distinguish keywords (the user spoke only of case). Profile key `input.folder_mode.keyword_compare: {unicode_normalization, case_fold}`. This replaces the earlier "NFC only" proposal.
- **PM proposals, pending the user's review (none is approved):**
  1. Manifest tag text of a folded group (several spellings differing in case): the most frequent spelling among the concept files of the run, ties broken by the first in sorted order; the concept report lists every folded group with its spellings.
  2. Configuration problems at profile load: separator missing, empty, or equal to `export.tag_separator` (the keyword-with-separator refusal is approved above).
  3. Per-keyword scores live in a new S3 table `keyword_scores`; S6 gets a band `partial` for multi-keyword concepts whose composite check did not pass; a composite-absent image is never rejected on the composite alone, it goes through keyword evidence, then review (approved as to review). This raises the review rate of multi-keyword folders; measure it in A6.
  4. S7 per-keyword verification, partial band only, inside the call budget; two forms, `per_keyword_calls` and `subset_call`, chosen by new experiment A16 on ground truth, not by assertion. A one-token logprob distribution gives no per-keyword probability from a single generated subset, hence the two forms. A16 is added to the plan's experiment list by T-003.
  5. New reason code `KEYWORD_SUBSET` (an image kept with a subset of its own keywords); `RETAGGED` stays for another concept. `concepts.max_tags` counts distinct keyword texts.
  6. Gold gives positives only: no negative label exists for one keyword of a multi-keyword folder, so partial-match scenarios carry silver negatives.
- **Profile keys added to the example (values `fit_from_gt` or default):** `input.folder_mode.keyword_separator: "|"`, `router.keyword_present_p_min`, `vlm.keyword_verification: {form, p_min}`.
- **Tests T-005 must add:** override (separator `;` splits line 1 and the CSV name column the same way; a non-default `export.tag_separator`), refusal (separator missing, empty, equal to `export.tag_separator`; keyword containing `export.tag_separator`, with the offender list and before any GPU stage), data-problem tests (empty piece, duplicate after folding, nothing left falls to CSV then folder name, folder name `A | B` stays one keyword), a shared keyword across folders is one tag, two spellings that differ only in case give one tag (manifest spelling by the most-frequent rule, tie by sorted order), spellings that differ in accents give two tags, `case_fold: false` gives two tags for case variants, an unknown `unicode_normalization` is refused, and Hypothesis property tests for the splitter and comparer (NFC, case folding, trimming, order, idempotence).
- **Not done:** no code, no experiment; thresholds stay `fit_from_gt`.

## 2026-11-09 MinIO, RWX PVC and the Kubernetes layout

- **User input:** MinIO; RWX PVC mounted in the VS Code pod; raw and durable results on MinIO, PVC as scratch; GPU Jobs mount the same PVC; the user built the environment and wants no I/O bottleneck; code is deployed by the user (decisions 17 to 22).
- **Risk found:** the MinIO community repository was archived on 2026-04-25 ([N089](note/N089-minio-repository-status.md)); the deployed edition is unknown, so probes run at start.
- **Interpretations:** decision 21 is read as "the agent does not create Jobs"; decision 22 means no credential or path in code. Both await confirmation.
- **Design added:** deployment overlay, scratch tiers, bottleneck map, benchmark matrix, proposals P12 to P14.
- **Agent-read, not re-read:** N089 to N092. **Not done:** no benchmark, no check of the user's MinIO build.

## 2026-11-09 request configuration, structured output and storage (later still)

- **User input:** UD-Q2_K_XL chosen (decision 13); VLM request fields incl. top-k, top-p, penalties, thinking and effort (14); work fast on SSD, S3 and PVC (15); `json_schema` and schema format (16).
- **Verified in source by the PM:** vLLM v0.11.0 `ChatCompletionRequest` fields and llama.cpp master chat-route handling of logprobs, reasoning and `response_format`; llama.cpp server defaults are not neutral ([vlm-request](../contracts/vlm-request.md)).
- **Agent-read, not re-read:** storage facts N058, N059, N082 to N087 (Haiku research agent); N088 is an assumption.
- **Interpretation:** "schema format" is read as the schema file format for structured output and profile roles (JSON Schema 2020-12 files in `contracts/schemas/`); schemas for the whole profile and manifest are planned in T-005.
- **Proposals added:** P10 (request rules), P11 (storage layer). Rule files now say `data_root` may be a URI.
- **Not done:** no storage benchmark; no check of S3-compatible vendors; structured output together with thinking is untested.

## 2026-11-09 dev machine and OpenAI-compatible VLM (later the same day)

- **User input:** RTX 5070 8 GB dev machine, test with Qwen3.5-4B 2-bit GGUF (decision 12). Files and sizes verified in [N056](note/N056-unsloth-qwen3-5-4b-gguf.md); llama.cpp and vLLM protocol facts in [N055](note/N055-llama-cpp-server.md) and [N057](note/N057-vllm-openai-server.md).
- **PM proposals added:** P8 (OpenAI-compatible protocol for S7), P9 (dev results are plumbing only); the 2-bit file choice is an open question.
- **Unverified:** logprobs and `allowed_token_ids` on the chat route of both servers; Blackwell and Windows support in llama.cpp; 2-bit quality.
- **Note counts:** 79 notes (7 source-verified, 66 documented, 6 assumption).

## 2026-11-09 repository seeding

- **Built from:** the PM's Technical Proposal ([N000](note/N000-proposal-provenance.md)), the sibling project's `CLAUDE.md`, `.agents/`, `tasks/` policy files and `tools/agent-workflow` (copied verbatim, see the rebinding inventory (archived: [tasks/archive/seed-2026-11-09/](../tasks/archive/seed-2026-11-09/))).
- **Deviation from the sibling CLAUDE.md:** sections 8 and 10 rewritten for a batch pipeline; section 4 and 6 gained the `.venv-vllm` and `data_root` exceptions as proposals P1 and P2 (pending user review, [tasks/STATUS.md](../tasks/STATUS.md)); header and section 12 adjusted. Everything else is unchanged and keeps the sibling's decision numbers as provenance.
- **Assumption:** the user's "keep rules, new state" answer means the policy files stay verbatim even though they name the sibling project; hence P5 and T-001.
- **Rejected:** a code skeleton (CLAUDE.md forbids stubs and implementation before an explicit command); the sibling's task history (1,500 files of old evidence).
- **Risk:** 66 of 79 research notes are agent-read and not re-read by the PM; seven are source-verified; six are assumptions ([note index](note/README.md)).
- **Not done:** no tool, hook or test of `tools/agent-workflow` was run here (`not_run`); the hook settings template was not registered.
