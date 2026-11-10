# S6 Router

**Purpose.** Put each cluster into one of the bands (`present`, `absent`, `uncertain`, `partial`; `general_only` for free-style sources) so the VLM runs only where cheap signals cannot decide.

**Input and output.** `concept_scores`, `concept_stats`, `clusters`, `flags`, `concepts.health`, then `routing` (`cluster_id`, `band`, `priority`, `candidates[]` with `p_present`, and `keyword_p[]` in band `partial`). A cluster is routed on its representative occurrence's content.

**Method.** Folder mode: a calibrator (`router.calibrator`, logistic regression or GBM, fitted in the `fit` mode on ground truth) turns the S3 evidence features of each (image, concept) pair into `p_present`, for the own concept and for every top-K candidate. All limits are fitted, never hand-set (R-004, R-032). Free-style sources get band `general_only` and skip S7.

**Bands (folder mode).**
- *present:* own concept `p_present >= router.present_p_min`, chosen so the precision of "present" on ground truth meets `router.precision_target`.
- *absent:* own concept `p_present <= router.absent_p_max` **and** the prototype signal agrees (two independent signals).
- *uncertain:* everything else.
- *partial (concepts with several keywords only, decisions 79, 81):* the composite check did not give `present`. An absent band from the composite alone would lose an image that shows only some keywords (R-001), so the per-keyword evidence decides first: the same calibrator, fitted per keyword on the S3 `keyword_scores` features, gives a per-keyword `p_present`; a keyword with `p_present >= router.keyword_present_p_min` is present, and the image is routed with that verified-by-score subset. The keywords not present by score (all of them when none is) go to S7 in this band, under the call budget; the keywords present by score keep that evidence and are not re-asked; the cluster is never absent by the composite alone. Concepts with one keyword use only `present`, `absent` and `uncertain`.
- *candidates:* other concepts with `p_present >= router.candidate_p_min`, after removing parent-child and related pairs; they go to S7 with the cluster.

**Budget.** The VLM queue is ordered by uncertainty and served by concurrent requests; when `vlm.budget_calls` is spent the rest goes to agent review. A cluster of an unhealthy folder skips per-image VLM calls and goes to folder review.

**Compute.** CPU.

**Depends on.** S3, S4, S5. All thresholds, including `router.keyword_present_p_min`, are `fit_from_gt`.

**Failure modes.** Thresholds fitted on a small ground truth are biased; the likely-absent band is inflated when the embedding is weak for local keywords, which pushes more images to the VLM (cheaper than wrong rejects); the share of clusters in the middle bands (`uncertain` and `partial`) is currently unknown.

**Experiments.** A6 (middle-band share on the user's `dataset/` scenarios, then a larger pilot).
