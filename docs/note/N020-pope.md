# N020 POPE: object hallucination in vision-language models (arXiv 2305.10355)

- **Source:** https://arxiv.org/pdf/2305.10355
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S7 calibration

## What this project relies on

Some large vision-language models answer 'Yes' about 99% of the time, so a 0.5 threshold is unsafe; gains on the benchmark can come from shifting the Yes ratio.

## Caveats

Motivates calibration on ground truth, not a measured Qwen3.8 yes-rate.
