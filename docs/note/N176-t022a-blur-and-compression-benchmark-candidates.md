# N176 T-022a blur and JPEG-compression benchmark candidates: KADID-10k, CERTH, ImageNet-C, RealBlur, GoPro, KonIQ

- **Source:** https://database.mmsp-kn.de/kadid-10k-database.html; `HEAD` of https://mklab.iti.gr/files/imageblur/CERTH_ImageBlurDataset.zip; https://zenodo.org/records/2235448 (ImageNet-C); https://cg.postech.ac.kr/research/RealBlur/; hub API `https://huggingface.co/api/datasets/<id>?blobs=true` for `myzhao1999/kadid10k`, `xyliu6/koniq10k-1024x768`, `HanzhouLiu/GoPro_Deblur`, `souravc83/ImageNet-C-defocus_blur-severity_5`, `Tsomaros/ImageNet-C-motion_blur-severity_5`; web search result text for the CERTH description (secondary). Nothing was downloaded beyond metadata.
- **Class:** source-verified (hub API fields, HTTP `Content-Length`); documented (the KADID, Zenodo and RealBlur pages were read through a page-to-markdown fetch, not raw); assumption (CERTH contents: from a search snippet only; KADID image size; every teacher-level outcome).
- **Verified by:** scout agent T-022a, 2026-11-13; the PM has not re-read it.
- **Used in:** tasks/active/T-022a-benchmarks.md (decision 175 download plan for `soft.blur`, `soft.compression`).

## Candidates

| Dataset | Where and revision | Licence as recorded (quote) | What it holds | Size | Gated |
| --- | --- | --- | --- | --- | --- |
| KADID-10k | primary `https://datasets.vqa.mmsp-kn.de/archives/kadid10k.zip` (the server gave no answer to a `HEAD`); hub mirror `myzhao1999/kadid10k` revision `251f5882d7c6f5072b37dae3f16a0ba6babf6c75` (one zip, mirror card has no licence) | "KADID-10k is freely available to the research community." (project page; it asks to cite the database; reference-image rights not stated) | "81 reference images and 10,125 distorted images", 25 distortion types at 5 levels; blur: Gaussian, lens, motion; compression: JPEG, JPEG2000. Arithmetic (assumption): 81 images per (type, level); JPEG levels 4 and 5 = 162 images, the three blur types at levels 4 and 5 = 486 | page: "~ 3.1 GB"; mirror 3,067,408,471 bytes | no |
| CERTH Image Blur Dataset | `https://mklab.iti.gr/files/imageblur/CERTH_ImageBlurDataset.zip` (HTTP 200, `Last-Modified` 2014-06-16) | none found on any page read (the GitHub repository that links it is GPL-3.0 for its code only) | search snippet: "undistorted, naturally-blurred and artificially-blurred images"; counts not read | `Content-Length` 4,022,804,823 | no |
| ImageNet-C (Hendrycks and Dietterich) | Zenodo record 2235448 | "Creative Commons Attribution 4.0 International"; the page says nothing about the ImageNet terms the base images fall under | corruptions: `blur.tar` (defocus, glass, motion, zoom), `digital.tar` (contrast, elastic, pixelate, JPEG), `extra.tar` (Gaussian blur, others); severity levels not described on the page | blur.tar 7.1 GB, digital.tar 7.8 GB (listed); single-severity hub mirrors: `souravc83/...defocus_blur-severity_5` 225,591,939 bytes, `Tsomaros/...motion_blur-severity_5` 334,023,080 bytes, both without a licence and with unknown tooling; the JPEG mirror named in search returned HTTP 401 | no |
| RealBlur | `https://cg.postech.ac.kr/research/RealBlur/` | none stated (page footer is a site-template copyright) | "training set : 3,758 image pairs of 182 different scenes", "test set : 980 image pairs of 50 different scenes" | not stated (Google Drive and a file host) | no |
| GoPro deblurring (hub copy) | `HanzhouLiu/GoPro_Deblur` revision `f1fdb945c8cc66ea444e1335cebce151d33d3193` | card has no licence | real motion blur from averaged video frames, with sharp counterparts | 6,493,795,669 (one tar.gz) | no |
| KonIQ-10k (hub copy) | `xyliu6/koniq10k-1024x768` revision `e06f08f327a532537cdb059a91a07a2cd1f7580f` | card `license: cc-by-4.0` for a copy of the DaRUS zip | quality scores (MOS), no blur or compression label | 5,608,799,013 | no |

## What follows for T-022a

- The fit's positive class is the teacher level `severe` (`fit.positive_levels`). No set holds that label; a set only supplies images likely to be at the defect. Proposed mapping (a proposal): KADID blur levels 4 and 5 (three blur types) as blur candidates and JPEG level 4 and 5 as compression candidates, the teacher decides `mild`/`severe`; CERTH naturally-blurred as natural blur candidates.
- One KADID archive serves both fits (blur and compression), which is why it leads the plan. Distorted KADID images derive from 81 references; every variant of one reference must stay on one side of the dev/test split (group key = reference id, the first characters of the file name per the database convention, not read here: assumption).
- Rejected for the plan: ImageNet-C (full archives 7.1 and 7.8 GB; images are low-resolution ImageNet crops, the mirrors are not the primary source and carry no licence); RealBlur (no licence, undefined archive sizes, Google Drive); GoPro copy (6.5 GB, no licence, one frame source of video); KonIQ (no blur or compression label; MOS only).
- JPEG compression: no natural compression-labelled set was found on the hub; KADID is the only candidate (synthetic, libjpeg-style quality steps). Say so in the fit report.

## Not verified

KADID image resolution and file naming; CERTH image counts, resolution and licence (the host page was not found); that the teacher marks KADID level 4 or 5 images `severe` (a pilot of the teacher on a few KADID images answers it before the full run); the ImageNet terms of the ImageNet-C base images.
