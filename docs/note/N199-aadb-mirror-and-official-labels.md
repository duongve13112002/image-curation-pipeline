# N199 AADB test set: third-party mirror, official label file, layout

- **Sources:** Hub API `https://huggingface.co/api/datasets/chitradrishti/AADB` and `.../tree/main`; official repository `https://github.com/aimerykong/deepImageAestheticsAnalysis` (file `AADBinfo.mat`, commit `fe81f56770c59cc09eb4b9359c90c55fe5eca74c`, 2016-07-21 "AADB status", the newest commit touching the file; git blob `8056556b5c7a89b778fe403c63f295eb415ffcda`); paper arXiv 1606.01621 (abstract only; its PDF text could not be read by the fetch tool).
- **Class:** source-verified (Hub API values, file layout and values read from the downloaded file), documented (README terms, N192), assumption (the paper's score definition).
- **Checked:** 2026-11-19 (T-AESAADB build part 1). Companion: [N192](N192-aadb-dataset.md).
- **Used in:** T-AESAADB; `experiments/aesthetic/datasets.py` `read_aadb_official`.

## Evidence label

**Third-party mirror, not checked against the official file.** The images come from a 2023 mirror with licence "unknown"; the labels come from the official repository. The join check below shows the mirror's 1,000 file names equal the official test list; it does not prove the pixels equal the official Google Drive images.

## Facts

- Mirror head `1779154384535ecc8860f1c7ffd814121bfdb703` (lastModified 2023-12-15, `license: unknown`; README holds only the front matter). Files: `AADB_newtest_originalSize.zip` 221,891,666 B, LFS SHA-256 `7a8fc9c170d4312c1abceef440ce91b01c2f299cd47046868c91e398edf72ac8`; `datasetImages_originalSize.zip` 2,190,275,815 B, SHA-256 `2b38f89ce0e39eef91258928ade41974a9d5dba50d08db519362a70deb61c310` (training images, not fetched). No label file on the mirror. [source-verified: raw Hub API JSON read with curl]
- Fetched through the experiment's `fetch` command: size and SHA-256 matched the pins; the zip holds 1,000 `.jpg` files in one folder (`AADB_newtest_originalSize/`), no other files. [experiment]
- `AADBinfo.mat`: 179,433 B, SHA-256 `307e6b84666f3901ac7c56d3fc058859634517cc8f11acc0db8865ab22d4b567`, MAT 5.0 file ("MATLAB 5.0 MAT-file, Platform: GLNXA64", created 2015-10-30), so `scipy.io.loadmat` reads it; no HDF5 needed. Variables: `testNameList` (1 x 1000 cell, each cell a one-element string array), `testScore` (1 x 1000 double), `trainNameList` (1 x 8458 cell), `trainScore` (1 x 8458 double). No attribute variables, no split field beyond the test/train pairs. [source-verified: read with scipy 1.17.1]
- Test labels: 1,000 unique names, all `.jpg`, no overlap with the train list; scores 0.05 to 1.0 (train 0.0 to 1.0), values such as 0.05, 0.1, 0.15, 0.188, 0.2, 0.333, so means of several rater scores on a 0 to 1 scale. The scale is the observed range; the paper's definition (rater count, averaging) was not read. [source-verified for the range; assumption for the definition]
- Join: all 1,000 labelled names have exactly one image and the zip holds no unlabelled image. [experiment]
- Terms (N192): Flickr Creative-Commons images, research use only; patent US20170294010A1 discourages commercial use. Nothing from this set is redistributed by the repository. [documented]

## Use

The reader takes the score range from the AADB dataset profile (`score_min`, `score_max`; the profile written for this run uses 0 and 1, the observed range), the `group` string from the profile (the file holds no attribute or content group), and `split` is `test` for every row.
