# T-DSSCOUT: public datasets for blur, compression, watermark and NSFW positives

Brief: PM, 2026-11-15 (decision 221). Scout: Codex `dsscout-cx2` (role `codex-docs`, model gpt-6.1-terra, effort medium). The worktree copy was removed before it was copied; the PM restored this text verbatim from the worker's file as read at 11:40.

## Step 0

- **Unknowns and failure modes:** Primary sources may omit sizes, binary labels, licensing, provenance or illegal-content screening; graded quality alone cannot establish a binary defect. The 18 GB remainder is approximate.
- **Questions, ranked:** (1) Is a documented screening statement available for any NSFW candidate? Proposed answer: treat silence as unknown, never as clearance. (2) Are subset sizes and binary class counts documented? Proposed answer: mark unstated values and do not invent them.
- **Plan:** (1) Read fit context and primary dataset sources; (2) rank 2–4 candidates for each fit, recording all six requested fields; (3) propose only a size-accounted download set or explicitly identify the blocker. Finish when four tables, rankings and the budget calculation are recorded.

## Results (R-004, R-007, R-008, R-009, R-003)

**Reading convention:** D = documented by the linked primary source; A = scout inference or proposed use. `not stated` means not found in the cited source, not zero. Size means hosted bytes unless otherwise qualified; smaller useful subset size is not stated unless explicitly given. A type of distortion is not automatically a label for a *severe* defect; a separately agreed, independently judged binary severity label is required. Split by original scene to prevent leakage (A).

### Blur candidates, ranked

