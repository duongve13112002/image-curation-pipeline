# N019 VQAScore (arXiv 2404.01291, ECCV 2024)

- **Source:** https://arxiv.org/abs/2404.01291
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S7

## What this project relies on

Score = P('Yes' | image, 'Does this figure show {text}? Please answer yes or no.').

## Caveats

Supports Yes/No logprob scoring only. The four-option A-D prompt is a PM proposal (assumption) pending experiment A3.
