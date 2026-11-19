# N202: Food-101 validation split (Hugging Face `ethz/food101`), downloaded copy (T-E2ELARGE phase 1a)

Date: 2026-11-19. Decisions 162, 228, 351, 358, 362, 363. Requirements R-007, R-008, R-037. Class of each row in the last column.

| Item | Value | Class |
| --- | --- | --- |
| URL | https://huggingface.co/datasets/ethz/food101 | documented |
| Revision | `83488de741c1bd1ce27aa6a2b33e19c7bdf92ca9` (hub API `sha`, 2026-11-19) | experiment |
| Split downloaded | `validation` only (3 shards); the `train` split (8 shards, 3.8 GB) was deliberately not fetched because it is the noisy half | experiment (decision 362) |
| Shard sizes and SHA-256 | 422,634,283 B `2815a26a...5f11`; 413,147,844 B `7ca90c61...d8bd`; 425,669,186 B `eb53efb5...2999`; each equals the hub LFS SHA-256 | experiment |
| Card row counts | train 75,750, validation 25,250 | documented (card) |
| Measured | 25,250 images, 101 classes, 250 per class (min = max), all JPEG, min side 213 px, 1,274,876,751 B of image bytes (1.3 GB on disk) | experiment |
| Label names | the 101 names in the parquet schema metadata (`apple_pie`, `baby_back_ribs`, `baklava`, ...) | experiment |
| Licence | card field `license: unknown`; the card's own text says the images come from Foodspotting, are not property of ETHZ, and use beyond scientific fair use must be negotiated with the picture owners | documented (card), recorded as a fact only (decision 228) |
| Source of images | `extended\|other-foodspotting` (card) | documented |

Layout: `data/datasets/food101/gold/<class_name>/validation_<row>.jpg` (original bytes, no re-encode); `manifest.parquet` (`relative_path` relative to the set root, `source_split`, `source_row`, `label_id`, `label_name`, `sha256`, `width`, `height`, `bytes`); `raw/archives.json` (revision, shard sizes and SHA-256) and `raw/hub-card-README.md`. Every written file's SHA-256 was re-read and equals the manifest (0 mismatches). The shards were deleted after extraction (S41).

Tool: `.tmp/e2edl/dl.py` and `extract.py` (untracked, project Python, `huggingface_hub` `hf_hub_download` pinned to the revision).
