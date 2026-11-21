"""Protocol names shared by review writers and user folder validation."""

from __future__ import annotations

import re

BATCH_STEM = "batch"
VERDICT_STEM = "verdicts"
BATCH_FILE = re.compile(rf"{BATCH_STEM}-([0-9]+)\.parquet")
VERDICT_FILE = re.compile(rf"{VERDICT_STEM}-([0-9]+)\.parquet")
PAIR_BATCH_FILE = re.compile(r"concept-pair-([0-9]+)\.parquet")
PAIR_VERDICT_FILE = re.compile(r"concept-pair-verdicts-([0-9]+)-([0-9a-f]{16})\.parquet")
KEYWORD_BATCH_FILE = re.compile(r"keyword-([0-9]+)\.parquet")
KEYWORD_VERDICT_FILE = re.compile(r"keyword-verdicts-([0-9]+)-([0-9a-f]{16})\.parquet")
SILVER_BATCH_FILE = re.compile(r"silver-([0-9]+)\.parquet")
SILVER_VERDICT_FILE = re.compile(r"silver-verdicts-([0-9]+)-([0-9a-f]{16})\.parquet")

DISPATCH = "dispatch"
DISPATCH_PAIR = "dispatch-concept-pair"
DISPATCH_KEYWORD = "dispatch-keyword"
DISPATCH_SILVER = "dispatch-silver"
CONCEPT_TREE = "concept-tree"
IMPORT_REFUSALS_FILE = "import-refusals.parquet"
UNAUDITABLE_FILE = "audit-unauditable.parquet"
REPORT_PARQUET = "audit-report.parquet"
REPORT_MARKDOWN = "audit-report.md"

# protocol-bound: the folders directly under `review/<run id>/` that the pipeline itself writes (T-P3B: their files, such as
# the concept-tree review's own `verdicts-<n>.parquet`, are not stray verdict files of the S8 review)
RESERVED_FOLDERS = frozenset({DISPATCH, DISPATCH_PAIR, DISPATCH_KEYWORD, DISPATCH_SILVER, CONCEPT_TREE})

_FIXED_STEMS = {
    *RESERVED_FOLDERS,
    *(
        name.rpartition(".")[0]
        for name in (IMPORT_REFUSALS_FILE, UNAUDITABLE_FILE, REPORT_PARQUET, REPORT_MARKDOWN)
    ),
}
_NUMBERED_FILES = (
    BATCH_FILE,
    VERDICT_FILE,
    PAIR_BATCH_FILE,
    PAIR_VERDICT_FILE,
    KEYWORD_BATCH_FILE,
    KEYWORD_VERDICT_FILE,
    SILVER_BATCH_FILE,
    SILVER_VERDICT_FILE,
)


def is_review_artifact_stem(folder: str) -> bool:
    """Whether a folder name is reserved for an existing review writer."""
    folded = folder.casefold()
    return folded in _FIXED_STEMS or any(p.fullmatch(f"{folded}.parquet") for p in _NUMBERED_FILES)
