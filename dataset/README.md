# dataset/ (the user's labelled subset; ground truth)

**Status: mock.** The user will put the real subset here. Until then this folder holds only this README and `_example/`, which shows the layout with text files and no images. Images under `dataset/` are Git-ignored (`.gitignore`); never commit them.

## What it is

A small set (in total under about 1,000 images) the user has already sorted by hand: every folder is one concept and every image in it shows that concept. These labels are **gold** (R-007, [G-ground-truth](../docs/stages/G-ground-truth.md)).

## Layout (folder mode)

```text
dataset/
  <concept folder>/            one folder per concept; the folder that directly holds images is the concept
    info.txt                   optional: line 1 = concept name (any language), next lines = description
    <image files>              any name, any common format
  mapping.csv                  optional: folder name -> proper name (optional column) -> description
```

- Concept text comes from `info.txt` if present, else the `mapping.csv` row, else the folder name (R-013). See `_example/` for both files.
- Names and descriptions may be in any language; keep them verbatim.

## Rules for agents

1. **Read only.** Never rename, move, edit or delete anything here. Scenarios are built as copies or as manifests under `data_root` or `.tmp/`, never in place.
2. **Scenarios** (T-003): merged folders, an image placed in a wrong folder, a split folder, added near-duplicates (resized, re-encoded, cropped copies), folders without `info.txt`, a mapping CSV instead of text files, and a free-style mix with no folder names. Each scenario writes a Parquet answer key generated from the gold folder labels.
3. **Independence.** A model never scores labels it produced; agent reviewers never judge scenario items whose answer key they wrote.
4. **Small sample.** Results are reported with confidence intervals; thresholds fitted here are confirmed on a larger sample before a production run.
5. `_example/` is documentation, not data: exclude it from every scenario and run.
