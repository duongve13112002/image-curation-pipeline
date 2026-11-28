"""Rows a stage has committed, for the run summary: the sum of `num_rows` over the Parquet footers of the files its state
files list. Nothing is recorded by the stages for this (a state file holds keys, sizes and checksums, not rows), so the
count is read, never estimated; any read problem is reported as unavailable, never as 0 (R-031)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from curation import cancel

STATE_DIR = "registry/state"  # protocol-bound: `registry/state/<stage>/<shard>.json` (contracts/README.md)
PARQUET_SUFFIX = ".parquet"  # protocol-bound: the table format of every stage output (R-030)


@dataclass(frozen=True, slots=True)
class CommittedRows:
    rows: int
    files: int
    shards: int

    def text(self) -> str:
        return f"committed rows {self.rows} in {self.files} Parquet file(s) of {self.shards} shard(s)"


def reference_shards(store: Any, source_ids: Sequence[str]) -> frozenset[str]:
    """The shard ids of the sources' current reference shards (T-REFINFO B1-B3: S2 embeds them under the decode shard
    id, in the same stage as the image shards). A source without a reference index adds none."""
    from curation.decode.index import read_index
    from curation.decode.listing import INFO_REFERENCE_ENTRY, REFERENCE_ENTRY

    ids: set[str] = set()
    for source_id in source_ids:
        for place in (REFERENCE_ENTRY, INFO_REFERENCE_ENTRY):
            try:
                ids |= {e.shard_id for e in read_index(store, source_id, place)}
            # no such index (no info tree, or an older decode pass): nothing to count apart
            except LookupError:
                continue
    return frozenset(ids)


def committed_rows(
    store: Any, stages: Sequence[str], keep: Callable[[str], bool] | None = None
) -> CommittedRows:
    """Rows of every committed shard of `stages` (only the shard ids `keep` accepts, when given). Raises on any listing,
    state or footer problem: the caller words it."""
    states = []
    for stage in stages:
        base = f"{STATE_DIR}/{stage}"
        for page in store.backend.list_pages(base):
            for info in page.items:
                name = info.key[len(base) + 1 :]
                if "/" in name or not name.endswith(".json"):
                    continue  # a temporary of a sibling attempt or a foreign file: never a committed state
                state = store.read_state(stage, name[: -len(".json")])
                if state is not None and (keep is None or keep(state.shard)):
                    states.append(state)
    jobs = [(state, f.key) for state in states for f in state.files if f.key.endswith(PARQUET_SUFFIX)]

    def footer(job: tuple[Any, str]) -> int:
        with store.open_parquet(job[0], job[1]) as parquet:
            return int(parquet.metadata.num_rows)

    counts = store.map_reads(footer, jobs) if jobs else []
    return CommittedRows(sum(counts), len(jobs), len(states))


def describe(store: Any, stages: Sequence[str], reference_sources: Sequence[str] | None = None) -> str:
    """`committed rows N in F Parquet file(s) of S shard(s)`, or `committed rows unavailable (<reason>)`. With
    `reference_sources` (the S2 step), the reference shards of those sources are counted apart:
    `...; reference images: committed rows N in F Parquet file(s) of S shard(s)`."""
    try:
        if reference_sources is None:
            return committed_rows(store, stages).text()
        refs = reference_shards(store, reference_sources)
        images = committed_rows(store, stages, lambda shard: shard not in refs)
        apart = committed_rows(store, stages, lambda shard: shard in refs)
        return f"{images.text()}; reference images: {apart.text()}"
    # a summary line must never fail the run, nor turn a stopped run into a command error: the cooperative
    # `Cancelled` (a `KeyboardInterrupt`) of a storage read cut by the stop is caught too (T-GPUSTART t07); a genuine
    # interrupt still leaves
    except (Exception, cancel.Cancelled) as exc:  # noqa: BLE001
        return f"committed rows unavailable ({type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''})"
