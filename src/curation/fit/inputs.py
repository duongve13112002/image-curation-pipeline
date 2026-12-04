"""What the fit reads: committed stage tables of scenario runs, joined to the answer key (R-007, R-031).

The fit never runs a model or a stage: `load_inputs` reads the committed tables (S0/S1 `files`, S3 `concepts` and
`concept_scores`, S4 audit export) and refuses, naming the stage, when one is missing or stale. The input source of a
scenario run is named after the scenario id (`labels_gt.occurrence_id.source_id`; the pilot profile names the source
after it, ground_truth/tables.py), so a label joins a `files` row on `(scenario_id, relative_path)`.

The builders below are pure functions of plain rows (what `to_pylist` returns) so the joins are tested without stores.
Scenario kinds the fits use (docs/stages/G-ground-truth.md, "Feeds"): technical fits `gold_baseline`; folder health
`gold_baseline`, `merged_folders`, `wrong_folder`; near duplicates `near_duplicates`. Another kind is listed as ignored.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Any

from curation.ground_truth import LoadedScenario, load_scenario
from curation.ground_truth.hooks import concept_reference_rows
from curation.profile.rules import copy_descriptor_identity
from curation.source_mode import ROOT_FOLDER

from .dedup import DupData, DupGroup, DupPair
from .errors import FitInputError
from .health import FolderItem
from .result import DEV, TEST
from .soft import SoftData
from .technical import GoldImage, fold_aspect

KIND_BASELINE = "gold_baseline"  # protocol-bound: scenario kinds of docs/stages/G-ground-truth.md
KIND_MERGED = "merged_folders"
KIND_WRONG = "wrong_folder"
KIND_NEAR_DUP = "near_duplicates"
TECHNICAL_KINDS = (KIND_BASELINE,)
HEALTH_KINDS = (KIND_BASELINE, KIND_MERGED, KIND_WRONG)
USED_KINDS = (KIND_BASELINE, KIND_MERGED, KIND_WRONG, KIND_NEAR_DUP)
FAMILY_TECHNICAL = (
    "technical"  # protocol-bound: the input families of the gold fits, named by `load_inputs(families=...)`
)
FAMILY_HEALTH = "health"
FAMILY_DEDUP = "dedup"
FAMILIES = (FAMILY_TECHNICAL, FAMILY_HEALTH, FAMILY_DEDUP)
KINDS_OF_FAMILY = {
    FAMILY_TECHNICAL: TECHNICAL_KINDS,
    FAMILY_HEALTH: HEALTH_KINDS,
    FAMILY_DEDUP: (KIND_NEAR_DUP,),
}
KEEP = "keep"  # protocol-bound: `labels_gt.expected_outcome` value
STATUS_OK = "ok"  # protocol-bound: `files.status` value (contracts/README.md)
SPLITS = (DEV, TEST)

Row = Mapping[str, Any]


def occurrence(row: Row) -> tuple[str, str]:
    occ = row["occurrence_id"]
    return occ["source_id"], occ["relative_path"]


def _split_of(row: Row) -> str:
    split = row["split"]
    if split not in SPLITS:
        raise FitInputError(
            f"labels_gt row {occurrence(row)} has split {split!r}, expected one of {list(SPLITS)}"
        )
    return str(split)


split_of = _split_of  # the calibration fits (pairs.py) share the split check


def files_by_occurrence(files: Iterable[Row]) -> dict[tuple[str, str], Row]:
    return {(str(f["source_id"]), str(f["relative_path"])): f for f in files}


# ---- technical fits ---------------------------------------------------------------------------------------------
def gold_images(
    labels: Sequence[Row],
    files: Iterable[Row],
    *,
    representatives: Mapping[str, tuple[str, str]] | None = None,
) -> tuple[list[GoldImage], dict[str, int]]:
    """Kept gold images (user labels, `gold_exact`, `expected_outcome` keep) that decoded: their sides and byte size.
    A row with a hard technical reason (`files.status` not `ok`) is counted and left out, as the G document says."""
    by_occ = files_by_occurrence(files)
    images: list[GoldImage] = []
    not_decoded = 0
    duplicate_excluded = 0
    seen_content: set[str] = set()
    for row in concept_reference_rows([dict(r) for r in labels]):
        if row["expected_outcome"] != KEEP:
            continue
        f = by_occ.get(occurrence(row))
        if f is None:
            raise FitInputError(
                f"S0 `files` has no row for {occurrence(row)}: the decode pass did not list this scenario crawl"
            )
        if f["status"] != STATUS_OK:
            not_decoded += 1
            continue
        content = f.get("content_id")
        if representatives is not None and (
            content is None or representatives.get(content) != occurrence(row)
        ):
            duplicate_excluded += 1
            continue
        if representatives is not None and content is not None:
            if content in seen_content:
                duplicate_excluded += 1
                continue
            seen_content.add(content)
        w, h, size = f["width"], f["height"], f["size_bytes"]
        if w is None or h is None or size is None:
            raise FitInputError(
                f"S0 `files` row {occurrence(row)} has status ok but no width, height or size"
            )
        images.append(GoldImage(_split_of(row), min(int(w), int(h)), fold_aspect(int(w), int(h)), int(size)))
    counts = {"kept_gold_images": len(images), "not_decoded_excluded": not_decoded}
    if duplicate_excluded:
        counts["duplicate_excluded"] = duplicate_excluded
    return images, counts


# ---- folder health ----------------------------------------------------------------------------------------------
def folder_items(
    scenario_id: str,
    labels: Sequence[Row],
    files: Iterable[Row],
    concepts: Iterable[Row],
    scores: Iterable[Row],
    *,
    representatives: Mapping[str, tuple[str, str]] | None = None,
) -> tuple[list[FolderItem], dict[str, int]]:
    """One item per folder of the scenario that S3 scored: its own ranks, its truth (`mixed_folder` of any image row)
    and its split. `concepts` are the S3 `concepts` rows, `scores` the `concept_scores` rows (own ranks per concept)."""
    concept_rows = sorted(concepts, key=lambda c: c["concept_ordinal"])
    n_concepts = len(concept_rows)
    ordinal_of = {c["folder"]: c["concept_ordinal"] for c in concept_rows}
    ranks: dict[int, dict[str, int]] = defaultdict(
        dict
    )  # ordinal -> {content_id: own rank}, distinct contents
    for s in scores:
        for ordinal, rank in zip(s["own_concept_ids"], s["own_rank"], strict=True):
            ranks[int(ordinal)][s["content_id"]] = int(rank)
    by_occ = files_by_occurrence(files)
    mixed: dict[str, bool] = {}
    split: dict[str, str] = {}
    groups: dict[str, set[str]] = defaultdict(set)
    allowed: dict[str, set[str]] = defaultdict(set)
    duplicate_excluded = 0
    for row in labels:
        f = by_occ.get(occurrence(row))
        if f is None or f.get("content_id") is None or f["status"] != STATUS_OK:
            continue  # side files, orphans and hard technical reasons say nothing about a folder's images
        if representatives is not None and representatives.get(f["content_id"]) != occurrence(row):
            duplicate_excluded += 1
            continue
        folder = f["folder"]
        allowed[folder].add(f["content_id"])
        if folder == ROOT_FOLDER:
            continue  # decision 307: the root's files are free-style; the root is no folder S3 scores
        group = row.get("split_group")
        if not group:
            raise FitInputError(
                f"image {row['occurrence_id']['relative_path']!r} of scenario {scenario_id} has no `split_group`: "
                "the labelled rows come from a build that wrote none, so the folder-health intervals cannot "
                "tell scenario copies of one gold folder from independent folders"
            )
        groups[folder].add(str(group))
        mixed[folder] = mixed.get(folder, False) or bool(row["mixed_folder"])
        side = _split_of(row)
        if split.setdefault(folder, side) != side:
            raise FitInputError(
                f"folder {folder!r} of scenario {scenario_id} has images on both split sides; the builder never mixes sides"
            )
    items: list[FolderItem] = []
    without_concept = without_scores = 0
    for folder in sorted(mixed):
        ordinal = ordinal_of.get(folder)
        if ordinal is None:
            without_concept += 1
            continue
        own = ranks.get(int(ordinal))
        if own and representatives is not None:
            own = {content: rank for content, rank in own.items() if content in allowed[folder]}
        if not own:
            without_scores += 1
            continue
        items.append(
            FolderItem(
                scenario_id,
                folder,
                split[folder],
                mixed[folder],
                n_concepts,
                tuple(sorted(own.values())),
                tuple(sorted(groups[folder])),
            )
        )
    counts = {
        "folders": len(items),
        "without_concept": without_concept,
        "without_scores": without_scores,
    }
    if duplicate_excluded:
        counts["duplicate_excluded"] = duplicate_excluded
    return items, counts


# ---- near duplicates --------------------------------------------------------------------------------------------
@dataclass
class ScenarioRows:
    """One scenario's key rows and the S0 `files` rows of its crawl."""

    scenario_id: str
    kind: str
    labels: Sequence[Row]
    files: Sequence[Row]
    extra: dict[str, Any] = field(default_factory=dict)


