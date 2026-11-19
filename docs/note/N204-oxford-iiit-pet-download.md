# N204: Oxford-IIIT Pet (Hugging Face `timm/oxford-iiit-pet`), downloaded copy (T-E2ELARGE phase 1a)

Date: 2026-11-19. Decisions 162, 228, 351, 358, 362, 363. Requirements R-007, R-008, R-037.

| Item | Value | Class |
| --- | --- | --- |
| URL | https://huggingface.co/datasets/timm/oxford-iiit-pet | documented |
| Revision | `089695c834a7deb60505b7cc506672db1c31a6aa` | experiment |
| Shards | `data/train-00000-of-00001.parquet` 377,611,203 B `b9ff432b...7422`; `data/test-00000-of-00001.parquet` 412,654,113 B `0997d474...f754`; both equal the hub LFS SHA-256 | experiment |
| Card split sizes | train 3,680, test 3,669 | documented (card) |
| Measured | 7,349 images (train 3,680, test 3,669), 37 breeds (the card has a `label_cat_dog` feature; the dog/cat split of the breeds was not counted), 184 to 200 per breed, 7,345 JPEG and 4 PNG, min side 103 px, 790,860,970 B of image bytes (771 MB on disk) | experiment |
| Label names | the card's 37 breed names (`abyssinian`, `american_bulldog`, ... `yorkshire_terrier`), used as folder and `label_name`; the card also has `image_id` and `label_cat_dog` columns, not copied to the manifest | documented (card), experiment |
| Licence | card field `license: cc-by-sa-4.0` | documented, recorded as a fact only (decision 228) |

Layout and verification as in [N202](N202-food101-validation-download.md): `data/datasets/oxfordpet/gold/<breed>/<split>_<row>.<ext>` (extension from the encoded bytes, original bytes kept); 0 hash mismatches; shards deleted.