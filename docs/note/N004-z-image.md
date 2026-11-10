# N004 Z-Image technical report (arXiv 2511.22699)

- **Source:** https://arxiv.org/abs/2511.22699
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S1, S4, S5

## What this project relies on

pHash computed from the byte stream is the first layer of data selection; embedding 100-NN graph with community detection takes about 8 hours per 1B items on 8 H800 GPUs; compression ratio and low-entropy signals; an AIGC classifier; VLM NSFW scoring. Duplicates are removed, not merged.

## Caveats

No numeric thresholds and no named dedup embedding model.
