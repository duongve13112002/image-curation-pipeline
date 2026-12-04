"""What the calibration fits read (T-022b): the committed S0 `files`, S3 `concepts`, `concept_scores`, `keyword_scores` and S7
`vlm_calls` tables of the scenario runs, joined to the answer key by `pairs.py`. Nothing runs: a missing or stale stage
output is a `FitInputError` naming the stage (R-031). The S7 rows are the raw answers of a collection run
(`python -m curation.fit collect-artifact`); `pairs.vlm_rows` refuses rows that went through a real calibration.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from curation.ground_truth import LoadedScenario, load_scenario
from curation.ground_truth.keyword_agent_labels import KeywordLabels, keyword_for_scorer
from curation.ground_truth.keywords import Compare
from curation.vlm.chunk_sets import (
    chunk_extent_digest,
    chunk_extent_shard,
    chunk_set_status,
    chunk_shard_id,
    unknown_chunk_set_message,
)

from .cal_settings import CalSettings
from .errors import FitInputError
from .inputs import (
    STATUS_OK,
    ScenarioRows,
    _read_files,
    content_splits,
    embedding_identity,
    files_by_occurrence,
    occurrence,
    one_build,
    production_representatives,
)
from .label_exclusions import VlmLabelExclusions
from .pairs import (
    GOLD_CERTAINTY,
    KEYWORD_SCORER,
    REFERENCE_HEAD,
    SCORER,
    ImageTruth,
    KeywordVerdicts,
    PairRow,
    RoleIdentity,
    VlmRow,
    keyword_verdicts,
    label_keyword,
    merge_runs,
    modes_of_answers,
    production_concept_label,
    router_pairs,
    truth_of,
    vlm_rows,
)
from .user_verdicts import ScenarioVerdicts, UserVerdicts, gold_copies

# protocol-bound: the scenario kinds whose answer key says which concepts an image shows (docs/stages/G-ground-truth.md
# "Feeds": the S6/S8 threshold fit and the keyword-level evidence of A16)
CAL_KINDS = (
    "gold_baseline",
    "merged_folders",
    "wrong_folder",
    "split_folder",
    "composite_split_by_keyword",
    "composite_receives_single",
)


@dataclass
class CalData:
    pairs: list[PairRow] | None = None
    vlm: list[VlmRow] | None = None
    roles: dict[str, RoleIdentity] = field(default_factory=dict)
    info: dict[str, Any] = field(default_factory=dict)
    # (scenario id, content id) -> the image's folder in that scenario's crawl: the external fit's per-concept-pair table
    # names it (T-CANDEXT); no fit reads it, and it is no part of a pair, so no pair digest moves
    folders: dict[tuple[str, str], str] = field(default_factory=dict)


def _production_candidates(
    rows: Sequence[ScenarioRows],
    *,
    compare: Compare | None = None,
) -> list[tuple[str, tuple[str, str], str, ImageTruth]]:
    candidates = []
    truth_kwargs: dict[str, Any] = {"production": True}
    if compare is not None:
        truth_kwargs["compare"] = compare
    for scenario in rows:
        by_occ = files_by_occurrence(scenario.files)
        for row in scenario.labels:
            if (
                row["tier"] != "gold"
                or row["annotator"] != "user"
                or row["label_certainty"] not in GOLD_CERTAINTY
                or row.get("expected_outcome") is None
            ):
                continue
            key = occurrence(row)
            f = by_occ.get(key)
            if f is None or f["status"] != STATUS_OK or f.get("content_id") is None:
                continue
            one, _ = truth_of(scenario.scenario_id, [row], [f], **truth_kwargs)
            if one:
                content = f["content_id"]
                candidates.append((scenario.scenario_id, key, content, one[content]))
    return candidates


def _production_truth_for_fit(
    rows: Sequence[ScenarioRows],
    candidates: list[tuple[str, tuple[str, str], str, ImageTruth]],
    eligible: set[tuple[str, str]],
) -> tuple[dict[str, dict[str, ImageTruth]], dict[str, tuple[str, str]]]:
    representatives = production_representatives(rows, eligible=lambda row: occurrence(row) in eligible)
    selected: dict[str, dict[str, ImageTruth]] = {row.scenario_id: {} for row in rows}
    for sid, key, content, item in candidates:
        if representatives.get(content) == key:
            selected[sid][content] = item
    return selected, representatives


def _scenarios(store: Any, scenario_ids: Sequence[str]) -> dict[str, LoadedScenario]:
    if not scenario_ids:
        raise FitInputError("no scenario id given: name the finished ground-truth scenarios to fit on")
    out: dict[str, LoadedScenario] = {}
    for sid in scenario_ids:
        sc = load_scenario(store, sid)
        if sc is None:
            raise FitInputError(
                f"stage G (ground truth): scenario {sid!r} is not built; run `python -m curation.ground_truth build`"
            )
        out[sid] = sc
    return out


@dataclass(frozen=True)
class S3References:
    """T-REFINFO B5: the `reference_scores` rows of a source (None: the source has no references) and the content ids
    of every reference (the leak guard of `router_pairs`)."""

    rows: list[dict[str, Any]] | None
    contents: frozenset[str]


def s3_references(store: Any, config: Any, sid: str) -> S3References:
    """Read as S6 reads them (`StorageInputs` over `Chain.references`, the current plan only)."""
    from curation.concepts import ConceptsSettings
    from curation.concepts.errors import ConceptsError, ConceptsStale
    from curation.router.errors import RouterInputError
    from curation.router.inputs import StorageInputs

    try:
        # `None`: unchecked representative population; this reader never touches the representative table
        reader = StorageInputs(store, ConceptsSettings.from_config(config), None)
        contents = reader.reference_contents(sid)
        rows: list[dict[str, Any]] | None = None
        for shard in reader.score_shards(sid):
            if reader.reference_attempt(sid, shard) is not None:
                # one shard's rows at a time, appended in place (a concatenation per shard copied every row so far)
                if rows is None:
                    rows = []
                rows.extend(reader.reference_scores(sid, shard).to_pylist())
    except (ConceptsStale, ConceptsError, RouterInputError, ValueError) as exc:
        raise FitInputError(
            f"stage S3 (reference scores): no current tables for source {sid!r}: {exc}"
        ) from exc
    return S3References(rows, contents)


def _s3_tables(
    store: Any, config: Any, sid: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], int, str]:
    """(concepts, concept_scores rows, keyword_scores rows, distinct keyword texts, the embedding model id) of one source."""
    from curation.concepts import ConceptsSettings
    from curation.concepts.errors import ConceptsError, ConceptsStale
    from curation.router.errors import RouterInputError
    from curation.router.inputs import StorageInputs

    try:
        # `None`: unchecked representative population; this reader never touches the representative table
        reader = StorageInputs(store, ConceptsSettings.from_config(config), None)
        concepts = reader.concepts(sid).to_pylist()
        scores: list[dict[str, Any]] = []
        keywords: list[dict[str, Any]] = []
        for shard in reader.score_shards(sid):
            scores += reader.concept_scores(sid, shard).to_pylist()
            keywords += reader.keyword_scores(sid, shard).to_pylist()
        n_texts = reader.n_keyword_texts(sid)
    except (ConceptsStale, ConceptsError, RouterInputError, ValueError) as exc:
        raise FitInputError(
            f"stage S3 (concept scores): no current tables for source {sid!r}: {exc}; run the score mode on this "
            "scenario with a profile whose input.sources names it"
        ) from exc
    models = {c["model_id"] for c in concepts}
    if len(models) != 1:
        raise FitInputError(
            f"S3 scored source {sid!r} with {len(models)} embedding models ({sorted(models)}); need one"
        )
    return concepts, scores, keywords, n_texts, models.pop()


def _families(config: Any) -> dict[str, str]:
    """`ground_truth.silver.families` (model id -> family name, R-007), the map the family guards share."""
    from curation.profile import thaw

    families = thaw(config.values).get("ground_truth", {}).get("silver", {}).get("families")
    if not isinstance(families, dict) or not all(
        isinstance(k, str) and isinstance(v, str) and v for k, v in families.items()
    ):
        raise FitInputError("ground_truth.silver.families must map model ids to non-empty family names")
    return dict(families)


@dataclass(frozen=True)
class _RunChunks:
    """The chunks of the latest S7 run of a set: its `extent` state (None: written before extents existed) and `reached`,
    whether the chunks read end exactly at the extent's queue length."""

    states: list[Any]
    extent: Any
    reached: bool


