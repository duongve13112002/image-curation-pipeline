# N193 Q-Judger (Qwen/Qwen-Image-Bench): a 27B text-to-image judge

- **Source:** https://huggingface.co/Qwen/Qwen-Image-Bench ; API https://huggingface.co/api/models/Qwen/Qwen-Image-Bench ; arXiv 2605.28091 (tag, paper not read)
- **Class:** documented (model card, HF API)
- **Verified by:** scout 2026-11-18
- **Checked:** 2026-11-18
- **Used in:** T-AESTHETIC candidate (5), likely rejected as scorer

## Facts

- Revision `1b77ff83564ac4e4e8140769eacff7ff73f35f3c` (2026-05-28), Apache-2.0, base `Qwen/Qwen3.6-27B`, class `qwen3_5`, 27.36B parameters, BF16. [documented]
- Files: `model-00001-of-00002.safetensors` 49,825,162,976 B (SHA-256 `cd93ba04b9dad1af628ecffdcdce16554621cae6ef6f00334c2baf28316aff3e`); `model-00002-of-00002.safetensors` 4,888,445,168 B (`07959f893b7e5315989c9f8644a375afbf447cb15f46b23db91bd13893f25602`); `tokenizer.json` 19,989,343 B (`87a7830d63fcf43bf241c3c5242e96e62dd3fdc29224ca26fed8ea333db72de4`); plus config files. Total about 54.7 GB. [documented, HF API]
- What it is: a judge that grades a (prompt, generated image) pair against checklists and returns nested JSON; each item scores 0 (Fail), 1 (Pass, 60), 2 (Excel, 100) or N/A. Thinking mode on; fixed settings seed 42, temperature 0, top_k 1, max_new_tokens 4096. Input CSV/JSON(L) with `ID` (1 to 1000), `prompt`, `image_path`, run through its `judge.py`. [documented]
- Aesthetics is one of five dimensions (with Quality, Alignment, Real-world Fidelity, Creative Generation). It needs a text prompt; photographs have none. [documented]
- Evidence: model-ranking Spearman 0.89 (Aesthetics) and 0.92 (overall) against human experts over 18 T2I models. This is not image-level aesthetic correlation. Training data is not described. [documented]
- It is not the Q-Align family (see N194): the scout conflated them.

## Caveats

54.7 GB of weights exceeds the whole 20 GB budget (decision 315); not usable on the dev GPU without quantization, and no image-level aesthetic score is published. Leak status unknown: training data undisclosed.
