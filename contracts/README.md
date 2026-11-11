# Data contracts

The single specification of identities, tables, enums and the manifest. No schema code exists yet (task T-005). A change here is a contract change: update the stage documents and [configs/curation.example.yaml](../configs/curation.example.yaml) in the same change. How runs, shards and resume work: [docs/execution.md](../docs/execution.md).

## Identity

| Name | Meaning |
| --- | --- |
| `source_id` | id of a configured input source (`input.sources[].id`) |
| `relative_path` | path of the file relative to its source root, forward slashes, kept byte for byte (no Unicode normalisation of the path itself; concept names are matched after NFC, keywords after NFC and Unicode case folding, decision 83) |
| `occurrence_id` | `(source_id, relative_path)`: one file at one place. Key of `files`, `decisions`, `review_queue`, `agent_reviews` and the manifest |
| `content_id` | `sha256:<hex>` of the file bytes. Key of everything computed from pixels (`features`, embeddings, `scores`, `concept_scores`, `vlm_calls`): identical files are processed once |
| `concept_id` | in folder mode, `(source_id, folder relative path)` of the folder that directly holds the images; files directly in a source root belong to the concept named by the root folder |

Two identical files in two folders are two occurrences with one `content_id`; they form one exact-duplicate cluster whose candidate concepts are both folders.

## Tables

