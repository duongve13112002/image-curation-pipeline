# S5 Soft flags (quality and safety)

**Purpose.** Apply configuration to stored scores; no model runs here.

**Input and output.** S1 features and S2c scores, then the `flags` table: each filter turns its signal into levels with fitted cut points and maps each level to an action (`flag`, `review`, `reject`) from `filters.<name>.actions`; flag names: [contracts](../../contracts/README.md#enums).

| Filter | Signal | Default mode | Threshold source |
| --- | --- | --- | --- |
| Resolution and size | `min_side`, aspect, `file_bytes` | `flag`; reject only below 32 px [A] | 256 px ([N005](../note/N005-qwen-image.md)); aspect 3.0 and 5 KB ([N028](../note/N028-datacomp.md), [N029](../note/N029-coyo-700m.md)); 512 px for a high-resolution profile ([N006](../note/N006-hunyuanimage-3.md)) |
| Blur | fixed-size Laplacian, learned IQA | `flag` | low percentile within an image type, `fit_from_gt` |
| Over-compression, upscaling | bytes per pixel, JPEG quality, spectrum | `flag` | `fit_from_gt`; flag only |
| Aesthetic | LAION predictor or own head | `off`; ranking or oversampling only | none, bias recorded ([N027](../note/N027-laion-aesthetics-audit.md)) |
| Watermark | detector model (one score `watermark_p`), later a probe on the main embedding | `watermark_obvious`, `watermark_medium`, `watermark_slight`, each flag by default (decision 148) | three ordered cut points on the score, fitted ([N007](../note/N007-seedream-3.md)) |
| Text-heavy, screenshot, collage | OCR detector area, image-type model | `flag` (kept); excluding screenshots and documents is optional, default off | `fit_from_gt` |
| NSFW | four-level model (neutral, low, medium, high), NudeNet for medium and above | `nsfw_explicit` reject, `nsfw_suggestive` flag, uncertain review | `filters.nsfw.level_map` from the model's four levels to the two flags is fitted (A12); reject only when both models agree |
| AI-generated (metadata) | PNG chunk, EXIF, XMP, C2PA | `reject` by profile | high precision, low recall |
| AI-generated (pixels) | detector model or linear probe on frozen features | `flag` by default, action configurable | false-positive rate target on ground truth ([N040](../note/N040-aigc-benchmark-2602-07814.md), [N042](../note/N042-simplicity-prevails.md)) |

**Also owned by S5 (moved from S4 in T-011):** `dedup.possible_dup_band` (the `possible_dup` flag over the `possible` pairs of S4's `dup_edges`) and `dedup.representative_order` (read by the representative stage that follows S5 and writes `is_rep` and `rep_occurrence_id` into its own table `clusters_rep`; [S4](S4-dedup.md)).

**As built (T-012 piece 1; PM decisions pending user review, [implementation notes](../implementation-notes.md)).** Code: `src/curation/flags/`; tables: [contracts](../../contracts/README.md#s5-tables).

- **Two stages, one global shard each.** `flags` writes the sparse `flags` table and a report that lists every filter as `ran`, `not_run: <reason>` or `disabled`; `dedup_rep` writes `clusters_rep` (one row per occurrence: `occurrence_id`, `content_id`, `cluster_id`, `is_rep`, `rep_occurrence_id`) and never rewrites S4's `clusters`. Its input digest binds the S4 `clusters` state and the `flags` commit, so a recomputed `flags` makes it and every later stage stale.
- **`not_run`, never a guess (R-004).** A filter whose cut point is a `fit_from_*` sentinel is `not_run` with the key; `flags` commits what can run (for example `ai_metadata`, which needs no cut point). `text_heavy`, `ai_detected` and the second NSFW model have no model in the repository and are `not_run`; `aesthetic` is ranking only. `dedup_rep` is `not_run` only while S4's `clusters` is absent; `possible_dup` is `not_run` while `dedup.possible_dup_band` is a sentinel or S4 has not committed.
- **Cut points as the profile holds them.** `min_side` (shorter side), `aspect` (long over short side), `file_bytes`: a value below or above the fitted cut raises `low_quality`, with the action of `filters.<name>.actions.low_quality`. `blur` and `compression`: `threshold` is a share in [0, 1] of the run's own scores; the lowest share is flagged, and `blur` flags an image only when every listed signal (`lap_fixed` from S1, `iqa` from S2) puts it there. `watermark` (decision 148): three levels on `watermark_p`, each with its own fitted cut point `slight_min` < `medium_min` < `obvious_min` (strictly ordered, checked at load; a cut point still a `fit_from_*` sentinel is skipped by the check and the filter is `not_run`); an image gets exactly the highest level its score reaches (`watermark_slight`, `watermark_medium` or `watermark_obvious`, a score equal to a cut point reaches it), with the action of that flag; all three are `flag` in the example profile. `nsfw`: `level_map` maps each label the model stores (the largest probability of `scores.extra`) to `none`, `nsfw_suggestive`, `nsfw_explicit` or `review`; a label mapped to `review` writes `nsfw_suggestive` with the action `filters.nsfw.uncertain` (`flag` or `review`, never `reject`); `nsfw_explicit` with the action `reject` becomes `review` while `reject_requires_two_models` is true and only one NSFW signal exists (R-001). No margin column is needed: the stored probabilities give the label directly.
- **`possible_dup`.** `dedup.possible_dup_band = {phash_hamming_max, sscd_cosine_min}`: a `possible` edge between two clusters raises `possible_dup` on both images when its hash distance is within the first or its cosine reaches the second; the action is `dedup.possible_dup_action` (`flag` or `review`, never `reject`: one signal).
- **Representative.** One occurrence per cluster, by `dedup.representative_order` (`folder_mode_first` from `input.sources[].mode`; `not_rejected`: no `reject`-action flag and no stored technical fact `below_min_side`, `zero_variance` or a status other than `ok`; `resolution` and `file_bytes` larger first; `iqa` higher first, a missing score last), then `occurrence_id` ascending, so the election is total and repeatable.

**Compute.** CPU over Parquet.

**Failure modes.** The AI-detection benchmark reports a best mean accuracy of 75% and no false-positive rate, so 1% false positives flags 10,000 real photos per million images. NSFW classifiers over-flag art and traditional dress ([N031](../note/N031-unsafebench.md), [N032](../note/N032-art-nsfw-study.md)); no measurement exists for kimono or ao dai. Embedding classifiers do not replace hash-based CSAM screening ([N030](../note/N030-laion-5b.md)); no known-content hash list is available (decision 50), so this pipeline has no hash screening and reports must say so.

**Experiments.** A9, A12, A13.

**References.** N004 to N007, N023 to N043.
