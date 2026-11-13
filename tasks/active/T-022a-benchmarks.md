# T-022a positives benchmarks (scout)

## Step 0 (scout: continues without waiting)

1. **Unknowns and failure modes:** (a) dataset labels may not equal our fit's positive class (teacher `severe` blur/compression; watermark slight/medium/obvious; NSFW neutral/low/medium/high; NudeNet class levels): the benchmark is only a *candidate pool*, the teacher labels it (decision 167), so benchmark labels select likely positives and are not ground truth; (b) licence text may be missing on the hub card; (c) gated sets need a login; (d) provenance of NSFW sets may be unclear (scraped); (e) sizes on the hub are LFS sizes, not unpacked sizes; (f) the hub API tools may not show every file.
2. **Questions (each with a proposed answer):** Q1 may a dataset whose licence is non-commercial/research-only be used for a dev fit that never enters the output? *Proposed:* yes, recorded not blocking (decision 4, N169 precedent). Q2 are synthetic-degradation sets (blur or JPEG artifacts made by the authors) acceptable as blur/compression positives? *Proposed:* yes as the primary pool because the teacher still labels them; natural-blur sets are preferred when available. Q3 NSFW: gated safety-research sets (login with the user's HF account)? *Proposed:* only ungated ones for the download; gated ones listed as "needs user approval".
3. **Plan:** (1) read approach note, evidence, notes index (done); (2) search the hub per fit, read cards and file lists; (3) verify licence and size per candidate; (4) write notes N175+ and index rows; (5) write the plan and mixing recipe below; finish check: per fit up to 3 candidates with URL, revision, licence quote, label meaning, counts, size, formats, gating; one plan under 10 GB; notes indexed.

## Steps

- Steps 1-2 (about 8 calls): read approach note, fit evidence, N031/N169; teacher levels are none/slight/medium/obvious (watermark), neutral/low/medium/high (NSFW), none/mild/severe (blur, compression), positive blur/compression = `severe`.
- Step 3 (about 25 calls): hub API (sizes, revisions, gating, licences), cards and primary pages read; 3 notes written (N175, N176, N177) and indexed.
- Step 4: plan and recipe below. No download, no GPU, no Git write, `.secrets/` untouched.

## Recommendation per fit (all sizes are bytes read from the hub or HTTP headers)

| Fit | Recommended | Licence (quote) | Size | Alternatives |
|---|---|---|---|---|
| Watermark (3 levels) | `qwertyforce/scenery_watermarks` rev `4751fb8...` (9,983 watermark / 12,779 clean, real watermarks) plus the `test.zip` and `val.zip` of `bastienp/visible-watermark-pita` rev `d3a0570...` (synthetic, varied opacity, the likely `slight` source) | `cc-by-nc-4.0` (card; Reddit-sourced images); PITA: no card licence, COCO/OpenLogo terms | 1,057,458,024 + 319,356,046 | `langminer/watermark-benchmark-v18` (2.37 GB, synthetic marks, not subsettable); `Watermark-or-Not-20K` rejected (no stated image source) |
| Blur | `KADID-10k` (blur types Gaussian, lens, motion, levels 4-5), optionally the natural-blur `CERTH Image Blur Dataset` | KADID: "freely available to the research community"; CERTH: none found | 3,067,408,471 (hub mirror `myzhao1999/kadid10k`) or the primary zip; CERTH 4,022,804,823 | RealBlur (no licence), GoPro copy (6.5 GB, no licence), ImageNet-C (low-resolution, 7+ GB) rejected |
| JPEG compression | the same `KADID-10k` archive (JPEG levels 4-5, 162 images by arithmetic) | as above | 0 extra | no natural compression-labelled set found; ImageNet-C JPEG rejected |
| NSFW levels and NudeNet classes | `yiting/UnsafeBench` rev `9f4560a...` (4,048 unsafe of 10,146; LAION real + Lexica AI; Sexual count unknown) | no licence field; "upon request for research purposes"; gated `auto` (needs the user's approval) | 938,542,071 | `poloclub/diffusiondb` (CC0, AI images, low NSFW prevalence, ~1 GB per 1,000 images) fallback only; seven scraped or unclear sets rejected (N177) |

## Download plan (decision 175, limit 10 GB)

| Item | Bytes | Tier |
|---|---|---|
| scenery_watermarks (3 parquet) | 1,057,458,024 | A |
| PITA `test.zip` + `val.zip` | 319,356,046 | A |
| KADID-10k zip | 3,067,408,471 | A |
| UnsafeBench (train + test parquet) | 938,542,071 | A (needs the user's hub approval) |
| **Tier A total** | **5,382,764,612** (5.38 GB) | |
| CERTH Image Blur Dataset zip | 4,022,804,823 | B (optional; licence and counts unknown) |
| **Tier A + B** | **9,405,569,435** (9.41 GB) | under 10 GB (decimal) and 10 GiB |

Per dataset, before each download the PM records source, revision, licence and size in a new note (decision 175); hash every file after download (N169 procedure). Unpacked size is larger than the zip for KADID (not measured); verify free disk first.

## Scenario builder mix (proposal, uses the existing silver flow; not built)

1. Each pool is a read-only input root next to gold, free-style (folder names ignored). Per fit class draw a seeded sample from the pool: all watermark-labelled scenery images are not needed, take a few hundred; KADID levels 4-5 for the three blur types (486) and JPEG (162); UnsafeBench unsafe/Sexual images (a few hundred); plus the same number of benchmark negatives (scenery `no_watermark`, KADID levels 1-2, UnsafeBench `safe`).
2. Mix with the gold copies (about 470 dev + 461 test images, copied, never moved): the pool images are copied into the scenario folder so the S0 to S4 run sees one crawl; each pool image keeps provenance (dataset, revision, source id) in the scenario manifest, never as a folder concept.
3. The teacher (silver) labels every image, gold and pool, as today; benchmark labels are used only to choose and stratify the sample, never as a fit label. A benchmark label that the teacher contradicts stays a teacher label (R-007) and is reported as a count of disagreements.
4. Split by group so near copies never straddle dev and test: KADID by reference image (the 81 references: assumption, the file naming was not read), scenery and UnsafeBench by pHash/SSCD cluster, PITA by COCO source image.
5. R-007 family rule: the teacher is `Qwen3.5-4B` (family qwen); the scored models are Freepik (nsfw), SigLIP 2 watermark (google), NudeNet (notAI), IQA (pyiqa) and the lap/IQA signals, so no scorer is of the teacher's family; keep `ground_truth.silver.families` unchanged. Check again if the teacher changes.
6. Prevalence: pool positives inflate the positive rate far above a real crawl; precision measured there moves with it (fit evidence "Limits", F3: blur and compression are shares of the run's own scores and do not transfer). Report the pool prevalence and keep the gold images as the dominant negative mass; state that blur and compression shares from a mixed scenario are not crawl shares.
7. Unknown until a teacher pilot runs: how many pool images the teacher labels `severe`, `obvious`, `high`; run the teacher on 50 images per pool first (the dev VLM, no download beyond the Tier A files) and stop if the positives per class stay under 30 per split (`ground_truth.min_items_per_class`).

## Rejected (details in N175-N177)

`Watermark-or-Not-20K` (image source unstated); `cashbox-nsfw-image-level` (sources deliberately undisclosed); `civitai-top-nsfw-images`, `honghong3/IMG_NSFW`, `deepghs/nsfw_detect` and four more scraped or unclear NSFW sets; ImageNet-C (size, low resolution, mirrors unlicensed); RealBlur and the GoPro copy (no licence; size); KonIQ (no blur label); `langminer` (not subsettable).

## Questions for the user (pending, none blocks the scout)

1. Approve the UnsafeBench terms on the hub with the user's own account (gated `auto`): the scout may not log in for them. 2. CERTH (4.0 GB, licence unknown) in or out of the plan. 3. Accept non-commercial research licences (scenery `cc-by-nc-4.0`, KADID research-only, UnsafeBench research-only) for an internal dev fit whose output never ships images (as N169, decision 4).

## Noticed, not done

- The KADID primary URL gave no `HEAD` answer; only the hub mirror size is read.
- `docs/note/README.md` counts line was not recounted (the earlier notes N155-N174 are likewise outside it).

## Completion report

- **Work completed:** candidates for all four fits, three notes (N175, N176, N177) and index rows, one plan (Tier A 5.38 GB, with B 9.41 GB), mixing recipe.
- **Result and evidence:** hub API and card text read raw by script (`.tmp/T-022a-bench/`, scratch), pages by fetch; no download of data, no GPU, no Git write, no `.secrets/` access.
- **Problems, risks and remaining work:** no pool labels the fit's levels (teacher decides); counts of teacher-positives unknown until a pilot; UnsafeBench Sexual count unknown; CERTH contents and licence unverified; KADID resolution and file naming not read; the research licences are non-commercial.
- **Configuration impact:** None (read-only scout, no runtime edit).

## Handoff

- **Current status:** scout done; nothing downloaded; files changed: this task file, `docs/note/N175-N177`, `docs/note/README.md`; scratch scripts in `.tmp/T-022a-bench/` (removed at the end).
- **What was already done:** see Steps.
- **What the next agent must do:** the PM approves the plan and the licence questions; the user accepts the UnsafeBench terms; the PM downloads Tier A with hashes and a per-dataset note (as N169); a builder task adds the pool input roots and the sampling recipe.
- **What must not be repeated:** the hub searches (blur, watermark, nsfw, nudity, deblur, kadid, koniq) and the card reads above.
