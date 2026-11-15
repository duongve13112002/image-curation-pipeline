# N181: PITA visible-watermark dataset, downloaded copy (T-DSDL)

Date: 2026-11-15. Decisions 162, 222. Classes: **documented** (hub card or API) or **measured** (read from the downloaded files in this task).

## Source

| Item | Value | Class |
| --- | --- | --- |
| Repository | `bastienp/visible-watermark-pita` (https://huggingface.co/datasets/bastienp/visible-watermark-pita) | documented |
| Pinned revision | `dea57119cf23f5e392e166af7a7b0887b26d4c59` (hub head at the time of N178 was `d3a05708...`) | documented |
| Licence | The card (head revision) states none; `cardData` has no `license`. Built from COCO images and Open Logo Detection Challenge logos, whose terms apply | documented |
| What it is | Synthetic: COCO images with a random text or logo watermark in a corner or the centre; about 20,000 images (card) | documented |
| Pinned-revision card | `README.md` is not present at the pinned revision (HTTP "Entry not found"); the description above is from the head revision | measured |

## Files (all under `data/datasets/pita-dea5711/default/`; the 3 `index.duckdb` files were skipped)

| File | Bytes | SHA-256 | Class |
| --- | --- | --- | --- |
| `test/0000.parquet` | 141,050,269 | `a0ed364414c4db3006865ecfbf92935a20b4be0cb2ad9896ce1e05072e82d920` | measured, equal to the manifest and the hub LFS oid |
| `train/0000.parquet` | 500,189,077 | `8e79c3f7332872d87edda970011b296583d9f059e9a5d7d2b5efe00470ccc6a7` | same |
| `train/0001.parquet` | 70,053,012 | `a139da786e3926e031679b31040281e7a36d3f9435efffaec02e102e0c5eb52d` | same |
| `val/0000.parquet` | 176,911,920 | `8622bc18c42f3d3491743ffe02dc3a9404169f35b6b23d25ad04c5e67d33b028` | same |

Total 888,204,278 B. Manifest: `data/datasets/t-dsdl-manifest.json`.

## Structure and counts (measured, Arrow reads)

Columns: `image` (struct of `bytes` and `path`), `bbox` (list of 4 int64), `id`, `area`, `image_id`, `category_id`. One row is one image with one box.

| Split | Rows | Unique `image_id` | Rows `category_id` 1 | Rows `category_id` 2 | Empty `bbox` |
| --- | --- | --- | --- | --- | --- |
| train (2 files) | 12,539 | 12,539 | 6,400 | 6,139 | 0 |
| val | 3,888 | 3,888 | 2,000 | 1,888 | 0 |
| test | 3,089 | 3,089 | 1,600 | 1,489 | 0 |
| total | 19,516 | 19,516 | 10,000 | 9,516 | 0 |

- **Every image carries a watermark: there are no negative (clean) images.** A watermark-presence fit needs clean images from another source.
- `category_id` 1 and 2 correspond to the card's two labels (text and logo), but the card does not say which id is which: **assumption** until the generator repository (`OrdinaryDev83/dnn-watermark`) is read.
- Decode check: 50 images (17 train, 17 val, 16 test, first row group of each split) decoded with Pillow from the parquet bytes: all JPEG, RGB, 512x512 (measured).
- Images are synthetic watermarks on COCO photos: they model position and opacity, not real stock-site watermarks (card).

## Limits

- Not run: the 3 skipped `index.duckdb` files; the generator repository was not read.
- R-009: a watermark benchmark only; no safety screening.
