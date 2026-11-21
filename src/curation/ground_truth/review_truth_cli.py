"""`python -m curation.ground_truth review-truth --profile P --project-root R --run-id RID` (T-025, decisions 401, 402).

Reads the imported `agent_reviews` table under the data root (read only) and commits the evaluation-only table
`review_truth.v1` with its count report (`review_truth.py`). CPU only: no model, no network. Exit 0 on success (a re-run
with the same verdicts resumes), 2 on a refusal (a profile without `review.truth`, no imported verdicts)."""

from __future__ import annotations

import sys
from pathlib import Path

from curation.profile import ProfileError, load_profile, thaw
from curation.storage import Storage, StorageError, StorageSettings

from .errors import GroundTruthError
from .review_truth import ReviewTruthSettings, commit, read_agent_reviews


def run_review_truth_command(profile: Path, project_root: Path, run_id: str) -> int:
    root = project_root.resolve()
    try:
        config = load_profile(profile, project_root=root)
        settings = ReviewTruthSettings.from_values(thaw(config.values))
        store = Storage.open(StorageSettings.from_config(config), root, run_id)
    except (ProfileError, GroundTruthError, StorageError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        report = commit(store, read_agent_reviews(store), settings)
    except (GroundTruthError, StorageError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        store.close(run_id)
    c = report.counts
    print(
        f"review truth: {c.items} item(s), agreement {c.by_agreement}, labels {c.by_label}, digest {report.digest}"
        + (" (already committed)" if report.resumed else "")
    )
    print(report.report)
    return 0
