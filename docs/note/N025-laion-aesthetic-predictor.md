# N025 LAION improved-aesthetic-predictor

- **Source:** https://github.com/christophschuhmann/improved-aesthetic-predictor
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S2c optional

## What this project relies on

CLIP ViT-L/14 plus MLP; Apache-2.0; AVA SRCC 0.665 (pyiqa `laion_aes`). The README gives no threshold.

## Caveats

Requires CLIP ViT-L/14 embeddings, which the main embedding is not.
