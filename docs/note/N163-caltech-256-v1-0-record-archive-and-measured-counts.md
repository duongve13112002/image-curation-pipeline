# N163 Caltech-256 v1.0 (CaltechDATA record nyy15-4j048): record, licence, archive hash and measured counts

- **Source:** `https://data.caltech.edu/api/records/nyy15-4j048` (record JSON, fetched 2026-11-12, SHA-256 of the JSON `c0736da525dd6ed56996ffdd15d113919a8b89db6f4249ed53ec10ab549f8106`); DOI 10.22002/D1.20087; the archive from the record's own content link `https://data.caltech.edu/api/records/nyy15-4j048/files/256_ObjectCategories.tar/content`, which redirects to `caltech2.osn.mghpcc.org` (the record's storage back end; the bytes are verified by the host's md5, below). Decision 162 (download within 30 GB), decision 163 (A4 on a public dataset).
- **Class:** record fields = **documented** (primary page read); archive hash and every count = **experiment** (measured on the downloaded bytes by `runs/a4-public/prepare.py`). Nothing is taken from memory or from the scout.
- **Checked:** 2026-11-12 (T-020d phase 2a).
- **Used in:** tasks/active/T-020d-a4-public-dataset.md; experiment A4 on a public dataset (`runs/a4-public/`, Git-ignored).

## Record (documented)

| Field | Value |
| --- | --- |
| Title, publisher, date, version | "Caltech 256", CaltechDATA, publication date 2022-04-06, version 1.0 (latest, index 1), record updated 2023-02-21 |
| Creators | Griffin, Gregory; Holub, Alex; Perona, Pietro (California Institute of Technology) |
| Licence (verbatim title) | "Creative Commons Attribution 4.0 International" (id `cc-by-4.0`, SPDX; legal code https://creativecommons.org/licenses/by/4.0/legalcode). Recorded, not blocking (decision 4). |
| Files | one: `256_ObjectCategories.tar`, 1,183,006,720 bytes, published checksum `md5:67b4f42ca05d46448c6bb8ecd2220f6d` |
| Description (verbatim parts) | "a challenging set of 256 object categories containing a total of 30607 images"; "the minimum number of images in any category is increased from 31 to 80"; "a new and larger clutter category is introduced for testing background rejection" |
| Related publication | Griffin, Holub, Perona (2007), Caltech-256 Object Category Dataset, https://resolver.caltech.edu/CaltechAUTHORS:CNS-TR-2007-001 |

## Download and verification (experiment)

- A default Python user agent got HTTP 403; the generic client name `dataset-fetch/1.0` was accepted. A single stream ran at about 0.26 MB/s (about 75 minutes), so the download used HTTP Range blocks (the host answers 206) over 6 connections: 809 s in total.
- Size 1,183,006,720 bytes = published; md5 `67b4f42ca05d46448c6bb8ecd2220f6d` = published; **SHA-256 `08ff01b03c65566014ae88eb0490dbe4419fc7ac4de726ee1163e39fd809543e`** (also in `data/datasets/caltech256/raw/archive.sha256`).
- Safe extraction (regular files and directories only, no absolute or `..` names, `tarfile` filter `data`): 30,868 members, 30,608 regular files, one top folder `256_ObjectCategories`.

## Measured counts (experiment; `runs/a4-public/measure.json`)

| Measure | Value |
| --- | --- |
| Folders | 257 = 256 object categories + `257.clutter` |
| Images (header sniffed with Pillow, no pixel decode) | 30,607, all JPEG; equals the record's "30607" (so that number includes the clutter folder) |
| Per-folder minimum / median / maximum | 80 / 100 / 827 (maximum is `257.clutter`; the largest object folders are `251.airplanes-101` 800 and `145.motorbikes-101` 798) |
| Non-image files | 2: `056.dog/greg` and `198.spider/RENAME2` (skipped by the header check) |
| Folder names | `NNN.name`, English; five carry a `-101` suffix (for example `251.airplanes-101`); kept verbatim |

## Conversion (decision 163; PM answers of 2026-11-12)

`257.clutter` is excluded: the record's own description names it a background-rejection category, not an object concept. Per concept, files are ordered by SHA-256 of (seed 0, folder, file name); the first N = 80 are copied byte-identically into `data/datasets/caltech256/gold/<NNN.name>/` with an `info.txt` of one line, the name without the numeric prefix (no description: the dataset has none). Result: 256 folders, 20,480 images; the table `runs/a4-public/sample.parquet` keeps the whole order and the flags `in_sample` and `in_nested` (the first 40 of the same order: 10,240 images, so phase 2b can switch to N = 40 without re-sampling).

## Limits

- Overlap of Caltech-256 with SigLIP 2 (WebLI) or Qwen3-VL-Embedding-2B training data is **unknown** (not stated in the sources read); the scout's remark that it is plausible is an assumption.
- The dataset has no multilingual or multi-keyword concept and no descriptions; A4 on it tests single-keyword English retrieval only.
