# N006 HunyuanImage 3.0 technical report (arXiv 2509.23951)

- **Source:** https://arxiv.org/abs/2509.23951
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S1, S4, S5

## What this project relies on

More than 10B raw images, under 45% kept. Stage 1: below 512 px, broken files, exposure and saturation, MD5. Stage 2: watermark, logo, text, collage, border and AIGC detectors plus clarity and aesthetic scores with a global and per-genre thresholds. Stage 3: embedding-cluster dedup removes about 0.5%. Sources with a high AIGC share are dropped.

## Caveats

Threshold values are not reported.
