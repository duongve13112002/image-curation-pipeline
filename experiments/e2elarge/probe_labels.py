"""T-032 labels for the probe fit (`python -m curation.fit.probe --labels`), built from the e2elarge label table.

Only the calibration side is read (decision 461 Q4: fit on `data/e2elarge-cal`; the held-out root only scores). Only
folder-mode rows with a known answer are kept: `folder_correct` (the folder's concept is visible: label true) or
`off_topic` (it is not: label false). Every other row (a defect, an unknown or partial gold label) has no probe label
and is left out. The split is the corpus's own `fit_split` (`dev` or `test`, grouped by `split_group`). The labels
come from the corpus construction and the user's gold (R-007), never from a model.

    python -m experiments.e2elarge.probe_labels --label-table data/e2elarge/label_table.parquet --out <file>
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .split import CALIBRATION, DEV, TEST

OUT_SCHEMA = pa.schema(  # protocol-bound: the labels contract of `curation.fit.probe.read_labels`
    [
        pa.field("source_id", pa.string(), nullable=False),
        pa.field("relative_path", pa.string(), nullable=False),
        pa.field("label", pa.bool_(), nullable=False),
        pa.field("split", pa.string(), nullable=False),
    ]
)
READ = (
    "source_id",
    "source_mode",
    "relative_path_in_source",
    "split",
    "fit_split",
    "folder_correct",
    "off_topic",
)
FOLDER_MODE = "folder"  # protocol-bound: `input.sources[].mode`


def probe_rows(table: pa.Table) -> tuple[list[dict[str, object]], Counter[str]]:
    """The labels rows (pure) and the count of every row left out, by reason."""
    out: list[dict[str, object]] = []
    skipped: Counter[str] = Counter()
    for r in table.select(list(READ)).to_pylist():
        if r["split"] != CALIBRATION:
            skipped["held_out"] += 1
        elif r["source_mode"] != FOLDER_MODE:
            skipped["free_style"] += 1
        elif r["fit_split"] not in (DEV, TEST):
            skipped["no_fit_split"] += 1
        elif r["folder_correct"] == r["off_topic"]:
            skipped["no_folder_answer"] += 1  # neither (defect, unknown) or both (never in a valid table)
        else:
            out.append(
                {
                    "source_id": r["source_id"],
                    "relative_path": r["relative_path_in_source"],
                    "label": bool(r["folder_correct"]),
                    "split": r["fit_split"],
                }
            )
    keys = [(r["source_id"], r["relative_path"]) for r in out]
    if len(keys) != len(set(keys)):
        raise SystemExit(
            "the label table holds one (source_id, relative_path) twice: it is not one corpus build"
        )
    return out, skipped


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m experiments.e2elarge.probe_labels", description=__doc__.split("\n\n")[0]
    )
    ap.add_argument("--label-table", required=True, type=Path)
    ap.add_argument(
        "--out", required=True, type=Path, help="the labels Parquet to write (inside the project)"
    )
    args = ap.parse_args(argv)
    root = Path.cwd().resolve()
    out = args.out.resolve()
    if not out.is_relative_to(root):
        raise SystemExit(f"--out {args.out} resolves outside the project root {root}")
    rows, skipped = probe_rows(pq.read_table(args.label_table))
    out.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=OUT_SCHEMA), out)
    counts = Counter((r["split"], r["label"]) for r in rows)
    print(
        {
            "rows": len(rows),
            "by_split_label": {f"{s}/{lab}": n for (s, lab), n in sorted(counts.items())},
            "skipped": dict(skipped),
        }
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
