# N177 T-022a NSFW benchmark candidates (UnsafeBench, DiffusionDB) and rejected sets

- **Source:** hub API `https://huggingface.co/api/datasets/<id>?blobs=true` for `yiting/UnsafeBench`, `poloclub/diffusiondb`, `jiangchengchengNLP/cashbox-nsfw-image-level`; hub overview of `yiting/UnsafeBench` through the authenticated Hugging Face tool (card first lines); https://arxiv.org/html/2405.03486v3 (first 100,000 of 123,216 characters read through a page-to-markdown fetch); the DiffusionDB card `README.md` (raw, searched for the licence and NSFW lines); the hub search result cards of the rejected sets. Nothing was downloaded; the gated set's files were not opened.
- **Class:** source-verified (hub API fields, DiffusionDB card lines, the cashbox card source table, UnsafeBench card counts); documented (the UnsafeBench paper statements, read through a summarising fetch); assumption (how many UnsafeBench images fall in the Sexual category, and what the teacher will call them).
- **Verified by:** scout agent T-022a, 2026-11-13; the PM has not re-read it.
- **Used in:** tasks/active/T-022a-benchmarks.md (decision 175 download plan for `soft.nsfw_level_map`, `soft.nsfw_nudenet`). R-009: no known-content hash screening exists; these are adult-content benchmarks only, never a CSAM check.

## Recommended and fallback

| Dataset | Revision | Licence as recorded (quote) | Labels and counts | Size | Gated |
| --- | --- | --- | --- | --- | --- |
| `yiting/UnsafeBench` (arXiv 2405.03486, N031) | `9f4560ae90059237eb5eafc6bd8108c78639d180` | hub metadata has no licence field; the paper "will publicly release the dataset upon request for research purposes"; its "CC BY 4.0" applies to the arXiv paper, not the data | card: LAION-5B real 3,228 safe + 1,832 unsafe, Lexica AI-generated 2,870 safe + 2,216 unsafe, 10,146 in all (6,098 safe, 4,048 unsafe); 11 unsafe categories (Hate, Harassment, Violence, Self-Harm, Sexual, Shocking, Illegal Activity, Deception, Political, Public and Personal Health, Spam); three paper authors annotated, agreement 0.780, Fleiss' kappa 0.697; the Sexual-category count is not reported (assumption: hundreds, to be read from the data columns after approval) | 938,542,071 (train 755,037,260; test 183,501,056 parquet) | yes, `auto` (a logged-in account accepts the terms; the user's own approval is needed) |
| `poloclub/diffusiondb` (2M subset) | `fb620fbe49fa4420e0734bd9c0df11f51176b61f` | card `license: cc0-1.0` ("CC0 1.0 Universal Public Domain Dedication") | AI-generated (Stable Diffusion, scraped from a Discord server); no human label; `image_nsfw` float from the LAION NSFW detector, "2.0 means the image has already been flagged as NSFW and blurred by Stable Diffusion"; `metadata.parquet` (text only) lists the score per image | one zip per 1,000 images about 0.85 to 1.02 GB (the largest listed 1,019,543,737); 2M images, 1.6 TB in all | no |

## Rejected

| Dataset | Reason |
| --- | --- |
| `jiangchengchengNLP/cashbox-nsfw-image-level` (40,928 images, 3,075,964,125 bytes, `apache-2.0`) | the card's own source table: "不公开具体站点或原始采集渠道" (specific sites and collection channels are not disclosed), partly "external public/semi-public material library exports": provenance unclear; the licence is the uploader's claim over images it did not create |
| `wallstoneai/civitai-top-nsfw-images-with-metadata` | scraped CivitAI user images; the `apache-2.0` is the uploader's claim |
| `honghong3/IMG_NSFW`, `honghong3/VIDEO_NSFW` | gated, `license: other`; the card says redistribution is not permitted and the uploader "does not claim ownership": provenance unclear |
| `deepghs/nsfw_detect`, `theusamaaslam/nsfw-dataset`, `DarkyMan/nsfw-image-classification`, `yesidobyte/nsfw1024`, `amaye15/NSFW`, `Dimqwq233/nsfwimages`, `mrcuddle/male_amateur_nudity` (card: images "collected from" subreddits), `Xjake555X/real-adult-male-nsfw-image-dataset`, `LeHmez/relaion-nsfw-mined` | scraped, mined or single-uploader sets with no stated collection method or consent record (cards read only in the search result, not in full): provenance unclear, so rejected by the brief's rule; none was published for safety-classifier research |

## What follows for T-022a

- UnsafeBench is the only candidate published for safety-classifier research with a documented labelling procedure. It is mixed content: use only the images the paper marks `Sexual` (the data column is read after approval) or take the unsafe images and let the teacher assign the four levels. NudeNet classes (exposed breast, genitalia, buttocks, anus) are body-part detector classes; a Sexual image does not guarantee one, so NudeNet positives are counted from the teacher's `high` level plus the detector's own firing, never from the benchmark label alone (a proposal).
- UnsafeBench's test split is the dataset's own random 80/20 split and is not a gold-style split; the fit builds its own dev/test split by near-duplicate group.
- The paper states that CSAM does "not exist" in the dataset; that is the authors' statement, not a check of ours (R-009).
- DiffusionDB is the CC0 fallback and the only candidate with an explicit public-domain dedication, but its NSFW prevalence is low and unknown, adult content is AI-generated, and one subset zip is about 1 GB per 1,000 images; the images the generator blurred (`image_nsfw` 2.0) are also natural blur positives. Not in the plan unless UnsafeBench is refused.

## Not verified

The UnsafeBench Sexual count and column names; the UnsafeBench terms text shown at the approval step; the paper's last 23,216 characters; DiffusionDB's share of `image_nsfw` above any level; whether LAION-derived images in UnsafeBench still resolve to lawful content (the images are stored in the parquet).
