# Prompt contracts

Runtime prompts used by the pipeline. They are English (AGENTS.md section 1) and versioned by `prompt_id`; a changed prompt is a new id and invalidates calibration. Rules for changing them: [tasks/VLM_VERIFIER_RULES.md](../docs/rules/VLM_VERIFIER_RULES.md).

## `concept_visibility_abcd_v0` (S7), status: unvalidated

Placeholders: `name` and `description` are the concept's text verbatim (any language; an empty description drops that sentence); `sibling_names` come from the concept tree and the line is dropped when there are none. No translation. A PM proposal built on the VQAScore idea ([N019](../docs/note/N019-vqascore.md)); the four-option form has no external evidence and is tested in experiment A3 against a Yes/No question. Image first, then:

```text
Concept: "{name}". {description}
Do not confuse with: {sibling_names}.
Which option best describes this concept in the image?
A) Not present
B) Present but too small or unclear for a person to recognize
C) Clearly visible but not the main subject
D) Clearly visible and the main subject
Answer with one letter.
```

Contract: thinking off; one generated token; read logprobs of A, B, C, D; normalise over the four letters and also record the probability mass outside them; `P_present = p_C + p_D`, prominence `p_D`; a second pass with the option order swapped on a sample to measure position bias. Variants to test: with or without the concept description (text file or CSV), with or without the sibling line, four options versus Yes/No.

## `concept_relation_v0` (S3 concept tree), status: not written

Text-only prompt that labels a concept pair as `same`, `parent`, `child`, `sibling`, `related` or `unrelated`. Write it with T-010 and review the resulting graph with a person.
