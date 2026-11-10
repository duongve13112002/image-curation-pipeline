# N053 Generation metadata in image files

- **Source:** https://docs.comfy.org/development/api-development/workflow-metadata
- **Class:** assumption (documented, source-verified, experiment or assumption)
- **Verified by:** Secondary source or search snippet only; no primary page read
- **Checked:** 2026-11-09
- **Used in:** S1 `ai_meta_flag`

## What this project relies on

Automatic1111 writes a PNG tEXt chunk `parameters`; ComfyUI writes `prompt` and `workflow` JSON chunks. IPTC `DigitalSourceType` and C2PA manifests are signed or editable and are commonly stripped by platforms.

## Caveats

Absence proves nothing. No prevalence figure exists; measure it on a 50K sample.
