# A4 main embedding bake-off: numbers

Primary metric: `keyword@1` (share of units whose own item is within the top k; units: 1140 image-keyword pairs, 936 images). Intervals: wilson, 95%; the difference uses a paired bootstrap over `split_group`.
Images per split: {'dev': 472, 'test': 464}; groups per split: {'dev': 19, 'test': 15}.

**Verdict: the gold set cannot separate the two models** (dev interval excludes 0: False; same sign on test: True).

Chosen arms (best on dev per model): A = `qwen-cased`, B = `siglip`.

## Difference A - B (primary metric)

| split | difference | low | high | groups |
|---|---|---|---|---|
| dev | -9.9 | -25.3 | 2.9 | 19 |
| test | -19.5 | -40.9 | -3.7 | 15 |

## Per arm (percent; interval in brackets)

| arm | metric | dev | test |
|---|---|---|---|
| qwen-cased | concept[name+name_and_description/max]@1 | 67.4 [63.0, 71.4] n=472 | 66.8 [62.4, 70.9] n=464 |
| qwen-cased | concept[name+name_and_description/max]@5 | 91.7 [88.9, 93.9] n=472 | 92.2 [89.4, 94.3] n=464 |
| qwen-cased | concept[name+name_and_description/mean]@1 | 65.7 [61.3, 69.8] n=472 | 65.9 [61.5, 70.1] n=464 |
| qwen-cased | concept[name+name_and_description/mean]@5 | 90.7 [87.7, 93.0] n=472 | 94.8 [92.4, 96.5] n=464 |
| qwen-cased | concept[name/max]@1 | 59.3 [54.8, 63.7] n=472 | 53.2 [48.7, 57.7] n=464 |
| qwen-cased | concept[name/max]@5 | 82.4 [78.7, 85.6] n=472 | 89.2 [86.1, 91.7] n=464 |
| qwen-cased | concept[name_and_description/max]@1 | 71.4 [67.2, 75.3] n=472 | 67.9 [63.5, 72.0] n=464 |
| qwen-cased | concept[name_and_description/max]@5 | 92.6 [89.9, 94.6] n=472 | 91.6 [88.7, 93.8] n=464 |
| qwen-cased | keyword@1 | 44.7 [41.0, 48.5] n=664 | 50.8 [46.4, 55.3] n=476 |
| qwen-cased | keyword@5 | 64.2 [60.4, 67.7] n=664 | 89.5 [86.4, 91.9] n=476 |
| qwen-instr | concept[name+name_and_description/max]@1 | 71.0 [66.7, 74.9] n=472 | 69.6 [65.3, 73.6] n=464 |
| qwen-instr | concept[name+name_and_description/max]@5 | 89.4 [86.3, 91.9] n=472 | 92.5 [89.7, 94.5] n=464 |
| qwen-instr | concept[name+name_and_description/mean]@1 | 69.1 [64.8, 73.1] n=472 | 68.8 [64.4, 72.8] n=464 |
| qwen-instr | concept[name+name_and_description/mean]@5 | 90.3 [87.2, 92.6] n=472 | 93.5 [90.9, 95.4] n=464 |
| qwen-instr | concept[name/max]@1 | 57.8 [53.3, 62.2] n=472 | 48.9 [44.4, 53.5] n=464 |
| qwen-instr | concept[name/max]@5 | 80.1 [76.2, 83.4] n=472 | 81.2 [77.4, 84.5] n=464 |
| qwen-instr | concept[name_and_description/max]@1 | 73.1 [68.9, 76.9] n=472 | 70.7 [66.4, 74.6] n=464 |
| qwen-instr | concept[name_and_description/max]@5 | 89.0 [85.8, 91.5] n=472 | 88.4 [85.1, 91.0] n=464 |
| qwen-instr | keyword@1 | 42.2 [38.5, 46.0] n=664 | 47.3 [42.8, 51.8] n=476 |
| qwen-instr | keyword@5 | 57.4 [53.6, 61.1] n=664 | 79.0 [75.1, 82.4] n=476 |
| qwen-raw | concept[name+name_and_description/max]@1 | 68.2 [63.9, 72.3] n=472 | 65.9 [61.5, 70.1] n=464 |
| qwen-raw | concept[name+name_and_description/max]@5 | 89.4 [86.3, 91.9] n=472 | 89.9 [86.8, 92.3] n=464 |
| qwen-raw | concept[name+name_and_description/mean]@1 | 64.0 [59.6, 68.2] n=472 | 62.1 [57.6, 66.4] n=464 |
| qwen-raw | concept[name+name_and_description/mean]@5 | 90.0 [87.0, 92.4] n=472 | 91.2 [88.2, 93.4] n=464 |
| qwen-raw | concept[name/max]@1 | 61.0 [56.5, 65.3] n=472 | 50.0 [45.5, 54.5] n=464 |
| qwen-raw | concept[name/max]@5 | 80.1 [76.2, 83.4] n=472 | 75.9 [71.8, 79.5] n=464 |
| qwen-raw | concept[name_and_description/max]@1 | 70.6 [66.3, 74.5] n=472 | 69.4 [65.1, 73.4] n=464 |
| qwen-raw | concept[name_and_description/max]@5 | 89.0 [85.8, 91.5] n=472 | 91.2 [88.2, 93.4] n=464 |
| qwen-raw | keyword@1 | 44.1 [40.4, 47.9] n=664 | 48.3 [43.9, 52.8] n=476 |
| qwen-raw | keyword@5 | 58.9 [55.1, 62.6] n=664 | 78.2 [74.2, 81.6] n=476 |
| siglip | concept[name+name_and_description/max]@1 | 73.3 [69.1, 77.1] n=472 | 72.4 [68.2, 76.3] n=464 |
| siglip | concept[name+name_and_description/max]@5 | 90.0 [87.0, 92.4] n=472 | 84.9 [81.4, 87.9] n=464 |
| siglip | concept[name+name_and_description/mean]@1 | 73.7 [69.6, 77.5] n=472 | 75.2 [71.1, 78.9] n=464 |
| siglip | concept[name+name_and_description/mean]@5 | 92.6 [89.9, 94.6] n=472 | 90.7 [87.7, 93.0] n=464 |
| siglip | concept[name/max]@1 | 74.4 [70.2, 78.1] n=472 | 71.6 [67.3, 75.5] n=464 |
| siglip | concept[name/max]@5 | 89.4 [86.3, 91.9] n=472 | 90.5 [87.5, 92.9] n=464 |
| siglip | concept[name_and_description/max]@1 | 66.5 [62.1, 70.6] n=472 | 70.9 [66.6, 74.9] n=464 |
| siglip | concept[name_and_description/max]@5 | 83.7 [80.1, 86.7] n=472 | 88.1 [84.9, 90.8] n=464 |
| siglip | keyword@1 | 54.7 [50.9, 58.4] n=664 | 70.4 [66.1, 74.3] n=476 |
| siglip | keyword@5 | 81.5 [78.3, 84.2] n=664 | 90.5 [87.6, 92.9] n=476 |

## Concept query form of the chosen arms (best on dev, frozen for test)

- `qwen-cased`: `name_and_description/max`
- `siglip`: `name/max`

Per language: not reported: the answer key has no language column and no per-keyword language; no language rule is applied.
