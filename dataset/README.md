# dataset/ (the user's labelled subset; ground truth)

**Status: supplied (decision 80, 2026-11-11).** The real subset is `dataset/real_dataset/` (Git-ignored; never commit images). `_example/` shows the layout with text files and no images.

## What it is

A small set (under about 1,000 images) the user has already sorted by hand: every folder is one concept and every image in it shows that concept, and, for a folder with several keywords, every keyword of the folder (decision 81). These labels are **gold** (R-007, [G-ground-truth](../docs/stages/G-ground-truth.md)); the gold label of an image is the full keyword list of its folder.

Measured by the PM on 2026-11-11 (a fact, not a spec):

- 43 concept folders, 936 images (jpg, webp, png); every folder has `info.txt` with two lines (line 1 keywords, line 2 one description).
- 9 folders have several keywords on line 1, separated by ` | `, for example `Áo Nhật Bình | Áo ngũ thân | Khăn vành dây | Khăn xếp` and `Áo bà ba | Nón lá | Khăn rằn`; the single description covers all of them.
- The same keyword text occurs in several folders (for example `Áo bà ba` in three folders, `Nón lá`, `Áo ngũ thân`, `Nón quai thao`, `Mấn xoắn thắt bím`, `Tình quân dân`): one keyword is one tag.
- 4 folders hold 438 `*.ideogram.json` side files; they are non-image rows with `remove=true` (decision 67).

## Layout (folder mode)

```text
dataset/
  real_dataset/
    <concept folder>/          one folder per concept; the folder that directly holds images is the concept
      info.txt                 optional: line 1 = one or more keywords (any language) separated by input.folder_mode.keyword_separator (default |), next lines = one description covering all keywords
      <image files>            any name, any common format
  _example/
    mapping.csv                optional: folder -> keywords (optional column, same separator) -> description
```

- Concept text comes from `info.txt` if present, else the `mapping.csv` row, else the folder name as one keyword (R-013). See `_example/` for both files, including a folder with two keywords.
- Keywords and descriptions may be in any language; keep them verbatim. A keyword is trimmed and compared after NFC and Unicode case folding (decision 83): case does not distinguish keywords, accents do.

## Rules for agents

1. **Read only.** Never rename, move, edit or delete anything here. Scenarios are built as copies or as manifests under `data_root` or `.tmp/`, never in place.
2. **Scenarios** (T-003): merged folders, an image placed in a wrong folder, a split folder, added near-duplicates (resized, re-encoded, cropped copies), folders without `info.txt`, a mapping CSV instead of text files, a free-style mix with no folder names, and the multi-keyword cases (a composite folder receiving single-keyword images, a composite split into its keywords, shared keywords). Each scenario writes a Parquet answer key generated from the gold folder labels (full keyword list per image; what gold cannot judge stays unknown). Definitions, construction, split and configuration: [G-ground-truth](../docs/stages/G-ground-truth.md#scenario-builder).
3. **Independence.** A model never scores labels it produced; agent reviewers never judge scenario items whose answer key they wrote.
4. **Small sample.** Results are reported with confidence intervals; thresholds fitted here are confirmed on a larger sample before a production run.
5. `_example/` is documentation, not data: exclude it from every scenario and run.
