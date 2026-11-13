# N175 T-022a watermark benchmark candidates: hub records, licences, counts, sizes

- **Source:** Hugging Face hub API `https://huggingface.co/api/datasets/<id>?blobs=true` (sizes, revision `sha`, `gated`, card licence), raw `README.md` of each repository, and `https://datasets-server.huggingface.co/statistics` (label counts); https://github.com/qwertyforce/scenery_watermarks README; https://github.com/OrdinaryDev83/dnn-watermark README. Nothing was downloaded beyond these metadata and card texts.
- **Class:** source-verified (hub API fields, card and README text, label frequencies read raw by the T-022a scout); documented (nothing else). Counts of the positives for the fit's three levels (slight, medium, obvious) do not exist in any set: they come from the teacher run (decision 167).
- **Verified by:** scout agent T-022a, 2026-11-13; the PM has not re-read it.
- **Used in:** tasks/active/T-022a-benchmarks.md (decision 175 download plan for `soft.watermark`).

## Candidates

| Repository | Revision | Licence as recorded (quote) | Labels | Counts | Size (hub LFS bytes) | Format | Gated |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `qwertyforce/scenery_watermarks` | `4751fb84bfebdb4e79e4fda756602104c23bbc2d` | card front matter `license: cc-by-nc-4.0`; the GitHub README states images are "manually annotated from /r/EarthPorn/" (Reddit-sourced third-party images; the card gives no per-image rights) | binary `no_watermark` / `watermark`, no level | 22,762 images: 9,983 `watermark`, 12,779 `no_watermark` (statistics API, not partial) | 1,057,458,024 (3 parquet files) | parquet, 512x512 | no |
| `bastienp/visible-watermark-pita` | `d3a05708127598d5fb58146d4d1010213133def3` | card has no licence field; its sources are COCO images and logos of the Open Logo Detection Challenge, whose terms were not read | detection boxes, classes `logo`, `text`; watermarks are synthetic overlays with random size, opacity, colour and position at corners or centre; ~20,000 watermarked images (card wording, "approximately 20 000") | positives only (no clean pairs inside) | 1,783,403,627 in all (test.zip 141,670,780; val.zip 177,685,266; train.zip 572,768,193; YOLO copies of each) | zip of images + labels, 512x512 per the code README | no |
| `prithivMLmods/Watermark-or-Not-20K` | `f2dbc82ec589b8bc4eb675221a3fb80fd1d95eed` | card `license: apache-2.0`; the card names no image source | binary | 20,000: 10,000 `Watermark`, 10,000 `No Watermark` | 2,642,975,354 (6 parquet files) | parquet | no |
| `langminer/watermark-benchmark-v18` | `de7dba4a078f403b75ae8641991d831aa1440c1b` | card `license: apache-2.0` for "the synthetic dataset, annotations, and marks"; bases "originate from Creative Commons sources (Wikimedia, Flickr CC-BY, and public domain collections)" | three classes clean / publisher / camera; the training images are NOT stored (a script regenerates them); stored: 6,528 clean bases + 2,796 marks, benchmarks of 139 news-broadcast stills, 131 camera-watermark photos, 259 "GLM-verified" images, 880 hard negatives | see label column | 2,366,150,148 (one `.tar.gz`, cannot be subset) | tar.gz | no |

## What follows for T-022a

- No set labels the fit's three levels; each is a binary or class pool, the teacher assigns the levels. Proposed mapping (a proposal, not a fact): benchmark `watermark` images are the candidate pool for slight, medium and obvious; the teacher label decides which level an image holds. PITA is the only set with varying opacity, so it is the likeliest source of the `slight` level.
- `Watermark-or-Not-20K`: the card states no image source or labelling method, so provenance is unclear and the set is not recommended (it is not an NSFW set, but the same standard is applied).
- `langminer`: only a 2.37 GB archive of which the useful part is about 1,200 benchmark images; the training-style images are synthetic and need a generation run. Not recommended for the budget.
- PITA subset: `test.zip` and `val.zip` together 319,356,046 bytes; whether one split yields at least 30 teacher-positive images per class and split is unknown until the teacher has labelled them (assumption).

## Not verified

The Open Logo Detection Challenge terms; the COCO image terms (N169 has them); the number of PITA images per split; the real watermark prevalence of the scenery set beyond the statistics counts; whether any image in these sets is also in the user's gold set.