def _run_chunks(store: Any, chunk_set: str | None) -> _RunChunks:
    """The committed chunk states of the latest S7 run of `chunk_set`: chunk 0, 1, ... until a state is missing, and never
    past the extent that run committed (fix round 2, P3-2: a chunk an earlier, longer run left behind is not this run's).
    A set written before the extent existed has none; its chunks are read until one is missing."""
    from curation.vlm.stage_tables import STAGE

    extent = store.read_state(STAGE, chunk_extent_shard(chunk_set))
    out: list[Any] = []
    while extent is None or extent.input_digest != chunk_extent_digest(len(out)):
        state = store.read_state(STAGE, chunk_shard_id(chunk_set, len(out)))
        if state is None:
            return _RunChunks(out, extent, False)
        out.append(state)
    return _RunChunks(out, extent, True)


def _vlm_calls(
    store: Any, run_id: str = "the profile's data root", chunk_set: str | None = None
) -> list[dict[str, Any]]:
    """Every row of the committed `vlm_calls` chunks of one collection run (`_run_chunks`: the latest run's extent; `None`:
    the unnamed `vlm/N` layout; a name: `vlm/<name>/N`, T-VLMFITID). Another set's chunks are never read.

    Refused: no chunk or routing-bound extent; chunks of more than one stage hash (an earlier, longer run left its chunks behind a newer one, so
    reading them all would pool two runs, T-VLMKINDS); a chunk set that is not the latest run's whole queue (T-VLMFITEXT:
    another stage hash than the extent's, fewer chunks than its count); a `retryable` row, with or without an extent
    (the run stopped or could not read an original: no final answer, fix round 1); a call id twice (the same cause with an
    equal stage hash)."""
    from curation.concepts.inputs import read_listed_table
    from curation.vlm.stage_tables import CALLS_FILE, STAGE

    rows: list[dict[str, Any]] = []
    hashes: dict[str, int] = {}
    run = _run_chunks(store, chunk_set)
    from .vlm_confirm import confirmation_tables, guard_confirmation_selection

    guarded = guard_confirmation_selection(store, chunk_set, run)
    states = run.states
    verified = confirmation_tables(store, chunk_set) if guarded else []
    for index, state in enumerate(states):
        hashes[state.stage_hash] = hashes.get(state.stage_hash, 0) + 1
        if guarded:
            import io

            from curation.concepts.inputs import file_key
            from curation.storage.tables import read_table

            key = file_key(state, CALLS_FILE)
            rows += read_table(io.BytesIO(verified[index]), name=key).to_pylist()
        else:
            rows += read_listed_table(store, state, CALLS_FILE).to_pylist()
    index = len(states)
    if index == 0 and chunk_set is not None:
        marker, _ = chunk_set_status(store, STAGE, chunk_set)
        if marker:
            raise FitInputError(
                f"stage S7 (vlm_calls), run {run_id!r}: chunk set {chunk_set!r} has its marker but no committed chunk 0 "
                "(S7 stopped before its first chunk, for example on the call budget); run S7 again under this set"
            )
        raise FitInputError(f"stage S7 (vlm_calls), run {run_id!r}: {unknown_chunk_set_message(chunk_set)}")
    if index == 0:
        raise FitInputError(
            f"stage S7 (vlm_calls), run {run_id!r}: no committed chunk; run the collection (S7 with the collect-artifact "
            "calibration) first"
        )
    if len(hashes) > 1:
        raise FitInputError(
            f"stage S7 (vlm_calls), run {run_id!r}: its {index} chunks hold {len(hashes)} stage hashes "
            f"({', '.join(f'{h[:19]} x{n}' for h, n in sorted(hashes.items()))}); chunks of an earlier run were left behind "
            "a newer one. Collect each run under its own vlm.stage.chunk_set (or in a data root of its own), run the collection "
            "to its end, and list each run in fit.vlm_runs"
        )
    # T-VLMFITEXT: the extent is the latest run's queue (stage hash and length); with one, the pool is that run's whole
    # queue or it is refused. A set without a routing-bound extent must be rebuilt.
    if run.extent is not None:
        got = next(iter(hashes))  # the one hash: `index > 0` and more than one was refused above
        if got != run.extent.stage_hash:
            raise FitInputError(
                f"stage S7 (vlm_calls), run {run_id!r}: its {index} chunk(s) were committed under stage hash {got[:19]}, "
                f"but the latest S7 run of this set (its extent) was committed under {run.extent.stage_hash[:19]}: that "
                "run stopped before rebuilding them (a call-budget stop, a kill, a changed setting), so these rows are an "
                "earlier run's. Run S7 to its end under the profile of the fit (stored answers are reused), then fit"
            )
        if not run.reached:
            raise FitInputError(
                f"stage S7 (vlm_calls), run {run_id!r}: only {index} chunk(s) are committed and the extent of the latest "
                "S7 run is longer: it stopped inside its queue (for example on the call budget), so the rows read would be "
                "a part of it. Run S7 to its end (stored answers are reused; raise vlm.budget_calls if the budget stopped "
                "it), then fit"
            )
        from curation.vlm.chunk_sets import ROUTING_PART

        routing = (run.extent.parts() or {}).get(ROUTING_PART)
        if routing is None or any((state.parts() or {}).get(ROUTING_PART) != routing for state in states):
            raise FitInputError(
                f"stage S7, run {run_id!r}: routing identity is missing or differs; run S7 to its end"
            )
    # T-VLMFITEXT fix round 1 (F1, F1b): a `retryable` row has no final answer: the stage stopped before asking it (a call
    # budget, a provider stop, contention), or the original could not be read. S7 itself retries such a chunk instead of
    # resuming it (`vlm/stage.py`, the resume check), so a pool holding one is not a finished run, with an extent or without
    # (a stop in the extent's last chunk leaves the count complete). A final no-answer (`retryable` false) stays counted
    pending = Counter(str(r["reason"]) for r in rows if r["retryable"])
    if pending:
        raise FitInputError(
            f"stage S7 (vlm_calls), run {run_id!r}: {sum(pending.values())} of {len(rows)} row(s) are retryable, with no final "
            f"answer ({', '.join(f'{reason} x{n}' for reason, n in sorted(pending.items()))}): the run stopped before asking "
            "them (a call budget, a provider stop) or could not read an original, so the rows read would be a biased part of "
            "it. Run S7 to its end (stored answers are reused; raise vlm.budget_calls if the budget stopped it), then fit"
        )
    if run.extent is None:
        raise FitInputError(f"stage S7, run {run_id!r}: routing extent is missing; run S7 to its end")
    call_ids = [r["call_id"] for r in rows]
    if len(set(call_ids)) != len(call_ids):
        raise FitInputError(
            f"stage S7 (vlm_calls), run {run_id!r}: {len(call_ids) - len(set(call_ids))} call id(s) appear in more than one "
            "chunk (chunks of two runs share this data root)"
        )
    return rows


