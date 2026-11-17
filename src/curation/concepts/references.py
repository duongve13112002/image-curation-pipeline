"""Reference images of the concepts (T-REFINFO B3; decisions 273-276; R-011, R-013, R-001, R-005, R-031, R-032).

One plan serves S2 and S3: per concept, the reference folder of the winning origin (the info tree's whole folder, else
the dataset's; never a merge), its decodable stills in natural order. S2 embeds the first `max_images` of them
(`order: natural`) or all of them (`order: diverse`, the selection needs every embedding); S3 selects, then measures
each reference against the others without any typed threshold:

- `natural`: the first `k` embedded references in natural order;
- `diverse`: greedy k-center over cosine distance, started at the first natural reference; a tie goes to the lowest
  natural rank, so the result depends only on the references and their vectors, never on the order they were read;
- leave-one-out cosine of each reference to the centroid of the concept's other selected references, by content (every
  copy of the same content is left out, so a duplicate is never its own evidence), and its robust z
  ((x - median) / (mad_scale x MAD) over the concept's selected references); null below 2 selected references or when
  the MAD is 0;
- `nearest_other_ordinal`: the other concept whose reference centroid (without this content) is nearest; `misplaced`:
  that centroid is nearer than the concept's own leave-one-out centroid (a comparison, no threshold);
- `far`: only with a fitted `concepts.references.outlier_z` (`loo_z < -outlier_z`); null while it is the sentinel.

Nothing is dropped: every decodable reference keeps its row, selected or not."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from curation.decode.index import read_current_rows
from curation.decode.listing import (
    INFO_REFERENCE_ENTRY,
    ORIGIN_DATASET,
    ORIGIN_INFO_TREE,
    REFERENCE_ENTRY,
)
from curation.storage import Storage

from .discover import (
    ConceptReferences,
    FolderRules,
    ReferenceFile,
    SourceInput,
    attach_references,
    info_text_folders,
    match_info,
)
from .errors import ConceptsInputError
from .kernels import NumpyBackend

NON_IMAGE = (
    "non_image"  # protocol-bound: `files.status` of a file no decoder identified (contracts/README.md)
)
EPS = 1e-12  # safety-bound: a centroid shorter than this has no direction (all its vectors cancel)


def tie_band(dim: int) -> float:
    """safety-bound: twice the worst-case error of a float32 dot product of two unit vectors of `dim` terms against
    the rescored float32 value ((dim + 3) u with u = eps / 2: Higham's gamma_dim, the float32 casts of both vectors and
    the rounding of the rescored value), rounded up to (dim + 4) eps. Any row whose rescored score ties or beats the
    k-th lies inside this band of the k-th blocked score, whatever the block size, engine or device."""
    return (dim + 4) * float(np.finfo(np.float32).eps)


# ---- the plan shared by S2 and S3 ---------------------------------------------------------------------------------
def reference_rows(store: Storage, rules: FolderRules, source: SourceInput) -> tuple[ReferenceFile, ...]:
    """The files of the source's reference shards (origin `dataset`) and, with an info tree, of its info-tree reference
    shards (origin `info_tree`); empty when the reference folder is disabled. A missing or unfinished index is a refusal:
    run the decode pass (it writes each index even when it lists nothing)."""
    if not rules.folder_mode.reference.enabled:
        return ()
    places = [(REFERENCE_ENTRY, ORIGIN_DATASET)]
    if source.info_root is not None:
        places.append((INFO_REFERENCE_ENTRY, ORIGIN_INFO_TREE))
    out: list[ReferenceFile] = []
    for place, origin in places:
        try:
            rows = list(read_current_rows(store, source.id, "files", place))
        except LookupError as exc:  # IndexStale is a LookupError
            raise ConceptsInputError(f"source {source.id!r}: {exc}; run the decode pass first") from exc
        out += [
            ReferenceFile(r["relative_path"], r["folder"], r["status"], r["content_id"], origin) for r in rows
        ]
    return tuple(out)


def reference_plan(store: Storage, rules: FolderRules, source: SourceInput) -> tuple[ConceptReferences, ...]:
    """The references of every concept of a folder-mode source, from what S0 committed (the image shards' folders, both
    reference indexes) and the info tree's listing: the same inputs and the same functions as S3's `discover`, so S2
    plans exactly the references S3 uses (a difference moves the S2 input digest and S3 refuses)."""
    refs = reference_rows(store, rules, source)
    if not refs:
        return ()
    try:
        folders = {r["folder"] for r in read_current_rows(store, source.id) if r["status"] != NON_IMAGE}
    except LookupError as exc:
        raise ConceptsInputError(f"source {source.id!r}: {exc}; run the decode pass first") from exc
    ordered = sorted(folders, key=lambda f: f.encode("utf-8", errors="surrogatepass"))
    match = None
    if source.info_root is not None:
        view = store.input_view(source.info_root, what=f"input.sources[{source.id}].info_root")
        info_folders = info_text_folders(view, rules.folder_mode)
        info_folders |= {r.folder.rpartition("/")[0] for r in refs if r.origin == ORIGIN_INFO_TREE}
        match = match_info(rules, ordered, info_folders)
    plan, _ = attach_references(rules, folders, refs, match)
    return plan


def embedding_wanted(rules: FolderRules, plan: Sequence[ConceptReferences]) -> dict[str, set[str]]:
    """origin -> relative paths S2 must embed: the first `used` per concept (`natural`) or every usable one
    (`diverse`)."""
    diverse = rules.folder_mode.reference.order == "diverse"
    out: dict[str, set[str]] = defaultdict(set)
    for c in plan:
        for f in c.images if diverse else c.images[: c.used]:
            out[c.origin].add(f.relative_path)
    return dict(out)


# ---- selection ------------------------------------------------------------------------------------------------------
def unit_rows(vectors: np.ndarray) -> np.ndarray:
    v = np.asarray(vectors, dtype=np.float64)
    norms = np.linalg.norm(v, axis=1, keepdims=True)
    return v / np.where(norms > EPS, norms, 1.0)


def select_natural(n: int, k: int | None) -> list[int]:
    """Indexes `0 .. min(k, n) - 1` (natural order); k None: all."""
    return list(range(n if k is None else min(k, n)))


def select_diverse(units: np.ndarray, k: int | None) -> list[int]:
    """Greedy k-center over cosine distance of unit rows given in natural order: the first row, then repeatedly the row
    farthest from everything selected (ties: the lowest index, i.e. natural rank). Returns indexes in selection order."""
    n = int(units.shape[0])
    want = n if k is None else min(k, n)
    if want <= 0:
        return []
    chosen = [0]
    far = 1.0 - units @ units[0]
    far[0] = -np.inf
    while len(chosen) < want:
        i = int(np.argmax(far))  # numpy returns the first maximum: the lowest natural rank wins a tie
        chosen.append(i)
        far = np.minimum(far, 1.0 - units @ units[i])
        far[chosen] = -np.inf
    return chosen


# ---- statistics -----------------------------------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class ReferenceRow:
    concept_ordinal: int
    content_id: str
    relative_path: str
    origin: str
    natural_rank: int  # 1-based among the concept's decodable references
    selected: bool
    selection_rank: int | None  # 1-based order of selection; None when not selected
    loo_cos: float | None
    loo_z: float | None
    nearest_other_ordinal: int | None
    misplaced: bool | None
    far: bool | None


@dataclass(frozen=True, slots=True)
class ReferenceResult:
    rows: tuple[ReferenceRow, ...]
    centroid_ordinals: tuple[int, ...]  # concepts with at least one selected reference, ascending
    centroid_counts: tuple[int, ...]
    centroid_sums: np.ndarray  # (len(centroid_ordinals), dim) float64 sums of the selected unit vectors
    missing_embeddings: int  # references S2 was asked for that have no vector (unreadable thumbnail)


def _robust_z(values: Sequence[float], mad_scale: float) -> tuple[float, float] | None:
    if len(values) < 2:
        return None
    arr = np.asarray(values, dtype=np.float64)
    med = float(np.median(arr))
    mad = float(np.median(np.abs(arr - med)))
    if mad <= 0.0:
        return None
    return med, mad_scale * mad


def unit_map(vectors: Mapping[str, np.ndarray]) -> dict[str, np.ndarray]:
    """content id -> float64 unit vector; a vector shorter than EPS has no direction and is left out."""
    unit: dict[str, np.ndarray] = {}
    for cid, v in vectors.items():
        u = np.asarray(v, dtype=np.float64)
        norm = float(np.linalg.norm(u))
        if norm > EPS:
            unit[cid] = u / norm
    return unit


@dataclass(frozen=True)
class CentroidSet:
    """The centroids of the selected references and who holds which content: all a `reference_nearest` task needs
    besides its own rows (B4 fix round 1b). `members`: content id -> {concept ordinal: selected copies}."""

    ords: tuple[int, ...]
    sums: np.ndarray  # (C, d) float64 sums of the selected unit vectors
    counts: tuple[int, ...]
    members: Mapping[str, Mapping[int, int]]

    @property
    def pos(self) -> dict[int, int]:
        return {o: p for p, o in enumerate(self.ords)}

    def units(self) -> np.ndarray:
        norms = np.linalg.norm(self.sums, axis=1) if self.ords else np.zeros(0)
        return self.sums / np.where(norms > EPS, norms, 1.0)[:, None] if self.ords else self.sums

    def leave_out(self, cid: str, ordinal: int, v: np.ndarray) -> float | None:
        """Cosine of `v` to the centroid of `ordinal` without content `cid` (None: nothing left or no direction)."""
        p = self.pos.get(ordinal)
        if p is None:
            return None
        k = self.members.get(cid, {}).get(ordinal, 0)
        if self.counts[p] - k <= 0:
            return None
        rest = self.sums[p] - k * v
        n = float(np.linalg.norm(rest))
        return None if n <= EPS else float(v @ rest / n)


def nearest_others(
    cset: CentroidSet,
    rows: Sequence[tuple[int, str]],
    unit: Mapping[str, np.ndarray],
    backend: Any,
    prepared: Any,
    block: int | None = None,
) -> dict[tuple[int, str], tuple[int, float] | None]:
    """(concept ordinal, content id) -> (nearest other centroid, its cosine) or None. The backend (the worker's device)
    computes every row against every centroid, `block` contents at a time (`concepts.run.score_block`, the memory bound
    of the exact products; None: all at once); only the centroids within `tie_band` of the row's best are rescored on
    the host as per-pair float64 row sums, and a centroid that holds the content is measured without it (exact), so the
    answer never depends on the device, the worker count, the block size or how rows are grouped. Ties go to the lowest
    ordinal."""
    out: dict[tuple[int, str], tuple[int, float] | None] = {}
    if not rows:
        return out
    if not cset.ords:
        return {r: None for r in rows}
    cids = sorted({c for _, c in rows})
    rows_of: dict[str, list[int]] = {}
    for o, cid in rows:
        rows_of.setdefault(cid, []).append(o)
    step = len(cids) if block is None else max(1, int(block))
    units = cset.units()
    for start in range(0, len(cids), step):
        chunk = cids[start : start + step]
        products = backend.unit_cosines(np.stack([unit[c] for c in chunk]), prepared)  # (b, C) float32
        for j, cid in enumerate(chunk):
            for o in rows_of[cid]:
                out[(o, cid)] = _nearest_row(cset, units, o, cid, unit[cid], products[j])
    return {r: out[r] for r in rows}


def _nearest_row(
    cset: CentroidSet, units: np.ndarray, o: int, cid: str, v: np.ndarray, products: np.ndarray
) -> tuple[int, float] | None:
    """One row of `nearest_others`: device candidates within the band, exact host rescoring, lowest ordinal on ties."""
    pos = cset.pos
    line = products.astype(np.float64)
    held = [pos[m] for m in cset.members.get(cid, {}) if m in pos]
    line[held] = -np.inf  # measured exactly below, without this content
    if o in pos:
        line[pos[o]] = -np.inf
    scored: dict[int, float] = {}
    if np.isfinite(line).any():
        cands = np.flatnonzero(line >= float(line.max()) - tie_band(v.shape[0]))
        exact = (units[cands] * v).sum(axis=1)
        scored.update(zip(cands.tolist(), exact.tolist(), strict=True))
    for m in cset.members.get(cid, {}):
        if m != o and m in pos:
            adjusted = cset.leave_out(cid, m, v)
            if adjusted is not None:
                scored[pos[m]] = adjusted
    if not scored:
        return None
    p = min(scored, key=lambda q: (-scored[q], q))  # the largest; a tie goes to the lowest ordinal
    return (cset.ords[p], float(scored[p]))


@dataclass(frozen=True)
class Selection:
    """The parent's part of `concept_references` (greedy selection is sequential per concept)."""

    unit: dict[str, np.ndarray]
    rank_of: dict[tuple[int, int], int]  # (concept ordinal, natural index) -> selection rank
    centroids: CentroidSet
    missing: int  # references S2 was asked for that have no vector (unreadable thumbnail)

    def rows(self, plan: Sequence[tuple[int, ConceptReferences]]) -> list[tuple[int, str]]:
        """Every embedded reference row (concept ordinal, content id), deduplicated, in plan order."""
        seen: dict[tuple[int, str], None] = {}
        for o, refs in plan:
            for f in refs.images:
                if f.content_id in self.unit:
                    seen.setdefault((o, str(f.content_id)), None)
        return list(seen)


def compute_references(
    plan: Sequence[tuple[int, ConceptReferences]],
    vectors: Mapping[str, np.ndarray],
    *,
    order: str,
    mad_scale: float,
    outlier_z: float | None,
    dim: int,
    nearest: Mapping[tuple[int, str], tuple[int, float] | None] | None = None,
) -> ReferenceResult:
    """Select and measure the references of one source. `plan`: (concept ordinal, references) in ordinal order;
    `vectors`: content id -> S2 main embedding (any norm); `nearest`: the committed `reference_nearest` answers (the
    stage), else computed here on the host (pure use and tests). Pure: the same inputs give the same rows."""
    sel = select_references(plan, vectors, order=order, dim=dim)
    if nearest is None:
        host = NumpyBackend()
        cset = sel.centroids
        nearest = nearest_others(cset, sel.rows(plan), sel.unit, host, host.prepare_units(cset.units()))
    return assemble_references(plan, sel, nearest, mad_scale=mad_scale, outlier_z=outlier_z)


def select_references(
    plan: Sequence[tuple[int, ConceptReferences]], vectors: Mapping[str, np.ndarray], *, order: str, dim: int
) -> Selection:
    """`natural` or `diverse` selection per concept and the centroids (parent: sequential per concept)."""
    unit = unit_map(vectors)
    rank_of: dict[tuple[int, int], int] = {}  # (concept ordinal, natural index) -> selection rank
    sums: dict[int, np.ndarray] = {}
    count: dict[int, int] = {}
    members: dict[str, Counter[int]] = defaultdict(
        Counter
    )  # content id -> concept ordinal -> selected copies
    missing = 0
    for ordinal, refs in plan:
        images = refs.images
        if order == "diverse":
            asked = list(range(len(images)))
            embedded = [i for i in asked if images[i].content_id in unit]
            picked_local = select_diverse(
                np.stack([unit[str(images[i].content_id)] for i in embedded])
                if embedded
                else np.zeros((0, dim)),
                refs.used,
            )
            picked = [embedded[j] for j in picked_local]
        else:
            asked = select_natural(len(images), refs.used)
            picked = [i for i in asked if images[i].content_id in unit]
        missing += sum(1 for i in asked if images[i].content_id not in unit)
        if not picked:
            continue
        sums[ordinal] = np.sum([unit[str(images[i].content_id)] for i in picked], axis=0)
        count[ordinal] = len(picked)
        for s_rank, i in enumerate(picked, start=1):
            rank_of[(ordinal, i)] = s_rank
            members[str(images[i].content_id)][ordinal] += 1
    cent_ords = tuple(sorted(sums))
    cent_sums = np.stack([sums[o] for o in cent_ords]) if cent_ords else np.zeros((0, dim))
    cset = CentroidSet(
        cent_ords, cent_sums, tuple(count[o] for o in cent_ords), {c: dict(m) for c, m in members.items()}
    )
    return Selection(unit, rank_of, cset, missing)


def assemble_references(
    plan: Sequence[tuple[int, ConceptReferences]],
    sel: Selection,
    nearest: Mapping[tuple[int, str], tuple[int, float] | None],
    *,
    mad_scale: float,
    outlier_z: float | None,
) -> ReferenceResult:
    """The rows of `concept_references` from the selection and the nearest other centroids (parent, O(d) per row)."""
    unit, rank_of, cset = sel.unit, sel.rank_of, sel.centroids
    counts = dict(zip(cset.ords, cset.counts, strict=True))
    own: dict[tuple[int, int], float | None] = {}
    near_of: dict[tuple[int, int], tuple[int, float] | None] = {}
    for o, refs in plan:
        for i, f in enumerate(refs.images):
            cid = str(f.content_id)
            if cid in unit:
                own[(o, i)] = cset.leave_out(cid, o, unit[cid]) if counts.get(o, 0) >= 2 else None
                near_of[(o, i)] = nearest[(o, cid)]
    rows: list[ReferenceRow] = []
    for o, refs in plan:
        sel_values = [
            own[(o, i)] for i in range(len(refs.images)) if (o, i) in rank_of and own.get((o, i)) is not None
        ]
        scale = _robust_z([float(x) for x in sel_values if x is not None], mad_scale)
        for i, f in enumerate(refs.images):
            loo = own.get((o, i))
            z = None if loo is None or scale is None else (loo - scale[0]) / scale[1]
            near = near_of.get((o, i))
            rows.append(
                ReferenceRow(
                    o,
                    str(f.content_id),
                    f.relative_path,
                    refs.origin,
                    i + 1,
                    (o, i) in rank_of,
                    rank_of.get((o, i)),
                    loo,
                    z,
                    None if near is None else near[0],
                    None if near is None or loo is None else near[1] > loo,
                    None if z is None or outlier_z is None else z < -outlier_z,
                )
            )
    return ReferenceResult(tuple(rows), cset.ords, cset.counts, cset.sums, sel.missing)
