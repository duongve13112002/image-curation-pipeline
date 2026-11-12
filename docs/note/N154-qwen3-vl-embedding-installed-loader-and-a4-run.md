# N154 Qwen3-VL-Embedding in the installed transformers 5.22.2, and the A4 run facts

- **Source:** the installed packages of the project `.venv` (transformers 5.22.2, torch 2.14.0+cu130, torchvision 0.29.0), read at `transformers/models/qwen3_vl/{modeling,processing}_qwen3_vl.py`; a CPU probe of `AutoProcessor` on the downloaded configuration files (no weights): `.tmp/T-020a/probe_proc.py`, output quoted below.
- **Class:** **source-verified** (class and signature reading), **experiment** (the CPU processor probe). **Not verified until the weights are present and the PM releases the GPU job:** `Qwen3VLModel.from_pretrained` on the checkpoint (key prefixes, no missing keys), bf16 numerics, VRAM, speed.
- **Checked:** 2026-11-12
- **Used in:** src/curation/gpu_pass/adapters/qwen3vl_embedding*.py, evidence/a4/report.md

## Facts

| Item | Result |
| --- | --- |
| Native classes | `Qwen3VLModel` (decoder without LM head; `forward(input_ids, attention_mask, pixel_values, image_grid_thw, mm_token_type_ids, ...)` returns `last_hidden_state`), `Qwen3VLForConditionalGeneration`, `Qwen3VLProcessor` exist: no `trust_remote_code` is needed on this evidence |
| Processor on the downloaded files (CPU probe) | `AutoProcessor.from_pretrained(dir, local_files_only=True)` gives `Qwen3VLProcessor` with `Qwen2VLImageProcessor` and `Qwen2Tokenizer`; `padding_side` right, pad id 151643; `apply_chat_template(..., add_generation_prompt=True, tokenize=False)` yields exactly the wrapper of N152 for a text and for an image |
| Ragged float images | `image_processor(images=[float CHW tensors in [0,1]], do_rescale=False, size={shortest_edge, longest_edge}, resample=3)` accepted two sizes (480x640, 300x200): grids `[1,28,38]` and `[1,18,12]` (patch 16 rounded to multiples of 32), `pixel_values` (1280, 1536); mean of a uniform random image after processing 0.001, i.e. the 0.5/0.5 normalisation is applied |
| Tokens per image | 28 * 38 / 4 = 266 image tokens for a 480x640 thumbnail; the full batch input was 288 tokens (padding right) |
| Pooling | the adapter takes the hidden state at the last attended position (looked up in the mask), so right and left padding agree (unit test) |
| Weights and header (experiment, `.tmp/T-020a/keys_probe.py`, no tensor read) | `model.safetensors` is 4,255,140,312 bytes, all 625 tensors BF16; the 625 names are exactly the 625 `state_dict` keys of `Qwen3VLModel(config)` built on the meta device, each with the extra prefix `model.` (`language_model.*` and `visual.*` under it) and no `lm_head` entry (tied); 2,127,532,032 parameters. So the head-class checkpoint should load into the base class by the usual prefix stripping (`base_model_prefix = "model"`); this is **not** proven until `from_pretrained` runs (the adapter refuses any missing or mismatched key) |
| Hashes | the PM's list (`.tmp/T-020a/qwen_hashes.txt`) equals the SHA-256 the dev worker computed for every small file; the size of `model.safetensors` equals the hub size; its SHA-256 is verified by the model store before the first load |
| GPU run | `not_run` (waits for the PM to notify the other GPU session) |

## Limits of the A4 metric

**Limitations (review F7, F8; no rerun, the verdict does not change).** (F7) The per-arm Wilson intervals are unclustered and descriptive: they treat the 664 dev and 476 test keyword units as independent although they come from 19 and 15 `split_group` groups, so they are too narrow; only the A - B difference uses the group bootstrap. (F8) `keyword@1` ranks an image's own sibling keywords of the same concept among the competitors: 294 of 664 dev units belong to concepts with 2 to 4 keywords against 24 of 476 test units, so dev has a lower ceiling than test (SigLIP 54.7 against 70.4). With the siblings excluded the reviewer's probe gives a dev difference of -13.6 [-32.2, 1.4]: the same verdict (no winner). The next bake-off should define the metric over distinct concepts or exclude the siblings in advance.

## Closing analysis (T-020c, experiment)

[evidence/a4/closing-report.md](../../evidence/a4/closing-report.md) reproduces the run-1 numbers above from the stored arms (0 differences in all 438 leaves of `a4_result.json`; answer key rebuilt, its split equal to `evidence/a4/split_pin_run1.parquet`) and adds exploratory readings: siblings excluded, every arm, concept query forms, keywords per folder, a seed and resample grid, and power by group resampling. It supersedes the "Per language: not reportable" and "not run: a repeat with another bootstrap seed" lines of `report.md`: a seed repeat was run (60 cells, no winner), per language stays not reportable.
