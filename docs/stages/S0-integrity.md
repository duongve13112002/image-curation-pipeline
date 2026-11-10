# S0 Integrity (first half of the single decode pass)

**Purpose.** Decide which files are really images and record the evidence. S0 and S1 are **one read and one decode per file**: S0 is the integrity half, [S1](S1-features.md) the feature half of the same pass.

**Input and output.** Input source (root, mode) and file, then a `files` row (`occurrence_id`, `content_id`, `status`, size, format, dimensions, `n_frames`) in Parquet ([contracts](../../contracts/README.md)). Configured concept files (`info.txt`, the mapping CSV) are never listed (decision 67).

**Method.** Read the bytes once, hash them (SHA-256 = `content_id`), open with Pillow and call `load()` (`verify()` is not enough because `open()` is lazy). Check the pixel count from the header before decoding. Extension, MIME type and magic bytes are metadata only (R-019). Use `pillow-heif` for HEIC and a fallback decoder (libvips, then OpenCV) before declaring a file broken. Pillow limits: 89,478,485 pixels warns, twice that raises; `LOAD_TRUNCATED_IMAGES` is False by default ([N050](../note/N050-pillow-limits.md)). A `content_id` seen before is not decoded again.

**Outcomes (technical facts, R-003).** Undecodable after fallbacks: `non_image` (`NON_IMAGE`) or `invalid` (`CORRUPT`). Truncated: `invalid` (`TRUNCATED`). GIF, APNG or WebP with more than one frame: `invalid` (`ANIMATED`, decision 70); other multi-frame formats (MPO, TIFF, HEIC bursts) use the first frame and get the flag `multi_frame`. Over the pixel limit but decodable: flag `too_large`, routed to review. Keys: `integrity.*`.

**Input listing and reads.** The file list comes from an inventory or manifest, or a parallel listing of folder prefixes, never a serial scan of every key; originals are read once, in parallel, with the `storage` read settings ([storage-backends](../storage-backends.md)). Shards: [execution](../execution.md#shards).

**Compute.** CPU, one worker per core over shards in parallel. The sibling estimate of 15 ms per image for this half (about 4.2 CPU-hours per million images) is an assumption [A].

**Depends on.** Nothing.

**Failure modes.** Rare valid formats reported broken (mitigated by fallbacks); polyglot files; legitimate huge images; read throughput on network storage.

**Experiments.** A11 (decode ms per image and cores available).

**References.** N050.
