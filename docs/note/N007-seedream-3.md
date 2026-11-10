# N007 Seedream 3.0 technical report (arXiv 2504.11346)

- **Source:** https://arxiv.org/abs/2504.11346
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S5

## What this project relies on

Defect-aware training: a defect detector trained on 15,000 annotated samples masks defective regions instead of dropping the image. Seedream 2.0 excluded watermark, overlay and subtitle images.

## Caveats

Motivates crop or mask instead of reject for watermarks; not tested here.
