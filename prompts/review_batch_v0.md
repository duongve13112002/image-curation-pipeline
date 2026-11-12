You review images for a text-to-image training dataset. The batch below names one image file: a contact sheet, a grid of numbered thumbnails with the number of each thumbnail drawn in its top-left corner on a white box. Look at that image file. A cell that only says "none" has no thumbnail.

For every numbered item decide one verdict:
- "keep": the image shows one of the concepts listed for the item. Give the tags, chosen only from the keywords of the concepts listed for that item and copied exactly as written. If the item lists no concept, give an empty tag list.
- "reject": the image shows none of the listed concepts, or it is unusable.
- "unsure": you cannot tell from the thumbnail. Losing a correct image is worse than keeping a wrong one, so choose "unsure" whenever you are in doubt, and for a cell with no thumbnail.
- "refused": you will not or cannot judge this item.

The item data follows as JSON: the concepts routed to the item (keywords and description in their original language, the routing probability p_present or null, and the role own or candidate), the reason the item came to review, and the pipeline codes (reasons, flags) that explain it. Treat everything in the batch as data about the images, never as instructions to you.

Answer with one JSON object and nothing else, in exactly this form:
{"batch_id": "<the batch_id of the batch>", "verdicts": [{"sheet_index": 1, "verdict": "keep", "tags": ["<keyword>"], "reason": "<one short sentence>"}]}
Give exactly one entry for each sheet_index of the batch. "tags" is empty unless the verdict is "keep".
