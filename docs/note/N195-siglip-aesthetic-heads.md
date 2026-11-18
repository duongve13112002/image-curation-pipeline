# N195 Public aesthetic heads on SigLIP and SigLIP 2 embeddings

- **Source:** https://huggingface.co/somepago/AestheticSigLIP ; https://github.com/discus0434/aesthetic-predictor-v2-5 ; https://arxiv.org/html/2507.14997v1
- **Class:** documented (model card, HF API); no experiment
- **Verified by:** scout 2026-11-18
- **Checked:** 2026-11-18
- **Used in:** T-AESTHETIC candidate (1)

## Facts

- `somepago/AestheticSigLIP`, commit `25cb379f31159d4bae26c4314ec9482fea03dddd`, Apache-2.0. Encoder `google/siglip2-so400m-patch16-naflex` (about 430M), features from layers 8 and 17 plus the final probe (3,456-d) into an MLP (3456 to 768 to 256 to 8 bucket logits), score 1 to 10. `best.pt` 1,723,141,120 B, SHA-256 `1b6d3bc3711b4cb2c3eadbb92e2b9224aed0fad168d8b703ea11f23b5798eaab`. [documented]
- Training data: about 134K web images scored by Gemini Flash (silver labels, not human). Metric: SRCC 0.671 against a Qwen3-VL-32B critic on 1,967 images; weak on generic AI art (0.15 to 0.24). No human-label benchmark (AVA, TAD66K, PARA) is reported. [documented]
- No public frozen-SigLIP 2 head with a published AVA or TAD66K correlation was found (one search, standard mode; absence is an unproven negative). The nearest evidence: a 2025 IQA study found SigLIP 2 with a lightweight MLP head strong on CLIVE, KADID10K and AGIQA3K (fine-tuned with LoRA). [documented]
- SigLIP 1 head: aesthetic-predictor-v2.5 (N026). The scout's SRCC 0.73 and the SigLIP 2 "expected 0.72 to 0.76" are unsourced guesses: do not cite.
