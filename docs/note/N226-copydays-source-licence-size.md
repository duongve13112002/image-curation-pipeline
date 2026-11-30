# N226 Copydays: source, rights notice, sizes and the mirror used (U-22, decision 645)

Read 2026-11-30 by the PM. Used by T-NDCONFIRM as the public near-duplicate benchmark next to the synthetic VOC2012 duplicates.

| Claim | Class | Source |
|---|---|---|
| INRIA is the copyright holder of all Copydays images; the set is provided "as is" without warranties; the page names no licence | documented | https://lear.inrialpes.fr/~jegou/data.php.html (Copydays section, read 2026-11-30) |
| Contents: the authors' personal holiday photos, each altered by JPEG, cropping and "strong" attacks; evaluated by merging the originals into a large distractor database | documented | same page |
| Listed sizes: original 208 MB; cropped 10-80 % 2.0 GB; scale (1/16 pixels) + JPEG quality 75 to 3, 77 MB; 229 strongly attacked images (print and scan, blur, paint), 60 MB | documented | same page |
| The official archive host `pascal.inrialpes.fr/data2/holidays/` did not answer (WinError 10060 connect timeout) | experiment (one attempt, 2026-11-30 about 16:2x) | `.tmp/pm-scripts/copydays_fetch.py` run output |
| Meta FAIR VISSL mirror `https://dl.fbaipublicfiles.com/vissl/datasets/` serves `copydays_original.tar.gz` (217,895,397 bytes) and `copydays_strong.tar.gz` (62,884,651 bytes); `copydays_jpeg.tar.gz` returns HTTP 403 | experiment (HEAD requests, 2026-11-30) | the mirror URL is named in the Hugging Face loader `galilai-group/INRIA-CopyDays` (`INRIA-CopyDays.py`) |
| SSCD models are trained on ImageNet or the DISC2021 training set (Table 2, section 5.2); Copydays is used only for evaluation, with 10k YFCC100M distractors (CD10K), mAP on the "strong" subset (section 5.1) | documented (re-read 2026-11-30) | Pizzi et al., "A Self-Supervised Descriptor for Image Copy Detection", arXiv 2202.10261 |

Decisions applied: the bounded subset is original + strong (0.281 GB, hard cap 0.45 GB in the fetch script); the cropped set (2.0 GB) is not fetched; the JPEG subset is unavailable on the mirror and its transforms are covered by the synthetic VOC2012 families. Rights are recorded as facts and do not hold the set back (S39, decision 228). Files live under `data/datasets/copydays/` (Git-ignored). Fetched 2026-11-30 (experiment, fetch script output): `copydays_original.tar.gz` 217,895,397 bytes, SHA-256 `8b85b7914fd0145bc258bde3440f6a622243ca91ee085fe2025ce7bdeb0bfb8e`, 157 files extracted; `copydays_strong.tar.gz` 62,884,651 bytes, SHA-256 `7852c64aa4a37e8329ce08159fc947c16f09c66737db0a2479a90fc9ae40760c`, 229 files extracted (both counts match the page); 0.281 GB written.
