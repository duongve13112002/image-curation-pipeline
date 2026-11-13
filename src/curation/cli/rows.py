"""Rows a stage has committed, for the run summary: the sum of `num_rows` over the Parquet footers of the files its state
files list. Nothing is recorded by the stages for this (a state file holds keys, sizes and checksums, not rows), so the
count is read, never estimated; any read problem is reported as unavailable, never as 0 (R-031)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

STATE_DIR = "registry/state"  # protocol-bound: `registry/state/<stage>/<shard>.json` (contracts/README.md)
PARQUET_SUFFIX = ".parquet"  # protocol-bound: the table format of every stage output (R-030)


@dataclass(frozen=True, slots=True)
class CommittedRows:
    rows: int
    files: int
    shards: int

    def text(self) -> str:
        return f"committed rows {self.rows} in {self.files} Parquet file(s) of {self.shards} shard(s)"


def committed_rows(store: Any, stages: Sequence[str]) -> CommittedRows:
    """Rows of every committed shard of `stages`. Raises on any listing, state or footer problem: the caller words it."""
    states = []
    for stage in stages:
        base = f"{STATE_DIR}/{stage}"
        for page in store.backend.list_pages(base):
            for info in page.items:
                name = info.key[len(base) + 1 :]
                if "/" in name or not name.endswith(".json"):
                    continue  # a temporary of a sibling attempt or a foreign file: never a committed state
                state = store.read_state(stage, name[: -len(".json")])
                if state is not None:
                    states.append(state)
    jobs = [(state, f.key) for state in states for f in state.files if f.key.endswith(PARQUET_SUFFIX)]

    def footer(job: tuple[Any, str]) -> int:
        with store.open_parquet(job[0], job[1]) as parquet:
            return int(parquet.metadata.num_rows)

    counts = store.map_reads(footer, jobs) if jobs else []
    return CommittedRows(sum(counts), len(jobs), len(states))


def describe(store: Any, stages: Sequence[str]) -> str:
    """`committed rows N in F Parquet file(s) of S shard(s)`, or `committed rows unavailable (<reason>)`."""
    try:
        return committed_rows(store, stages).text()
    except Exception as exc:  # noqa: BLE001  a summary line must never fail the run
        return f"committed rows unavailable ({type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''})"
