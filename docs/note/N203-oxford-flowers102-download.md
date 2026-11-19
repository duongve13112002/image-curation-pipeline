# N203: Oxford Flowers 102 (Hugging Face `nkirschi/oxford-flowers`), downloaded copy (T-E2ELARGE phase 1a)

Date: 2026-11-19. Decisions 162, 228, 351, 358, 362, 363. Requirements R-007, R-008, R-037.

| Item | Value | Class |
| --- | --- | --- |
| URL | https://huggingface.co/datasets/nkirschi/oxford-flowers (card `source_datasets`: https://www.robots.ox.ac.uk/~vgg/data/flowers) | documented |
| Revision | `a37b1891609c0376fa81eced756e7863e1bd873b` | experiment |
| Shards | `data/train-00000-of-00001-12de94e121bdbead.parquet` 303,357,373 B `f53b6c9f...2610`; `data/test-00000-of-00001-96eeec628415add6.parquet` 43,240,600 B `f7582775...e4a0`; both equal the hub LFS SHA-256 | experiment |
| Card split sizes | train 7,169, test 1,020 (8,189 total) | documented (card) |
| Measured | 8,189 images (train 7,169, test 1,020), 102 classes, 40 to 258 per class, all JPEG, all 500 px or more per side, 346,809,251 B of image bytes (350 MB on disk) | experiment |
| Label names | **bare numbers.** The card's `class_label` names are the strings `'1'` to `'102'` (sorted as text, so label id 0 is `'1'`, id 1 is `'10'`); no species names are in the card or the shards. Kept as numbers: `label_name` is the card string, the folder is the number zero-padded to 3 digits (`001` to `102`). The official species list is not part of the hub files and was not fetched | documented (card), experiment (mapping read from the shards) |
| Licence | card field `license: unknown`; the card has no other text | documented, recorded as a fact only (decision 228) |

Layout and verification as in [N202](N202-food101-validation-download.md): `data/datasets/flowers102/gold/<NNN>/<split>_<row>.jpg`, `manifest.parquet`, `raw/archives.json`, `raw/hub-card-README.md`; 0 hash mismatches; shards deleted. These shards carry no `huggingface` schema metadata, so the names were parsed from the card's first `class_label` block.
