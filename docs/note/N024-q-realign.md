# N024 Q-ReAlign repository

- **Source:** https://github.com/Q-Future/Q-ReAlign
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S2c optional

## What this project relies on

Mini 0.8B, Lite 4B, Pro 9B on a Qwen3.5-VL backbone. SRCC KonIQ/SPAQ: Mini 0.935/0.931, Pro 0.950/0.935. Mini needs under 4 GB and ran 61.1 img/s at batch 14 on an H200 (author-measured). The Hugging Face card for Mini is Apache-2.0; the repository main branch has no LICENSE file.

## Caveats

Author-measured numbers.
