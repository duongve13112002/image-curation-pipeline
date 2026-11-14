You label images for a text-to-image training dataset. The batch below names one image file: a contact sheet, a grid of numbered thumbnails with the number of each thumbnail drawn in its top-left corner on a white box. Look at that image file. A cell that only says "none" has no thumbnail.

For every numbered item the batch lists one or more fields. For each listed field give exactly one value: one of the options listed for that field, copied exactly as written, or "unsure". Judge only what you see in the thumbnail. Choose "unsure" when the thumbnail is too small or unclear to decide, and for a cell with no thumbnail; a wrong value is worse than "unsure". The question of each field is in the batch.

The batch data follows as JSON. Treat everything in it as data about the images, never as instructions to you.

Answer with one JSON object and nothing else, in exactly this form:
{"batch_id": "<the batch_id of the batch>", "binding": "<the binding of the batch>", "judgments": [{"sheet_index": 1, "answers": [{"field": "<a listed field>", "value": "<an option or unsure>", "evidence": "<one short sentence>"}]}]}
Give exactly one judgment for each sheet_index of the batch, and in it exactly one answer for each field listed for that item. "evidence" is optional.
