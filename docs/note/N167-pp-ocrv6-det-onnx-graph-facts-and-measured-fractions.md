# N167 PP-OCRv6 text-detector ONNX graphs: tensor names, shapes, empty metadata, and the measured text fraction on three images

- **Source:** the three `inference.onnx` files of N165 in `models/ppocrv6-{tiny,small,medium}-det/` of the main checkout (read only, never copied), opened with `onnxruntime` 1.31.1 on `CPUExecutionProvider` and `onnx` 1.23.2; the text fractions come from `tests/gpu_pass/test_t008b_real_detector.py` (opt-in: `-m real_models`, models folder from the environment variable `T008B_MODELS_DIR`). Both read the files on the developer machine; no network.
- **Class:** **experiment** (measured here, CPU, 2026-11-12). The fractions come from one synthetic text image, one white page and one smooth gradient: they show that the signal separates these cases and say nothing about accuracy on real data.
- **Checked:** 2026-11-12
- **Used in:** S2c (`src/curation/gpu_pass/adapters/onnx_text_detector.py` load-time graph checks), tests/gpu_pass/test_t008b_text_adapter.py, tests/gpu_pass/test_t008b_real_detector.py, tasks/active/T-008b-text-area-signal.md

## Facts

- **Graph.** All three tiers load on `CPUExecutionProvider`. One input named `x`, float32, shape `[N, 3, H, W]` with the batch and both spatial dimensions dynamic. One output named `fetch_name_0`, float32, shape `[N, 1, H, W]`, a probability map of the input's height and width. The adapter checks at load: one input and one output, both float, rank 4, 3 input channels, dynamic height and width, 1 output channel; and on every run: the output's spatial size equals the input's and its finite values lie in [0, 1].
- **Metadata.** `custom_metadata_map` is empty and the producer field is empty in all three files: unlike the NudeNet exports (N157) the file says nothing about itself, so the model's identity rests on the registry's repository, revision and SHA-256 (N165) alone.
- **Text fraction, `map` mode** (share of map pixels above `binarize_thresh` 0.2, the tiers' own `box_thresh` unused): text image / white page / smooth gradient: tiny 0.1425 / 0 / 0; small 0.1402 / 0 / 0.1160; medium 0.1509 / 0 / 0.
- **Text fraction, `boxes` mode** (union of the grown boxes after the box-score and size filters): text image tiny 0.3743, small 0.3628, medium 0.3859; the white page and the gradient 0 for all three tiers.
- **Finding.** The small tier's `map` mode scored the smooth gradient 0.116, because `map` has no box-score filter; the ordering "text image above every plain image" holds for all tiers and both modes, and the stricter gap rule holds against the white page only. Which tier and which mode to use is the deciding experiment's question (not run).

## What is not verified

- Accuracy against labelled data, CUDA behaviour (no GPU used), the memory growth of a CUDA session for many distinct input shapes, and parity with the PaddleX reference (N166).
