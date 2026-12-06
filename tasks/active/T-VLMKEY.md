# T-VLMKEY: `sampling_fields` leaves the S7 answer and calibration identity

Kind: small fix (decision 743 C), PM-direct. R-IDs: R-006, R-031, R-004. Status: PM decision pending user review.

## Finding (T-SIMRUN diagnosis, 2026-12-06)

- Commit `93d1380c` (2026-12-04, T-AF-09/T-AF-11, F-006) added `sampling_fields` to `backend_identity` (`src/curation/vlm/stage.py`), which feeds `ask_key_of`, `request_identity`, the stage hash and `calibration_key`.
- `sampling_fields` is the loader's allow-list of role sampling keys (`src/curation/vlm/settings.py` `_role_sampling_allowed`); no adapter reads it to build a request (in `src/`, only `settings.py`, the `client.py` probe shape, this identity and an `adapters/anthropic.py` docstring name it). The values a request sends are the role's `sampling`, already in every key through the role part.
- Effect: every stored S7 answer since 2026-11-20 lost its key. `curation.vlm.precount` on the simulated crawl gave `already_answered 0`; with only `sampling_fields` dropped (scratch process, no send) it gave held-out 9,252/9,252 and calibration 9,271/9,396 answered. A rerun would otherwise need about 18,623 paid calls for identical requests.

## Change

- `src/curation/vlm/stage.py`: `backend_identity` no longer holds `sampling_fields` (comment states why).
- `tests/vlm/test_audit_f006_calibration_identity.py`: `sampling_fields` leaves the field list that must invalidate calibration; new `test_sampling_fields_allow_list_is_not_request_identity` shows widening the allow-list keeps `request_identity` and `calibration_key`, and a role sampling value still changes the identity.
- Not changed: `src/curation/vlm/client.py` probe/request shape (F-067) keeps `sampling_fields`; probe records are cheap to redo and that identity is separate.

- `tests/vlm/test_answer_modes.py` and `tests/vlm/test_s7s_stage.py`: the four pinned ask keys and stage digests return to their exact values before `93d1380c` (read from `git show 93d1380c`), which shows the identity is again the one the stored answers were written under.

## Checks

- `tests/vlm` + `tests/fit/test_fit_calibration_only.py` (`-n 2`, short basetemp): 1038 passed, 1 skipped, 4 failed before the pin update; the 4 were exactly these pins, each computing the pre-`93d1380c` value.

## Configuration audit

No key added, removed or renamed; `vlm.backends.*.sampling_fields` is still required and validated (tests in `tests/vlm/test_vlm_settings.py` unchanged). Retained literals: none new.

## Rejected alternatives

- Spend about 18,623 Haiku calls to re-ask identical requests (decision 364 allowance): wasteful for the same bytes.
- A key migration or bridge over the old keys: more code than removing a field that never decided a request.
