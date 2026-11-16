# N187: PASCAL VOC devkit layout and label codes (the importer's input)

Task T-CANDEXT. **Not re-read by the build agent** (no network call was allowed in the build): the claims below are the Step 0 planner's reading of 2026-11-16 (`tasks/active/T-CANDEXT.md`, "Answers with citations") and must be re-read at the primary source before the live run. The importer does not depend on them for correctness: it reads the layout from profile values and refuses any label outside the closed set, so a wrong claim fails loudly (tests: `tests/ground_truth/test_voc_import.py`).

| Claim | Class | Source |
| --- | --- | --- |
| Main-task labels per image and class are `1` (at least one object of the class), `-1` (no object of the class), `0` (only difficult objects) (devkit section 10.1.2) | documented (planner reading, not re-verified) | PASCAL VOC devkit documentation, the VOC2012 challenge page https://www.robots.ox.ac.uk/~vgg/projects/pascal/VOC/voc2012/ links it; the exact document URL is unverified |
| The devkit does not promise that every object of every class is annotated for the Main task ("objects of the twenty classes are annotated", section 2.5), so `-1` means "not labelled present"; a missed positive counts as absent and makes the measured precision conservative | documented (planner reading) + assumption (what the sentence implies) | same |
| Layout used by the importer: `JPEGImages/<id>.jpg`, `Annotations/<id>.xml` (`object` with `name`, `difficult`), `ImageSets/Main/<set>.txt` and `ImageSets/Main/<class>_<set>.txt` (lines `<id> <label>`) | documented (planner reading); the directory names are profile values, not constants | same |
| trainval size: devkit Table 1 says 11,540 images, the challenge page 11,530 | documented, the two disagree; the run counts the extracted set | same |
| `VOCtrainval_11-May-2012.tar`, "2GB tar file"; no checksum is published on the challenge page or in the devkit document | documented (planner reading); the absolute download URL is unverified; the run records its own SHA-256 and size (class: experiment) | same |
