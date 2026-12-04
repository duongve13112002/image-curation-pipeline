# N231 Mistral Multimodal Embed 1B candidate

- Sources: [model card](https://huggingface.co/mistralai/Mistral-Multimodal-Embed-1B), pinned revision `bfdaf7bd6fd65a1c3c5cbb3cecf884ce153751ff`, local model files and the [task record](../../tasks/active/T-EMB-CLIPSTRAL.md).
- Documented: Apache-2.0, 1.24 billion parameters, 1024-dimensional image and text embeddings. The model card describes a shared contrastive space.
- Source-verified: the pinned processor uses `keep_ratio`, size 448 and OpenCV by default; dimensions round up to the model's 28-pixel grid. The model pools text at EOS and returns unit vectors. Sentence-transformers is not required by the reviewed code.
- Vendor's unverified benchmark claims, under its own best-over-resolution-and-transform evaluation (not A4 measurements):

| Model | Image retrieval | Image classification | Video retrieval | Video classification |
|---|---:|---:|---:|---:|
| Mistral Multimodal Embed 1B | 80.2 | 79.2 | 64.0 | 57.0 |
| SigLIP2-So400m | 73.1 | 77.9 | 46.7 | 49.3 |
| Qwen3-VL-Embedding-2B | 77.5 | 69.5 | 61.9 | 57.8 |
- Review finding (see task record): the PM's static remote-code verdict is SAFE WITH CONDITIONS: verify the pinned files and load only locally with trusted remote code and hub offline; keep HF home and module caches under the project root; pass only PIL or uint8 tensor images; retain EOS in every text; use the transformers auto classes; confirm OpenCV and torchvision imports in the first smoke.
- Assumption: performance and resource usage on this project's data are unknown until the A4 and GPU smoke runs.
- Source-verified: the processor upscales small images to the configured longest-side size. Its packed path groups images by processed shape, so the declared batch and VRAM budget must cover the largest resulting group; smoke resource values are unmeasured. EXIF orientation is applied upstream in `src/curation/decode/analyse.py` before thumbnail generation.
- Source-verified: the image entry's `input.resample` selects the processor backend: `CV2_AREA` matches the checkpoint preprocessor configuration; `BICUBIC` selects torchvision. The text entry declares `resample: null` because it does not process images.
