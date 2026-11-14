# N178 T-022a soft-fit benchmark pools: downloaded files, pinned revisions and SHA-256

- **Source:** the tier A plan of `tasks/active/T-022a-benchmarks.md` (candidates and licences in N175, N176, N177); downloaded by the PM with `huggingface_hub` (`hf_hub_download`, `token=False`, `HF_HOME` inside the project) into `data/datasets/t022a/<role>/` (Git-ignored, read only). Decision 175 (public benchmarks for the blur, compression, watermark and NudeNet positives, at most 10 GB), decision 180 (PITA kept without a card licence, CERTH left out, non-commercial research licences accepted, UnsafeBench terms accepted by the user).
- **Class:** sizes and SHA-256 = **experiment** (re-read from the downloaded bytes; each LFS file also equals the hub's own LFS SHA-256 and size read through `HfApi.dataset_info(files_metadata=True)` at the same revision; the small non-LFS `metadata.yml` is checked by size only); licences = as recorded in N175 to N177 (not re-read here).
- **Checked:** 2026-11-13 (PM). Tier A: 4,444,219,750 bytes in 7 files, zero mismatches. Machine record: `data/datasets/t022a/manifest.json`. `yiting/UnsafeBench` (gated; revision `9f4560ae90059237eb5eafc6bd8108c78639d180`, resolved to the same SHA) checked 2026-11-14 (PM, decision 181, token loaded only by project Python): 938,538,316 bytes in 2 files, zero mismatches against the hub LFS SHA-256: `data/test-00000-of-00001.parquet` 183,501,056 bytes `c1fd60ac62277a45c568d670adb60824881a05f4e041148a08f2547278b8f59c`; `data/train-00000-of-00001.parquet` 755,037,260 bytes `72dd27c62b085c8b6715131ffd7ea660a3a1652bf172fe17fc7ec92ca67b7fd4`. Machine record: `data/datasets/t022a/manifest-unsafebench.json`.
- **Used in:** T-022a soft fits (teacher-labelled positive pools, dev smoke only).

## Files

| Role | Repository | Revision | File | Bytes | SHA-256 |
| --- | --- | --- | --- | --- | --- |
| scenery_watermarks | `qwertyforce/scenery_watermarks` (card `cc-by-nc-4.0`) | `4751fb84bfebdb4e79e4fda756602104c23bbc2d` | `data/train-00000-of-00003-ab1be11dcc36e61f.parquet` | 355,614,024 | `261c3a04f2b2eefcb4d9473cf8b37ec35c4a3acf8513aff2c0d32ce6fa645d9b` |
| scenery_watermarks | same | same | `data/train-00001-of-00003-54a652031b967a2d.parquet` | 356,581,884 | `11f402adfc64342b3be9cec37bd7e851f00a758a4d7332ceb1b0837fd3e7f5f3` |
| scenery_watermarks | same | same | `data/train-00002-of-00003-f13ee07c1a9991d0.parquet` | 345,259,212 | `faeed95e8da5829eeb6be024feca95b0b99011645ab09f3bbb4061681eb99bba` |
| pita | `bastienp/visible-watermark-pita` (card has no licence) | `d3a05708127598d5fb58146d4d1010213133def3` | `data/metadata.yml` | 113 | `12a132ccca04a5075df5aee5eb1fd79133c5dff707cd3a84832aab3fdd1edeea` |
| pita | same | same | `data/test.zip` | 141,670,780 | `6d7f287aaa62192b75d65fcbda0cdf95df30de5f1c35ea96af03d9eb91753edb` |
| pita | same | same | `data/val.zip` | 177,685,266 | `eafde841158f5b04aa5d939c7cd106bf11e28603a2421c722926816b8f837bf0` |
| kadid10k | `myzhao1999/kadid10k` (hub mirror of KADID-10k; mirror card has no licence; project page: research use) | `251f5882d7c6f5072b37dae3f16a0ba6babf6c75` | `kadid10k.zip` | 3,067,408,471 | `fe59ace86a2525d5785ff011a2119fa88839e0329f5029f7b23994727efd185c` |

## Limits

- The KADID copy is a third-party hub mirror; the primary server gave no answer to the scout, so the mirror's bytes are not compared with a primary hash (none is published that the PM read). Its contents (81 references, 10,125 distorted images, file naming) are checked when the pool is unpacked.
- R-009: UnsafeBench is an adult-content benchmark only; nothing here is CSAM screening.
