"""Child of the T-AF-24 spool test: plans 64 rows into the journal of <root> and dies abruptly after two batches.

Usage: spool_child.py <root>. Exits 23 from inside the Parquet writer (before the file is closed), like a killed
planner; prints nothing.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from apply_helpers import apply_settings

from curation.apply import CurrentExport, build_plan
from curation.export.manifest import manifest_schema


def main() -> None:
    root = Path(sys.argv[1])
    real = pq.ParquetWriter.write_batch
    written = [0]

    def dying(self: pq.ParquetWriter, batch: pa.RecordBatch, row_group_size: int | None = None) -> None:
        real(self, batch, row_group_size)
        written[0] += 1
        if written[0] == 2:
            os._exit(23)

    pq.ParquetWriter.write_batch = dying
    rows = [
        {"relative_path": f"d/{i}.jpg", "remove": False, "tags": [], "content_id": "x"} for i in range(64)
    ]
    table = pa.Table.from_pylist(rows, schema=manifest_schema(("content_id",)))
    current = CurrentExport(latest={"attempt_id": "a"}, manifests={"a": table}, manifest_sha256={"a": "h"})
    build_plan(apply_settings(root, **{"apply.chunk_ops": 4}), current)


if __name__ == "__main__":
    main()
