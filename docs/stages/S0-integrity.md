# S0 Integrity (first half of the single decode pass)

**Purpose.** Decide which files are really images and record the evidence. S0 and S1 are **one read and one decode per file**: S0 is the integrity half, [S1](S1-features.md) the feature half of the same pass. Code: `src/curation/decode/` (stage name `decode`, entry `run_decode_pass`).

**Input and output.** Input source (root, mode) and file, then a `files` row in Parquet ([contracts](../../contracts/README.md#tables)): `occurrence_id` parts, `content_id`, `status`, `problem`, `decoder`, `flags`, size, format, dimensions, `n_frames`. Configured concept files (`info.txt`, the mapping CSV) are never listed (decision 67). Facts, not verdicts: `status` records what was found; whether a file is later removed or reviewed is policy (R-002). In this text `invalid` means that later outcome, never a stored `status`.

**Method.** Read the bytes once (storage read pool, `ReadOnlyView`), hash them (SHA-256 = `content_id`), open with Pillow, check the pixel count from the header, then `load()` once (`verify()` is not enough because `open()` is lazy). Extension, MIME type and magic bytes are metadata only (R-019; `mime_declared` comes from Python's built-in suffix table, never the file system registry). `pillow-heif` adds HEIC/HEIF. A file no Pillow plugin identifies goes to the decoders named in `integrity.decode_fallbacks`, in order, one call each; only `opencv` is implemented and available, and `vips` is refused with a clear error because no `libvips` wheel is usable on all four platform pairs ([N122](../note/N122-libvips-wheels.md)). A fallback is tried when Pillow identified nothing, and also when Pillow identified the format but its open-time header parse raised (an exception class, never its message text): a second decoder may read what the first could not open, and then the row is `ok`. It never overrules a verdict Pillow reached on a file it opened (`truncated`, a `load()` failure), so a decoder that tolerates truncation cannot turn a damaged file into `ok` (R-003). If no fallback accepts an open-time error the row stays `corrupt` and `problem` is `open_failed_fallback_declined` (a fallback was consulted) or `open_failed` (none was configured). Pillow limits: `integrity.max_image_pixels` warns above it and raises above twice it; `LOAD_TRUNCATED_IMAGES` is off ([N050](../note/N050-pillow-limits.md), [N120](../note/N120-pillow-13-decode-behaviour.md)). Decoding runs in worker processes with a per-file deadline (`integrity.decode_time_limit_s`) and a byte cap (`integrity.max_file_bytes`); both are resource bounds, as is `integrity.worker_start_timeout_s` (a worker not `ready` in time is killed and replaced); the OpenCV pixel guard is set before its import ([N125](../note/N125-opencv-pixel-guard-env.md)); a file is read with ranged reads of at most the cap plus one byte, never whole, so a file that grew after listing cannot exhaust memory ([N124](../note/N124-decode-determinism-and-pool-lifecycle.md)).

**Status values (technical facts, R-003).**

| `status` | Meaning |
| --- | --- |
| `ok` | Decoded; S1 features and a thumbnail exist. |
| `non_image` | No decoder identified the bytes (including an empty file). |
| `corrupt` | Identified but unreadable: `problem` is `open_failed` or `open_failed_fallback_declined` (header) or `load_failed` (pixel data). |
| `truncated` | Pixel data ends early; the file decodes under truncation tolerance, so the header is sound. |
| `animated` | GIF, APNG (an `acTL` chunk is confirmed) or WebP with more than one frame (decision 70), per `integrity.animated_formats`. |
| `too_large` | The header size is above twice `integrity.max_image_pixels` (Pillow's decompression-bomb error); the pixels are not decoded. |
| `unprocessed` | The pass could not decide: never a removal reason, later policy sends it to review (R-001). `problem` says why. |

`unprocessed` problems: `read_failed` (the read failed after `runtime.retry_limit` retries), `key_refused` (the storage layer refused the file's name, see the layer follow-up in the task report), `over_byte_cap`, `decode_timeout`, `worker_crash` (a worker died on this file `runtime.retry_limit` times), `decoder_exception` (an unexpected error in a decoder). A file is never dropped: every listed file has a row. An `ok` row may carry `problem` `icc_unusable` (an embedded profile could not be applied under `paths.thumb_color.icc: to_srgb`; the image is kept, recall first).

**Flags** (`files.flags`, fixed order `too_large`, `multi_frame`). `too_large`: decodable but above `integrity.max_image_pixels`, routed to review later. `multi_frame`: a multi-frame format other than the animated ones (MPO, TIFF, HEIC burst) decoded as its first frame, under `integrity.other_multi_frame: first_frame_and_flag`.

**Input listing and reads.** One listing per source, in the storage backend's order (a POSIX tree lists depth-first by component name, an object store by full key), then fixed-size shards of `runtime.shard_size` files; a shard id is derived from the source, its first path and its size, so an insertion before a shard's first file re-cuts every later shard and those shards are redone (documented in [execution](../execution.md#shards)). Originals are read once, in parallel, with the `storage` read settings ([storage-backends](../storage-backends.md)). A `content_id` seen again within one shard is decoded once; identical files in different shards are decoded in each (no cross-shard table lookup, so shards stay independent and resumable).

**Compute.** CPU, `runtime.cpu_workers` worker processes over shards in parallel. The sibling estimate of 15 ms per image for this half (about 4.2 CPU-hours per million images) is an assumption [A]; the pass records no timing claim.

**Depends on.** Nothing.

**Failure modes.** Rare valid formats reported broken (mitigated by the OpenCV fallback); polyglot files; legitimate huge images; read throughput on network storage; a name the storage layer refuses becomes `unprocessed`, so the dataset is short of those images until the layer follow-up.

**Experiments.** A11 (decode ms per image and cores available).

**References.** N050, N120, N122, N124, N125.
