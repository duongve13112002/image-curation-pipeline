# S6 Router

**Purpose.** Put each cluster into one of three bands so the VLM runs only where cheap signals cannot decide.

**Input and output.** `concept_scores`, `concept_stats`, `clusters`, `flags`, `concepts.health`, then `routing` (`cluster_id`, `band`, priority, candidates with `p_present`). A cluster is routed on its representative occurrence's content.

**Method.** Folder mode: a calibrator (`router.calibrator`, logistic regression or GBM, fitted in the `fit` mode on ground truth) turns the S3 evidence features of each (image, concept) pair into `p_present`, for the own concept and for every top-K candidate. All limits are fitted, never hand-set (R-004, R-032). Free-style sources get band `general_only` and skip S7.

**Bands (folder mode).**
- *present:* own concept `p_present >= router.present_p_min`, chosen so the precision of "present" on ground truth meets `router.precision_target`.
- *absent:* own concept `p_present <= router.absent_p_max` **and** the prototype signal agrees (two independent signals).
- *uncertain:* everything else.
- *candidates:* other concepts with `p_present >= router.candidate_p_min`, after removing parent-child and related pairs; they go to S7 with the cluster.

**Budget.** The VLM queue is ordered by uncertainty and served by concurrent requests; when `vlm.budget_calls` is spent the rest goes to agent review. A cluster of an unhealthy folder skips per-image VLM calls and goes to folder review.

**Compute.** CPU.

**Depends on.** S3, S4, S5. All thresholds are `fit_from_gt`.

**Failure modes.** Thresholds fitted on a small ground truth are biased; the likely-absent band is inflated when the embedding is weak for local keywords, which pushes more images to the VLM (cheaper than wrong rejects); the share of clusters in the middle band is currently unknown.

**Experiments.** A6 (middle-band share on the user's `dataset/` scenarios, then a larger pilot).
