# N010 Qwen3-VL-Embedding (arXiv 2601.04720)

- **Source:** https://arxiv.org/abs/2601.04720
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S2a, S3

## What this project relies on

2B (dim 2048) and 8B (dim 4096), 32K context, MRL. MMEB-V2 overall 73.2 (2B) and 77.8 (8B); image retrieval 74.8 (2B) and 80.2 (8B, as the agent read Table 2; an earlier sibling proposal said 80.0). 33 languages listed in the README (https://github.com/QwenLM/Qwen3-VL-Embedding) including Vietnamese. Apache-2.0.

## 8B checkpoint (source-verified by the PM on 2026-11-15)

Hub repository `Qwen/Qwen3-VL-Embedding-8B` (https://huggingface.co/Qwen/Qwen3-VL-Embedding-8B), read through the hub file API:
- `config.json`: `Qwen3VLForConditionalGeneration`, `model_type` qwen3_vl, bf16, text hidden_size 4096, 36 layers, vision depth 27, vision out_hidden_size 4096; the 2B has the same architecture class with hidden_size 2048, 28 layers.
- `1_Pooling/config.json`: embedding_dimension 4096, pooling_mode lasttoken, include_prompt true (the 2B: 2048, lasttoken).
- Weights: four safetensors shards, 4,998,056,552 + 4,915,962,464 + 4,915,962,496 + 1,459,698,112 bytes = 16,289,679,624 bytes (15.2 GiB); the weights alone exceed the 8,151 MiB dev GPU.
- Model card: licence apache-2.0, base model Qwen3-VL-8B-Instruct, output dimension 64 to 4096 (MRL). Its MMEB-V2 table gives overall 73.4 (2B) and 77.9 (8B), image retrieval 74.9 and 80.0, which differ slightly from the paper figures above; neither is a measurement on this project's data.

## Caveats

No published image throughput; no head-to-head with SigLIP 2; MMEB measures retrieval with instructions, not threshold-calibrated presence.
