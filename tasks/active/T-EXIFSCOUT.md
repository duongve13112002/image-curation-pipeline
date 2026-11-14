# T-EXIFSCOUT: are the `ai_metadata:exif_software` reject flags right (read only scout)

Kind: scout. R-IDs: R-001, R-003, R-007, R-002, R-036. Template: `.agents/policy/AGENT_TASK_TEMPLATE.md` (scout: Step 0 on top, then the report).

## Step 0

- **Unknowns:** whether the flag reads a string list or a model; origin of `reject`; what the 74 strings are. All resolved below.
- **Questions:** none open.
- **Plan:** read S1/S5 code and profiles; join the 74 flagged `content_id`s to `dataset/real_dataset/` by sha256; read EXIF Software with Pillow; look at a seeded sample of 10. Finish line: the four answers below.

## Configuration impact

None: read-only; no code, profile or threshold changed. Scratch only in `.tmp/T-EXIFSCOUT/` (`probe1-4.py`, `recs.json`, `sheet.jpg`).

## 1. How the flag is decided

- Tag: EXIF `Software` (0x0131) via `im.getexif().get(EXIF_SOFTWARE)`, `src/curation/decode/features.py:240-245`. **Any non-empty value** adds the mark `exif_software` (`ai_marks`, docstring: "Presence only: nothing is judged here (N053)"). Stored as `ai_meta_source` (`docs/stages/S1-features.md:15`).
- S5: `_ai_metadata` (`src/curation/flags/filters.py:255-260`) emits one FlagRow per image with any mark; level = the mark names; `signal_value` = the count of marks. No model, no fitted threshold, no string list: pure presence test.
- Action origin: **profile value** `filters.ai_metadata.actions.ai_metadata: reject`, `configs/curation.example.yaml:427`. Not set in `curation.dev*.yaml` (grep: no match), so it comes from the example/default. No fit evidence stands behind it (R-004 not applied; no `fit_from_*` sentinel because the filter has no cut). `docs/stages/S5-soft-flags.md:24` says `ai_metadata` "needs no cut point". `docs/note/N053` has no word on the Software tag (grep: no match for "software").
- Store: the same 82 S5 rows exist in both flags runs of `data/t022b-cal` (identical sets): 74 `ai_metadata/exif_software/reject`, 5 `nsfw_suggestive/review`, 3 `low_quality/flag`. All 74 content ids match a file in `dataset/real_dataset/` (sha256) and are rows of `sc-d0bc086ce2646b01`. No flagged image has PNG text, `caBX` or `DigitalSourceType`; exif_software is the only mark (levels list a single mark).

## 2. The 74 software strings (read from the files)

| Group | n | Examples |
|---|---|---|
| Adobe Photoshop / Lightroom / Camera Raw | 54 | "Adobe Photoshop CS5/CS6/CC 2019/23.1/26.8", "Adobe Lightroom 5.3/11.1.0 (iOS)/8.4.1 (Android)", "Adobe Photoshop Camera Raw 13.0" |
| Other editors | 11 | "Windows Photo Editor 10.0.10011.16384" (5), "PhotoScape" (2), "BeFunky Photo Editor", "Photopea Editor", "ACD Systems Digital Imaging" |
| Bare "Google" (no make/model; 1-3 EXIF tags; not an image-generator signature on its own) | 8 | "Google" |
| Camera firmware | 1 | "ILCE-6300 v2.01" (Sony) |
| Known AI generator names | **0** | none of Midjourney, Stable Diffusion, DALL-E, Firefly etc. |

48 of 74 also carry a camera Make/Model (Canon EOS 6D, EOS R, EOS-1D X II, Nikon D40X, Sony ILCE-7M3, DJI, Apple...); 70 have an Exif sub-IFD. All JPEG except 2 WEBP.

Seeded sample (seed 20261115, `random.sample` over the 74 in `recs.json` order), sheet `.tmp/T-EXIFSCOUT/sheet.jpg`, viewed:

| # | file | Software / camera | Verdict |
|---|---|---|---|
| 0 | nha_gian_dk1_viet_nam_vnexpres_000371 | Photoshop CS5 / Canon EOS 6D | real photo (the T-022d sample 1) |
| 1 | hau_dong_001116 | Photoshop CS6 / Sony ILCE-7M3 | real photo |
| 2 | sen_001578 | Photoshop CS6 / none | real photo (lotus, sharp, edited look) |
| 3 | com_tam_001565 | BeFunky Photo Editor | real photo (food, filtered) |
| 4 | mai_vang_001664 | Google | real photo (macro flowers) |
| 5 | luc_quan_viet_nam_quan_khu_1_000162 | Photopea / Canon EOS-1D X II | real photo (event) |
| 6 | cho_ben_thanh_000000 | Photoshop CS2 / Nikon D40X | real photo |
| 7 | skyline_quan_1_..._000263 | Photoshop 24.6 / none | real photo, heavy colour grade; unclear only in the sense that grading is strong, no generation artefacts seen |
| 8 | ao_nhat_binh_001708 | Photoshop CC 2019 / Canon EOS R | real photo |
| 9 | cho_ben_thanh_002007 | Photoshop CS6 / none | real photo (aerial) |

