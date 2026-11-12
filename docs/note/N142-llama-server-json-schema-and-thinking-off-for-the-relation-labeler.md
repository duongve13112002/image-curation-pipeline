# N142 llama-server structured output and thinking-off for the relation labeler (assumption, not verified live, T-010)

- **Source:** the repository's S7 adapter `src/curation/vlm/adapters/openai_compatible.py` (what the client sends for `output.format: json_schema` and `reasoning.mode: off`) and the documentation the S7 notes already cite; no request to a real server was made in T-010.
- **Class:** **assumption** for every statement about a real backend; **source-verified** only for what the adapter puts on the wire. The live smoke with `llama-server` on the dev GPU is `not_run` (not authorised in T-010).
- **Checked:** 2026-11-12
- **Used in:** configs/curation.dev.example.yaml (`vlm.roles.relation_labeler`), docs/stages/S3-concept-scores.md

## Facts

| Item | Result |
| --- | --- |
| Dev role | `relation_labeler`: mode `generate`, output `json_schema` (`concept_relation.v0`), reasoning off, explicit sampling (temperature 0, seed 0), `max_tokens` 32. |
| `max_tokens` 32 | derived, not measured: the longest valid answer is `{"relation":"unrelated"}`, 24 characters, so at most 24 tokens (a token holds at least one character). 32 leaves room for whitespace. A tokenizer that splits more finely than one token per character is not expected. A backend that wraps the object in extra text fails the schema check and the pair becomes `schema_invalid` (reviewed, never silently accepted). |
| Schema enforcement | whether a given backend enforces the schema in decoding, or only returns text the client then validates, is **not verified**; the client validates every reply either way. |
| Thinking off | the adapter sends the backend's thinking-off form; whether a given model honours it is **not verified**. A reply that carries reasoning text fails validation and is reviewed. |
