# aesthetic_abcd_anchored_v1

Versioned prompt of the `aesthetic_score` VLM source (`aesthetic.source: vlm`, T-AESSCORE, decision 379). The text is the
prompt `v3` of the part 2 experiment (evidence `evidence/aesthetic/aesscore-vlm-v3.json`): four ordered levels, each with a
short anchor. A changed word is a new prompt id and invalidates the fitted letter scores, because they are bound to the
digest of the two texts below. The loader reads only the first fenced block under each heading; the text of a block is
exactly what is sent (no trailing newline). The first-token form asks for one letter; the structured form is used by a
backend that returns no token logprobs and asks for the best level and a confidence for each letter.

## id

```
aesthetic_abcd_anchored_v1
```

## letters

```
A B C D
```

## first_token

```
Rate the overall aesthetic quality of the image as an average human viewer would, considering composition, lighting, colour, sharpness and subject appeal. A = poor: obvious faults, or a dull or cluttered snapshot. B = fair: an ordinary snapshot with no clear strength. C = good: pleasing composition and light. D = excellent: a striking, professional-quality image. Answer with one letter.
```

## structured

```
Rate the overall aesthetic quality of the image as an average human viewer would, considering composition, lighting, colour, sharpness and subject appeal. A = poor: obvious faults, or a dull or cluttered snapshot. B = fair: an ordinary snapshot with no clear strength. C = good: pleasing composition and light. D = excellent: a striking, professional-quality image. Return the best level in `choice` and, for each of A, B, C and D, a confidence from 0 to 1 that it is the right level.
```
