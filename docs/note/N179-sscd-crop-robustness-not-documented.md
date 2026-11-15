# N179 SSCD and crops: what the primary sources say (T-CROP)

- **Source:** https://arxiv.org/abs/2202.10261 (abstract page), https://arxiv.org/pdf/2202.10261 (PDF fetched through a summarising reader: the introduction, abstract and figure captions were readable; Section 4.2, Section 5.3 and Appendix B were not), https://github.com/facebookresearch/sscd-copy-detection (README)
- **Class:** assumption (no crop-robustness claim could be read in a primary source); the only measurement is the project's own run record below, classed experiment
- **Verified by:** the T-CROP implementer, 2026-11-15; the fetches were summarised by a small model, so a quoted sentence below is a lead until the PDF sections are read raw (R-008)
- **Checked:** 2026-11-15
- **Used in:** S4 (`dedup.crop_copies`, decision 213), `docs/stages/S4-dedup.md`

## What was found

| # | Statement | Class |
| --- | --- | --- |
| 1 | The abstract says the method adapts contrastive learning to "augmentations that combine images" (mixup and cutmix) and beats SimCLR descriptors "by 48% absolute" on DISC2021. It does not mention crops. | documented |
| 2 | The introduction names partial content as a use case: a "mobile phone screenshot that captures additional content" and "adversarial edits to evade moderation". It gives no number for cropped copies. | documented |
| 3 | The README names the model variants only by augmentation label ("strong blur", "advanced", "advanced + mixup") and says cosine above 0.75 on DISC pairs is a copy at 90% precision for `sscd_disc_mixup`. It does not mention crops or partial copies. | documented |
| 4 | Therefore "SSCD is robust to crops" is **not documented** in what was read. The project treats it as unproven and does not rely on it for safety: a crop copy merges only when a second signal (the main-model embedding) also passes a fitted cut (R-001), and the band is fitted on gold pairs (R-004). | assumption |
| 5 | Measured in the project: three crop copies at `keep_fraction` 0.9 had SSCD cosine 0.867, 0.9196 and 0.869 against 0.99329 for a merge, run T-E2E-SMOKE (`tasks/active/T-E2E-SMOKE.md`, section Root causes). The copies sit below the near cut but above the 0.86 search envelope: the cosine falls with a crop yet stays high, which is what a fitted band needs. Three pairs are not a rate. | experiment (the record's numbers, not recomputed) |

## Not verified

The PDF sections on augmentations and per-transformation results (Section 4.2, Section 5.3, Appendix B) were not read raw. Whether SSCD training used random resized crops is unknown here. A crop below `dedup.near_dup.start.sscd_cosine_min` is never searched for, so its cosine does not matter to this option.
