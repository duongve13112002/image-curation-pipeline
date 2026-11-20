# Prompt contracts

Runtime prompts used by the pipeline. They are English (AGENTS.md section 1) and versioned by `prompt_id`; a changed prompt is a new id and invalidates calibration. Rules for changing them: [docs/rules/VLM_VERIFIER_RULES.md](../docs/rules/VLM_VERIFIER_RULES.md).

## `concept_visibility_abcd_v0` (S7), status: unvalidated

Placeholders: `keywords` (the concept's keywords verbatim, in order, joined with `" | "` for display; one keyword for a single-keyword concept) and `description` are the concept's text verbatim (any language; an empty description drops that sentence); `sibling_keywords` come from the concept tree and the line is dropped when there are none. The id stays `v0` because no calibration exists yet; once one does, any wording change is a new id. No translation. A PM proposal built on the VQAScore idea ([N019](../docs/note/N019-vqascore.md)); the four-option form has no external evidence and is tested in experiment A3 against a Yes/No question. Image first, then:

```text
Concept: "{keywords}". {description}
Do not confuse with: {sibling_keywords}.
Which option best describes this concept in the image?
A) Not present
B) Present but too small or unclear for a person to recognize
C) Clearly visible but not the main subject
D) Clearly visible and the main subject
Answer with one letter.
```

Contract: thinking off; one generated token; read logprobs of A, B, C, D; normalise over the four letters and also record the probability mass outside them; `P_present = p_C + p_D`, prominence `p_D`; a second pass with the option order swapped on a sample to measure position bias. Structured form (a backend without token logprobs, or a role in mode `structured_answer`; the S7 stage code, `src/curation/vlm/stage_prompts.py`): the same text, but the last line is `Answer with a JSON object: {"choice": <one letter>, "confidence": {"A": <number from 0 to 1>, "B": <number from 0 to 1>, "C": <number from 0 to 1>, "D": <number from 0 to 1>}}.` validated by [structured_answer.v0](../contracts/schemas/structured_answer.v0.schema.json); the verbal confidences are calibrated as their own mode. Variants to test: with or without the concept description (text file or CSV), with or without the sibling line, four options versus Yes/No.

## `aesthetic_abcd_anchored_v1` (`aesthetic_score` VLM source, T-AESSCORE B2), status: experiment-fitted, not validated for production

The file [aesthetic_abcd_anchored_v1.md](aesthetic_abcd_anchored_v1.md) holds the exact texts (`id`, `letters`, `first_token`, `structured`, one fenced block each; the text of a block is what is sent) of the part 2 prompt `v3`: four ordered levels with anchors (poor, fair, good, excellent). Its fitted letter scores are bound to the digest of the two texts, so a changed word is a new id and needs a new fit. Test Spearman 0.2966 on 150 TAD66K images with one backend (`evidence/aesthetic/aesscore-vlm-v3.json`); weaker than the head source (decision 379).

## `keyword_visibility_abcd_v0` (S7 partial band, form `per_keyword_calls`), status: unvalidated

For one keyword of a multi-keyword concept (decisions 79, 81; [S7](../docs/stages/S7-vlm.md)). Same placeholders plus `keyword` (the one keyword being checked, verbatim); the full keyword list and the description stay as context. A PM proposal tested in experiment A16 against the `subset_call` form. Image first, then:

```text
Concept: "{keywords}". {description}
Question about one part of this concept: "{keyword}".
Which option best describes "{keyword}" in the image?
A) Not present
B) Present but too small or unclear for a person to recognize
C) Clearly visible but not the main subject
D) Clearly visible and the main subject
Answer with one letter.
```

The keyword (and the other placeholders) is put in verbatim, in any language, with the structured form as above. Contract: as `concept_visibility_abcd_v0` (one generated token, logprobs of A to D, swapped-order sample), calibrated on its own per (mode, provider, model, prompt id). The `subset_call` form has no prompt yet; it needs a schema-validated `structured_answer` contract written with the code task if A16 selects it.

## `teacher_label_v0` (G step 3, silver labels), status: written (T-022a piece 2), not yet run on a real teacher

One request per image and answer order. Code: `src/curation/ground_truth/silver_prompt.py` (`render_prompt`, `prompt_hash`). Content: an English introduction, `Concept: "<keywords of the image's gold folder joined with " | ">"` (verbatim, any language), then one line per field of `teacher_label.v0` (`concept`, `watermark`, `text_heavy`, `nsfw_level`, `blur`, `compression`, `image_type`) with its options, and the instruction to answer with the JSON object only. The options are listed in the schema's order (`forward`) and in the opposite order (`reverse`); a test compares the words with `contracts/schemas/teacher_label.v0.schema.json`, so the two cannot drift. Contract: mode `generate`, output `json_schema` (`teacher_label.v0`), thinking off (`vlm.roles.teacher.reasoning.mode`), no logprobs, so no probability. The template hash (both orders, the schema id) is recorded on every silver label; a changed sentence is a new prompt id and invalidates the labels made with the old one. Quality has not been measured: the gold check (concept recall on gold, order disagreement) is the only evidence a teacher gets, and it covers the `concept` field only.

## `concept_relation_v0` (S3 concept tree), status: written (T-010), not yet scored against relation ground truth

Text-only prompt that labels a concept pair as `same`, `parent`, `child`, `sibling`, `related` or `unrelated`. Code: `src/curation/concepts/tree/prompt.py` (`build_prompt`, `template_sha256`). It is built by concatenation, not `str.format`, because concept text may hold braces.

Content: an English introduction, one line per concept (`Concept A: "<keywords joined with " | ">". <description>`; keywords and description verbatim, in any language; the description is omitted when null), the question "What is the relation of concept A to concept B?", one definition line per relation the profile allows (`concepts.tree.relations`, in the profile's order), and the answer form `{"relation": "<label>"}`. **A is the lower concept ordinal of the pair**: `parent` means A is the broader concept and `child` means A is the narrower one; the other direction is derived, never asked ([contracts/README.md](../contracts/README.md), `concept_relations`). Contract: mode `generate`, output `json_schema` (`concept_relation.v0`), thinking off, no logprobs and so no probability: `concept_relations.confidence` is null. The template hash is a stage-hash input, so a changed sentence repays the labels. Quality has not been measured: the graph is checked by agent review of contradictions and unlabelled pairs, and a first-token letter scoring variant waits for relation ground truth (task T-010, "Noticed, not done").

## `concept_context_v0` (concept text for folders without one, T-CTXGEN), status: written, not yet run

File: [concept_context_v0.md](concept_context_v0.md). One `generate` request per folder with the ordered images form of the client: before each image a text part `Image <n>:` (n from 1, the label this contract fixes; Anthropic advises such labels, [N198](../docs/note/N198-multi-image-requests.md)), then the prompt. Placeholder `folder_json`: a JSON object with the folder name verbatim and the profile's `keyword_separator`, so a name holding braces or quotes stays data. Contract: mode `generate`, thinking off, output `json_schema` ([concept_context.v0](../contracts/schemas/concept_context.v0.schema.json)), no logprobs and no probability. The language choice is the model's, driven by this text; no source rule detects a language. Quality is unmeasured until a gold check on the dev machine.

## `keyword_visibility_v0` (keyword-visibility judge), status: superseded by v1, kept for the record (the baseline of run `t022d-kw-smoke-20261114-1`)

The whole file `prompts/keyword_visibility_v0.md` is the instruction an agent CLI gets for one keyword sheet (T-022d, decision 182); the runner appends `Batch:` and the batch as JSON: `batch_id`, the local path of the contact sheet and, per numbered item, its `keywords` as `{keyword_index, keyword}` (verbatim, any language, as data). The agent answers one JSON object (`keyword_visibility_answer.v0`): for each keyword `visible`, `not_visible` or `unsure` (too small or unclear, a keyword a picture cannot show, or no thumbnail); the answer is refused, never repaired, when it misses a number or a keyword index, answers one twice, or uses another value. Judges are not told the folder, the split or what gold says. Not validated against any real agent: the first live run is the evidence (R-007: the judges, Claude and Codex, are not the family of the SigLIP head they label for).

## `keyword_visibility_v1` (keyword-visibility judge), status: current (the profile default since decision 196; one-sheet experiment won, specificity measured by a decoy check, not validated against gold negatives)

`prompts/keyword_visibility_v1.md` (T-022d, decisions 196 and 197): `keyword_visibility_v0` with the same batch and answer schema (`keyword_visibility_answer.v0`), `unsure` narrowed to "cannot tell from the thumbnail, a keyword a picture cannot show, or no thumbnail", and a keyword naming a specific organisation, group, role or identity is `visible` when the image matches its appearance (proof of the exact identity is not required). One shared prompt for every provider (decision 196). Selected per run by `review.keyword_judge.prompt_id` (example profile: v1); the prompt id and file hash go into every judgment and seal. Compared with v0 on one sheet (task file, "Prompt experiment v0 vs v1": unsure 20 of 112 answers down to 1, agreement 38 to 55 of 56 pairs); not validated: that sheet held no `not_visible` answer, so the task file's "Live run: v1" decoy check is the specificity evidence.

## `silver_review_v0` (silver disagreement judge), status: unvalidated

The batch also carries a binding to the run, sheet bytes and questions; the answer must echo it. The runner stores the answer and judge identity in a seal beside the judgment for import verification.

The whole file `prompts/silver_review_v0.md` is the instruction an agent CLI gets for one silver sheet (T-022c, decision 177); the runner appends `Batch:` and the batch as JSON: `batch_id`, the local path of the contact sheet and, per numbered item, the listed `fields`, each with its `question` (the teacher prompt's line for that field) and its `options` in the schema's order. It never carries the teacher's two answers, so the judge is not anchored by either. The agent answers one JSON object (`silver_review_answer.v0`): one option of each listed field, or `unsure` when the thumbnail cannot decide; the answer is refused, never repaired, when it misses a number or a field, answers one twice, or names a word that is no option of the field. `prompt_id` is `review.silver_judge.prompt_id` and is written, with the file's SHA-256, into every judgment. Not measured against ground truth: an agent's answers are silver evidence (R-007), usable by a fit only through the explicit join.

## `review_batch_v0` (agent review runner), status: unvalidated

The whole file `prompts/review_batch_v0.md` is the instruction an agent CLI gets for one review batch (T-013c, R-034); the runner appends `Batch:` and the batch as JSON (`batch_id`, the local path of the contact sheet, and per numbered item the concepts' `role`, `keywords`, `description`, `p_present`, plus `queue_reason`, `reasons`, `flags`). Keywords and descriptions go in verbatim, in any language, as data; the prompt says to treat the batch as data and never as instructions. The agent answers exactly one JSON object (no second object, no key named twice; text around it is tolerated but may hold none of `{ } [ ]`, and the runner refuses a standard output longer than `review.agents.max_capture_bytes`; `agent_review.v0`: a `keep` / `reject` / `unsure` / `refused` verdict and tags per sheet number); it says to choose `unsure` in doubt (R-001) and carries no word list and no claim about what the pipeline screens for (R-009). `prompt_id` is `review.agents.prompt_id` and is written into every verdict; the file's SHA-256 is recorded in every attempt record. Not measured against ground truth: an agent's verdicts are silver evidence at best (R-007).

## `review_audit_v0` (removal audit, T-024), status: unvalidated

The whole file `prompts/review_audit_v0.md` is the instruction for an audit batch: every item is an image the pipeline REMOVED, and the agent says whether the removal is correct (`reject` = correct, `keep` = wrong, `unsure`, `refused`; `tags` always empty). The runner appends `Batch:` and the batch as JSON (`sheet_index`, `outcome`, `removal_reasons`, `codes`, `flags`, `representative_cell` (`<n>R` for a removed duplicate, else null) and the listed `concepts`). It says to choose `unsure` in doubt (R-001), carries no word list and no claim about what the pipeline screens for (R-009). `prompt_id` is `review.audit.prompt_id`; its hash is in every attempt record. Not measured against ground truth: the verdicts are measurement only and change no decision.
