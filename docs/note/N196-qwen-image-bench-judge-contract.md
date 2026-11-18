# N196 Qwen-Image-Bench judge script: request, output and reduction contract

- **Source:** https://github.com/QwenLM/Qwen-Image-Bench at commit `8ab1fb47df2fba7b0cb046770a87f6323b98ecfc` (2026-06-18): `judge.py`, `checklists.py`, `score_utils.py`, `backends/ms_swift_backend.py`, `LICENSE`; model card https://huggingface.co/Qwen/Qwen-Image-Bench
- **Class:** documented (read by a PM fetch agent 2026-11-18); source-verified by the PM for the 1024 resize (`judge.py:49-54`), `SCORE_MAP` (`score_utils.py:4`), the last-`</think>` split (`score_utils.py:10`) and `enable_thinking` (`ms_swift_backend.py:33`). Local copies (PM download, read only) in `D:/Project_github/image-curation-pipeline/.tmp/qib-src/`, SHA-256: `checklists.py` 0b2608752afb8adfd2ee38a7cd09ea6b11fd87365c94111eb70d10d60fd2eab3, `score_utils.py` 48a28d8cd457e39d19ce2fe56344ce70f7fbc60a8b705d96e533ffd1a837d5b4, `judge.py` a9fd7f2102441c433ce9a818ff247ddfffbdfcb3a7cdf80d8f7cf13c241bd9825, `backends/ms_swift_backend.py` 9657218bca94f68c0a86e217e1e743e449f0772b6deab825eb77ba270ddce65c, `LICENSE` c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4.
- **Checked:** 2026-11-18
- **Used in:** T-AESTHETIC candidate (5), the Q-Judger client (N193)

## Facts

- The HF model repository (revision `1b77ff83...`, N193) holds only weights, tokenizer, `chat_template.jinja` and configs; the judge code is in the GitHub repository above. Which GitHub commit matches the HF weights revision is not stated.
- Upstream invocation is ms-swift (`TransformersEngine`), not an OpenAI-compatible server. Messages: `system` = `SYSTEM_PROMPT`; `user` = `USER_PROMPT_TEMPLATE` filled with `{prompt}`, `{level1_dim}` (here "Aesthetics") and `{format_checklist}`, containing a literal `<image>` marker; the image is passed separately as a PIL image.
- Image preparation upstream: RGB; if the longest side exceeds 1024, resize to exactly 1024 x 1024 (LANCZOS, aspect ratio not kept).
- Generation: `max_tokens` 4096, `temperature` 0, `top_k` 1, `top_p` 1.0, `repetition_penalty` 1.05, `seed` 42; thinking enabled through `template_kwargs = {"enable_thinking": True}`.
- Aesthetics checklist: the fixed constant `AESTHETICS_CHECKLIST` in `checklists.py`, Markdown, six L2 groups with one L3 item each: Composition / Composition; Color Harmony / Color Harmony; Lighting / Lighting & Atmosphere; Anatomical Portraiture / Anatomical Fidelity; Emotional Expression / Emotional Expression; Style Control / Style Control.
- Output: JSON only after the thinking block, `{"<L2>": {"<L3>": {"score": 0|1|2|"N/A"}}}`. Parsing (`score_utils.extract_json_from_response`): text after the last `</think>`, `json.loads`; on failure the span from the first `{` to the last `}`, `json.loads`; else `None` (a parse failure, no retry). `fix_score_json` re-nests flat or misplaced L3 keys through `CHECKLIST_L3_TO_L2`.
- Reduction: `SCORE_MAP = {0: 0.0, 1: 60.0, 2: 100.0}`; N/A and unconvertible values are excluded; L2 = mean of its non-excluded L3 values; L1 = mean of non-empty L2 values; `None` when nothing remains.
- Licence: Apache-2.0 (repository `LICENSE`, model card).

## Caveats

The judge grades a (generation prompt, generated image) pair; photographs have no generation prompt, so using it on TAD66K or AADB is off-label (N193). No sample model output was read: the real raw output format is untested. The doubled braces in the template's output example become single-brace literals after `.format()`; model behaviour on that is unknown.
