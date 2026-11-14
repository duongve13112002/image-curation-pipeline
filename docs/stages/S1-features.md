# S1 Features, hash and thumbnail (second half of the single decode pass)

**Purpose.** Compute every cheap CPU feature on the image S0 already decoded and write a thumbnail so GPU stages never decode the original.

**Input and output.** The decoded image of S0, then `features` keyed by `content_id` (`phash144`, `blur_lap`, `tenengrad`, `brightness_mean`, `brightness_std`, `entropy`, `zero_variance`, `jpeg_q_est`, `bytes_per_pixel`, `aspect`, `ai_meta_source`, `below_min_side`, `thumb_shard`, `thumb_offset`; [contracts](../../contracts/README.md#tables)) and thumbnail shards (plain tar, one `<sha256 hex>.jpg` member per image, [N123](../note/N123-thumbnail-tar-shards.md); WebDataset naming is a later view, [N045](../note/N045-webdataset.md)). Only `ok` files get a features row. `curation.decode.read_thumbnail(store, thumb_shard, thumb_offset)` returns the member name and its JPEG bytes with one ranged read (the shard's state file names the tar).

**Method.** On the decoded image: `exif_transpose`, convert to 8-bit RGB (`paths.thumb_color`), compute the features, write the thumbnail (`paths.thumb_long_side`, JPEG `paths.thumb_jpeg_quality`; both fitted in experiment A8). A thumbnail is never upscaled. Definitions:

- `phash144`: 144-bit perceptual hash, 18 bytes. The grey image is box-resized to 48 x 48, an integer type-II DCT is taken with a cosine table built in decimal arithmetic (no platform `libm`, no BLAS), the lowest 12 x 12 block is thresholded at the median of its AC coefficients, row-major, most significant bit first. Same bytes on every platform ([N124](../note/N124-decode-determinism-and-pool-lifecycle.md)). Banded LSH candidates (no all-pairs comparison) are built from it later, as in [N001](../note/N001-institutional-books-ve.md).
- `blur_lap`, `tenengrad`: variance of the 4-neighbour Laplacian and mean squared Sobel magnitude over the interior of the grey image at `features.working_size_long_side`; null under 3 pixels in a side. Scene-dependent signals, a flag only.
- `brightness_mean`, `brightness_std` (population), `entropy` (Shannon, bits) of the 8-bit grey values at the working size.
- `zero_variance`: every pixel of every band identical. A hard fact (R-003), so it is measured on the decoded, oriented image in its own mode **before** any conversion: an alpha band counts (a white logo on a transparent background is not flat), and 16-bit, 32-bit integer and float modes are compared on their raw values (a 16-bit grey image of 0 to 128 is not flat). It does not change with `paths.thumb_color`. On the OpenCV fallback it is measured on OpenCV's own array, not on the 8-bit copy made for Pillow.
- `jpeg_q_est`: IJG quality that would produce the first quantization table, from Pillow's tables (null for non-JPEG).
- `bytes_per_pixel` (file bytes over pixels, [N004](../note/N004-z-image.md)), `aspect` (width over height after orientation).
- `ai_meta_source`: metadata marks present, in the fixed order `png_parameters`, `png_prompt`, `png_workflow`, `exif_software`, `xmp_digital_source_type`, `c2pa` ([N053](../note/N053-ai-generation-metadata.md)). Presence only, not proof of generation; absence does not mean real.

**Thumbnail colour (`paths.thumb_color`).** `alpha: composite|discard`, `background_rgb`, `icc: to_srgb|ignore`. The example uses `composite`, white, `ignore`. This is a **representation choice** to be compared in experiment A8 together with the thumbnail size, not a fitted threshold; the sentinel rule does not apply. 16-bit grey is scaled to 8-bit with rounding because Pillow's own conversion clips it ([N121](../note/N121-pillow-mode-conversion-clipping.md)). The resampling filter and the JPEG chroma subsampling are experiment variables of A8, so they are required profile keys, not source constants: `paths.thumb_resample` (a `PIL.Image.Resampling` member name such as `BILINEAR`, used for the thumbnail and for the working-size resize that sharpness and tone are measured on) and `paths.thumb_jpeg_subsampling` (`4:4:4`, `4:2:2` or `4:2:0`). The example profile uses `BILINEAR` and `4:2:0`; both are in the stage hash and recorded in each shard's `decode_meta.json`. JPEG `optimize` and `progressive` stay fixed off (`artifact-bound`: they change how the same quantised coefficients are entropy coded, never a pixel; [N123](../note/N123-thumbnail-tar-shards.md)).

**Outcomes.** Technical facts only: `zero_variance` and `below_min_side` (the smaller side is below `integrity.min_side_px`; null while the profile still holds its `fit_from_*` sentinel, so no value is invented). Both are facts here; the later `invalid` verdict (`ZERO_VARIANCE`, `TOO_SMALL`) is policy over these columns. Everything else is a score for S5.

**Shards.** Per shard the pass writes `files.parquet`, `features.parquet`, the thumbnail tar files and `decode_meta.json`, then the state file last ([execution](../execution.md#shards)); a tar is cut at about `storage.write.shard_target_mb`.

**Compute.** CPU, parallel over shards. Thumbnails need about 60 to 120 KB each, roughly 60 to 120 GB per million images [P]; check disk first.

**Depends on.** S0 (same pass).

**Failure modes.** Laplacian variance depends on the scene (flat backgrounds and bokeh look blurry), so it is a flag only; pHash is not robust to mirroring or strong crops; stripped metadata means no flag does not mean real.

**Experiments.** A8 (does the thumbnail size and colour handling keep watermark and text signals), A9 (learned IQA versus Laplacian), A15 (thumbnail size and disk).

**References.** N001, N004, N045, N050, N053, N121, N123, N124.
