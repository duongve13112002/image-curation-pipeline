# N033 LAION CLIP-based NSFW detector

- **Source:** https://github.com/LAION-AI/CLIP-based-NSFW-Detector
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S2c optional

## What this project relies on

MLP on CLIP ViT-L/14 embeddings, MIT; accuracy 0.96 on a 3,000-sample test set (LAION blog).

## Caveats

Test set was not fully manually annotated. The head only works on CLIP ViT-L/14 embeddings.
