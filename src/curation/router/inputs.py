"""What S6 reads of the earlier stages (decision 92: committed state on the shared storage is the only input).

`RouterInputs` is the seam: the real reader (`StorageInputs`) follows the S3 chain of every folder-mode source, the
decode-pass index and the representative table of the stage `dedup_rep` (piece 1 of T-012: `clusters_rep`, one row per
occurrence, read only through its contract); a labelled in-memory provider may feed the stage from plain tables in a test.
Anything stale or missing is refused (R-031), a null `healthy` too: the folder-health values are fitted, not guessed."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Callable, Sequence
from typing import Any, Protocol

import pyarrow as pa

from curation.concepts import ConceptsSettings, ConceptsStale, open_chain
from curation.concepts.errors import ConceptsError
from curation.concepts.inputs import read_listed_table
from curation.concepts.reader import (
    read_concept_scores,
    read_concepts,
    read_folder_health,
    read_keyword_stats,
)
from curation.decode import read_current_rows
from curation.flags.errors import FlagsError
from curation.flags.tables import REP_FILE as REP_FILE  # re-exported by `curation.router`
from curation.flags.tables import REP_STAGE as REP_STAGE
from curation.flags.tables import rep_shard_id
from curation.storage import ShardState, Storage
from curation.storage.keys import shard_id_for

from .errors import RouterInputError, RouterPopulationError

# protocol-bound: the representative table of piece 1. The stage, the file and the shard name are the writer's own
# constants (`flags/tables.py`); the shard id is the one the writer commits under (`shard_id_for(stage, "all")`,
# `flags/run.py`), never the bare name: a state is found by its id.
REP_SHARD = rep_shard_id()

S = pa.string()
MEMBER = pa.struct([pa.field("source_id", S, nullable=False), pa.field("folder", S, nullable=False)])
REPS_SCHEMA = pa.schema(
    [
        pa.field("cluster_id", S, nullable=False),
        pa.field("content_id", S, nullable=False),  # the representative's content
        pa.field("source_id", S, nullable=False),  # the representative occurrence
        pa.field("relative_path", S, nullable=False),
        pa.field("folder", S, nullable=False),
        pa.field(
            "members", pa.list_(MEMBER), nullable=False
        ),  # (source, folder) of every occurrence of the cluster
    ]
)
FILES_SCHEMA = pa.schema(
    [
        pa.field("relative_path", S, nullable=False),
        pa.field("content_id", S),
        pa.field("folder", S, nullable=False),
    ]
)


class RouterInputs(Protocol):
    def digest(self) -> str:
        """Hash of the committed attempts every table below is read from (cheap: no table is read)."""
        ...

    def model_id(self) -> str:
        """The embedding model of the S3 scores (the calibrator must have been fitted on it)."""
        ...

    def representatives(self) -> pa.Table:
        """`REPS_SCHEMA`, one row per cluster, sorted by `cluster_id`."""
        ...

    def concepts(self, source_id: str) -> pa.Table:
        """S3 `concepts` of a folder-mode source (`concept_ordinal`, `folder`, `keywords`)."""
        ...

    def folder_health(self, source_id: str) -> pa.Table:
        """S3 `folder_health` (`concept_ordinal`, `healthy`)."""
        ...

    def n_keyword_texts(self, source_id: str) -> int:
        """The number of distinct keyword texts of the source (the range of `keyword_scores.rank`)."""
        ...

    def score_shards(self, source_id: str) -> list[str]:
        """The S3 score shards of the source in listing order."""
        ...

    def shard_files(self, source_id: str, shard: str) -> pa.Table:
        """`FILES_SCHEMA`: the occurrences of the shard (the representative is routed in the shard that holds it)."""
        ...

    def concept_scores(self, source_id: str, shard: str) -> pa.Table: ...

    def keyword_scores(self, source_id: str, shard: str) -> pa.Table: ...

    def reference_attempt(self, source_id: str, shard: str) -> str | None:
        """The attempt of the S3 `reference_scores` shard of an S2 shard, None when the source has no references."""
        ...

    def reference_scores(self, source_id: str, shard: str) -> pa.Table:
        """S3 `reference_scores` of the shard (read only when `reference_attempt` is not None)."""
        ...


def free_shard_id(source_id: str) -> str:
    return shard_id_for("route-free", source_id)


def route_shard_id(source_id: str, shard: str) -> str:
    return shard_id_for("route", source_id, shard)


def digest_parts(*parts: str) -> str:
    h = hashlib.sha256()
    for part in parts:
        raw = part.encode("utf-8", errors="surrogatepass")
        h.update(len(raw).to_bytes(8, "big"))
        h.update(raw)
    return "sha256:" + h.hexdigest()


class StorageInputs:
    """The real reader. `settings` is the S3 settings built from the same profile (the S3 chain is found again from them:
    a shard written under another stage hash or for other inputs raises `ConceptsStale`, never a mixed read)."""

    def __init__(
        self,
        store: Storage,
        settings: ConceptsSettings,
        rep_stage_hash: str | None,
        election: Callable[[], ShardState] | None = None,
    ) -> None:
        """`rep_stage_hash` is the stage hash S5 commits the representative table under for THIS profile (`rep_hash`,
        `flags/run.py`): the table is read only when its state carries that hash, since the table is data-root wide and
        another run's sources or S5 profile would otherwise be trusted after the digest check alone. `None` = unchecked,
        for the read-only fit collectors that route nothing. `election` (`gpu_pass.schedule.mode: lazy` only, T-030
        Part 3): returns the election state when the lazy chain is current through it, or raises; the table is then
        read only when the committed attempt is that one."""
        self.store, self.settings, self.rep_stage_hash = store, settings, rep_stage_hash
        self._election = election
        self._chains: dict[str, Any] = {}
        self._reps: pa.Table | None = None
        self._rep_pinned: ShardState | None = None
        # T-032: the probe scores (`curation.probe.reader.ProbeScores`) when `concepts.probe.enabled`; the caller sets
        # it (`cli/compose.py`, `attach_probe`), and S6 refuses an enabled probe without it
        self.probe: Any = None

    # ---- the S3 chain -----------------------------------------------------------------------------------
    def _chain(self, source_id: str) -> Any:
        if source_id not in self._chains:
            try:
                self._chains[source_id] = open_chain(self.store, self.settings, source_id)
            except (ConceptsStale, ConceptsError) as exc:
                raise RouterInputError(f"S3 is not current for source {source_id!r}: {exc}") from exc
        return self._chains[source_id]

    def _folder_sources(self) -> list[str]:
        return [s.id for s in self.settings.sources]

    def digest(self) -> str:
        parts = ["router.inputs.v1"]
        for sid in self._folder_sources():
            chain = self._chain(sid)
            parts += [sid, chain.concepts.attempt_id, chain.health.attempt_id]
            parts += [s.attempt_id for s in chain.scores]
        parts.append(self._rep_state().attempt_id)
        return digest_parts(*parts)

    def _rep_state(self) -> ShardState:
        """The representative state of this run. The first call reads the committed state, refuses it unless it was built
        for this profile and PINS it: the digest and the rows S6 routes then come from that one attempt. Every later call
        reads the committed state again and refuses (never trusts) one that is not the pinned attempt, so a state S5
        commits between the digest and the data read cannot be routed unchecked."""
        state = self.store.read_state(REP_STAGE, REP_SHARD)
        if state is None:
            raise RouterInputError(f"stage {REP_STAGE!r} (the representatives) has no committed shard")
        pinned = self._rep_pinned
        if pinned is not None and state.attempt_id == pinned.attempt_id:
            return pinned
        if self.rep_stage_hash is not None and state.stage_hash != self.rep_stage_hash:
            raise RouterPopulationError(self._population_message(state))
        if pinned is not None:
            raise RouterInputError(
                f"the representative table changed during this run (attempt {pinned.attempt_id} was read first, "
                f"{state.attempt_id} is committed now); run S6 again"
            )
        if self._election is not None:
            # lazy schedule: the election must be the one the chain finds current (early shards, S4, election)
            try:
                current = self._election()
            except FlagsError as exc:
                raise RouterInputError(str(exc)) from exc
            if current.attempt_id != state.attempt_id:
                raise RouterInputError(
                    f"the representative table changed while it was checked (attempt {current.attempt_id} is "
                    f"current, {state.attempt_id} was read); run S6 again"
                )
        self._rep_pinned = state
        return state

    def _population_message(self, state: ShardState) -> str:
        """Names the profile's sources and the table's (clusters per source) so the operator sees which side differs.
        The counts only explain; the refusal itself rests on the recorded stage hash."""
        table = read_listed_table(self.store, state, REP_FILE, ["occurrence_id", "cluster_id"])
        clusters: dict[str, set[str]] = defaultdict(set)
        for occ, cid in zip(table["occurrence_id"].to_pylist(), table["cluster_id"].to_pylist(), strict=True):
            clusters[occ["source_id"]].add(cid)
        found = ", ".join(f"{sid} ({len(c)} clusters)" for sid, c in sorted(clusters.items())) or "none"
        profile = sorted(
            self.settings.gpu.source_ids
        )  # every configured source (`settings.sources` is folder-mode only)
        same = sorted(clusters) == profile
        cause = (
            "the sources match, so the S5 representative order, library versions or code version differ"
            if same
            else "it was written for other sources"
        )
        return (
            f"the representative table (stage {REP_STAGE!r}) was not built for this profile: {cause}; "
            f"profile sources: {', '.join(profile)}; sources in the table: {found}. "
            "Run S5 again for this profile (`python -m curation score`, which resumes finished stages), then route again"
        )

    def model_id(self) -> str:
        ids: set[str] = set()
        for sid in self._folder_sources():
            table = read_concepts(self.store, self._chain(sid))
            ids.update(table["model_id"].to_pylist())
        if len(ids) != 1:
            raise RouterInputError(
                f"S3 scored with {len(ids)} embedding models ({sorted(ids)}); S6 needs exactly one"
            )
        return ids.pop()

    # ---- tables -----------------------------------------------------------------------------------------
    def concepts(self, source_id: str) -> pa.Table:
        return read_concepts(self.store, self._chain(source_id))

    def folder_health(self, source_id: str) -> pa.Table:
        return read_folder_health(self.store, self._chain(source_id))

    def n_keyword_texts(self, source_id: str) -> int:
        return int(read_keyword_stats(self.store, self._chain(source_id)).num_rows)

    def score_shards(self, source_id: str) -> list[str]:
        return [ref.job.shard_id for ref, _ in read_concept_scores(self.store, self._chain(source_id))]

    def shard_files(self, source_id: str, shard: str) -> pa.Table:
        chain = self._chain(source_id)
        ref = next(r for r in chain.ctx.refs if r.job.shard_id == shard)
        from curation.decode import STAGE as DECODE_STAGE

        state = self.store.read_state(DECODE_STAGE, ref.job.shard_id)
        if state is None or state.attempt_id != ref.job.decode_attempt_id:
            raise RouterInputError(f"decode shard {shard} is not the attempt S3 read")
        table = read_listed_table(
            self.store, state, "files.parquet", ["relative_path", "content_id", "folder"]
        )
        return table.cast(FILES_SCHEMA)

    def _score_state(self, source_id: str, shard: str) -> Any:
        chain = self._chain(source_id)
        for ref, state in zip(chain.ctx.refs, chain.scores, strict=True):
            if ref.job.shard_id == shard:
                return state
        raise RouterInputError(f"source {source_id!r} has no S3 score shard {shard!r}")

    def concept_scores(self, source_id: str, shard: str) -> pa.Table:
        from curation.concepts.tables import FILE_SCORES

        return read_listed_table(self.store, self._score_state(source_id, shard), FILE_SCORES)

    def keyword_scores(self, source_id: str, shard: str) -> pa.Table:
        from curation.concepts.tables import FILE_KEYWORD_SCORES

        return read_listed_table(self.store, self._score_state(source_id, shard), FILE_KEYWORD_SCORES)

    def _reference_state(self, source_id: str, shard: str) -> Any:
        """The `reference_scores` state of the S2 shard from `Chain.references` (the current plan only, T-REFINFO B4),
        or None when the source has no references."""
        chain = self._chain(source_id)
        if chain.references is None:
            return None
        for ref, state in zip(chain.ctx.refs, chain.references.scores, strict=True):
            if ref.job.shard_id == shard:
                return state
        raise RouterInputError(f"source {source_id!r} has no S3 reference_scores shard {shard!r}")

    def reference_attempt(self, source_id: str, shard: str) -> str | None:
        state = self._reference_state(source_id, shard)
        return None if state is None else str(state.attempt_id)

    def reference_scores(self, source_id: str, shard: str) -> pa.Table:
        from curation.concepts.tables import FILE_REF_SCORES

        state = self._reference_state(source_id, shard)
        if state is None:
            raise RouterInputError(f"source {source_id!r} has no references: reference_scores is not read")
        return read_listed_table(self.store, state, FILE_REF_SCORES)

    def reference_contents(self, source_id: str) -> frozenset[str]:
        """The content ids of every reference of the source's current `concept_references` (empty without one): the
        fit's leak guard (T-REFINFO B5)."""
        from curation.concepts.tables import FILE_REFERENCES

        chain = self._chain(source_id)
        if chain.references is None:
            return frozenset()
        table = read_listed_table(self.store, chain.references.references, FILE_REFERENCES, ["content_id"])
        return frozenset(c for c in table["content_id"].to_pylist() if c is not None)

    # ---- the representatives ---------------------------------------------------------------------------
    def representatives(self) -> pa.Table:
        if self._reps is not None:
            return self._reps
        state = self._rep_state()
        table = read_listed_table(self.store, state, REP_FILE)
        for col in ("occurrence_id", "content_id", "cluster_id", "is_rep", "rep_occurrence_id"):
            if col not in table.column_names:
                raise RouterInputError(f"{REP_FILE} lacks the column {col!r} of its contract")
        folders: dict[tuple[str, str], str] = {}
        for sid in {o["source_id"] for o in table["occurrence_id"].to_pylist()}:
            for row in read_current_rows(self.store, sid, "files"):
                folders[(sid, row["relative_path"])] = row["folder"]
        self._reps = reps_from_rows(table.to_pylist(), folders)
        return self._reps


