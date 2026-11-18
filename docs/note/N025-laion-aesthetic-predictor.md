# N025 LAION improved-aesthetic-predictor

- **Source:** https://github.com/christophschuhmann/improved-aesthetic-predictor ; https://api.github.com/repos/christophschuhmann/improved-aesthetic-predictor/contents
- **Class:** documented (README, GitHub API)
- **Verified by:** primary page and GitHub API re-read 2026-11-18 (T-AESTHETIC-RES)
- **Checked:** 2026-11-18
- **Used in:** S2c optional; T-AESTHETIC candidate (2)

## What this project relies on

Apache-2.0. The README gives no threshold, no benchmark and no input size; it says only "CLIP embeddings" (the `l14` in the file names suggests ViT-L/14; the page does not confirm it). AVA SRCC 0.665 comes from pyiqa `laion_aes` (earlier note); the Q-Align paper table lists an "Aesthetic Predictor" at 0.721 SRCC on AVA test (https://arxiv.org/html/2312.17090, N194), which is not the same measurement.

## Revision and files

Latest commit `6934dd81792f086e613a121dbce43082cb8be85e` (2023-10-12). Weights in the repository: `sac+logos+ava1-l14-linearMSE.pth` 3,714,759 B (git blob `7c0d8aa2923efd62fcdddced392cf17c237150dd`), `ava+logos-l14-linearMSE.pth` 3,714,759 B, `ava+logos-l14-reluMSE.pth` 3,714,887 B. No SHA-256 is published; the scout's 2.6 MB size is wrong. [documented]

## Training data (leak table input)

AVA ("already prepared" Google Drive data), plus SAC and Logos named only in file names. The AVA split used is not stated, so the whole of AVA is treated as seen. TAD66K, PARA, AADB: not mentioned (unknown, not proven unseen). [documented]

## Caveats

Requires CLIP embeddings, which the main embedding is not.
