# N169 T-008b Job 2 text-area benchmark files: sources, pinned revisions, licences and SHA-256

- **Source:** six public Hugging Face dataset repositories at pinned revisions, listed and justified by the T-008b dev-GPU worker in `runs/t008b-smoke-2026-11-13/report.md` (section "Download list for Job 2"); downloaded by the PM with `huggingface_hub` 2.4.0 (`hf_hub_download`, `token=False`, `HF_HOME` inside the project) into `data/datasets/t008b/<role>/` (Git-ignored, read only). Decision 162 (public datasets up to 30 GB, recorded here), decision 168 (the T-008b detector smoke plus tier experiment).
- **Class:** sizes and SHA-256 = **experiment** (re-read from the downloaded bytes; every file also equals the hub's own LFS SHA-256 and size, read through `HfApi.dataset_info(files_metadata=True)` at the same revision); licences = **documented** where a primary page was read (below), else recorded as not found.
- **Checked:** 2026-11-13 (PM). Total 3,668,989,925 bytes in 20 files; zero mismatches. Machine record: `data/datasets/t008b/manifest.json`.
- **Used in:** T-008b Job 2 (tier × thumbnail experiment and `boxes` check on the dev GPU; dev smoke only, never thresholds or calibration).

## Repositories and licences

| Role | Repository (resolved name) | Revision | Licence as recorded | Licence source |
| --- | --- | --- | --- | --- |
| docvqa, infographicvqa | `lmms-lab/DocVQA` (the hub resolves it to `lmms-lab-encoder/DocVQA`) | `539088ef8a8ada01ac8e2e6d4e372586748a265e` | `apache-2.0` (card front matter of this formatted copy; the original DocVQA and InfographicVQA terms were not read) | dataset card |
| screenspot | `bevaya/ScreenSpot` | `0be08781e2e188582f6131625ae1598d443b4d5d` | `apache-2.0` (card) | dataset card |
| funsd | `nielsr/funsd` | `7e7eeeedd84ce86540eb83cbbf7c75a3fcc7c7a5` | card has none; upstream FUNSD "License and Terms of Use": non-commercial, research and educational use only; the images are copyrighted (from RVL-CDIP) and the licensee is responsible for clearances | https://guillaumejaume.github.io/FUNSD/work (read 2026-11-13) |
| coco_val | `detection-datasets/coco` | `cf0b22332314a937e9dc8a1957b21725430bb41d` | card has none; upstream COCO: annotations and website CC BY 4.0 (COCO Consortium); the Consortium does not own the image copyright and image use must follow the Flickr Terms of Use | https://cocodataset.org/#termsofuse (read 2026-11-13, rendered page) |
| textvqa_val | `lmms-lab/textvqa` (resolves to `lmms-lab-encoder/textvqa`) | `9c0699cd19768ac5ab97568f6b3cbac4c0062884` | card has none; the authors' own hub card `facebook/textvqa` declares `cc-by-4.0`; the images come from Open Images, whose image terms were not read (https://textvqa.org/dataset/ did not render) | https://hf.co/datasets/facebook/textvqa (card metadata) |

Licences are recorded, not blocking (decision 4). Use here is internal evaluation of a detector; nothing from these sets enters the curated output or the repository.

## Files (size in bytes, SHA-256 of the downloaded bytes)

| Role | File | Size | SHA-256 |
| --- | --- | --- | --- |
| docvqa | `DocVQA/validation-00000-of-00006.parquet` | 114,817,746 | `a31507f0b700ac64f3ead52057c5dc3ccfb0baadcc62bc0d19d17159f080a4d8` |
| docvqa | `DocVQA/validation-00001-of-00006.parquet` | 160,435,747 | `ce63ba45f11bfb4e17362f9c073984b4c6c84a0e966ba3d33a86fa285a1fb3dc` |
| docvqa | `DocVQA/validation-00002-of-00006.parquet` | 184,452,290 | `2d580a39996ad05226ad462f2d31bad0df02f0f47f46263d96ad8df584a5667b` |
| docvqa | `DocVQA/validation-00003-of-00006.parquet` | 177,861,893 | `588a587567d1548a174b83b160132d97eb2b12a7d57374675d3c45b431403354` |
| docvqa | `DocVQA/validation-00004-of-00006.parquet` | 206,232,388 | `b43b8aa3e28a1b0f8728243fdf776b798a684b5baafb27d6a734edbbe3983302` |
| docvqa | `DocVQA/validation-00005-of-00006.parquet` | 212,034,964 | `5bba6d5f7b8e6ee0b64df2e4c2885f93cd759c732998e4d6f9b86ce4c690fcf2` |
| infographicvqa | `InfographicVQA/validation-00000-of-00004.parquet` | 63,414,360 | `a71b63eca8d3cedc5bda7f7d2a4c959b041dca8766592675f6bd0ac49500775a` |
| infographicvqa | `InfographicVQA/validation-00001-of-00004.parquet` | 72,073,153 | `12cbc18ad5a499deebca691fcdf9a852c3d3917e448b30dc604bfdfb4559e756` |
| infographicvqa | `InfographicVQA/validation-00002-of-00004.parquet` | 57,944,291 | `0f4b8f8633105395d8acb5fd341311c614033f35d99cc25337e43c7fd905b3c1` |
| infographicvqa | `InfographicVQA/validation-00003-of-00004.parquet` | 73,025,844 | `254fdbd3f69499aca70292167f61d89430fb485b3f6a2fce939ab84f02ae5776` |
| screenspot | `data/test-00000-of-00003.parquet` | 134,512,659 | `ff06d312270eecc9d9ac968a51ceb0bc54f80cfda691ccccb8ebf4b4e5faa8fb` |
| screenspot | `data/test-00001-of-00003.parquet` | 198,971,508 | `d48b8275f9dcff56f9c1bfedafbeb018cc200cbb649f8a92299cba0a9130891a` |
| screenspot | `data/test-00002-of-00003.parquet` | 268,832,649 | `a28a1e9f027003730c1375550bfdd3b212d0c0b5c24b338140309a2af3674e5b` |
| funsd | `data/train-00000-of-00001.parquet` | 12,254,116 | `b6abbe52888c51c5e55321461e70a8b23de43d8bee319a51898e21cff2bc456f` |
| funsd | `data/test-00000-of-00001.parquet` | 4,377,897 | `268d70be5399a5f5066b3cf6e47f2952f6ebc104fed453f8497564ecc07bb055` |
| coco_val | `data/val-00000-of-00002-c4f2e391ee4aba11.parquet` | 403,698,375 | `dc7a465827eab75e825eb38c9993e6b04fcf918fc2f034504d5760aedfa71d7c` |
| coco_val | `data/val-00001-of-00002-7af5414a3b178949.parquet` | 403,728,505 | `fa7fcf60b688c5555b92778ca9654da9400c72d1612b09f3a094a18266e8d859` |
| textvqa_val | `data/validation-00000-of-00003.parquet` | 310,398,494 | `491649b5b8add2c5bde13a1e36707002fcd11898699255d65e2e568ac4fbddff` |
| textvqa_val | `data/validation-00001-of-00003.parquet` | 311,190,265 | `909ad12a378217431548a7f4b66fda163a6def9d21e70844c96449e64206c2dd` |
| textvqa_val | `data/validation-00002-of-00003.parquet` | 298,732,781 | `a770d03ec95fef58def04cda949d97669b7666caaf174af927856d75684e6fe6` |

## Not verified

Row and distinct-image counts (the worker's figures marked "from memory" stay leads until the Job 2 preparation counts them from these bytes); the original DocVQA, InfographicVQA and Open Images image terms.
