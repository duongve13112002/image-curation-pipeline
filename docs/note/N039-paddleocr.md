# N039 PaddleOCR 3.x

- **Source:** https://github.com/PaddlePaddle/PaddleOCR
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S2c

## What this project relies on

Apache-2.0. Detector latency on a T4 without batching: PP-OCRv5 mobile 10.7 ms, server 89.6 ms. PP-OCRv5 Latin models including Vietnamese reach 84.7% on their own set. PP-OCRv6 arrived in 3.7.0.

## Caveats

No images-per-second figure on H200; text coverage needs detection only.
