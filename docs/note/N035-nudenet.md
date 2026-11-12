# N035 NudeNet v3

- **Source:** https://pypi.org/project/nudenet
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S2c, S5

## What this project relies on

YOLOv8n or m, 18 body-part classes, MIT on PyPI. Locates body parts, which separates swimwear from genital exposure.

## Caveats

YOLOv8 weights may carry AGPL exposure (assumption, now resolved: the weights' own metadata and the repository `LICENSE` say AGPL-3.0, while PyPI says MIT; the user accepted AGPL-3.0 for this research project, decisions 129 and the T-008c answer, see [N157](N157-nudenet-v3-artifact-and-reference.md)). Sexual F1 0.650 on LAION real images (N031).

## Update 2026-11-12 (T-008c)

The artifact, its metadata, the reference pre- and post-processing and the licence were read from the primary sources and from the PM's download: [N157](N157-nudenet-v3-artifact-and-reference.md). The detector runs with onnxruntime, not with the `nudenet` package ([N158](N158-onnxruntime-1-31-1-wheels-and-cuda-provider.md)). It runs on every image or only above a classifier level, as the profile says (`gpu_pass.heads.nudenet.run_on`); "only for medium and above" is no longer fixed.
