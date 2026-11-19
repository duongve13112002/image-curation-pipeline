# N201: PASCAL VOC2012 trainval archive, downloaded copy (T-CANDEXT)

Date: 2026-11-19. Decisions 162, 222, 261, 263, 351. Class: **experiment** (measured in this run), except the HEAD fields (also measured, 2026-11-19).

| Item | Value | Class |
| --- | --- | --- |
| Challenge page | https://www.robots.ox.ac.uk/~vgg/projects/pascal/VOC/voc2012/ links `VOCtrainval_11-May-2012.tar` | experiment |
| URL fetched | `https://www.robots.ox.ac.uk/~vgg/projects/pascal/VOC/voc2012/VOCtrainval_11-May-2012.tar`, 301 to `https://thor.robots.ox.ac.uk/pascal/VOC/voc2012/VOCtrainval_11-May-2012.tar` (same Oxford domain) | experiment |
| HEAD | `Content-Length: 1999639040`, `Accept-Ranges: bytes`, `Last-Modified: Thu, 11 Sep 2025 15:48:46 GMT`, `ETag: "68c2ef5e-77301200"`; no checksum is published | experiment |
| Downloaded size | 1,999,639,040 B, equal to the HEAD length | experiment |
| SHA-256 | `e14f763270cf193d0b5f74b169f44157a4b0c6efa708f4dd0ff78ee691763bcb` (record: `data/datasets/voc2012/raw/archive.sha256`; the tar itself is deleted after the import, decision 165) | experiment |
| Tool | `runs/t-candext-voc/voc_fetch.py` (resumable Range download, 5 bounded retries, safe extract); log `runs/t-candext-voc/download.log` | experiment |
| Extraction | 40,189 members (40,178 regular files), single top-level `VOCdevkit`; no absolute name, no `..`, no link or special member (the script refuses them) | experiment |

Layout and label counts read from the extraction are in [N187](N187-voc-devkit-format.md). No licence text was read in this run.
