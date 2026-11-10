# S1 Features, hash and thumbnail (second half of the single decode pass)

**Purpose.** Compute every cheap CPU feature on the image S0 already decoded and write a thumbnail so GPU stages never decode the original.

**Input and output.** The decoded image of S0, then `features` keyed by `content_id` (original size, aspect, mode, frame count, orientation, `jpeg_q_est`, `bytes_per_pixel`, `phash144`, `blur_lap`, `tenengrad`, brightness, entropy, `zero_variance`, `ai_meta_source`) and thumbnail shards (WebDataset tar, [N045](../note/N045-webdataset.md)).

**Method.** On the decoded image: `exif_transpose`, resize to `features.working_size_long_side`, compute features, write the thumbnail (`paths.thumb_long_side`, JPEG `paths.thumb_jpeg_quality`; both fitted in experiment A8). pHash is 144-bit (DCT 12x12) with banded LSH candidates (no all-pairs comparison), as in [N001](../note/N001-institutional-books-ve.md). JPEG quality is estimated from Pillow's quantization tables. AI metadata: PNG chunks `parameters`, `prompt`, `workflow`, EXIF Software, XMP `DigitalSourceType`, presence of C2PA ([N053](../note/N053-ai-generation-metadata.md)). Bytes per pixel and a low-entropy signal follow [N004](../note/N004-z-image.md).

**Outcomes.** Technical facts only: every pixel identical (`invalid`, `ZERO_VARIANCE`); a side below `integrity.min_side_px` (`invalid`, `TOO_SMALL`; the value is fitted, start 32 [A]). Everything else is a score for S5.

**Shards.** Thumbnail tar files are written to scratch and committed with a manifest last; size about `storage.write.shard_target_mb` ([execution](../execution.md#shards)).

**Compute.** CPU, parallel over shards. Thumbnails need about 60 to 120 KB each, roughly 60 to 120 GB per million images [P]; check disk first.

**Depends on.** S0 (same pass).

**Failure modes.** Laplacian variance depends on the scene (flat backgrounds and bokeh look blurry), so it is a flag only; pHash is not robust to mirroring or strong crops; stripped metadata means no flag does not mean real.

**Experiments.** A8 (does the thumbnail size keep watermark and text signals), A9 (learned IQA versus Laplacian), A15 (thumbnail size and disk).

**References.** N001, N004, N045, N050, N053.
