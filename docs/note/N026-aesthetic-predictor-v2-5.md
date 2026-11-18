# N026 aesthetic-predictor-v2.5

- **Source:** https://github.com/discus0434/aesthetic-predictor-v2-5 ; https://huggingface.co/datasets/nyanko7/tmp-public/blob/main/aesthetic_predictor_v2_5.pth
- **Class:** documented; head layout source-verified; state dict experiment
- **Verified by:** primary page re-read 2026-11-18 (T-AESTHETIC-RES)
- **Checked:** 2026-11-18
- **Used in:** T-AESTHETIC candidate (3); previously a rejected default

## What this project relies on

Scale 1 to 10 ("5.5 and above is great"), AGPL-3.0, needs `trust_remote_code`, loaded with `convert_v2_5_from_siglip`. Latest commit `c0e15567fa61252cbff43d70c49a8bd27202ca9a` (2024-12-18). Encoder: "SigLIP-based"; the page names no checkpoint or input size (the scout's `google/siglip-so400m-patch14-384` 384 px is plausible but not confirmed on this page). The README gives no training data, benchmark or limitation. The scout's SRCC 0.73 / 0.68 and "AVA and TAD66K training" claims are unsourced: do not use.

## Weights

There is no `discus0434/aesthetic-predictor-v2-5` model repository (HF model lookup: not found); `discus0434` owns only a Space of that name (runtime error on 2026-11-18 listing). Where the package downloads its head from was not found. A third-party copy, `nyanko7/tmp-public` dataset, commit `6d69b6ce7858ff2475a26710655fa1c88e2adef1`: `aesthetic_predictor_v2_5.pth` 2.64 MB, SHA-256 `a6caf256b3dc434273c98dcb12f6bf17c5d4fc647d8df11f038386923dd06220` (not proven equal to the author's file). The PyPI wheel `aesthetic_predictor_v2_5-2024.5.28` has SHA-256 `8441e0c64d2a4926982cfaee995ee2f021679fc0bd4e7c28d8a6ba0407fa77e9`. [documented via search; unverified on the host pages]

## Author's weights and head layout (source-verified and experiment, PM 2026-11-18)

- **Author's file:** the repository itself holds `models/aesthetic_predictor_v2_5.pth` at commit `c0e15567fa61252cbff43d70c49a8bd27202ca9a` (GitHub contents API: size 2644834, git blob `60efe17c0a08919dba527940b8af1dd02732bf78`; raw URL `https://raw.githubusercontent.com/discus0434/aesthetic-predictor-v2-5/c0e15567fa61252cbff43d70c49a8bd27202ca9a/models/aesthetic_predictor_v2_5.pth`). Downloaded once to `.tmp/`: SHA-256 `a6caf256b3dc434273c98dcb12f6bf17c5d4fc647d8df11f038386923dd06220`, the same bytes as the `nyanko7` copy above. The package's own download constant points at `raw/main/...` (mutable); pin the commit URL instead.
- **Head (source `src/aesthetic_predictor_v2_5/siglip_v2_5.py` at that commit):** `scoring_head = nn.Sequential(Linear(hidden_size, 1024), Dropout(0.5), Linear(1024, 128), Dropout(0.5), Linear(128, 64), Dropout(0.5), Linear(64, 16), Dropout(0.2), Linear(16, 1))`, no activations. Loaded strictly with `model.layers.load_state_dict(state_dict)`, no key renaming.
- **State dict (experiment, `torch.load(weights_only=True)`):** an `OrderedDict` of 10 bfloat16 tensors: `scoring_head.{0,2,4,6,8}.{weight,bias}` with weights (1024, 1152), (128, 1024), (64, 128), (16, 64), (1, 16). Input width 1152 = the SigLIP so400m vision hidden size.
- **Embedding:** encoder default `google/siglip-so400m-patch14-384` (`SiglipVisionModel`, processor `SiglipImageProcessor` from the same id); `pooler_output`, then divided by its L2 norm (no epsilon), then the head. The output is the raw last-layer value: no affine map or clamp; the 1 to 10 scale is only the README's description.
- **Licence:** `LICENSE` = AGPL-3.0.

## Training data (leak table input)

Unknown: no statement anywhere read.

## Caveats

No published validation.
