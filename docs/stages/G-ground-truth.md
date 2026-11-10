# G Ground truth

**Purpose.** Measure and fit the pipeline on labels it did not produce (R-007).

**Source.** The user supplies a small labelled subset, `dataset/`: many folders, each already classified by the user, in total under about 1,000 images. These labels are **gold**. Agents read the folders as they are; they never edit them.

| Step | Content |
| --- | --- |
| 1. Scenarios | Agents build test inputs from `dataset/` without changing it: copies with folders merged (two concepts in one folder), images moved to a wrong folder, folders split, duplicates and near-duplicates added (resized, re-encoded, cropped copies), files without a text file, a mapping CSV, and a free-style mix with no folder names. Each scenario records the expected outcome and tags per occurrence in a Parquet answer key (`labels_gt`) generated from the gold folder labels. Gold labels are single-label; several-tag correctness is measured only on images the user labels with several concepts or on composite images built for a scenario |
| 2. Run | The pipeline runs on every scenario on the dev machine (decision 61); results are compared with the answer key |
| 3. Silver labels | For signals the subset does not label (watermark, text, NSFW, blur, image type), a teacher labels images: first the test model (decision 55), with swapped answer order; it is accepted only if its labels meet the target against the gold `dataset/` labels per class, otherwise the teacher becomes a configured cloud model (Claude, default `claude-haiku-5-5`, or Gemini, default `gemini-3.1-flash-lite`) after the user supplies a key and a call budget. Agreement goes to silver; disagreement goes to agent review |
| 4. Measure | Precision and recall with confidence intervals per outcome and per scenario; the interval is reported, never only the point value |
| 5. Avoid circularity | A model never scores labels it produced; a teacher counts only after its labels are measured against gold |
| 6. AI-generated labels | Only from generation metadata or images generated here by a known generator; never "looks synthetic" |
| 7. Splits | Dev (fit thresholds) and test (report), split by folder so a folder never sits in both |
| 8. Later rounds | Agent-review verdicts become silver labels; those the user confirms become gold |

**Metrics (R-001 to R-007).** Recall retained, auto-keep precision, review rate, removal precision, tag correctness (single and several tags), duplicate precision and recall. Thresholds are chosen for the smallest review rate with recall retained at or above `decision.recall_target`. With n labelled items the 95% interval of a rate p is about 1.96 x sqrt(p(1 - p) / n): a small subset gives wide intervals, so results are ranges, and thresholds fitted on it are confirmed on a larger sample before a production run.

**Limits.** A subset under about 1,000 images cannot fit every threshold tightly; rare outcomes need targeted scenarios; label quality depends on how the "visible to the eye" rule is worded, so the user reviews the labelling instructions first.
