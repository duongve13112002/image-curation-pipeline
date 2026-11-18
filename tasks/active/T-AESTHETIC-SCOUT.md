# T-AESTHETIC-SCOUT: public aesthetic ground truth and candidate facts

Kind: scout. R-IDs: R-004, R-007, R-008, R-037 (decisions 228, 301, 302, 303, 306, 314, 315).
Role: read-only research scout (Gemini Flash). Write nothing except the review result; the PM writes the notes in `docs/note/` from your report.

## Context
- Decision 301: aesthetic scoring is wanted, as ranking or flag only (R-001: never a reject reason). Candidates are compared per image on human aesthetic scores before any adoption.
- Decision 302: candidates are (1) a small head trained on the stored SigLIP 2 image embeddings (first candidate), (2) the LAION improved aesthetic predictor (note N025), (3) aesthetic-predictor-v2.5 (note N026), (4) the configured dev VLM with an aesthetic prompt, (5) Q-Judger (`Qwen/Qwen-Image-Bench`) on the user's backend only. Metrics: per-image Spearman and Pearson correlation, the low-score flag operating point, pairwise order agreement, a bias audit (N027), cost per image.
- Decision 303: ground truth is public sets with per-image human aesthetic scores only.
- Decision 315: downloads total at most 20 GB under `data/datasets/` (a subset when a set is larger; archives deleted after extraction).
- S39 (decision 228): licence, privacy and source are recorded as facts only, never a reason to drop a set.
- S44 (decision 306): never propose dropping or switching a candidate model; report facts only.

## Goal
1. A ranked shortlist (at most 5) of public image sets with per-image human aesthetic scores, for example AVA, AADB, TAD66K, KonIQ-10k style sets, LAION-Aesthetics human-rated subsets, PARA, or newer ones (2024-2026). For each: primary page URL, host and download route (direct file, Hugging Face repo id, Kaggle, Google Drive), total size in GB, image count, score format (mean opinion score, vote histogram, rater count per image), official splits, checksum availability, licence and terms as facts, and the subset that fits the 20 GB cap.
2. For each candidate model (2) to (5): primary source URL, the exact Hugging Face repo id and file names with sizes where public, input resolution, the image encoder it expects (CLIP ViT-L/14, SigLIP, other), whether its published training data overlaps a shortlisted set (a train/test leak to avoid), and any published correlation on a shortlisted set with the URL.
3. For candidate (1): whether any public work trains an aesthetic head on SigLIP or SigLIP 2 embeddings, with its reported correlation and URL.
4. A recommended ground-truth plan: which sets, which subset, which split for fitting the head versus testing every candidate, and why.

## Rules
- Every number carries a claim class: documented (read on the primary page, give the URL), source-verified, or assumption. A number you did not read on its primary page is an assumption.
- No downloads, no code, no edits to tracked files, no paid or provider calls, no GPU.
- Report in English.

## Report
Your answer is the report: sections Goal 1 to Goal 4, then `Noticed, not done`. Keep it under about 120 lines.
