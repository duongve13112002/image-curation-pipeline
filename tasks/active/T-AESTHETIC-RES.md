# T-AESTHETIC-RES: primary-source verification for T-AESTHETIC

Kind: scout (read-only, notes only). R-IDs: R-004, R-007, R-008. Decisions 301, 302, 303, 315. Brief: `.tmp/pm-briefs/aesres.md` (main checkout). Status: done 2026-11-18; no code, no downloads. Configuration impact: none (no runtime change).

## Step 0

Unknowns: PARA route and sizes; TAD66K split counts; AVA subset route. Plan: read primary pages and HF APIs, write one note per dataset and model, leak table, download plan. Finish line: notes indexed, tables below, every number with URL and class.

## Research evidence

| Claim | Source | Class |
|---|---|---|
| TAD66K zip 10.65 GB with SHA-256; labels.zip 1.9 MB | N189 (HF API) | documented |
| AVA zip 33.2 GB, SHA-256; no subset | N191 | documented |
| PARA is split by subject; route unconfirmed | N190 | documented |
| AADB test set about 200 MB, train about 2 GB | N192 | documented |
| Q-Judger = 27B T2I judge, 54.7 GB | N193 | documented |
| Q-Align trained on AVA, not TAD66K | N194 | documented |
| AestheticSigLIP (SigLIP 2) trained on Gemini labels | N195 | documented |

Scout corrections: TAD66K, PARA and AADB repository URLs and PARA's arXiv id were wrong; its TAD66K and PARA split counts, sizes and SRCC values were unsourced; Q-Judger is not Q-Align; KonIQ-10k is a quality set (MOS of quality), excluded. Better sets not verified (no budget): ArtiMuse-10K (https://huggingface.co/datasets/gltscc/ArtiMuse-10K, appeared in search only).

## Leak table (training data the candidate may have seen)

| Candidate | TAD66K | PARA | AVA | AADB | Source |
|---|---|---|---|---|---|
| (1) own SigLIP 2 head | no if trained on a split we choose | no | no | no | our own training |
| (2) LAION improved | unknown | unknown | yes (AVA split not stated) | unknown | N025 |
| (3) v2.5 | unknown | unknown | unknown | unknown | N026: nothing published |
| (4) dev VLM | not recorded (R-006) | | | | |
| (5) Q-Judger | unknown (training data undisclosed) | unknown | unknown | unknown | N193 |
| ref: Q-Align / OneAlign | no (not mentioned) | no | yes (official train, 236K) | not mentioned | N194 |
| ref: AestheticSigLIP | unknown (134K Gemini-scored web images) | unknown | unknown | unknown | N195 |

"Unknown" is never "no". The cleanest shared test: TAD66K test split (needs `labels.zip`) or PARA, both with unknown exposure for (3) and (5); AVA is leaked for (2).

## Download plan (cap 20 GB, decision 315)

1. `labels.zip` from the TAD66K HF mirror (1.9 MB, SHA-256 in N189): read the split first.
2. `TAD66K.zip` (10.65 GB, SHA-256 in N189) from the HF mirror at commit `904f0fe0...`; no subset route, whole archive.
3. AADB test set (about 0.2 GB, Google Drive) plus train (about 2 GB) only if needed.
4. PARA: route unconfirmed; user to check the project page (N190). Size unknown, so not planned.
5. AVA: 33.2 GB, over the cap, no subset: excluded unless the user approves a torrent per-file fetch.
Total planned: about 10.9 GB (TAD66K) up to about 13.1 GB with AADB. The scout's 17.9 GB plan is not reproducible.

Dev VLM: id read from the profile config is deliberately not recorded (R-006).

## Noticed, not done

- N027 not re-verified. TAD66K split counts and PARA/AVA exact split files need a human open of `labels.zip` or a browser. The shell blocked a heredoc, so the index rows were added with Edit.
- Step count was above the 45-call budget slightly because of retries on wrong scout URLs.

Handoff labels. Current status: done. Already done: 7 new notes (N189-N195), N025/N026 updated, index. Next agent: read `labels.zip` split before fixing the test set; confirm PARA route. Must not repeat: re-checking the scout URLs listed above.
