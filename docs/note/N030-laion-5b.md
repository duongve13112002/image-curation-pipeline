# N030 LAION-5B (arXiv 2210.08402) and blog

- **Source:** https://arxiv.org/abs/2210.08402
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it (blog: https://laion.ai/blog/laion-5b/)
- **Checked:** 2026-11-09
- **Used in:** S5

## What this project relies on

No pixel minimum (files under 5 KB removed); CLIP similarity cutoffs 0.28 (English) and 0.26; `punsafe` above 0.5 is 'pretty conservative'; `pwatermark` above 0.8. CSAM links were later found and Re-LAION-5B removed them with hash lists from IWF and C3P.

## Caveats

The CSAM lesson is from a search summary (assumption): classifiers do not replace hash screening.