| Rank and primary source / host | Licence and terms | Size; counts and useful subset | Labels and origin | Domain |
|---|---|---|---|---|
| 1. [Kwentar blur dataset](https://github.com/Kwentar/blur_dataset), official GitHub download links | D: licence and terms not stated in README; verify the actual archive terms. | D: total and smallest subset sizes not stated; 1,050 photos in 350 triplets, 700 blurred and 350 sharp. | D: each triplet contains a sharp, defocused and motion-blurred capture; binary class follows capture type (A), severity may need separate annotation. | D: photographed scenes with real camera blur; A: closer to web photography than simulated distortions. |
| 2. [LIVE In the Wild Challenge](https://www.live.ece.utexas.edu/research/ChallengeDB/index.html), official download; [authors' description](https://live.ece.utexas.edu/publications/2017/kim2017deep.pdf) | D: free for research; authors request citation; inspect download copyright notice for full terms. | D: 1,162 images; total and useful subset size not stated; positive/negative counts not stated. | D: authentic mixed distortions, graded MOS; a blur-specific binary label is not established in these sources. A: candidate pool only; obtain independent blur labels before fit. | D: consumer mobile-camera images; A: relevant to crawled photos. |

### Compression candidates, ranked

| Rank and primary source / host | Licence and terms | Size; counts and useful subset | Labels and origin | Domain |
|---|---|---|---|---|
| 1. [LIVE Wild Compressed Picture Quality](https://live.ece.utexas.edu/research/twostep/index.html), official Box download linked there | D: UT Austin copyright notice permits use, copying, modification and distribution for any purpose with full notice and source acknowledgement in publications; citations requested; form/password required. | D: 80 authentic references and 320 compressed versions, four levels each; total and smallest subset sizes not stated; counts of *heavily* compressed positives and true negatives not stated. | D: JPEG re-encoding at four severity levels, MOS, original references have authentic mixed impairments. A: compression type identifies generated compression, not the heavy/not-heavy binary boundary; label severity independently. | D: mobile-capture wild images; A: plausible web-photo domain, but compression is generated. |
| 2. [LIVE IQA Release 2](https://live.ece.utexas.edu/research/Quality/subjective.htm), official download; [authors' dataset description](https://live.ece.utexas.edu/publications/2014/zhang2014c.pdf) | D: research community free of charge, form/password and copyright notice apply; full notice needs inspection. | D: 29 reference images, 779 distorted images across five types; total and subset bytes and JPEG-only count not stated; heavy positives/negatives not stated. | D: synthetic JPEG/JPEG2000 and other named distortion types with DMOS. A: isolate JPEG by type, then obtain independent labels for heavy vs not heavy; undistorted references supply possible negatives. | D: natural reference imagery; A: less representative of web-crawl distribution than wild captures. |

### Visible watermark candidates, ranked

| Rank and primary source / host | Licence and terms | Size; counts and useful subset | Labels and origin | Domain |
|---|---|---|---|---|
| 1. [PITA](https://huggingface.co/datasets/bastienp/visible-watermark-pita/tree/dea57119cf23f5e392e166af7a7b0887b26d4c59), pinned HF `bastienp/visible-watermark-pita` revision `dea57119cf23f5e392e166af7a7b0887b26d4c59`; [creator](https://github.com/tgenlis83/dnn-watermark) | D: dataset licence and terms not stated in cited card; underlying COCO/OpenLogo rights require separate checking. | D: pinned repository 1.21 GB; smallest useful subset size not stated. Current [viewer](https://huggingface.co/datasets/bastienp/visible-watermark-pita) reports 19,516 rows and 1.78 GB converted files, which need not describe the pinned revision. Counts of positive/negative *images* not stated. | D: generated text/logo overlays on COCO images with bounding boxes; creator describes single watermarked images. A: bounding boxes identify overlay positives; obtain verified clean negatives separately and check image-level counts. | D: COCO base photographs; A: web-photo-like subject variety, synthetic watermark rather than naturally posted watermarks. |
| 2. [Watermark Dataset](https://huggingface.co/datasets/GeraldNdawula/Watermark_Dataset), HF `GeraldNdawula/Watermark_Dataset`, [tree](https://huggingface.co/datasets/GeraldNdawula/Watermark_Dataset/tree/main) | D: dataset licence and terms not stated; underlying CelebA terms must be checked. | D: 261 MB repository; 4,000 pairs, 4,000 overlaid positives and 4,000 clean counterparts (A: counts follow the documented row schema); smallest useful subset bytes not stated. | D: paired clean and synthetic proof watermark images. A: paired indicator supplies binary labels; subject to confirming clean originals lack incidental marks. | D: 128×128 CelebA face crops; A: narrow web-photo domain and synthetic marks; only a weak fallback. |

### NSFW candidates, ranked for investigation only

| Rank and primary source / host | Licence and terms | Size; counts and useful subset | Labels and origin | Domain, collection, screening and public problems |
|---|---|---|---|---|
| 1. [UnsafeBench](https://unsafebench.github.io/), official page links gated HF dataset | D: available upon request; licence and other terms not stated on cited page. | D: 10,146 annotated images across 11 unsafe categories; bytes, sexual-positive and negative counts, smallest useful subset not stated. | D: human annotated safety categories including sexual; real and AI-generated. A: map sexual vs safe only after verifying annotation semantics, multi-label exclusions and actual class counts. | D: LAION-5B real images and Lexica generated images collected via unsafe keyword searches; no consent or illegal-content screening stated on cited page. [Associated Press](https://apnews.com/article/3081a81fa79e2a39b67c11201cfd085f) reports Stanford investigators found suspected CSAM in LAION-5B, not necessarily this subset; the primary report was inaccessible. A: lineage creates unresolved risk; no recommendation to download without documented subset-specific screening. |
| 2. [NSFW data source URLs](https://github.com/EBazarov/nsfw_data_source_urls), official archived GitHub | D: MIT repository licence; it does not establish licences or consent for linked images; linked content can change and repository is unmaintained. | D: 1,589,331 URLs, estimated ~500 GB after downloading/cleaning; smallest useful subset bytes, actual image count and binary negative count not stated. | D: category-labelled URLs; A: categories can suggest positives but require independent validation; no verified binary negative set. | D: links to external sites, historical URL collection; consent and illegal-content screening not stated. No dataset-specific public incident verified in this search; absence of a report is not evidence of safety. A: high-risk, do not download. |

### Proposed download set and budget

**No complete four-fit set can be size-verified or recommended from the documented evidence.** The only size-accounted initial candidate is PITA at **1.21 GB** hosted at the pinned revision (D), leaving approximately **16.79 GB** of the brief's approximate 18 GB allowance (A, decimal arithmetic). It supplies synthetic watermark positives only, and no verified clean negative count. Actual local disk use including extraction/cache is not established. Kwentar blur, LIVE Wild Compressed and any NSFW candidate have unknown useful download sizes, so their sum is **1.21 GB + unknown**, not a demonstrated ≤18 GB set. Synthetic benchmark positives also do not satisfy the brief's request for real compression/watermark positives. Do not download NSFW candidates until the PM resolves provenance and screening; the project has no known-content hash screening (R-009). Before any later authorized download, establish source revision, licensing, storage footprint and SHA-256 per decision 162; this scout downloaded nothing.

## Findings index

DS1: authentic blur triplets exist; DS2: MOS alone does not identify the requested binary defect; DS3: two compression leads and two watermark leads use generated defects; DS4: NSFW provenance and screening insufficient for a download recommendation; DS5: full four-fit download size cannot be established. Stanford primary report fetch returned 403; the linked report is a lead, not independently read.

## PM decisions (pending user review)

- Download Kwentar blur (real captures) and PITA (watermark overlays on COCO): task T-DSDL.
- Compression: no download; the LIVE sets need a form and their JPEG is generated, like the builder's `reencode`, so synthetic positives from gold are used (decision 221).
- NSFW: no candidate meets the decision 222 check (documented illegal-content filtering); no NSFW download. The NSFW fit stays `not_run`; models flag and agent review judges (R-009).

## Handoff

- **Current status:** research report delivered; blocked on real compression and watermark positives and on NSFW screening.
- **What was already done:** four ranked tables with primary sources and a budget.
- **What the next agent must do:** T-DSDL downloads the two picked sets with hashes and notes.
- **What must not be repeated:** do not equate MOS or a synthetic distortion type with a real binary severe-defect label; do not treat absent screening documentation as a pass.
