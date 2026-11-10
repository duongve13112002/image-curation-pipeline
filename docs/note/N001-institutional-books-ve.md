# N001 Institutional Books: Visual Elements (arXiv 2608.18957)

- **Source:** https://arxiv.org/abs/2608.18957
- **Class:** source-verified (documented, source-verified, experiment or assumption)
- **Verified by:** PM read the primary source on 2026-11-09 (PDF text: Table 4, sections 5 and 6.1.2)
- **Checked:** 2026-11-09
- **Used in:** S1, S2b, S4

## What this project relies on

Table 4 on a set of 376 grayscale illustration crops in 70 duplicate groups (232 unique): SSCD P 0.93, R 0.82, F1 0.87 at threshold 0.83, 123 img/s; OpenCLIP F1 0.74; CLIP 0.65; MetaCLIP 2 0.61 (31 img/s); SigLIP 2 0.59; pHash size 16 best F1 0.72 (278 img/s). Resize to a fixed size gave P 0.84 / R 0.82 and padding gave P 0.92 / R 0.75. Final dedup uses the intersection of pHash groups (144-bit, Hamming 16) and SSCD embedding groups (cosine distance 0.14, FAISS HNSW): 43.7M candidates, pHash alone -22.2%, embedding alone -31.0%, intersection -19.6%; the largest embedding group had 824,599 items. Captions came from GPT-4.1-nano at 47.8 captions/s wall-clock with 128 CPU workers.

## Caveats

Tiny evaluation set of book illustrations; thresholds do not transfer to web photos. The sibling research report called the captioner GPT-4.1 and pHash F1 0.70; both were wrong (see N080).
