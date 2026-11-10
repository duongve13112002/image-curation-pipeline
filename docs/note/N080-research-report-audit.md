# N080 Audit of the two earlier research documents

- **Source:** https://claude.ai/artifact/UXRaiMSoaaFNV6UrXbFd7a
- **Class:** source-verified (documented, source-verified, experiment or assumption)
- **Verified by:** PM checked the rows marked 'PM' against the PDF or API on 2026-11-09; the other rows come from research agents
- **Checked:** 2026-11-09
- **Used in:** R-008

## What this project relies on

Verdicts on claims in `deep-research-report.md` (sibling research report) and the earlier Keyword-Folder proposal.

| Claim | Verdict | Evidence |
| --- | --- | --- |
| SSCD F1 0.87, P 0.93, R 0.82, 123 img/s; pHash F1 0.70 | SSCD numbers true, pHash wrong (best is 0.72), context missing | PM, Table 4 of N001; set of only 376 images |
| Institutional Books used GPT-4.1 for captions, 47.8 captions/s | Model is GPT-4.1-nano; throughput true | PM, N001 section 6.1.2 |
| Institutional Books dedup is two-stage hash plus embedding | True; final dedup is the intersection of the two groupings | PM, N001 section 5.2 |
| Z-Image merges duplicates with hash plus embedding | Partly: pHash then 100-NN community detection; duplicates are removed, not merged | agent, N004 |
| FOX has AUC 97.4% and is robust to JPEG | AUC is a mean over 14 unseen generators, not accuracy; robustness is only in a figure; code unreleased | agent, N041 |
| A SigLIP2 fine-tune reaches ~94% (listed under AIGC detection) | Mixed up tasks: 94.27% belongs to a watermark detector | agent, N037 |
| LAION recommends keeping only images of 256 px or more | No evidence; LAION-5B has no pixel floor | agent, N030, N028, N029 |
| FXAI Detector, ClipCap as AI detectors | Not verified; dropped | agent |
| Qwen3.8-27B: Apache-2.0, accepts images, class Qwen3_5ForConditionalGeneration | True | PM, N014 |
| vLLM brings its own PyTorch, so use a separate environment | True, and stronger: 0.33.0 pins torch 2.14.0 | PM, N016 |
| Meta CLIP 2 weights unclear | Public, CC-BY-NC-4.0 | agent, N009 |
| Qwen3-VL-Embedding image retrieval 74.8 (2B) and 80.0 (8B) | 2B right; 8B read as 80.2 | agent, N010 |
| Best AIGC detector 75.0%, 18 to 30% on new generators | True at abstract level; paper is internally inconsistent and reports no false-positive rate | agent, N040 |


## Caveats

Research-agent numbers must be re-checked against the primary source before use in code or thresholds.
