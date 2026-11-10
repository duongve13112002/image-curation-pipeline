# N037 Watermark-Detection-SigLIP2 model card

- **Source:** https://huggingface.co/prithivMLmods/Watermark-Detection-SigLIP2
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S2c baseline

## What this project relies on

SigLIP2-base-patch16-224 fine-tune, Apache-2.0. Accuracy 0.9427 and macro F1 0.9414 on 22,762 images; watermark class precision 0.962 and recall 0.905. The 94.3% figure in the sibling report is this model and is about watermarks, not AI-generated images.

## Caveats

Community model trained only on scenery_watermarks; origin of the evaluation split is undocumented; recall 0.905 is low for a recall-first filter.
