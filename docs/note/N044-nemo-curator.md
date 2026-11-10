# N044 NVIDIA NeMo Curator image pipeline

- **Source:** https://github.com/NVIDIA-NeMo/Curator
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** architecture reference

## What this project relies on

Apache-2.0, Ray-based, DALI GPU reader, CLIP ViT-L/14 768-d embeddings, aesthetic filter (default 0.5), NSFW filter (default 0.5), semantic dedup, tar plus Parquet export. No AIGC or watermark filter ships.

## Caveats

Has no concept-verification step.
