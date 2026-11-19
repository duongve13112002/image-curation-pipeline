# T-QJRAW: raw Q-Judger text per call, keep-ratio pilot profiles (lite lane)

R-IDs: R-004, R-008, R-031, R-040; decisions 317, 319, 320, 345, 346. Kind: code. Worktree branch `qjraw` (not committed).

## Step 0
- **Unknowns / questions (default taken, no stop):** (1) Store the raw text of the final attempt only (default yes; earlier attempts were HTTP 400/429/5xx with no assistant text). (2) A 200 body without string content: `raw_text` is `null`, unit is `parse_failed` (default). (3) Size bound: none needed, see Configuration impact. (4) Old-format journals (no evidence keys) are refused, not upgraded (default: no pilot journal exists yet; the smoke run already has a report). (5) Per-item file: the existing score Parquet gains columns; the report names it.
- **Plan / finish line:** `JudgeResult` carries raw text, checklist JSON, sent size; the unit journal file holds them (one atomic write per unit, so resume keeps each exactly once); the score table and report expose them; tests below pass.

## Configuration impact
No new profile key. Raw text size: bounded already by profile `qjudger.max_tokens` (generation) and the transport's body cap (`src/curation/vlm/transport.py:52`, safety-bound, refuses a larger body unread); a separate stored-size bound would be a hidden second limit, so none is added. Headers and the key are never read into the result (only `response.body`). Literals touched: journal key names and `per_item_columns` (`protocol-bound`, schema). Keep-ratio needs no code; it is `qjudger.image_mode` / `image_max_side` (existing validated keys, `profile.py:371-419`).

## Research evidence
| Claim | Source | Class |
|---|---|---|
| Response is `HttpResponse(status, headers, body: bytes)` | `src/curation/vlm/transport.py:66-70` | source-verified |
| Client reads `json.loads(response.body)["choices"][0]["message"]["content"]` | `qjudger_client.py` `_one` (end) | source-verified |
| Journal: one `u<item>-<repeat>.json` per unit, written via `_atomic_write` (tmp + fsync + replace); `_load_units` validates keys exactly | `judge_pilot.py` `_atomic_write`, `_load_units`, `journal_unit` | source-verified |
| `keep_ratio_max_side` uses `thumbnail` (uniform scale) | `qjudger.py` `prepare_judge_image` | source-verified; test below |

## Changes
- `qjudger_client.py`: `JudgeResult` gains `raw_text`, `checklist_json`, `image_size` (defaults `None`, so doubles still build); `_one` fills them (`text` verbatim before `parse_checklist`; size of the prepared image actually encoded).
- `judge_pilot.py`: unit record and `_load_units` carry and validate the three keys (`_EVIDENCE_KEYS`; wrong type, non-positive size, or a missing key is refused); score table gains `image_key`, `prepared_width`, `prepared_height`, `raw_text`, `checklist_json`; report gains `per_item_table` and `per_item_columns`.
- Tests: `test_qjudger_client.py::test_raw_text_and_sent_size_are_kept_and_keep_ratio_sends_1024x512` (loopback HTTP double decodes the request image: 2000x1000 at max side 1024 arrives as 1024x512; raw text kept verbatim incl. non-JSON wrapper and non-ASCII; unparsable and non-string content). `test_judge_pilot.py`: `test_report_links_every_item_and_repeat_to_its_raw_text_and_sent_size`, `test_resume_after_interruption_keeps_each_raw_text_exactly_once`, `test_journal_entry_without_evidence_fields_or_with_bad_size_is_refused`; `Double` now emits unique raw text per call.

## Pre-mortem (own code)
- **Resume / partial write:** text lives in the same atomic unit file as the score, so there is no sibling that can disagree; a kill leaves a `.tmp` that the loader deletes, the unit reruns (one extra charged call, already documented in the report comment). Tested: finished units are not re-called and their files are byte-identical after resume.
- **Oversized text:** bounded by `max_tokens` and the transport body cap; a larger body raises before any text exists. Journal/table hold whatever fits.
- **Old journals:** refused with "does not match this run"; the 4-call smoke journal is complete and reported, so nothing to migrate. A mid-run journal from before this change cannot be resumed (none exists for `pilot`).
- **Secrets:** only `response.body` content is stored; no headers or key.
- `image_size` is of the image encoded (after `prepare_judge_image`), not the original.

## Configuration audit
| Setting | Validated config | Example profile | Override test | Refusal test | Result |
|---|---|---|---|---|---|
| `qjudger.image_mode` / `image_max_side` | `profile.py:417-419` | `profile.example.json` | new keep-ratio test (1024 -> 1024x512), `test_config_effect.py:88` | `test_config_effect.py:236` | pass |
| raw-text storage | no user value (no bound, see impact) | n/a | n/a | n/a | n/a, classified |

## PM: exact profile edits (Git-ignored, main checkout; PM edits)
In `runs/t-aesthetic/profiles/pilot.json` and `pilot-smoke.json`, section `qjudger`: `"image_mode": "keep_ratio_max_side"` (was `"upstream_square_1024"`), `"image_max_side": 1024` (unchanged value; it is read only by the keep-ratio mode). No other field changes. Both files change hash: recompute SHA-256 of the file bytes and pass it to `check-profile --sha256`. The existing `pilot-smoke` state has an old-format journal and a finished report, so use a fresh `score_table`/`evidence_report`/journal path (or the pilot profile) for any rerun; `pilot` has no journal yet.

## Checks
- Mutants (scratch copy, 9, `.tmp/qjraw/mutate.ps1`): width/height swap, `strip()` of raw text, JSON re-formatting of the checklist, raw text dropped on write, raw text dropped on load, `image_key` from identity, report table name, size `>= 0`, evidence keys not required. **9 of 9 killed** (each run has a failing test; the extra "1 error" in each run is the copy's session-teardown helper, not the code).
- Full `experiments/aesthetic` through `test_slot.py -n 2` (free RAM 17.2 GB, commit 27.7 GB): **583 passed, 5 skipped** on the bytes before a comment-only line move in `judge_pilot.py`; after that move the two touched test files rerun: 33 passed, 2 skipped. ruff check: All checks passed; `ruff format --check`: 4 files already formatted; mypy: no issues in 4 files.
- `not_run`: configs sweep, `test_config_key_effect.py`, digest-pin suites (brief says not needed); any live server/GPU/network call; real keep-ratio run (the test uses a loopback double, not live evidence).

## Noticed, not done
- `upstream_square_1024` with max side > 1024 stretches non-uniformly (already noted in T-AESTHETIC); a bare 400/5xx body is not kept (only successful 200 content).

## Handoff labels
- **Current status:** code and tests done, uncommitted in worktree `qjraw`. **What was already done:** above. **What the next agent must do:** PM applies the profile edits and reruns the pilot; the report's `per_item_table` holds image key, prepared size, raw text, checklist, score per (item, repeat). **What must not be repeated:** do not resume an old-format journal; do not regenerate profiles with `make_profiles.py`.