def reps_from_rows(rows: Sequence[dict[str, Any]], folders: dict[tuple[str, str], str]) -> pa.Table:
    """The `REPS_SCHEMA` table of the occurrence rows of `clusters_rep` and the folder of every occurrence."""
    members: dict[str, set[tuple[str, str]]] = defaultdict(set)
    rep_row: dict[str, dict[str, Any]] = {}
    for r in rows:
        occ = r["occurrence_id"]
        key = (occ["source_id"], occ["relative_path"])
        if key not in folders:
            raise RouterInputError(f"occurrence {key!r} of clusters_rep has no `files` row (stale inputs)")
        members[r["cluster_id"]].add((occ["source_id"], folders[key]))
        if r["is_rep"]:
            if r["cluster_id"] in rep_row:
                raise RouterInputError(f"cluster {r['cluster_id']!r} has more than one representative")
            rep_row[r["cluster_id"]] = r
    missing = sorted(set(members) - set(rep_row))
    if missing:
        raise RouterInputError(f"cluster {missing[0]!r} has no representative row")
    out = []
    for cid in sorted(rep_row):
        r = rep_row[cid]
        occ = r["rep_occurrence_id"]
        key = (occ["source_id"], occ["relative_path"])
        if key not in folders:
            raise RouterInputError(f"representative {key!r} has no `files` row (stale inputs)")
        out.append(
            {
                "cluster_id": cid,
                "content_id": r["content_id"],
                "source_id": occ["source_id"],
                "relative_path": occ["relative_path"],
                "folder": folders[key],
                "members": [{"source_id": s, "folder": f} for s, f in sorted(members[cid])],
            }
        )
    return pa.Table.from_pylist(out, schema=REPS_SCHEMA)


def check_health(table: pa.Table, source_id: str) -> dict[int, bool]:
    """`concept_ordinal -> healthy`; a null `healthy` means the fitted health values are still sentinels or the folder
    has no scored row: S6 does not guess either (R-004)."""
    out: dict[int, bool] = {}
    for ordinal, healthy in zip(
        table["concept_ordinal"].to_pylist(), table["healthy"].to_pylist(), strict=True
    ):
        if healthy is None:
            raise RouterInputError(
                f"folder_health of source {source_id!r} concept {ordinal} has a null `healthy` "
                "(concepts.health values unfitted or no scored image): S6 refuses to guess it"
            )
        out[int(ordinal)] = bool(healthy)
    return out
