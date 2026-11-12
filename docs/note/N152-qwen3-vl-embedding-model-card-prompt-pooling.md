# N152 Qwen3-VL-Embedding-2B: prompt, pooling and input facts at the pinned revision

- **Source:** the files of `Qwen/Qwen3-VL-Embedding-2B` at revision `9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda` as downloaded by the PM into `models/qwen3-vl-embedding-2b/`: `README.md` (the model card), `config.json`, `modules.json`, `1_Pooling/config.json`, `sentence_bert_config.json`, `config_sentence_transformers.json`, `preprocessor_config.json`, `chat_template.jinja`, `tokenizer_config.json`. Paper: https://arxiv.org/abs/2601.04720 (see [N010](N010-qwen3-vl-embedding.md)).
- **Class:** **documented** (model card and config files at the pinned revision, read raw by the dev worker); the installed-library behaviour is in [N154](N154-qwen3-vl-embedding-installed-loader-and-a4-run.md).
- **Checked:** 2026-11-12
- **Used in:** src/curation/gpu_pass/adapters/qwen3vl_embedding.py, qwen3vl_embedding_text.py, src/curation/concepts/settings.py, configs/*.example.yaml

## Facts

| Item | Result | Where read |
| --- | --- | --- |
| Architecture | one `Qwen3VLForConditionalGeneration` checkpoint (`model_type qwen3_vl`), `dtype` bfloat16, text hidden size 2048, 28 layers, vision tower 24 layers with `out_hidden_size` 2048, tied embeddings, `transformers_version` 4.57.1: no separate image and text towers, one instance serves both sides | `config.json` |
| Embedding width | 2048; the card says user-defined dimensions from 64 to 2048 are supported (MRL); this project uses the full 2048 | `1_Pooling/config.json` (`embedding_dimension` 2048), card |
| Modules | `Transformer` (task `feature-extraction`, output `last_hidden_state`), `Pooling`, `Normalize` | `modules.json`, `sentence_bert_config.json` |
| Pooling | `pooling_mode: lasttoken`, `include_prompt: true`: the hidden state of the last token of the whole wrapped input, then L2 normalisation | `1_Pooling/config.json` |
| Input wrapper | a chat: `<\|im_start\|>system\n{prompt}<\|im_end\|>\n<\|im_start\|>user\n{content}<\|im_end\|>\n<\|im_start\|>assistant\n` (`add_generation_prompt: true`); an image is `<\|vision_start\|><\|image_pad\|>...<\|vision_end\|>` expanded to one pad per merged patch | `chat_template.jinja`, `sentence_bert_config.json` |
| Default prompt | `Represent the user's input.` (the card: "by default, all inputs are wrapped with ... via a system prompt; you can customize this") | `config_sentence_transformers.json`, card |
| Instructions | the card: instructions typically improve results by 1 % to 5 % over none (a vendor statement, not measured here); for multilingual use, write the instruction in English | card |
| Image preprocessing | `Qwen2VLImageProcessor`: patch 16, merge 2, `min_pixels` 4096, `max_pixels` 1,310,720, `image_mean`/`image_std` 0.5, resample 3 (BICUBIC), `do_rescale` true | `preprocessor_config.json` |
| Languages | the card lists 30+ languages, Vietnamese among them (see N010) | card |

## Decisions that follow (PM answers of 2026-11-12, each pending user review)

The adapter wraps with the card's template and takes the last attended token; `models.<id>.input.system_prompt` holds the prompt, `embedding.query_instruction` (null = the default prompt) replaces it on the query side only; `input.max_pixels` is the pixel budget. The `lowercase` text form of S3 is a SigLIP 2 requirement (N008), kept for both models in the primary protocol so both see the same strings.