def technical_eligible(row: Row) -> bool:
    return bool(concept_reference_rows([dict(row)])) and row["expected_outcome"] == KEEP


def production_representatives(
    scenarios: Sequence[ScenarioRows], *, eligible: Callable[[Row], bool] = lambda row: True
) -> dict[str, tuple[str, str]]:
    """Choose the least decoded eligible occurrence per content across production sources."""
    representatives: dict[str, tuple[str, str]] = {}
    for scenario in scenarios:
        by_occ = files_by_occurrence(scenario.files)
        for row in scenario.labels:
            if not eligible(row):
                continue
            key = occurrence(row)
            file = by_occ.get(key)
            content = None if file is None else file.get("content_id")
            if file is None or file["status"] != STATUS_OK or content is None:
                continue
            representatives[content] = min(key, representatives.get(content, key))
    return representatives


def content_splits(scenarios: Sequence[ScenarioRows]) -> dict[str, str]:
    """The one split side of every decoded content over ALL scenarios a fit reads (R-007).

    The shared invariant of every fit: a content is on one side only, whatever the scenario. Scenarios of one build
    keep it (a copy inherits its original's side); scenarios of two builds need not, so a content found on both sides
    is refused here, for the technical, health and duplicate fits alike."""
    content_split: dict[str, str] = {}
    for sc in scenarios:
        by_occ = files_by_occurrence(sc.files)
        for row in sc.labels:
            f = by_occ.get(occurrence(row))
            content = None if f is None else f.get("content_id")
            if f is None or content is None or f["status"] != STATUS_OK:
                continue
            side = _split_of(row)
            if content_split.setdefault(content, side) != side:
                raise FitInputError(
                    f"content {content} is on both split sides in the answer keys (seen again in scenario "
                    f"{sc.scenario_id}): the scenarios come from different ground-truth builds; list the scenario "
                    "ids of one build"
                )
    return content_split