def _check_request(store: Any, run_id: str, chunk_set: str | None, request: str) -> None:
    """Fix round 1 (F2): every committed chunk `_vlm_calls` read carries the S7 request identity (hash part `request`,
    `vlm.stage.request_identity`) of this profile: prompts, modes, backend identity with the model revision, and the image
    preparation. The calibration key takes the revision and image size from the profile, so rows asked under another
    identity would be keyed as this one's."""
    from curation.vlm.stage_calibration import PART_REQUEST

    run = _run_chunks(store, chunk_set)
    from .vlm_confirm import guard_confirmation_selection

    guard_confirmation_selection(store, chunk_set, run)
    for index, state in enumerate(run.states):
        got = (state.parts() or {}).get(PART_REQUEST)
        if got != request:
            raise FitInputError(
                f"stage S7 (vlm_calls), run {run_id!r}: chunk {index} was asked under request identity "
                f"{got or 'unrecorded (written before fix round 1)'}, this profile's roles, backends (model revision) and "
                f"image preparation give {request}: the calibration key would relabel those answers. Fit with the "
                "profile the collection ran under; for an unrecorded identity, run S7 (`route`) again on that data root "
                "with that profile (a finished chunk is committed again from its stored rows: no request is sent and no "
                "key file is read)"
            )


