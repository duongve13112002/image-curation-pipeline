# N189 TAD66K aesthetic dataset: routes, sizes, hashes, terms

- **Source:** https://github.com/woshidandan/TANet (README); https://huggingface.co/datasets/Shuai1995/TAD66K_for_Image_Aesthetics_Assessment; https://www.ijcai.org/proceedings/2022/132
- **Class:** documented (README, HF card, HF API, IJCAI page); split counts unknown
- **Verified by:** scout read the pages 2026-11-18 (HF API via WebFetch); no download made
- **Checked:** 2026-11-18
- **Used in:** T-AESTHETIC test set (decisions 301-303, 315)

## Facts

- The scout's GitHub URL `shuaiHe99/TAD66K` is a 404. The official repository is `woshidandan/TANet`. [documented]
- Scores: 1 to 10, ground truth is the mean rating; "more than 1200 people" annotate the set with theme criteria (README: "at least 1200 effective annotations" per image). The per-image rater count is not stated. [documented, IJCAI page]
- Images: about 66K; IJCAI Table 1 lists 66,327; 47 themes in 7 super-themes. Largest side scaled to 800. [documented]
- Routes: Google Drive folder `1b2D9LeeG5XZzhEa8ldnIZjGh0IHadHhU` and Baidu Pan (code 8888); sizes not shown. [documented]
- Hugging Face mirrors (third party, same bytes): `Shuai1995/TAD66K_for_Image_Aesthetics_Assessment` commit `904f0fe00332d63d3149b8306b2c704e89231e26`; `TPagent/TAD66K_for_Image_Aesthetics_Assessment` commit `2dd66029b5ba2316c875434f7a2f95acb4877ef4`. [documented, HF API]
  - `TAD66K.zip` 10,650,676,575 B (10.65 GB), SHA-256 `fb1b3eb3304f80aec5a18313b05611c3cd6a0adb83ea4a6eceecb91646894895`
  - `labels.zip` 1,893,529 B, SHA-256 `2aac79655aab651b5cbc6acdf28862e391cfb3186ce7b405e3fd93679262ae0e`
- Splits: neither the README, the card nor the IJCAI page gives counts or file names. They are probably inside `labels.zip` (assumption). The scout's 46,433 / 6,633 / 13,266 is unsourced: do not use. A 4:1 split (about 52.9K / 13.2K) is also unconfirmed.
- Licence: no dataset licence stated; HF card metadata and repository sidebar say Apache-2.0 (S39: a fact about the metadata, not a grant for the third-party web photos). [documented]
- Subset without the full archive: no. `TAD66K.zip` is one 10.65 GB file; `labels.zip` alone (1.9 MB) can be fetched first. Range reads of the zip central directory are possible in principle (assumption, untested).

- `labels.zip` read by the PM 2026-11-18 (SHA-256 matched the value above): `labels/merge/train.csv` 52,248 rows and `labels/merge/test.csv` 14,079 rows (header `image,score`, score the mean rating, for example `hs_yin152947873.jpg,1.9`); `labels/unmerge/{train,test}/<theme>.csv` hold the same rows per theme. 52,248 + 14,079 = 66,327, matching IJCAI Table 1. The official split is train and test only; no validation file. [source-verified]

## Caveats

Read the split policy from `labels.zip` before any leak claim.
