"""The representative of every duplicate cluster (R-005): one occurrence per cluster, chosen by
`dedup.representative_order`, so S6 to S8 decide on the representative and propagate.

Pure and total: the order is a tuple of the criteria the profile lists, in that order, and the last key is the
occurrence id (`source_id`, `relative_path`), so two runs on the same tables elect the same occurrence and no tie is
left to the iteration order. A member that is rejected (a `reject`-action flag of S5, or a technical fact S0/S1 stored:
`below_min_side`, `zero_variance`, a status other than `ok`) ranks after the members that are not, so a kept image is
preferred as the representative (the cluster is still decided as a whole by S8). S5 reads those facts; it never
derives them."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pyarrow as pa

from curation.source_mode import FOLDER, effective_mode, folder_of

from .filters import dense
from .inputs import Inputs
from .settings import FlagsSettings
from .tables import OCCURRENCE_TYPE, REP_SCHEMA

# protocol-bound: `files.status` of a file the decode pass could use
STATUS_OK = "ok"


@dataclass(frozen=True, slots=True)
class RepResult:
    table: pa.Table
    clusters: int
    occurrences: int
    rejected_representatives: int  # clusters whose elected representative itself ranks as rejected


def elect(settings: FlagsSettings, x: Inputs, flag_rejected: np.ndarray) -> RepResult:
    """`flag_rejected`: per node, True when S5 wrote a `reject`-action flag for it."""
    if x.clusters is None:
        raise ValueError("the clusters are needed to elect a representative")
    cluster_id = x.clusters.cluster_id
    node_rejected = flag_rejected | x.below_min_side | x.zero_variance
    iqa = dense(x.scores["iqa"], len(x.content_ids)) if "iqa" in x.scores else None
    modes = settings.source_modes

    def key(i: int) -> tuple[object, ...]:
        node = int(x.occ_node[i])
        parts: list[object] = []
        for criterion in settings.representative_order:
            if criterion == "folder_mode_first":
                # decision 307: a file directly in a folder-mode source root is free-style, so it ranks as one
                mode = effective_mode(modes[x.occ_source[i]], folder_of(x.occ_path[i]))
                parts.append(0 if mode == FOLDER else 1)
            elif criterion == "not_rejected":
                parts.append(1 if node_rejected[node] or x.occ_status[i] != STATUS_OK else 0)
            elif criterion == "resolution":  # larger first; an unknown size ranks last
                w, h = int(x.width[node]), int(x.height[node])
                parts.append(-(w * h) if w > 0 and h > 0 else 0)
            elif criterion == "iqa":  # higher first; no score ranks last
                v = float(iqa[node]) if iqa is not None else math.nan
                parts.append(-v if math.isfinite(v) else math.inf)
            else:  # file_bytes: larger first
                size = int(x.size_bytes[node])
                parts.append(-size if size >= 0 else 0)
        return (*parts, x.occ_source[i], x.occ_path[i])

    best: dict[str, tuple[tuple[object, ...], int]] = {}
    for i in range(len(x.occ_node)):
        cid = cluster_id[int(x.occ_node[i])]
        k = key(i)
        if cid not in best or k < best[cid][0]:
            best[cid] = (k, i)
    order = sorted(range(len(x.occ_node)), key=lambda i: (x.occ_source[i], x.occ_path[i]))
    rep_of = {cid: i for cid, (_, i) in best.items()}

    def occ(i: int) -> dict[str, str]:
        return {"source_id": x.occ_source[i], "relative_path": x.occ_path[i]}

    cluster_col = [cluster_id[int(x.occ_node[i])] for i in order]
    table = pa.table(
        {
            "occurrence_id": pa.array([occ(i) for i in order], type=OCCURRENCE_TYPE),
            "content_id": pa.array([x.content_ids[int(x.occ_node[i])] for i in order], type=pa.string()),
            "cluster_id": pa.array(cluster_col, type=pa.string()),
            "is_rep": pa.array(
                [rep_of[c] == i for c, i in zip(cluster_col, order, strict=True)], type=pa.bool_()
            ),
            "rep_occurrence_id": pa.array([occ(rep_of[c]) for c in cluster_col], type=OCCURRENCE_TYPE),
        },
        schema=REP_SCHEMA,
    )
    rejected_reps = sum(
        1 for _, i in best.values() if node_rejected[int(x.occ_node[i])] or x.occ_status[i] != STATUS_OK
    )
    return RepResult(table, len(best), len(order), rejected_reps)