def one_build(scenarios: Mapping[str, Mapping[str, Any]]) -> None:
    """Refuse scenarios built from different gold contents: one gold fingerprint.

    The scenario's `config_hash` is not compared (T-FUP-C, review N1): it hashes the whole `ground_truth` block, and
    scenarios resume by their own per-kind stage hash, so editing one scenario's block gives that scenario a new
    `config_hash` while its siblings keep the old one although their splits agree. What the comparison stood for, no
    image on both split sides, is `content_splits`'s job over every scenario read: a rebuild with another seed or split
    setting that moves a content is refused there ("both split sides"), the leak itself rather than a proxy for it."""
    values = {sid: str(row["gold_fingerprint"]) for sid, row in scenarios.items()}
    if len(set(values.values())) > 1:
        raise FitInputError(
            f"scenarios of different ground-truth builds (gold fingerprints differ: "
            f"{dict(sorted(values.items()))}); list the scenario ids of one build"
        )


GroupCosines = Callable[[Sequence[str]], Mapping[str, float]]


def legitimate_groups(
    groups: Iterable[Iterable[str]], content_split: Mapping[str, str], cosines: GroupCosines | None
) -> tuple[DupGroup, ...]:
    """The legitimate near-duplicate groups of the chaining-guard fits: construction groups that share a content are
    one group (S4 merges contents, so the same original in two scenarios is one node); a group needs two contents.
    `cosines` maps a group's contents to each member's smallest cosine to another member (members it leaves out have no
    usable descriptor); None means no descriptor source was given and every member is without one. The groups must
    already be checked to sit on one split side (`dup_data`'s pair loop raises on a group across sides, and merging by a
    shared content keeps a merged group on that side), so the side is read from the first member."""
    parent: dict[str, str] = {}

    def find(v: str) -> str:
        parent.setdefault(v, v)
        while parent[v] != v:
            parent[v] = parent[parent[v]]
            v = parent[v]
        return v

    for members in groups:
        first, *rest = sorted(members)
        find(first)
        for other in rest:
            parent[find(other)] = find(first)
    merged: dict[str, list[str]] = defaultdict(list)
    for v in list(parent):
        merged[find(v)].append(v)
    out: list[DupGroup] = []
    for members_unsorted in merged.values():
        members = tuple(sorted(members_unsorted))
        if len(members) < 2:
            continue
        got = cosines(members) if cosines is not None else {}
        out.append(DupGroup(content_split[members[0]], members, tuple(got.get(m) for m in members)))
    return tuple(sorted(out, key=lambda g: g.members))


