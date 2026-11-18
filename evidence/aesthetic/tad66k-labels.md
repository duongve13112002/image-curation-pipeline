# TAD66K label split inspection

PM decision pending user review. The PM supplied `labels.zip`, with SHA-256 verified against N189, and extracted it under `.tmp/T-AESTHETIC/labels/labels/`. The merged CSVs have 52,248 train rows and 14,079 test rows. Inspecting the theme-level files found 52,726 train rows, including 478 identities assigned to merged test, and 13,601 test rows. For identities present in the corresponding merged split, their scores matched. The 478 misplaced theme rows occur in merged test.

The experiment uses merged CSVs as the authoritative split and reads both theme directories only to attach themes; all 478 remain held out. Candidate 1 reserves its tune subset from merged train using its explicitly recorded seed and count. The real-label regression test is `experiments/aesthetic/test_datasets.py::test_real_tad66k_labels_when_present`.
