# S2 GPU pass: embeddings and heads

**Purpose.** Turn thumbnails into every GPU-derived signal in one read.

**Input and output.** Thumbnails, then the main embedding (fp16), the SSCD 512-d descriptor (fp16) and head scores (`iqa`, `nsfw_level`, `watermark_p`, `text_area_ratio`, later `image_type` and `aigc_p`).

**Method.**
- **S2a main embedding.** Bake-off between SigLIP 2 So400m ([N008](../note/N008-siglip2.md)) and Qwen3-VL-Embedding 2B or 8B ([N010](../note/N010-qwen3-vl-embedding.md)), with Meta CLIP 2 ([N009](../note/N009-meta-clip-2.md)) as a third signal for non-English keywords. Each concept gets three queries: native name, English pivot name, and a short description of at most 60 tokens (SigLIP 2 has a 64-token limit).
- **S2b copy descriptor.** SSCD `sscd_disc_mixup` with L2 and centering ([N002](../note/N002-sscd.md)). Resize versus pad changes the operating point ([N001](../note/N001-institutional-books-ve.md)).
- **S2c models (NSFW, watermark, text, AI-generated are model detections, R-035).** Learned IQA (TOPIQ-NR or MUSIQ, [N023](../note/N023-pyiqa.md)); NSFW four-level model ([N034](../note/N034-freepik-nsfw.md)) plus NudeNet only for medium and above ([N035](../note/N035-nudenet.md)); watermark baseline ([N037](../note/N037-watermark-detection-siglip2.md)); PaddleOCR detector only, for text area ([N039](../note/N039-paddleocr.md)). Phase 2: linear probes on the main embedding for watermark, image type and AI-generated. LAION heads need CLIP ViT-L/14 embeddings, an extra pass ([N025](../note/N025-laion-aesthetic-predictor.md), [N033](../note/N033-laion-clip-nsfw.md)).

**Decisions.** None; scores only.

**Compute.** GPU, one data-parallel process per configured GPU, each holding every model that fits its VRAM budget (Qwen3-VL-Embedding-8B in BF16 is about 16 GB; a smaller GPU runs the models one after another and frees VRAM in between). FLOP lower bounds per million images at about 35% utilisation of one 989 TFLOPS GPU: SigLIP 2 about 27 minutes, Qwen-2B about 58 minutes, Qwen-8B about 3.8 hours, divided by the number of GPUs [P, assumes 300 to 730 image tokens, unmeasured]; real runs are decode and I/O bound.

**Depends on.** S1.

**Failure modes.** A 640 px thumbnail can lose small text and faint watermarks; learned IQA shifts with resolution; SigLIP 2 lowercases text and truncates at 64 tokens; scores of different models are not comparable; NSFW models are biased on traditional dress and art ([N032](../note/N032-art-nsfw-study.md)).

**Experiments.** A4 (main embedding), A5 (per language), A8, A12, A11.

**References.** N001, N002, N008, N009, N010, N023, N025, N033, N034, N035, N037, N039.
