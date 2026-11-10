# N002 SSCD: self-supervised descriptor for copy detection (CVPR 2022)

- **Source:** https://arxiv.org/abs/2202.10261
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S2b, S4

## What this project relies on

ResNet50 `sscd_disc_mixup`, 512-d, MIT licence. DISC2021 uAP 72.4% with score normalization (61.4% without); Copydays strong mAP 86.6 to 88.4%. The repository suggests cosine above 0.75 for about 90% precision on DISC pairs and recommends centering, whitening and L2 normalization.

## Caveats

No verified H100/H200 throughput. The operating point shifts with resize versus padding (N001).