def _open_run_store(store: Any, config: Any, project_root: Path, data_root: str, run_id: str) -> Any:
    """A store over another collection run's data root: the profile's storage settings with that root (the same containment
    and backend rules apply). Only read from; the caller closes it."""
    import dataclasses

    from curation.storage import Storage, StorageError, StorageSettings
    from curation.storage.keys import validate_component

    try:
        settings = dataclasses.replace(StorageSettings.from_config(config), data_root=data_root)
        validate_component(run_id, what="run id")
        return Storage.open_read_only(settings, project_root)
    except (StorageError, OSError) as exc:
        raise FitInputError(f"fit.vlm_runs: the data root {data_root!r} cannot be opened: {exc}") from exc


def load_cal_inputs(
    store: Any,
    config: Any,
    project_root: Path,
    scenario_ids: Sequence[str],
    s: CalSettings,
    *,
    router: bool,
    vlm: bool,
    keyword_labels: KeywordLabels | None = None,
    concept_labels: tuple[list[dict[str, Any]], dict[str, Any]] | None = None,
    production: bool = False,
    run_id: str | None = None,  # the fit's run id, validated before opening another data root
) -> CalData:
    if production and (s.user_verdicts_file is not None or s.vlm_label_exclusions_file is not None):
        raise FitInputError(
            "production calibration accepts manifest labels only; external verdicts and exclusions are refused"
        )
    loaded = _scenarios(store, scenario_ids)
    kinds = {sid: str(sc.scenario["kind"]) for sid, sc in loaded.items()}
    live = [
        sid for sid in scenario_ids if kinds[sid] in CAL_KINDS and not loaded[sid].scenario["skipped_reason"]
    ]
    if not live:
        raise FitInputError(
            f"none of the scenarios {dict(kinds)} has a kind the calibration fits use: {list(CAL_KINDS)}"
        )
    production_ids = {sid for sid in live if loaded[sid].report.get("schema") == "production_scenario.v1"}
    if production_ids and len(production_ids) != len(live):
        raise FitInputError("dev and production scenarios cannot be mixed in one calibration fit")
    if production and not production_ids:
        raise FitInputError(f"dev scenario(s) {sorted(live)} cannot be loaded in production calibration mode")
    if not production and production_ids:
        raise FitInputError(
            f"production scenario(s) {sorted(production_ids)} require production calibration mode"
        )
    if not production_ids:
        one_build({sid: loaded[sid].scenario for sid in live})
    files = {sid: _read_files(store, sid) for sid in live}
    scenario_rows = [ScenarioRows(sid, kinds[sid], loaded[sid].labels, files[sid]) for sid in live]
    content_splits(scenario_rows)
    candidates = _production_candidates(scenario_rows, compare=s.keyword_compare) if production else []
    representatives = (
        production_representatives(
            scenario_rows,
            eligible=lambda row: (
                row["tier"] == "gold"
                and row["annotator"] == "user"
                and row["label_certainty"] in GOLD_CERTAINTY
                and row.get("expected_outcome") is not None
            ),
        )
        if production
        else {}
    )
    truth: dict[str, dict[str, ImageTruth]] = {}
    info: dict[str, Any] = {
        "scenarios": {sid: kinds[sid] for sid in scenario_ids},
        "ignored_scenarios": sorted(sid for sid in scenario_ids if sid not in live),
        "gold_fingerprints": sorted({str(loaded[sid].scenario["gold_fingerprint"]) for sid in live}),
        "split_strategies": sorted({str(r["split_strategy"]) for sid in live for r in loaded[sid].labels}),
        "construction_negatives": not production,
        "calibration": {"truth": {}},
    }
    for sid in live:
        labels = loaded[sid].labels
        excluded = 0
        unlabelled = 0
        if production:
            by_occ = files_by_occurrence(files[sid])
            selected = []
            for row in labels:
                occ = row["occurrence_id"]
                key = (occ["source_id"], occ["relative_path"])
                file = by_occ.get(key)
                if (
                    file is not None
                    and file.get("status") == STATUS_OK
                    and file.get("content_id") is not None
                ):
                    if representatives.get(file["content_id"]) != key:
                        if file["content_id"] in representatives:
                            excluded += 1
                        else:
                            unlabelled += 1
                        continue
                selected.append(row)
            labels = selected
        truth_kwargs: dict[str, Any] = {}
        if production:
            truth_kwargs["production"] = True
        if s.keyword_compare is not None:
            truth_kwargs["compare"] = s.keyword_compare
        truth[sid], counts = truth_of(sid, labels, files[sid], **truth_kwargs)
        if production:
            if excluded:
                counts["duplicate_excluded"] = excluded
            if unlabelled:
                counts["unknown_or_partial"] = unlabelled
        info["calibration"]["truth"][sid] = counts
    data = CalData(info=info)
    data.folders = {(sid, content): item.folder for sid in live for content, item in truth[sid].items()}
    tables = {sid: _s3_tables(store, config, sid) for sid in live}
    user_table: UserVerdicts | None = None
    scoped: dict[str, ScenarioVerdicts] = {}
    if not production and s.user_verdicts_file is not None and s.keyword_compare is not None:
        from curation.ground_truth.user_verdicts import UserVerdictError, read_user_verdicts

        try:
            v_rows, v_record = read_user_verdicts(store, s.user_verdicts_file, s.keyword_compare)
        except UserVerdictError as exc:
            raise FitInputError(f"fit.user_verdicts.file: {exc}") from exc
        user_table = UserVerdicts(s.user_verdicts_file, v_rows, v_record["digest"], s.keyword_compare)
        for sid in live:
            scoped[sid] = user_table.for_scenario(
                sid,
                [c["keywords"] for c in tables[sid][0]],
                truth[sid].keys(),
                gold_copies(loaded[sid].labels, files_by_occurrence(files[sid])),
            )
    exclusions: VlmLabelExclusions | None = None
    if not production and vlm and s.vlm_label_exclusions_file is not None and s.keyword_compare is not None:
        from curation.ground_truth.vlm_label_exclusions import ExclusionError, read_exclusions

        try:
            x_rows, x_record = read_exclusions(store, s.vlm_label_exclusions_file, s.keyword_compare)
            exclusions = VlmLabelExclusions(
                s.vlm_label_exclusions_file, x_rows, x_record["digest"], s.keyword_compare
            )
        except ExclusionError as exc:
            raise FitInputError(f"fit.vlm_label_exclusions.file: {exc}") from exc
    if router:
        data.pairs = []
        models = {t[4] for t in tables.values()}
        if len(models) != 1:
            raise FitInputError(f"the scenarios were scored with {len(models)} embedding models; need one")
        info["embedding_model_id"] = models.pop()
        info["embedding_model"] = embedding_identity(config)
        concept_map: dict[tuple[str, str], bool | None] | None = None
        if concept_labels is not None:
            import json

            from curation.ground_truth.concept_pairs import PAIR_VERSION, pair_table, validate_against_build
            from curation.ground_truth.silver import family_of, recorded_family

            rows, record = concept_labels
            pair_rows = []
            for row in rows:
                try:
                    words = json.loads(row["concept_key"])["keywords"]
                    pair_rows.append(
                        {
                            **{
                                k: row[k]
                                for k in (
                                    "content_id",
                                    "source_id",
                                    "relative_path",
                                    "concept_key",
                                    "split",
                                    "role",
                                )
                            },
                            "version": PAIR_VERSION,
                            "keywords": words,
                        }
                    )
                except (ValueError, KeyError, TypeError) as exc:
                    raise FitInputError("concept labels: invalid pair identity") from exc
            validate_against_build(pair_table(pair_rows), store, config, live, compare=s.keyword_compare)
            families = _families(config)
            scorer_family = family_of(info["embedding_model_id"], families)
            for judge in record["judges"]:
                # decision 190: the judge's family is recomputed from its model id (an id with no entry is its own family,
                # warned once; a stored family that conflicts is refused, naming both); the stored value is never compared
                if (
                    recorded_family(judge.get("family"), judge["model"], families, "concept labels")
                    == scorer_family
                ):
                    raise FitInputError("concept labels: a judge's family matches the scorer's (R-007)")
            concept_map = {
                (r["content_id"], r["concept_key"]): r["value"] for r in rows if r["role"] == "candidate"
            }
            info["concept_labels"] = record
        counts_by: dict[str, Any] = {}
        agent_rows: list[dict[str, Any]] = []
        if keyword_labels is not None:
            if s.keyword_cross_rows is None:
                raise FitInputError(
                    "the router fit needs fit.keyword_labels.cross_concept_rows to join keyword labels"
                )
            # R-007: the scorer under test is the S3 embedding model; a judge of its own family is refused, never filtered
            agent_rows = keyword_for_scorer(keyword_labels, [info["embedding_model_id"]], _families(config))
            stray = sorted({r["source_id"] for r in (*agent_rows, *keyword_labels.excluded)} - set(live))
            if stray:
                raise FitInputError(
                    f"keyword run {keyword_labels.run_id!r} has labels for sources {stray} that are not among the "
                    f"scenarios being fitted {sorted(live)}: the judgments belong to another build; export and judge again"
                )
            info["keyword_labels"] = {
                "run_id": keyword_labels.run_id,
                "min_judges": keyword_labels.record["min_judges"],
                "judges": keyword_labels.record["judges"],
                "labels": len(agent_rows),
                "labels_by_value": dict(keyword_labels.record["labels_by_value"]),
                "excluded": dict(keyword_labels.record["excluded"]),
                "input_digest": keyword_labels.record["input_digest"],
                "cross_concept_rows": s.keyword_cross_rows,
            }
        production_refs = {sid: s3_references(store, config, sid) for sid in live} if production else {}
        if production:
            usable_router: set[tuple[str, str]] = set()
            score_index: dict[tuple[str, str], Any] = {}
            keyword_index: dict[tuple[str, str], list[Any]] = defaultdict(list)
            concepts_by_folder = {sid: {c["folder"]: c for c in tables[sid][0]} for sid in live}
            for sid in live:
                for score in tables[sid][1]:
                    score_index.setdefault((sid, score["content_id"]), score)
                for keyword in tables[sid][2]:
                    keyword_index[(sid, keyword["content_id"])].append(keyword)
            for sid, key, content, item in candidates:
                concept = concepts_by_folder[sid].get(item.folder)
                if concept is None:
                    continue
                ordinal = int(concept["concept_ordinal"])
                words = concept["keywords"]
                found_score = score_index.get((sid, content))
                own_score = found_score is not None and ordinal in found_score["own_concept_ids"]
                concept_label = production_concept_label(words, item, own=True)
                keyword_label = any(
                    int(k["concept_ordinal"]) == ordinal
                    and 0 <= int(k["keyword_index"]) < len(words)
                    and label_keyword(words[int(k["keyword_index"])], item) is True
                    and production_concept_label([words[int(k["keyword_index"])]], item, own=True) is True
                    for k in keyword_index[(sid, content)]
                )
                if (own_score and concept_label is not None) or keyword_label:
                    usable_router.add(key)
            truth, router_reps = _production_truth_for_fit(scenario_rows, candidates, usable_router)
            data.folders = {
                (sid, content): item.folder for sid in live for content, item in truth[sid].items()
            }
        for sid in live:
            concepts, scores, keywords, n_texts, _ = tables[sid]
            verdicts: KeywordVerdicts | None = None
            vcounts: dict[str, int] = {}
            if keyword_labels is not None:
                assert s.keyword_cross_rows is not None
                keyword_rows = agent_rows
                excluded_rows = keyword_labels.excluded
                skipped_keyword = 0
                if production:
                    by_occ = files_by_occurrence(files[sid])

                    def representative_keyword(
                        row: dict[str, Any],
                        scenario_id: str = sid,
                        files_index: dict[tuple[str, str], Any] = by_occ,
                    ) -> bool:
                        nonlocal skipped_keyword
                        if row["source_id"] != scenario_id:
                            return True
                        key = (row["source_id"], row["relative_path"])
                        file = files_index.get(key)
                        if (
                            file is not None
                            and file["status"] == STATUS_OK
                            and file.get("content_id") == row["content_id"]
                            and router_reps.get(row["content_id"]) is not None
                            and router_reps.get(row["content_id"]) != key
                        ):
                            skipped_keyword += 1
                            return False
                        return True

                    keyword_rows = [row for row in keyword_rows if representative_keyword(row)]
                    excluded_rows = [row for row in excluded_rows if representative_keyword(row)]
                by_content, vcounts = keyword_verdicts(
                    sid, keyword_rows, excluded_rows, files[sid], truth[sid]
                )
                if skipped_keyword:
                    vcounts["keyword_duplicate_excluded"] = skipped_keyword
                verdicts = KeywordVerdicts(by_content, s.keyword_cross_rows)
            # T-REFINFO B5: the reference rows only when the head reads them or ANN candidates are merged (as S6); the
            # leak guard always
            if s.reference_ann is None:
                raise FitInputError("the router fit needs router.candidates.reference_ann")
            if s.top_k is None:
                raise FitInputError("the router fit needs concepts.top_k")
            refs = production_refs[sid] if production else s3_references(store, config, sid)
            common: dict[str, Any] = {
                "features": s.features,
                "keyword_features": s.keyword_features,
                "top_k": s.top_k,
                "n_keyword_texts": n_texts,
                "verdicts": verdicts,
                "user": scoped.get(sid),
                "reference_contents": refs.contents,
                **({"concept_verdicts": concept_map} if concept_map is not None else {}),
            }
            # decision 292: the no-reference head's rows are those of a run without references (no reference rows, no
            # ANN candidates), so its artifact and cuts stay byte-identical to that run
            got, counts = router_pairs(sid, truth[sid], concepts, scores, keywords, **common)
            data.pairs += got
            counts_by[sid] = {**counts, **vcounts}
            if s.reference_features is not None:
                # the reference head's rows: only the pairs whose concept has references (REFERENCE_HEAD), with the
                # candidate set S6 scores (`reference_ann`)
                ref_got, ref_counts = router_pairs(
                    sid,
                    truth[sid],
                    concepts,
                    scores,
                    keywords,
                    **common,
                    reference_rows=refs.rows,
                    reference_ann=s.reference_ann,
                    reference_features=s.reference_features,
                )
                ref_rows = [r for r in ref_got if r.head == REFERENCE_HEAD]
                data.pairs += ref_rows
                counts_by[sid]["reference_pairs"] = len(ref_rows)
                counts_by[sid]["reference_pairs_ann_merged"] = int(s.reference_ann)
                del ref_counts  # the reference call's other counts repeat the no-reference call's
        info["calibration"]["router_pairs"] = counts_by
    if vlm:
        from curation.vlm.answer_modes import expected_modes_of
        from curation.vlm.settings import VlmSettings
        from curation.vlm.stage import request_identity

        settings = VlmSettings.from_config(config, project_root, (SCORER, KEYWORD_SCORER))
        for name in (SCORER, KEYWORD_SCORER):
            role = settings.roles[name]
            backend = settings.backends[role.backend]
            data.roles[name] = RoleIdentity(
                role.prompt_id,
                backend.model_revision,
                settings.image_max_side,
                role.mode,
                expected_modes_of(role, backend),
                request_identity(settings),
            )
        # fix round 1 (F2): the key takes revision and image size from this profile, so every run's chunks must have been
        # asked under this profile's request identity (S7 records it per chunk); never relabel another identity's answers
        request = request_identity(settings)
        keywords_of = {
            (sid, int(c["concept_ordinal"])): tuple(c["keywords"]) for sid in live for c in tables[sid][0]
        }
        folders_of = {
            (sid, int(c["concept_ordinal"])): str(c["folder"]) for sid in live for c in tables[sid][0]
        }
        per_run: list[tuple[str, list[VlmRow]]] = []
        run_counts: dict[str, Any] = {}

        def read_runs() -> Iterator[tuple[str, list[dict[str, Any]]]]:
            from .vlm_confirm import check_confirmation_requests

            check_confirmation_requests(request)
            for entry_id, entry_root, entry_set in s.vlm_runs:
                if entry_root is None:
                    calls = _vlm_calls(store, entry_id, entry_set)
                    _check_request(store, entry_id, entry_set, request)
                else:
                    if run_id is None:
                        raise FitInputError(
                            "fit.vlm_runs names another data root: load_cal_inputs needs the fit's run id"
                        )
                    other = _open_run_store(store, config, project_root, entry_root, run_id)
                    try:
                        calls = _vlm_calls(other, entry_id, entry_set)
                        _check_request(other, entry_id, entry_set, request)
                    finally:
                        other.close()
                yield entry_id, calls

        collected = list(read_runs()) if production else read_runs()
        vlm_truth = truth
        vlm_reps: dict[str, tuple[str, str]] = {}
        if production:
            by_occurrence: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
            for _, calls in collected:
                for call in calls:
                    by_occurrence[(call["source_id"], call["relative_path"], call["content_id"])].append(call)
            usable_vlm: set[tuple[str, str]] = set()
            for sid, key, content, item in candidates:
                selected_calls = by_occurrence[(sid, key[1], content)]
                vlm_got, _ = vlm_rows(
                    selected_calls,
                    {sid: {content: item}},
                    keywords_of,
                    data.roles,
                    s.vlm_kind_groups,
                    folders_of=folders_of,
                )
                if vlm_got:
                    usable_vlm.add(key)
            vlm_truth, vlm_reps = _production_truth_for_fit(scenario_rows, candidates, usable_vlm)
            if not router:
                data.folders = {
                    (sid, content): item.folder for sid in live for content, item in vlm_truth[sid].items()
                }
        for entry_id, calls in collected:
            skipped_calls = 0
            if production:
                retained_calls = []
                for call in calls:
                    rep = vlm_reps.get(call["content_id"])
                    if rep is not None and rep != (call["source_id"], call["relative_path"]):
                        skipped_calls += 1
                        continue
                    retained_calls.append(call)
                calls = retained_calls
            run_rows, run_counts[entry_id] = vlm_rows(
                calls,
                vlm_truth,
                keywords_of,
                data.roles,
                s.vlm_kind_groups,
                scoped or None,
                exclusions,
                **({"folders_of": folders_of} if production else {}),
            )
            if skipped_calls:
                run_counts[entry_id]["duplicate_excluded"] = skipped_calls
            per_run.append((entry_id, run_rows))
        data.vlm, merged = merge_runs(per_run)
        # the mode of an answer is the one it was scored in, not the profile's (a first-token role answered by the fallback)
        data.roles, followed = modes_of_answers(data.roles, data.vlm)
        info["calibration"]["vlm_rows"] = {**merged, "per_run_rows": run_counts}
        info["calibration"]["vlm_mode_follows_answers"] = followed
        info["calibration"]["vlm_roles"] = {
            n: {
                "prompt_id": r.prompt_id,
                "revision": r.revision,
                "image_max_side": r.image_max_side,
                "mode": r.mode,
            }
            for n, r in data.roles.items()
        }
    if user_table is not None:
        info["user_verdicts"] = user_table.report(list(scoped.values()))
    if exclusions is not None:
        info["vlm_label_exclusions"] = exclusions.report()
    return data
