# Lessons Learned

Read the Rules digest before every task (AGENTS.md section 9). Each line is a prevention rule; a recurring or multi-attempt mistake adds an entry under "Recent entries" (symptom, root cause, prevention, evidence); fold old entries into the digest and archive them verbatim.

## Rules digest

### Research and evidence

- A research agent's number is a lead. In the first round, agents misreported a pHash F1 (0.70, real 0.72), the captioning model (GPT-4.1, real GPT-4.1-nano) and a watermark model's accuracy filed under AI-generated detection ([N080](../docs/note/N080-research-report-audit.md)); open the primary source (PDF text or API) before a number enters a note or a threshold.
- A benchmark on a tiny or different domain proves a ranking at most, never a threshold ([N001](../docs/note/N001-institutional-books-ve.md): 376 book-illustration crops).
- Timing from FLOP counts is an estimate; label it and plan a measurement.

### Agents and process

- Files copied from another project carry its bindings (package name, paths, branches, runners, decision numbers, numeric start points such as `applied_from_decision`); put every project value in `.agents/project.json` and let `setup_project.py check` find leftovers (`foreign_bindings`).
- Two byte-identical rule files drift and double the context; keep one `AGENTS.md` and import it from `CLAUDE.md`.
- Tests that pin another project's text (hashes, verbatim rule wording) break on reuse; test structure and budgets instead.
- Prose rules are not enforced; a rule that must hold needs a hook or CI check (N060, N066).
- Generated text with escaped Unicode can garble Vietnamese; write raw UTF-8 and re-read the result.

## Recent entries

- **2026-11-10, condensing dropped a rule.** Symptom: the rewritten PM_POLICY lost the instruction to arm the 45-minute supervisor (it survived only as standing rule S26). Root cause: the policy was condensed from memory of its sections, not by checking every rule of the old text against the new one. Prevention: when condensing, list each rule of the old file and mark where it now lives (or that it was archived on purpose) before deleting the old text.
- **2026-11-11, supervisor armed at 28 minutes instead of 45.** Symptom: the PM started `pm-supervisor.ps1 -MaxMinutes 28` and the user corrected it ("super visor nên cho default là 45 phút"). Root cause: the Monitor tool ends a watch after 30 minutes, and the PM shortened the heartbeat to fit the tool instead of keeping rule S26. Prevention: the heartbeat is always 45 minutes; when the Monitor tool cannot hold it, run `pm-supervisor.ps1 -MaxMinutes 45 -ExitOnEvent` as a background job (its completion notice is the wake-up) and re-arm it after each wake.