def dup_data(
    scenarios: Sequence[ScenarioRows], audit: Iterable[Row], cosines: GroupCosines | None = None
) -> DupData:
    """True pairs from `near_dup_group`s of `near_duplicates` scenarios; every audit pair judged against them. The
    legitimate groups and each member's smallest cosine to another member (`cosines`, see `legitimate_groups`) feed the
    two chaining-guard fits."""
    content_split = content_splits(scenarios)
    groups: dict[tuple[str, str], set[str]] = defaultdict(set)
    for sc in scenarios:
        if sc.kind != KIND_NEAR_DUP:
            continue
        by_occ = files_by_occurrence(sc.files)
        for row in sc.labels:
            f = by_occ.get(occurrence(row))
            content = None if f is None else f.get("content_id")
            if f is None or content is None or f["status"] != STATUS_OK:
                continue
            if row["near_dup_group"] is not None:
                groups[(sc.scenario_id, row["near_dup_group"])].add(content)
    positive: set[frozenset[str]] = set()
    for members in groups.values():
        positive.update(frozenset(pair) for pair in combinations(sorted(members), 2))
    positives = {s: 0 for s in SPLITS}
    for pair in positive:
        a, b = sorted(pair)
        if content_split[a] != content_split[b]:
            raise FitInputError(f"near-duplicate group members {a} and {b} are on different split sides")
        positives[content_split[a]] += 1
    pairs: list[DupPair] = []
    excluded = {"cross_split": 0, "unlabelled_content": 0}
    semantic = False  # T-CROP: True when the audit rows carry `sem_cos` (the crop option was on in S4)
    for r in audit:
        semantic = semantic or "sem_cos" in r
        a, b = r["a_content_id"], r["b_content_id"]
        if a not in content_split or b not in content_split:
            excluded["unlabelled_content"] += 1
        elif content_split[a] != content_split[b]:
            excluded["cross_split"] += 1
        else:
            pairs.append(
                DupPair(
                    a,
                    b,
                    int(r["phash_dist"]),
                    float(r["sscd_cos"]),
                    frozenset((a, b)) in positive,
                    content_split[a],
                    None if r.get("sem_cos") is None else float(r["sem_cos"]),
                )
            )
    contents = {s: sum(1 for v in content_split.values() if v == s) for s in SPLITS}
    return DupData(
        tuple(pairs),
        positives,
        contents,
        excluded,
        max((len(m) for m in groups.values()), default=0),
        legitimate_groups(groups.values(), content_split, cosines),
        semantic,
    )


# ---- reading the stores -----------------------------------------------------------------------------------------
@dataclass
class FitInputs:
    gold_images: list[GoldImage] | None  # None: no scenario of the kind was given
    folder_items: list[FolderItem] | None
    dup: DupData | None
    info: dict[str, Any]
    digests: dict[str, Any] = field(default_factory=dict)
    soft: SoftData | None = (
        None  # the silver-label data (T-022a piece 2), set by `run_fit` when a silver run is given
    )
    defect: Any = None  # T-SYNTH: label class -> SoftData of the synthetic / benchmark labels, set by `run_fit` on request
    cal: Any = None  # the router and VLM calibration data (T-022b, `cal_inputs.CalData`), set by `run_fit` on request


