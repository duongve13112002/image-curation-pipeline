# S5 Soft flags (quality and safety)

**Purpose.** Apply configuration to stored scores; no model runs here.

**Input and output.** S1 features and S2c scores, then the `flags` table: each filter turns its signal into levels with fitted cut points and maps each level to an action (`flag`, `review`, `reject`) from `filters.<name>.actions`; flag names: [contracts](../../contracts/README.md#enums).

| Filter | Signal | Default mode | Threshold source |
| --- | --- | --- | --- |
| Resolution and size | `min_side`, aspect, `file_bytes` | `flag`; reject only below 32 px [A] | 256 px ([N005](../note/N005-qwen-image.md)); aspect 3.0 and 5 KB ([N028](../note/N028-datacomp.md), [N029](../note/N029-coyo-700m.md)); 512 px for a high-resolution profile ([N006](../note/N006-hunyuanimage-3.md)) |
| Blur | fixed-size Laplacian, learned IQA | `flag` | low percentile within an image type, `fit_from_gt` |
| Over-compression, upscaling | bytes per pixel, JPEG quality, spectrum | `flag` | `fit_from_gt`; flag only |
| Aesthetic | LAION predictor or own head | `off`; ranking or oversampling only | none, bias recorded ([N027](../note/N027-laion-aesthetics-audit.md)) |
| Watermark | detector model (one score `watermark_p`), later a probe on the main embedding | `watermark_obvious` reject, `watermark_medium` review, `watermark_slight` flag | two cut points on the score, fitted ([N007](../note/N007-seedream-3.md)) |
| Text-heavy, screenshot, collage | OCR detector area, image-type model | `flag` (kept); excluding screenshots and documents is optional, default off | `fit_from_gt` |
| NSFW | four-level model (neutral, low, medium, high), NudeNet for medium and above | `nsfw_explicit` reject, `nsfw_suggestive` flag, uncertain review | `filters.nsfw.level_map` from the model's four levels to the two flags is fitted (A12); reject only when both models agree |
| AI-generated (metadata) | PNG chunk, EXIF, XMP, C2PA | `reject` by profile | high precision, low recall |
| AI-generated (pixels) | detector model or linear probe on frozen features | `flag` by default, action configurable | false-positive rate target on ground truth ([N040](../note/N040-aigc-benchmark-2602-07814.md), [N042](../note/N042-simplicity-prevails.md)) |

**Also owned by S5 (moved from S4 in T-011):** `dedup.possible_dup_band` (the `possible_dup` flag over the `possible` pairs of S4's `dup_edges`) and `dedup.representative_order` (read by the representative stage that follows S5 and writes `is_rep` and `rep_occurrence_id` into `clusters`; [S4](S4-dedup.md)).

**Meaning of the fitted cut points (fit mode, T-022a).** `filters.min_side.flag_below` and `filters.file_bytes.flag_below` flag a value strictly below the cut (`x < cut`); `filters.aspect.flag_above` flags strictly above it (`x > cut`); the aspect is folded to `max(width / height, height / width)` before the comparison (S1 stores width / height). `dedup.possible_dup_band` is the object `{phash_hamming_max, sscd_cosine_min}`: a pair is possible when its Hamming distance is at most the first and its cosine at least the second, and it is not near. A consumer that uses non-strict or unfolded comparisons reads a different value than the one fitted.

**Compute.** CPU over Parquet.

**Failure modes.** The AI-detection benchmark reports a best mean accuracy of 75% and no false-positive rate, so 1% false positives flags 10,000 real photos per million images. NSFW classifiers over-flag art and traditional dress ([N031](../note/N031-unsafebench.md), [N032](../note/N032-art-nsfw-study.md)); no measurement exists for kimono or ao dai. Embedding classifiers do not replace hash-based CSAM screening ([N030](../note/N030-laion-5b.md)); no known-content hash list is available (decision 50), so this pipeline has no hash screening and reports must say so.

**Experiments.** A9, A12, A13.

**References.** N004 to N007, N023 to N043.
