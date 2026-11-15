# N182: Kwentar blur dataset, downloaded copy (T-DSDL)

Date: 2026-11-15. Decisions 162, 222. Classes: **documented** (README) or **measured** (read from the downloaded files in this task).

## Source

| Item | Value | Class |
| --- | --- | --- |
| Project | https://github.com/Kwentar/blur_dataset (350 triplets: sharp, defocused, motion-blurred) | documented |
| Licence | README: "CC0: Public Domain" | documented |
| Links in the README | Kaggle `kwentar/blur-dataset` (images scaled to 2048 px on the widest side), Google Drive id `1RObmCDPeQ1Lg-V6u7dT02Pf0qH-QMcTp` ("source images"), Yandex Disk `yadi.sk/d/_Wli3wSSScnzCg`; no sizes stated | documented |
| Downloaded | the Google Drive file `blur_dataset.zip` (the author's link from the README): **full-resolution source images, not the 2048 px Kaggle version** | measured |
| Zip size and SHA-256 | 5,022,489,629 B (Drive page said 4.7G); `de5cfe8dec172870ce1f51a3e9ba190268d7daec08d5522e4bd08627b9defada`, equal to the manifest `data/datasets/t-dsdl-manifest.json` | measured |

## Contents (measured)

- 1,054 zip entries: 4 directories and 1,050 files, all `.JPG`/`.JPEG`; no absolute path, no `..`, no non-image member. Extracted to `data/datasets/kwentar-blur/extracted/blur_dataset/`; nothing from the archive was run.
- Classes: `sharp` 350, `defocused_blurred` 350, `motion_blurred` 350. Names `<index>_<CAMERA>_{S,F,M}.JPG`; the 350 base names are identical across the three classes: **350 complete triplets**.
- There is no label file: the class is the folder and the suffix. There are no splits.
- Decode check: 50 images (every 21st in sorted order) decoded with Pillow: 38 JPEG/RGB and 12 MPO/RGB (multi-picture JPEG from phones); sizes from 2272x4608 to 6000x4000, widest sides between 3264 and 6000 px.
- Per-file hashes: `data/datasets/kwentar-blur/extracted.sha256.json` (1,050 entries: path, bytes, SHA-256).
- The zip was deleted after all 1,050 files were extracted and hashed; the zip hash above is the record of it.

## Limits

- The blur labels are the author's capture protocol (sharp, defocus, motion), not a graded severity; the README gives no severity scale.
- Not read: the Kaggle and Yandex copies.
- R-009: a blur benchmark only; no safety screening.
