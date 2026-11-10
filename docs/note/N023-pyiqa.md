# N023 pyiqa / IQA-PyTorch benchmark tables

- **Source:** https://github.com/chaofengc/IQA-PyTorch
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S2c, S5

## What this project relies on

SRCC (KonIQ / LIVEC / SPAQ): BRISQUE 0.23/0.31/0.53; NIQE 0.38/0.45/0.69; CLIPIQA 0.66/0.70/n.a.; MUSIQ 0.87/0.79/0.87; MANIQA 0.89/0.84/0.82; TOPIQ-NR 0.93/0.81/0.87; Q-Align LIVEC 0.88. Time on RTX 3090 for 1080x800 (units assumed seconds): BRISQUE 0.019, LIQE 0.0235, laion_aes 0.025, MUSIQ 0.035, CLIPIQA 0.040, TOPIQ-NR 0.050, MANIQA 0.41, Q-Align 0.118 (15.4 GB). Licence: PolyForm Noncommercial 1.0.0 plus NTU S-Lab for parts.

## Caveats

Models were trained on KonIQ, so KonIQ is in-domain. Units of the efficiency CSV are not stated.
