# N034 Freepik nsfw_image_detector

- **Source:** https://huggingface.co/Freepik/nsfw_image_detector
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S2c, S5

## What this project relies on

EVA02-base at 448 px, four levels (neutral, low, medium, high), MIT. Per-level accuracy 99.5, 97.0, 98.3, 99.9 on the vendor's internal set; 6.4 ms per image on an RTX 3090 (BF16, batch 16).

## Caveats

Vendor benchmark only.
