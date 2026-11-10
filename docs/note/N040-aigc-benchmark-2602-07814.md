# N040 How well do open AIGI detectors work out of the box (arXiv 2602.07814)

- **Source:** https://arxiv.org/abs/2602.07814
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it (full text)
- **Checked:** 2026-11-09
- **Used in:** S5

## What this project relies on

16 methods, about 2.6M images, 291 generators. Abstract: best mean accuracy 75.0%; Flux Dev, Firefly v4 and Midjourney v7 push most detectors to 18 to 30%. Table 3: Community-Forensics mean 0.780. By generator (mean over detectors): ProGAN 87%, SD1.4 73%, DALL-E 3 31%, Midjourney v7 24%, Flux Dev 21%, Imagen 4 19%, Firefly v4 18%.

## Caveats

Internal inconsistencies (21 versus 19 detectors; 0.780 versus 0.750). No false-positive rate, no licence, no JPEG or resize robustness reported.
