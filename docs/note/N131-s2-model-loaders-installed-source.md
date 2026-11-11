# N131 How the installed libraries load and run the S2 models (transformers 5.22.2, timm 1.0.31, torch 2.14.0+cu130)

- **Source:** the installed packages in the project `.venv` (Windows, Python 3.12.10; the PM installed them, T-008 install answer of 2026-11-11), read at: `transformers/models/siglip/modeling_siglip.py` (`SiglipVisionModel`, `SiglipModel.get_image_features`, `SiglipForImageClassification`), `transformers/models/timm_wrapper/{modeling,configuration}_timm_wrapper.py`; and the four downloaded checkpoints' own `config.json` and `preprocessor_config.json` (records: `models/README.md` of the main checkout). The runs are CPU, offline (`local_files_only=True`, `trust_remote_code=False`), by `.tmp/T-008/probe_load.py` (output summarised below) and `tests/gpu_pass/test_real_models.py`. No documentation is quoted.
- **Class:** **source-verified** for the code reading, **experiment** for the CPU runs on the real files. Not verified: anything on the GPU (the PM's `cuda_check` shows only that an fp16 matmul runs on the RTX 5070), Linux, Python 3.11, other library versions.
- **Checked:** 2026-11-11
- **Used in:** src/curation/gpu_pass/adapters/{siglip2,hf_classifier,sscd,_torch}.py, configs/curation.example.yaml (`models`), tests/gpu_pass/test_real_models.py, docs/stages/S2-gpu-pass.md

## Facts

| Item | Result |
| --- | --- |
| SigLIP 2 So400m patch14-384 `config.json` | `model_type: siglip` (not a SigLIP 2 NaFlex type): `transformers` serves it with `SiglipVisionModel`; vision `hidden_size` 1152, `image_size` 384, `patch_size` 14 |
| Image embedding | `SiglipVisionModel(...)(pixel_values=...).pooler_output`, the attention-pooling head over the patch tokens (`self.head`, `use_head` true by default): measured shape `(n, 1152)`; `last_hidden_state` `(n, 729, 1152)`. Loading the vision tower from the full checkpoint reports the text-tower weights as UNEXPECTED (ignored) and no MISSING key |
| SigLIP preprocessing | `preprocessor_config.json`: size 384x384 (a square, no crop), `resample: 2` (= PIL BILINEAR), rescale 1/255, mean and std 0.5 |
| Watermark classifier | `SiglipForImageClassification`: logits from a linear layer over the mean of the patch tokens; `id2label` `{0: "No Watermark", 1: "Watermark"}`; 224x224, same normalisation (`preprocessor_config.json`) |
| Freepik NSFW | `TimmWrapperForImageClassification` over timm `eva02_base_patch14_448`; `config.json` has `label_names` `neutral, low, medium, high` and no `id2label`: `TimmWrapperConfig.from_dict` builds `id2label = dict(enumerate(label_names))`; preprocessing is `pretrained_cfg` (448, `crop_mode: squash`, bicubic, mean 0.48145466 0.4578275 0.40821073, std 0.26862954 0.26130258 0.27577711); the checkpoint is stored as bfloat16 |
| Remote code | none of the three `config.json` files has `auto_map`. With `trust_remote_code=False`, a config with an unknown `model_type` and an `auto_map` is refused with a message naming `trust_remote_code`, and the repository's module is not imported (tested with a marker file) |
| SSCD TorchScript | `torch.jit.load(file)` runs; input `(n, 3, h, w)` at 288 and at 320 both answer `(n, 512)`; the rows have unit norm (1.0 to 7 digits). `torch.jit.load` and `torch.jit.save` emit a `FutureWarning` ("deprecated, switch to torch.export") in torch 2.14: a future torch may remove them, and the file is TorchScript only |
| `from_pretrained` argument | the dtype argument is `dtype=` (accepted and used in 5.22.2) |
| Not in the downloaded files | the SSCD README's preprocessing text (the profile's 320 square resize with ImageNet mean and std is an **assumption**, listed for the GPU smoke, which prints the descriptor norm and a self-similarity check on two resizes of one image), the TOPIQ-NR file (see [N132](N132-pyiqa-0-1-16-topiq-nr-path.md)) |
