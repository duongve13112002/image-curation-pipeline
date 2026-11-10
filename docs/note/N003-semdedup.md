# N003 SemDeDup (arXiv 2303.09540)

- **Source:** https://arxiv.org/abs/2303.09540
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S4 (explicitly not used to merge)

## What this project relies on

k-means (50K clusters for LAION-440M) then cosine comparison inside each cluster; epsilon 0.03 removes about 50% of LAION; about 110 GPU-hours for 440M items.

## Caveats

Semantic thinning of training data, not copy detection. This project does not use it to decide that two images are the same.
