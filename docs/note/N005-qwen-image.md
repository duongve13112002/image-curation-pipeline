# N005 Qwen-Image technical report (arXiv 2508.02324)

- **Source:** https://arxiv.org/abs/2508.02324
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S1, S5

## What this project relies on

Seven-stage filter. Stage 1: broken file, file size, resolution below 256p, dedup, NSFW. Stage 2: rotation, clarity, luma, saturation, entropy, texture. Stage 4: dense or very small text. Stage 5: quality, aesthetic, watermark, QR and barcode. Images from other AI models are excluded as a conservative stance. A strict 1328p cut caused significant data loss.

## Caveats

No numeric thresholds beyond the 256p resolution floor.