def _read_files(store: Any, scenario_id: str) -> list[Row]:
    from curation.decode.index import IndexStale, read_current_rows

    try:
        return list(read_current_rows(store, scenario_id, "files"))
    except (LookupError, IndexStale) as exc:
        raise FitInputError(
            f"stage S0/S1 (decode pass): no current `files` table for source {scenario_id!r}: {exc}; "
            "run the score mode on this scenario first"
        ) from exc


def production_provenance(
    store: Any, config: Any, project_root: Path, data_root: Path, scenario_ids: Sequence[str]
) -> tuple[str, ...]:
    """Revalidate production scenario evidence, source bytes, labels and current S0 occurrences."""
    from curation.ground_truth.build import build_context
    from curation.ground_truth.config import GroundTruthSettings
    from curation.ground_truth.gold import scan_gold
    from curation.ground_truth.production_ingestion import prepare_scenario_rows, validate_production_input
    from curation.profile import thaw

    if not scenario_ids or len(set(scenario_ids)) != len(scenario_ids):
        raise FitInputError("production fit needs unique production scenarios")
    digests: set[str] = set()
    content_sides: dict[str, str] = {}
    for sid in scenario_ids:
        sc = load_scenario(store, sid)
        if sc is None or sc.report.get("schema") != "production_scenario.v1":
            raise FitInputError(f"scenario {sid!r} has no production provenance; dev inputs cannot be mixed")
        report = sc.report
        paths = report.get("manifest_paths")
        hashes = report.get("production_provenance_digests")
        snapshot = report.get("snapshot_id")
        if not (
            isinstance(paths, list)
            and all(isinstance(p, str) for p in paths)
            and isinstance(hashes, list)
            and all(isinstance(h, str) for h in hashes)
            and isinstance(snapshot, str)
            and report.get("source_id") == sid
            and sc.scenario.get("kind") == "gold_baseline"
        ):
            raise FitInputError(f"scenario {sid!r} has invalid production provenance")
        valid = validate_production_input(
            thaw(config.values),
            manifest_paths=tuple(Path(p) for p in paths),
            reviewed_digests=tuple(hashes),
            project_root=project_root,
            data_root=data_root,
            source_id=sid,
            snapshot_id=snapshot,
        )
        if report.get("manifests") != [m.canonical_bytes.decode("utf-8") for m in valid.manifests]:
            raise FitInputError(f"scenario {sid!r} manifest bytes changed")
        settings = GroundTruthSettings.from_config(config)
        gold = scan_gold(valid.source_root, settings.exclude, settings.folder_mode)
        context = build_context(settings, gold, project_root)
        gold_files = {image.rel: image for folder in gold.folders for image in folder.images}
        expected_rows, expected_files = prepare_scenario_rows(
            valid, context.split, gold_files, seed=settings.seed
        )
        if (
            sc.scenario.get("gold_fingerprint") != gold.fingerprint
            or report.get("gold_fingerprint") != gold.fingerprint
            or sc.scenario.get("config_hash") != settings.config_hash()
            or sc.labels != expected_rows
            or sc.files != expected_files
        ):
            raise FitInputError(f"scenario {sid!r} source, split or label binding changed")
        rows = {occurrence(r): r for r in sc.labels}
        source_files = files_by_occurrence(_read_files(store, sid))
        if len(rows) != len(sc.labels) or len(rows) != len(valid.items):
            raise FitInputError(f"scenario {sid!r} label occurrences do not match its manifest")
        for item in valid.items:
            key = (sid, item.relative_path)
            current = source_files.get(key)
            if current is None or current.get("content_id") != item.content_sha256:
                raise FitInputError(f"scenario {sid!r} source {item.relative_path!r} differs from current S0")
            if content_sides.setdefault(item.content_sha256, item.split) != item.split:
                raise FitInputError("production content crosses the dev/test split across sources")
        digests.update(valid.provenance_digests)
    return tuple(sorted(digests))


def embedding_identity(config: Any) -> dict[str, str]:
    """The main embedding the S3 tables were scored with (`open_chain` refuses S2/S3 tables of another stage hash, so
    the profile's model is the tables' model): key, repository and revision. The fit record names it for the values
    fitted on those scores (T-020b, rules.py `fitted_origin`)."""
    from curation.concepts.errors import ConceptsError
    from curation.concepts.settings import ConceptsSettings

    try:
        main = ConceptsSettings.from_config(config).main
    except (ConceptsError, ValueError) as exc:
        raise FitInputError(
            f"stage S3 (concept scores): the profile's main embedding is unusable: {exc}"
        ) from exc
    return {"model": main.model_id, "repository": main.repository, "revision": main.revision}


