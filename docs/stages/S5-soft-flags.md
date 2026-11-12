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
| NSFW | four-level model (neutral, low, medium, high) and NudeNet's two level scores (`nudenet_suggestive`, `nudenet_explicit`) | `nsfw_explicit` reject, `nsfw_suggestive` flag, uncertain review | `filters.nsfw.level_map` from the model's four levels to the two flags and `filters.nsfw.nudenet_cuts` (a suggestive and an explicit cut of the NudeNet scores) are fitted (A12, T-022). **Combination (T-008c; S5 code not built yet):** both models at explicit: `nsfw_explicit` with `actions.nsfw_explicit`; exactly one at explicit, or NudeNet did not run on the image (gate, head off): `uncertain` (review); either at suggestive and none at explicit: `nsfw_suggestive`; `reject_requires_two_models: false` lets one explicit signal take the `nsfw_explicit` action. A missing NudeNet row is "not run", never "not explicit". No hash screening and no CSAM screening exist (R-009) |
| AI-generated (metadata) | PNG chunk, EXIF, XMP, C2PA | `reject` by profile | high precision, low recall |
| AI-generated (pixels) | detector model or linear probe on frozen features | `flag` by default, action configurable | false-positive rate target on ground truth ([N040](../note/N040-aigc-benchmark-2602-07814.md), [N042](../note/N042-simplicity-prevails.md)) |

**Also owned by S5 (moved from S4 in T-011):** `dedup.possible_dup_band` (the `possible_dup` flag over the `possible` pairs of S4's `dup_edges`) and `dedup.representative_order` (read by the representative stage that follows S5 and writes `is_rep` and `rep_occurrence_id` into `clusters`; [S4](S4-dedup.md)).

**Compute.** CPU over Parquet.

**Failure modes.** The AI-detection benchmark reports a best mean accuracy of 75% and no false-positive rate, so 1% false positives flags 10,000 real photos per million images. NSFW classifiers over-flag art and traditional dress ([N031](../note/N031-unsafebench.md), [N032](../note/N032-art-nsfw-study.md)); no measurement exists for kimono or ao dai. Embedding classifiers do not replace hash-based CSAM screening ([N030](../note/N030-laion-5b.md)); no known-content hash list is available (decision 50), so this pipeline has no hash screening and reports must say so.

**Experiments.** A9, A12, A13.

**References.** N004 to N007, N023 to N043.
