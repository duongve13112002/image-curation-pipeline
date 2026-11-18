# N190 PARA personalized aesthetics dataset

- **Source:** https://arxiv.org/abs/2203.16754 ; https://ar5iv.labs.arxiv.org/html/2203.16754 ; project page https://cv-datasets.institutecv.com/#/data-sets
- **Class:** documented (paper); download route not verified
- **Verified by:** scout read the abstract and ar5iv text 2026-11-18; the project page is script-rendered and returned no entry
- **Checked:** 2026-11-18
- **Used in:** T-AESTHETIC bias-audit and cross-domain candidate

## Facts

- The scout's `yangj1e/PARA` repository and arXiv id 2203.04586 are wrong; the paper is 2203.16754 (CVPR 2022). No GitHub repository found; Hugging Face search "PARA aesthetics" returned nothing. [documented]
- 31,220 images, 438 subjects, about 25.87 annotations per image on average (not a fixed 25). [documented]
- Scores: aesthetics 1 to 5 with half-point values; quality 1 to 5; 9 image attributes, 4 subjective attributes, desensitized subject traits. [documented]
- Split: by subject, not by image: 40 subjects (10%) are test subjects, each with a 10 or 100-image support set and a 50-image query set. The scout's 24,976 / 6,244 image split is unsourced. [documented]
- Image sources: Flickr Creative-Commons search, plus about 3,000 from Unsplash, SPAQ and KonIQ-10k. No PARA licence on the pages read; the scout's CC BY-NC 4.0 is unverified. [documented]
- Size, hashes, subset route: unknown.

## Caveats

The user must confirm the route in a browser. A mean aesthetics score per image is computable, but the set is built for personalized prediction.