def _read_health_tables(store: Any, config: Any, scenario_id: str) -> tuple[list[Row], list[Row]]:
    from curation.concepts import open_chain, read_concept_scores, read_concepts
    from curation.concepts.errors import ConceptsError, ConceptsStale
    from curation.concepts.settings import ConceptsSettings

    try:
        settings = ConceptsSettings.from_config(config)
        chain = open_chain(store, settings, scenario_id)
        concepts = read_concepts(store, chain).to_pylist()
        scores: list[Row] = []
        for _ref, table in read_concept_scores(store, chain):
            scores.extend(table.select(["content_id", "own_concept_ids", "own_rank"]).to_pylist())
    except (ConceptsStale, ConceptsError, ValueError) as exc:
        raise FitInputError(
            f"stage S3 (concept scores): no current tables for source {scenario_id!r}: {exc}; run the score mode "
            "on this scenario with a profile whose input.sources names it"
        ) from exc
    return concepts, scores


def _read_audit(store: Any, config: Any) -> list[Row]:
    from curation.dedup.audit import read_audit
    from curation.dedup.errors import DedupError
    from curation.dedup.settings import DedupSettings

    try:
        table = read_audit(store, DedupSettings.from_config(config))
    except (DedupError, ValueError) as exc:
        raise FitInputError(f"stage S4 (dedup pairs): no current audit export: {exc}") from exc
    # T-CROP: the semantic cosine is in the audit only while `dedup.crop_copies.enabled` (read_audit decides)
    columns = ["a_content_id", "b_content_id", "phash_dist", "sscd_cos"]
    columns += ["sem_cos"] if "sem_cos" in table.column_names else []
    rows: list[Row] = table.select(columns).to_pylist()
    return rows


def _group_cosines(store: Any, config: Any) -> GroupCosines:
    """The member-to-medoid cosines of the S4 guard's own computation (centred SSCD descriptors of the committed
    corpus); a corpus that changed since the centering is refused."""
    from curation.dedup.errors import DedupError
    from curation.dedup.groups import group_cosine_reader
    from curation.dedup.settings import DedupSettings

    try:
        return group_cosine_reader(store, DedupSettings.from_config(config))
    except (DedupError, ValueError) as exc:
        raise FitInputError(f"stage S4 (dedup center): the group descriptors are unusable: {exc}") from exc