Result: 10 of 10 real photos (false positives); one with a caveat (7). Evidence class: experiment (visual look; no detector run). The 74 are hand-sorted gold, so by R-007 each reject there is a false positive unless the user says some gold image is AI.

## 3. Rule check (text compared against)

- **R-001** "Recall first: losing a correct image is worse than keeping a wrong one; auto-reject only when two independent signals agree; doubt goes to review". The path rejects on **one** signal (a tag presence) and sends no doubt to review: **not met**. 74 of 936 gold images (7.9%) would be auto-rejected.
- **R-003** "only technical facts are hard reasons (undecodable, truncated, animated GIF/APNG/WebP, zero-variance, too small, duplicate); everything else maps levels to `flag`, `review` or `reject` with fitted thresholds". A Software tag is not on the hard list, and the soft path has no fitted level: **not met** (soft reason, unfitted reject). Also R-004: no committed experiment for this action.
- **R-002** policy is a pure function of scores and config: met in form (the action is a profile value); the defect is the profile value, not the mechanism.
- **R-036/S36 and Data rules** "no hand-written rules (no keyword lists, regular expressions or per-language rules for content): decisions come from models and calibrated thresholds". There is no keyword list here (presence test only), so S36 is **not violated as written**; but making the test smarter by listing editor or generator names would violate it. Any improvement must stay structural (C2PA / `DigitalSourceType`, which the code already reads) or model-based.
- AGENTS section 5 / Configuration audit: the action is configurable (met); no fitted-value or refusal evidence for the default `reject`.

## 4. Options and recommendation (nothing changed)

| Option | Cost | Effect on the 74 |
|---|---|---|
| A. Profile: `ai_metadata: flag` (or `review`) for `exif_software` | one profile line; no code. `review` adds review load (74 here, 7.9% of gold); `flag` adds none | no longer rejected |
| B. Split the action per mark: strong marks (`c2pa`, `xmp_digital_source_type`, `png_*` generator params) `reject`; `exif_software` `flag`. Needs a per-level action map in the profile (code + schema + tests) | medium; stays structural, no word list | none rejected |
| C. Require a second independent signal (e.g. `ai_detected` model, not in the repo yet) for reject | high: no model exists (`S5` doc) | none rejected until it exists |
| D. Provenance-only label (store `ai_meta_source`, no action) | small; metadata is already stored | none flagged |
| E. Editor-name list to exempt Photoshop etc. | **rejected**: breaks S36 and misses new tools | n/a |

**Recommendation:** A now (set `exif_software`-driven action to `flag`; zero code), then B when time allows so C2PA/DigitalSourceType can still reject. Until then no decision, fit or silver label should read these 74 as AI-generated; treat them as real photos. This is a PM decision pending user review (not applied).

## Steps

- Read code and profiles (filters.py, features.py, S1/S5 docs, example yaml; dev profiles have no `ai_metadata` line). Next: data.
- Joined flags to files by sha256 and read EXIF of all 74 with Pillow, grouped, sampled 10 (seed 20261115) and viewed the sheet. Next: report.

## Handoff labels

- **Current status:** scout done; answers 1-4 above; no code, profile or threshold changed; no GPU, model or provider call; no process left running.
- **What was already done:** code path read; 74 EXIF Software strings grouped; 10 images viewed (10 real).
- **What the next agent must do:** the PM decides option A/B; an implementer (after `BẮT ĐẦU IMPLEMENTATION`) changes the profile value or adds the per-mark action map with the Configuration audit. Re-run S5/S8 on the store afterwards; check the other scenarios' `exif_software` counts, not only `sc-d0bc086ce2646b01`.
- **What must not be repeated:** do not re-hash `dataset/real_dataset` or re-view the sample; do not add an editor-name list (S36).

## Noticed, not done

- `docs/note/N053` does not discuss the EXIF Software tag; the "presence only" choice has no recorded evidence.
- `curation.dev*.yaml` do not set `ai_metadata`; the dev run uses the example value.
- Scratch `.tmp/T-EXIFSCOUT/` kept (small, cited); `not_run`: no AI-image control set was tested (no generated images available), so the recall of the tag on real AI images is unmeasured.