Append-only Parquet or Arrow (R-030), partitioned by shard, written by resumable stages (R-031). Every row computed by a model carries `model_id` (repository, revision, weights hash) and `stage_hash` ([execution](../docs/execution.md#stage-hash)).

| Table | Key | Main columns | Written by |
| --- | --- | --- | --- |
| `files` | `occurrence_id` | `content_id`, `folder`, `size_bytes`, `format`, `status` (`ok`, `non_image`, `corrupt`, `truncated`, `animated`, `too_large`, `unprocessed`), `problem`, `decoder`, `flags[]`, `mime_declared`, `magic`, `width`, `height`, `mode`, `n_frames`, `exif_orientation` (columns and enums below) | S0/S1 |
| `features` | `content_id` | `phash144`, `blur_lap`, `tenengrad`, `brightness_mean`, `brightness_std`, `entropy`, `zero_variance`, `jpeg_q_est`, `bytes_per_pixel`, `aspect`, `ai_meta_source`, `below_min_side`, `thumb_shard`, `thumb_offset` (columns below) | S0/S1 |
| `embedding`, `copy_descriptor` | `content_id` | `model_id`, `vector` (fixed-size list of float16, L2-normalised), `stage_hash` (columns below) | S2a, S2b |
| `scores` (long) | `content_id`, `signal`, `model_id` | `value`, `extra` (JSON), `stage_hash`; signals `iqa`, `nsfw_level`, `watermark_p` (S2, T-008), later `nudenet`, `text_area_ratio` (T-008b), `image_type`, `ai_detected_p` | S2c |
| `concepts` | `concept_id` | `keywords[]` (ordered, one or more; each is one tag text), `keywords_source` (`text_file`, `csv`, `folder_name`), `keyword_problems[]` (dropped empty or duplicate pieces, fallbacks taken), `description`, `text_hash`, `health` (`coherence`, `healthy`) | S3 |
| `concept_stats` | `concept_id`, `model_id` | `median`, `mad` of image-to-concept similarity over all images (for z-scores of any concept) | S3 |
| `concept_scores` | `content_id`, `model_id` | `topk_concept_ids[]`, `topk_scores[]`, `topk_z[]` (K = min(`concepts.top_k`, number of concepts)), `proto_cos_own` | S3 |
| `keyword_scores` | `content_id`, `concept_id`, `keyword_index`, `model_id` | `score`, `z`, `rank` of the keyword's own text embedding against the image, for the keywords of the own concept and of each top-K concept that has several keywords; `z` uses that keyword's own statistics over all images | S3 |
| `concept_relations` | `a`, `b` | `relation` (`same`, `parent`, `child`, `sibling`, `related`, `unrelated`), `source` (`model`, `agent`, `user`), `confidence` | S3 |
| `dup_edges`, `clusters` | `a`, `b` / `content_id` | `kind` (`near`, `possible`; an exact duplicate is one `content_id` with `n_occurrences` above 1, not an edge), `phash_dist`, `sscd_cos`, `via`, `in_cluster`; `cluster_id`, `cluster_size`, `n_occurrences`, `guard`, `embedding_status` (the representative columns `is_rep`, `rep_occurrence_id` come from a later stage after S5; see [S4 tables](#s4-tables)) | S4 |
| `flags` | `content_id`, `flag` | `level`, `action` (`flag`, `review`, `reject`), `signal_value` | S5 |
| `routing` | `cluster_id` | `priority` (VLM queue order, by uncertainty), `band` (`present`, `absent`, `uncertain`, `partial`, `general_only`), `candidates[]` with `p_present` per (concept), `keyword_p[]` per keyword for the own concept in band `partial` | S6 |
| `vlm_calls` | `call_id` | `content_id`, `concept_id`, `prompt_id`, `provider`, `model_id`, `scoring_mode` (`score_first_token`, `structured_answer`), `p_a`..`p_d`, `incomplete_letters`, `warnings[]`, `request_hash`, `latency_ms` | S7 |
| `decisions` | `occurrence_id`, `run_id` | `outcome`, `tags[]`, `flags[]`, `reasons[]`, `config_hash` | S8 |
| `review_queue`, `agent_reviews` | `occurrence_id`, `batch_id` | `queue_reason`; per verdict `agent`, `model`, `effort`, `prompt_id`, `verdict`, `tags[]`, `reason`, `reviewed_at` | S8, agent review |
| `labels_gt` | `occurrence_id`, `scenario_id`, `task` | `expected_outcome` (null when gold does not support one), `forbidden_outcomes[]`, `expected_tags[]` (recall target), `known_present_tags[]`, `unknown_tags[]`, `label_certainty` (`gold_exact`, `gold_partial`, `construction_only`), `source_occurrence_id` (gold occurrence the row derives from), `dup_group` (equal-bytes group by SHA-256, null if alone; scored on S4 exact duplicates), `near_dup_group` (an original and its transformed copies, null if none; scored on pHash and SSCD clusters; kept separate because the two stages are scored differently), `mixed_folder` (bool), `label`, `tier` (`gold`, `silver`), `annotator`, `seed`, `split` (`dev`, `test`), `split_group` (keyword component or folder), `split_strategy` (`keyword_components`, `per_folder`) | G |
| `ground_truth_scenarios` | `scenario_id` | `kind` (scenario name), `instance_index`, `seed`, `config_hash` (of the `ground_truth` block), `gold_fingerprint` (SHA-256 over the gold file listing, the size and the SHA-256 of every file, so a swapped image of equal size changes it), `steps` (JSON: operations with source and destination occurrence ids), `materialise` (`copies`, `manifests`), `root`, `n_rows`, `skipped_reason` (null unless the instance found no structure) | G |
| `registry` | `run_id` | profile, profile hash, code version, model manifest, stage states | every run |

**Decode-pass columns (T-006/T-007, `src/curation/decode/tables.py`).** One `files` row per listed file, so no image is dropped; one `features` row per `content_id` per shard, only for `status` `ok`. A column unknown for a row is null, never a placeholder.

- `files.status`: `ok` (decoded), `non_image` (no decoder identified the bytes), `corrupt` (identified, unreadable), `truncated` (pixel data ends early, header sound), `animated` (GIF, APNG or WebP with several frames, decision 70), `too_large` (header size above twice `integrity.max_image_pixels`), `unprocessed` (the pass could not decide; never a removal reason, later policy sends it to review, R-001). These are facts; the outcome `invalid` (`CORRUPT`, `TRUNCATED`, `ANIMATED`, ...) is computed later from them.
- `files.problem` (null or one code): `open_failed` (the identified format's header raised and no fallback decoder was configured), `open_failed_fallback_declined` (the same, and every configured fallback decoder was consulted and declined), `load_failed` (on `corrupt`); `read_failed`, `key_refused`, `over_byte_cap`, `decode_timeout`, `worker_crash`, `decoder_exception` (on `unprocessed`); `icc_unusable` (on `ok`: the embedded profile could not be applied, the image is kept).
- `files.decoder`: `pillow` or `opencv` (the decoder that produced the pixels or the verdict), null when none ran.
- `files.flags[]`: a subset of `too_large` (decodable but above `integrity.max_image_pixels`, on the first decoder and on the OpenCV fallback alike) and `multi_frame` (first frame of a non-animated multi-frame format), in that order; empty list when none.
- `files.folder`: the relative folder of the file (empty for the source root). `files.relative_path` of a name that is not valid UTF-8 is stored with backslash escapes for the invalid bytes.
- `features.zero_variance`: every pixel of every band of the decoded, oriented image is identical, measured in the image's own mode before any conversion; an alpha band counts, and 16-bit, 32-bit integer and float modes use their raw values. It does not depend on `paths.thumb_color`.
- `features.below_min_side`: the smaller side is below `integrity.min_side_px`; null while that key holds a `fit_from_*` sentinel.
- `features.thumb_shard` is `<shard id>/<tar file name>` of the stage `decode`; `thumb_offset` is the byte offset of the 512-byte tar header of the member `<content hex>.jpg` ([N123](../docs/note/N123-thumbnail-tar-shards.md)). Read back with `curation.decode.read_thumbnail`.
- Profile keys added for the pass: `paths.thumb_color` (`alpha`, `background_rgb`, `icc`: a representation choice, not a fitted threshold), `paths.thumb_resample` (a `PIL.Image.Resampling` member name, upper case; thumbnail and working-size resize) and `paths.thumb_jpeg_subsampling` (`4:4:4`, `4:2:2`, `4:2:0`), all three in the stage hash; `integrity.decode_time_limit_s`, `integrity.max_file_bytes` and `integrity.worker_start_timeout_s` (resource bounds, not in the stage hash); `runtime.redo_undecided_shards` (bool, not in the stage hash; [execution](../docs/execution.md#resume)).

### Decode pass index

Table `decode_index` (one file `pass_index.parquet` per source, stage `decode_index`, shard id `shard_id_for(source_id, "decode-pass-index")`; written through the storage layer after every decode shard of the source has committed and only when the pass had no error; code `src/curation/decode/index.py`). While a pass that changes a shard is running, or after it was killed before its index write, the same index shard holds an "open" marker instead (one file `pass_index_open.json`, no table) and readers raise `IndexStale`; the final index write replaces it. This covers a killed or interrupted pass; two passes over one source at the same time are unsupported (one pass per source at a time: a PM rule pending user review; decision 92 itself fixes one writer per shard) and can leave a reader with the rows of the first pass's listing ([execution](../docs/execution.md#shards), known limit). One row per current shard, in listing order:

| Column | Type | Meaning |
| --- | --- | --- |
| `source_id` | string | the source |
| `position` | int64 | order of the shard in the source's listing |
| `shard_id` | string | the decode shard that is current for this stage hash and listing |
| `files` | int64 | number of `files` rows (occurrences) in that shard |
| `input_digest` | string | the shard's input digest |
| `attempt_id` | string | the committed attempt of that shard's state file |

A reader calls `curation.decode.read_index` for the entries and `read_current_rows` for exactly one `files` row per listed occurrence; the latter raises `IndexStale` when a listed shard's committed attempt no longer matches. Shards of an older listing stay on storage and are not listed. With no index (a failed or interrupted pass) a reader must not assume the shards on storage are the current ones.

### S2 GPU pass tables

Stage `gpu_pass` (T-008; code `src/curation/gpu_pass/`). One shard per current decode shard; its state file (committed last, through the storage layer) lists five files. Resume, stage hash and the reader: [S2](../docs/stages/S2-gpu-pass.md); a reader calls `curation.gpu_pass.read_tables(store, settings, source_id, file_name)`, which raises `GpuPassStale` when any current shard is missing or was written under another stage hash.

| File | Columns (all non-null unless stated) | Meaning |
| --- | --- | --- |
| `index.parquet` | `content_id`, `status` (`ok`, `thumb_unreadable`, `bad_output`), `problem` (null when `ok`) | one row per `features` row of the decode shard, in its order, so no image vanishes (R-001); `thumb_unreadable`: the thumbnail member could not be read or decoded and no model saw the image; `bad_output`: some slot answered with a non-finite or zero value for it (the problem names the slot) |
| `embedding.parquet` | `content_id`, `model_id`, `vector` (`fixed_size_list<halffloat>[output_dim]`), `stage_hash` | S2a; the vector is L2-normalised in float32, then stored as float16; a row missing here has `status` other than `ok` in the index |
| `copy_descriptor.parquet` | same columns | S2b; **L2-normalised raw descriptor, not centered**: centering is a global step of [S4](../docs/stages/S4-dedup.md) |
| `scores.parquet` | `content_id`, `signal`, `model_id`, `value` (float64), `extra` (JSON text or null), `stage_hash` | `iqa`: the metric's raw score (TOPIQ-NR: higher is better, roughly 0 to 1; no threshold, R-004; one row per image when `gpu_pass.heads.iqa.enabled`, no row when it is off), `extra` = `{"metric": ...}`; `nsfw_level`: sum of (label position x probability) over the model's own label order, `extra` = `{"labels": [...], "p": [...]}`; `watermark_p`: probability of the label named by `gpu_pass.heads.watermark_p.positive_label`, `extra` null. Scores only; no decision (R-002) |
| `gpu_meta.json` | `code_version`, `device`, `images`, `statuses`, `peak_vram_mb`, `slots` (per slot: `model`, `model_ref`, `precision`) | evidence of what ran; not a result |

`model_id` is `<repository>@<revision>:<16 hex>` of the registry entry (`ModelSpec.model_ref`; the 16 hex digits are the start of the SHA-256 of the entry's file list: paths, sizes and hashes). The widths of the vectors are the registry's `output_dim`, checked against every model answer. Profile keys: `models.<id>.*`, `embedding.{main_model,copy_descriptor}`, `gpu_pass.*`, `runtime.vram_check.*`; the stage hash covers the models' identity, preprocessing and the library versions, not batch size, devices, workers or budgets.

**Row encoding of `labels_gt` (ground-truth builder).** `occurrence_id` and `source_occurrence_id` are structs `{source_id, relative_path}`. A scenario file has `source_id` = its `scenario_id` (the pilot profile names the source after it); a gold file has the literal `gold` and its path below the gold root. Builder rows have `task` = `concept`, `tier` = `gold` (`label_certainty` carries the difference), `annotator` = `user` for every image row (a transformed copy keeps `user` because its tags are the user's; `label_certainty` = `construction_only` marks it as built) or `builder` for side-file rows, and `label` null. Rows are sorted by key. A side file copied into a scenario has `expected_outcome` = `non_image`, empty tag sets and `construction_only`; concept files (`info.txt`, the mapping CSV) have no row.

## S4 tables

Written by `src/curation/dedup/` (T-011; [S4](../docs/stages/S4-dedup.md)), all Parquet, global (one shard of the stage named in the first column). Profile keys: `dedup.candidate_search.*`, `dedup.near_dup.*`, `dedup.max_cluster_size`, `dedup.medoid_cosine_min`; `dedup.possible_dup_band` and `dedup.representative_order` are read by S5 and the later representative stage, not by S4.

| Stage and file | Columns | Notes |
| --- | --- | --- |
| `dedup_center` `nodes.parquet` | `node` (int64, the row index), `content_id`, `phash144`, `embedding_status` (`ok`, `no_descriptor`, `degenerate`), `n_occurrences`, `first_source_id`, `first_relative_path`, `thumb_shard`, `thumb_offset` | one row per distinct `content_id` of `features`, first-seen order across sources |
| `dedup_center` `centering.parquet` | `model_id`, `n`, `nodes`, `searchable`, `dim`, `ids_digest` (digest of the ordered content ids; a resumed run refuses another order), `mean` (float64 list) | the corpus mean of the descriptors (decision 120); `n` 0 when the corpus has no descriptor |
| `dedup_pairs` `pairs.parquet`, `pairs_meta.json` | `a`, `b` (node indices, `a` < `b`), `phash_dist`, `sscd_cos` (centered, float32, null when a side has no usable descriptor), `via` (bit mask: 1 hash, 2 embedding) | every candidate inside the envelope `dedup.near_dup.start.*` with both raw signals and no threshold applied: the audit export for A7; the hash channel keeps the `dedup.candidate_search.hash_k` nearest neighbours per query, the embedding channel at most `k + 1` hits per query, so a block holds at most `block_rows * (k + 1 + hash_k)` rows; a pair the cap drops and the embedding top-k also misses is not stored (a possible lost merge, counted per query) (`pairs_meta.json`: `queries`, `hash_queries`, `saturated`, `hash_saturated`, `hash_pairs`, `embedding_pairs`, `pairs`, `engine`); read it with `curation.dedup.read_audit` (joined to content ids, refuses pairs of another centering or of another pairs stage hash) |
| `dedup_recall` `recall.parquet` | `query`, `true_neighbours`, `found` | seeded exact re-run of sampled queries against the approximate engine; absent when the probe is off or the engine is exact |
| `dedup_clusters` `dup_edges.parquet` | `a`, `b` (`content_id`, `a` < `b`), `kind` (`near`: both signals pass; `possible`: exactly one passes, never merged), `phash_dist`, `sscd_cos`, `via`, `in_cluster` | no `exact` rows: identical bytes are one `content_id`, see `clusters.n_occurrences`; `in_cluster` is false for a `near` edge cut by the chaining guard |
| `dedup_clusters` `clusters.parquet`, `dedup_report.json` | `content_id`, `cluster_id` (the smallest `content_id` of the cluster), `cluster_size` (distinct `content_id`), `n_occurrences`, `guard` (`none`, `kept_after_guard`, `split_off`, `dissolved`), `embedding_status` | one row per node, so every image has a cluster; no `is_rep` or `rep_occurrence_id` |

**Interface of the later representative stage (after S5; not built in T-011).** It reads `clusters` and S5 `flags`, orders the members by `dedup.representative_order` and writes the representative columns `is_rep` and `rep_occurrence_id` for each occurrence, so S6 to S8 decide on the representative and propagate. S4 never needs S5.

## Enums

**Outcome** (one per occurrence, `decisions.outcome`):

| Outcome | Meaning | `remove` (export profile defaults) |
| --- | --- | --- |
| `keep` | kept; `tags` may hold one or several keywords (none in free-style) | `false` |
| `no_match` | folder mode: no concept is present | `export.remove.no_match`, default `false` (kept with empty tags, decision 66) |
| `review` | still unresolved after agent review (`unsure`, `refused`, or not reviewed because quota ran out) | `export.remove.unresolved_review`, default `false` (decision 65) |
| `reject` | a soft filter at action `reject`, a reviewed reject, or an absent concept with two independent signals and no other concept | `true` |
| `duplicate` | a non-representative member of a duplicate cluster | `true` |
| `non_image` | not decodable as an image (by content, R-019) | `true` |
| `invalid` | corrupt, truncated, animated (GIF, APNG or WebP with several frames, decision 70), zero-variance, below the minimum side | `true` |

Only the export profile computes `remove` (S9), from the outcome and optionally from flags (`export.remove.flags`, default empty); stages never write `remove`.

**Flags** (`flags.flag`): `watermark_slight`, `watermark_medium`, `watermark_obvious`, `text_heavy`, `screenshot_document`, `nsfw_suggestive`, `nsfw_explicit`, `ai_metadata`, `ai_detected`, `low_quality`, `blur`, `over_compressed`, `too_large`, `multi_frame` (non-animated multi-frame formats: first frame used), `possible_dup`. Each filter maps its levels to an action in the profile (`filters.<name>.actions`).

**Reason codes** (`decisions.reasons`): `NON_IMAGE`, `CORRUPT`, `TRUNCATED`, `ANIMATED`, `ZERO_VARIANCE`, `TOO_SMALL`, `EXACT_DUP`, `NEAR_DUP`, `NO_MATCH`, `RETAGGED`, `KEYWORD_SUBSET`, `MULTI_CONCEPT`, `UNCERTAIN_CONCEPT`, `FOLDER_UNHEALTHY`, `WATERMARK`, `TEXT_HEAVY`, `NSFW`, `AI_METADATA`, `AI_DETECTED`, `LOW_QUALITY`, `REVIEW_REJECT`, `UNRESOLVED_REVIEW`.

**Warnings** (`vlm_calls.warnings`, run reports): `SCORING_FALLBACK`, `PARAM_UNSUPPORTED`, `PARAM_OVERRIDDEN`, `IMAGE_FORMAT_CHANGED`, `PROVIDER_REFUSED`, `QUOTA_EXHAUSTED`.

**Agent review verdicts** (`agent_reviews.verdict`): `keep` (with `tags`, each from the run's keywords), `reject`, `unsure`, `refused` (the provider declined the image). An agent verdict is final evidence: `keep` and `reject` resolve the item; `unsure` and `refused` leave the outcome `review`.

## Tags

A concept has an ordered list of one or more **keywords**; a tag is one keyword, verbatim (decisions 68, 79, 81). Sources, in order (R-013): line 1 of the concept text file, else the CSV name column (when `name_column_enabled`), else the folder name. Text-file line 1 and the CSV name column are split on `input.folder_mode.keyword_separator` (default `|`, one value for both); each piece is trimmed and otherwise kept verbatim; the folder name is one keyword and is never split. Keywords are compared after Unicode NFC followed by Unicode case folding (`input.folder_mode.keyword_compare`, decision 83): spellings that differ only in case are one keyword and one tag; accents still distinguish keywords; case folding is a script-independent Unicode operation, not a per-language rule. The tag text written to the manifest is the most frequent spelling among the concept files of the run, ties broken by the first in sorted order, and the concept report lists every folded group with its spellings (PM proposal, pending the user's review). The same keyword text in several folders is one tag; each folder keeps its own description and its own verification. No translation, no parent added (a present child does not add its parent). Tags of `same` concepts stay separate names. Free-style occurrences have no tags.

Example: `info.txt` line 1 `Áo bà ba | Nón lá | Khăn rằn` gives keywords `["Áo bà ba", "Nón lá", "Khăn rằn"]`; a kept image of that folder that shows all three has `decisions.tags` = those three, and the manifest `tags` = `Áo bà ba,Nón lá,Khăn rằn` with the default `export.tag_separator`.

**Data problems** in one concept file never stop a run (approved, decision 84): an empty piece (two separators in a row, or a trailing one) is dropped; a duplicate (equal after trimming, NFC and case folding) keeps its first occurrence; both are listed in `concepts.keyword_problems` and the concept report. When no keyword remains, the next source applies (CSV row, then folder name) and the report says so.

**Configuration problems** are refused: `input.folder_mode.keyword_separator` missing or empty, or equal to `export.tag_separator`, is refused when the profile is loaded. A keyword that contains `export.tag_separator` is refused when concepts are loaded (S3 concept loading, before any GPU work), with the list of every offending concept and keyword, so the manifest could not be corrupted later.

## Manifest (S9)

`data_root/exports/<run_id>/<source_id>/manifest.parquet` (or `.arrow`), plus `data_root/exports/latest.json` naming the newest run. One row per occurrence, including non-images; configured concept files (`info.txt`, the mapping CSV) are never listed.

| Column | Type | Content |
| --- | --- | --- |
| `relative_path` | string | as in Identity |
| `remove` | bool | from the export profile |
| `tags` | string | the kept keywords of the occurrence, joined by `export.tag_separator` (default `,`) in the order of `decisions.tags`, empty when none |
| `outcome`, `reasons`, `content_id`, `run_id`, `config_hash` | string, list | optional (`export.extra_columns`) |

## Schemas

JSON Schema draft 2020-12 files in [schemas/](schemas/): `teacher_label.v0`, `concept_relation.v0`, `vlm_role.v0` (drafts, `vlm_role.v0` updated by T-005 for the `structured_answer` mode, the role-to-backend binding and a null image size). T-005 generates `profile.v0`, `decision.v0` and `manifest.v0` from the loader's definitions (`python -m curation.profile.export --dir contracts/schemas --write`; `--check` fails on drift, and a test runs the same check); do not edit them by hand. `profile.v0` lists the sentinels and the rules across keys (`x-cross-field-rules`) that only the loader enforces. Its roles refer to `$defs.role_template`, which the exporter derives from `vlm_role.v0`: a property of `vlm_role.v0` that carries `x-curation-sentinels` also accepts the sentinels it lists, so the loader (which reads the same annotation) and `profile.v0` accept the same role keys as unfitted. Written files always have LF line endings; the drift check ignores CRLF (a Windows checkout may convert). T-013c owns `review_batch.v0` and `agent_review.v0`; T-012a owns `structured_answer.v0`. VLM request fields and provider mapping: [vlm-request.md](vlm-request.md).

## Profile contract

- **Full profiles** (`configs/curation.example.yaml`) define every key. A profile may `extends:` another and override any key (the dev profile does); **deployment overlays** (`overlay_of:`) may override only `deployment`, `storage`, `runtime`, `paths` and `pvc`, never a model, threshold or prompt. `extends` and `overlay_of` are mutually exclusive, and the parent path is relative to the file that names it. Maps merge by key; scalars and lists replace. The merged profile is validated, then hashed. The `pvc` block exists exactly when `storage.scratch.tier` is `pvc_rwx` (an overlay supplies it).
- `status` is `template` (sentinels allowed; it can be inspected, never run) or `ready` (the value a profile gets once every key its run mode reads holds a real value; a run refuses `template`).
- Every key is required after merging; an unknown key or a missing key is refused. An absent value is written as YAML `null` (never the word `none`), only where a key allows it; a key with nothing after the colon is refused, never read as `null` (write `null` or `~`). A key that is optional (absent allowed) is one the contracts say so for: `vlm.backends.<name>.base_urls`, `model.{source, file, mmproj_file}`, `pvc` and the manifest's optional columns. `storage.capabilities` and `pvc.backend_fs` accept the enum value `probed_at_start`.
- The loader takes the project root as an explicit argument; relative paths resolve against it, never against the working directory. A relative path is written with `/` on every platform: a backslash in a relative path is refused (it is a separator on Windows and part of a file name on Linux), and an absolute path is native. `extends` and `overlay_of` may use `..` but must resolve (links included) to a file inside the project root. A path that leaves the project (links resolved) is refused unless its key may point anywhere; object-store locations are URIs (`s3://...`) for `data_root` and the input roots; a credential path must lie under the project's `.secrets/` folder, has no `..` segment, and is never opened by the loader.
- **YAML is read strictly:** a duplicate key, an anchor, an alias, a tag or a second document is refused, and a sentinel is read only from a plain (unquoted) scalar (a quoted reserved word is text on a key that lists no sentinel and refused on one that does, see Sentinels). A plain `null`, `true`, `false` or number is never accepted as text: quote it. Quoting is also how a keyword separator or any text value that looks like another type is written. Parser limits (protocol-bound): a plain number longer than 100 characters or not finite (`1e999`), and nesting deeper than 64 levels, are refused with the file and line, never an uncaught error. `Config.get("a.b")` raises `KeyError` for a path the profile does not have (no default parameter); it returns `None` only for a key whose value is `null`.
- The config object holds values only (no process state): two loads of the same files give byte-identical canonical JSON and the same `sha256:` hash, on any machine and working directory. `python -m curation.profile <file> --project-root <dir> [--mode <m>]` checks a profile and prints that hash.
- **Sentinels** mark values not known yet; a run refuses a sentinel only in the keys its stages read ([execution](../docs/execution.md#run-modes)): `fit_from_gt`, `fit_from_bench`, `fit_from_pilot`, `fit_from_audit` (an experiment produces the value, never a person guessing it, R-004), `pin_required` (an exact model revision), `deploy_required` (set for the machine or deployment), `design_required` (decided by the implementing task with evidence), `ask_user` (the PM asks the user, only for call budgets of paid providers). Only `ask_user` is ever a question for the user. A sentinel is read only from a plain (unquoted) scalar and only where the key lists it (in a role: where `vlm_role.v0` lists it with `x-curation-sentinels`, today `design_required`). On a key that lists sentinels a reserved word is refused in any quoting (a quoted `"pin_required"` would otherwise pass as a real revision), and a reserved word is refused everywhere inside a value whose shape no document states (an opaque map or list), as a value or as a map key.
- YAML pitfall: YAML 1.1 parsers read unquoted `off`, `on`, `yes`, `no` as booleans; enum values are quoted and the loader parses with a schema.

**Commit protocol (T-005a; code in `src/curation/storage`).** A stage result of many files is committed by its state file, written last. Each attempt writes its data files under its own random directory (`shards/<shard>/<stage>/<attempt>/<name>` with `storage.write.key_prefix_spread: shard_id`, `shards/<stage>/<shard>/<attempt>/<name>` with `none`; the attempt is 32 lowercase hex digits), each file atomically (a temporary name then `os.replace` on posix, one upload on an object store). The state file `data_root/registry/state/<stage>/<shard>.json` is then written as one atomic single-key replace or PUT. Readers and the resume check trust only the files it lists. `storage_state.v1` is one JSON object (UTF-8, sorted keys, at most 16 MiB), every field required, unknown and duplicate keys refused:

| Field | Type | Meaning |
| --- | --- | --- |
| `schema` | string | `storage_state.v1` |
| `stage`, `shard` | string | one path component each; must equal the names in the file's key |
| `stage_hash` | string | hash of the stage's configuration and model revisions; a resume with another value redoes the shard |
| `input_digest` | string | digest of the shard's inputs |
| `attempt_id` | string | 32 lowercase hex digits; every listed key has a directory named by it and is not under `registry/` |
| `status` | string | `complete` |
| `created_at` | string | ISO 8601 time (the writer uses UTC) |
| `files` | list | `{key, size, checksum: {algo: "sha256", hex}}` per file, sorted by key; keys unique, no two differing only by case |

**What the resume check proves.** The state file parses, its `stage_hash` and `input_digest` match, and every listed file exists with the listed size (one size check per file, in parallel). **A size check does not detect a corruption that keeps the size** (bit rot, a bad copy, a store that rewrote bytes). `verify_shard` re-reads each file and compares sha256; it is meant to run on demand: audits, experiments, before the apply script copies or moves a shard's files, and after copying a data root, not on every resume. Two writers of one shard end with exactly one writer's complete list (decision 92); the guaranteed and not-guaranteed behaviour is in [storage-backends](../docs/storage-backends.md#two-writers-of-one-shard-decision-92). **The capability record is one file per process:** `registry/storage/<run id>/<process id>.json` (`storage_probe.v1`; `<process id>` is 32 random hex digits per opened store, and the record carries it, `scratch_tier` and the TLS mode `disabled` / `certifi` / `ca_bundle`). Several processes of one run never write the same record or probe key (each probes under `registry/probes/<run id>/<process id>/` and cleans only that). **The orphan sweep** (the clock is the store's own, `registry/clock/<hex>`) never removes the attempt the state file names when it deletes, an attempt whose newest file is younger than `storage.write.orphan_min_age_s`, or an unnamed attempt while the state file itself is younger than that age (it may be the result a reader still holds); `orphan_min_age_s` must exceed the longest gap between two files of one attempt and the longest read of a superseded result. `storage_state.v1` is unchanged by this rule: the state file's own modification time is the moment of supersession. **Evidence for that age:** each process's final run record holds `counters.commit.max_gap_ms` (the longest gap between two landed files of one attempt, and between the last file and the state write, in milliseconds on that process's monotonic clock); set `orphan_min_age_s` well above the largest value over the runs. **A process that is killed writes no final record**, so its counters are lost (the record written at open has none). **Listing and input names (T-005c):** the storage layer lists in full-key order (UTF-8 bytes of the key) on every backend, so a source's listing, and therefore its shard cut, is the same on a local disk and on an object store; a read-only input view accepts every name its backend can hold and keeps only the containment rules (a name that is not valid UTF-8, or on Windows a name Windows would open as another file, is refused with its reason), see [storage-backends](../docs/storage-backends.md#listing-order-and-input-names-t-005c).

**Storage keys in the profile (T-005a).** `storage.scratch.evict` is the enum `lru`; `storage.write.key_prefix_spread` is `shard_id` or `none`; `storage.read.cache` is `scratch` or `direct`; `storage.object.probes.<name>: false` records the capability as `not_probed` and a caller that requires it stops with its name and the backend. New keys (sentinels in the base example until fitted or designed): `storage.write.parallel_writes` (`fit_from_bench`), `storage.write.orphan_min_age_s`, `storage.posix.replace_retries.{max,backoff_s}`, `storage.scratch.claim_stale_s` (a claim not refreshed for this long belongs to a dead or stalled owner; an owner refreshes it every third of that time while its part file is being written; it must be at least twice the longest time between two writes of a fill), `storage.scratch.claim_poll_s` (seconds between looks at another process's claim; greater than 0 and at most `claim_stale_s`), `storage.object.timeouts.{connect_s,read_s}` (`design_required`). Run modes that read them: [execution](../docs/execution.md#run-modes). `storage.object.tls.ca_bundle: null` means the trust bundle shipped with botocore (certifi), not the operating system store.