def load_inputs(
    store: Any, config: Any, scenario_ids: Sequence[str], *, families: Collection[str] = FAMILIES
) -> FitInputs:
    """Read the scenarios of the input `families` the run will fit; a missing stage output is a `FitInputError` naming
    the stage. A family not named is not built, and a scenario of a kind only that family reads is neither listed nor
    checked nor read (a calibration-only run names none: its own loader `cal_inputs.load_cal_inputs` reads and checks the
    scenarios the router and VLM fits use). The default builds every family."""
    unknown = sorted(set(families) - set(FAMILIES))
    if unknown:
        raise FitInputError(f"unknown input families {unknown}: known are {list(FAMILIES)}")
    wanted = {kind for family in families for kind in KINDS_OF_FAMILY[family]}
    if not scenario_ids:
        raise FitInputError("no scenario id given: name the finished ground-truth scenarios to fit on")
    if len(set(scenario_ids)) != len(scenario_ids):
        raise FitInputError("a scenario id is listed twice")
    loaded: dict[str, LoadedScenario] = {}
    for sid in scenario_ids:
        sc = load_scenario(store, sid)
        if sc is None:
            raise FitInputError(
                f"stage G (ground truth): scenario {sid!r} is not built; run `python -m curation.ground_truth build`"
            )
        loaded[sid] = sc
    kinds = {sid: str(sc.scenario["kind"]) for sid, sc in loaded.items()}
    ignored = sorted(
        sid for sid, k in kinds.items() if k not in wanted
    )  # scenario ids of kinds no wanted fit reads
    skipped = sorted(
        sid for sid, sc in loaded.items() if sc.scenario["skipped_reason"] and kinds[sid] in wanted
    )
    live = [sid for sid in scenario_ids if kinds[sid] in wanted and sid not in skipped]
    production_ids = {sid for sid in live if loaded[sid].report.get("schema") == "production_scenario.v1"}
    if production_ids and len(production_ids) != len(live):
        raise FitInputError("dev and production scenarios cannot be mixed in one fit")
    if not production_ids:
        one_build({sid: loaded[sid].scenario for sid in live})
    files = {sid: _read_files(store, sid) for sid in live}
    rows = [ScenarioRows(sid, kinds[sid], loaded[sid].labels, files[sid]) for sid in live]
    content_splits(rows)  # before any fit: one split side per content across every scenario read
    production_rows = [row for row in rows if row.scenario_id in production_ids]
    technical_reps = production_representatives(
        [row for row in production_rows if row.kind in TECHNICAL_KINDS], eligible=technical_eligible
    )
    info: dict[str, Any] = {
        "scenarios": {sid: kinds[sid] for sid in scenario_ids},
        "ignored_scenarios": ignored,
        "skipped_scenarios": skipped,
        "gold_fingerprints": sorted({str(loaded[sid].scenario["gold_fingerprint"]) for sid in scenario_ids}),
        "split_strategies": sorted({str(r["split_strategy"]) for sid in live for r in loaded[sid].labels}),
    }
    production_records = sorted(
        (sid, str(sc.report["snapshot_id"]), digest)
        for sid, sc in loaded.items()
        if sc.report.get("schema") == "production_scenario.v1"
        for digest in sc.report["production_provenance_digests"]
    )
    if production_records:
        info["production_provenance"] = [
            {"source_id": sid, "snapshot_id": snapshot, "digest": digest}
            for sid, snapshot, digest in production_records
        ]
    technical = [sid for sid in live if FAMILY_TECHNICAL in families and kinds[sid] in TECHNICAL_KINDS]
    images: list[GoldImage] | None = None
    if technical:
        images = []
        for sid in technical:
            got, counts = gold_images(
                loaded[sid].labels,
                files[sid],
                **({"representatives": technical_reps} if sid in production_ids else {}),
            )
            images.extend(got)
            info.setdefault("technical", {})[sid] = counts
    items: list[FolderItem] | None = None
    health = [sid for sid in live if FAMILY_HEALTH in families and kinds[sid] in HEALTH_KINDS]
    if health:
        items = []
        info["embedding_model"] = embedding_identity(config)
        health_tables = {
            sid: _read_health_tables(store, config, sid) for sid in health if sid in production_ids
        }
        eligible_health: set[tuple[str, str]] = set()
        for sid in health:
            if sid not in production_ids:
                continue
            concepts, scores = health_tables[sid]
            ordinals = {c["folder"]: c["concept_ordinal"] for c in concepts if c["folder"] != ROOT_FOLDER}
            scored = {(s["content_id"], int(ordinal)) for s in scores for ordinal in s["own_concept_ids"]}
            by_occ = files_by_occurrence(files[sid])
            for label in loaded[sid].labels:
                key = occurrence(label)
                f = by_occ.get(key)
                if (
                    f is not None
                    and f["folder"] in ordinals
                    and (f.get("content_id"), ordinals[f["folder"]]) in scored
                ):
                    eligible_health.add(key)
        health_reps = production_representatives(
            [row for row in production_rows if row.scenario_id in health],
            eligible=lambda row: occurrence(row) in eligible_health,
        )
        for sid in health:
            concepts, scores = (
                health_tables[sid] if sid in health_tables else _read_health_tables(store, config, sid)
            )
            got_items, counts = folder_items(
                sid,
                loaded[sid].labels,
                files[sid],
                concepts,
                scores,
                **({"representatives": health_reps} if sid in production_ids else {}),
            )
            items.extend(got_items)
            info.setdefault("health", {})[sid] = counts
    dup: DupData | None = None
    if any(
        kinds[sid] == KIND_NEAR_DUP for sid in live
    ):  # live holds near-dup scenarios only for the dedup family
        dup = dup_data(rows, _read_audit(store, config), _group_cosines(store, config))
        # T-RESID (P5): the record names the copy descriptor the audit's cosines came from (the loader compares it)
        info["dedup_model"] = copy_descriptor_identity(config.values)
    return FitInputs(images, items, dup, info)
