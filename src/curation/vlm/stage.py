"""Stage S7: adjudication of the uncertain and partial bands and of candidate concepts by the configured VLM
(docs/stages/S7-vlm.md, VLM_VERIFIER_RULES), over the merged client (`VlmClient`, T-012a to T-012c).

What it asks: per cluster, in the order of the global queue (`routing.priority`, highest first), the own concept for band
`uncertain`, each keyword not present by score for band `partial` (form `per_keyword_calls`), then the candidate concepts,
at most `vlm.max_calls_per_cluster` requests in all. A `general_only` cluster, a cluster of an unhealthy folder (whole-folder
review) and a cluster without a concept are never asked. The queue is cut into chunks of `vlm.stage.chunk_requests`
requests; a chunk is one resumable shard (stage `vlm_calls`, one writer per shard, state file last), and every chunk runs its
requests concurrently through the client's pool, under the shared call budget.

What it never does: threshold a probability (it records the calibrated `p_present`; the decision belongs to S8), send a
request the ledger did not count, turn a request it could not answer into an `absent` (R-001: that request is recorded as
unadjudicated with a reason, and S8 sends it to review), or touch the original image (read only; the client prepares a copy
by `vlm.image_max_side`, decision 89). A request that has no row in `vlm_calls` is unadjudicated too."""

from __future__ import annotations

import dataclasses
import hashlib
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

import pyarrow as pa

from curation.router.artifact import canonical
from curation.router.inputs import digest_parts
from curation.storage import ShardState, Storage
from curation.storage.keys import shard_id_for

from .client import BACKEND_STOP_STATUSES, VlmClient
from .errors import (
    BudgetExhausted,
    BudgetNotSet,
    ImageError,
    LedgerError,
    ProviderRejected,
    ProviderUnavailable,
    QuotaExhausted,
    TransportError,
    VlmError,
)
from .stage_calibration import IMAGE_SOURCE_ORIGINAL, Calibration, CalibrationError, load_calibration
from .stage_prompts import LETTERS, ConceptText, concept_prompt, keyword_prompt
from .stage_settings import KEYWORD_SCORER, SCORER, StageSettings
from .stage_tables import (
    BUDGET_EXHAUSTED,
    CALIBRATION_MISSING,
    CALLS_FILE,
    IMAGE_UNREADABLE,
    INCOMPLETE_LETTERS,
    KIND_CANDIDATE,
    KIND_KEYWORD,
    KIND_OWN,
    LEDGER_CONTENTION,
    PROVIDER_REFUSED,
    PROVIDER_STOPPED,
    PROVIDER_UNAVAILABLE,
    QUOTA_EXHAUSTED,
    REQUEST_REJECTED,
    ST_FAILED,
    ST_NON_LETTER,
    ST_OK,
    ST_REFUSED,
    ST_SCHEMA_INVALID,
    ST_UNADJUDICATED,
    STAGE,
    UNEXPECTED_FAILURE,
    CallRow,
    calls_table,
    row_of,
)
from .types import MODE_FIRST_TOKEN, MODE_STRUCTURED, NON_LETTER_FIRST_TOKEN, REFUSED, SCHEMA_INVALID, Outcome

CODE_VERSION = "vlm_stage.v1"  # bump when a table layout or a rule changes: it enters every stage hash
BACKEND_DOWN = (
    "BACKEND_DOWN"  # protocol-bound: stop reason of a chunk in which no request reached the backend
)
BAND_PARTIAL, BAND_UNCERTAIN, BAND_GENERAL = (
    "partial",
    "uncertain",
    "general_only",
)  # protocol-bound: routing bands
NO_CONFIDENCE = "NO_CONFIDENCE"  # a structured answer whose four confidences sum to zero
BUDGET_NOT_SET = "BUDGET_NOT_SET"


@dataclass(frozen=True, slots=True)
class ConceptInfo:
    folder: str
    text: ConceptText


class StageInputs(Protocol):
    def routing(self) -> tuple[list[pa.Table], str]:
        """The current `routing` tables and a digest of the attempts they come from (`curation.router.read_routing`)."""
        ...

    def concept(self, source_id: str, ordinal: int) -> ConceptInfo:
        """The folder and the words (keywords, description, sibling keywords when the tree has them) of a concept."""
        ...

    def read_image(self, source_id: str, relative_path: str) -> bytes:
        """The bytes of an original image, read only."""
        ...


class StorageStageInputs:
    """The real reader. `concepts(source_id)` returns the S3 `concepts` table of a folder-mode source;
    `siblings(source_id, ordinal)` the keywords of the concept's siblings in the tree (T-010), or nothing."""

    def __init__(
        self,
        store: Storage,
        settings: StageSettings,
        routing: Callable[[], tuple[list[pa.Table], str]],
        concepts: Callable[[str], pa.Table],
        siblings: Callable[[str, int], tuple[str, ...]] | None = None,
    ) -> None:
        self.store, self.settings = store, settings
        self._routing, self._concepts, self._siblings = routing, concepts, siblings
        self._cache: dict[str, dict[int, tuple[str, tuple[str, ...], str | None]]] = {}
        self._views: dict[str, Any] = {}

    def routing(self) -> tuple[list[pa.Table], str]:
        return self._routing()

    def concept(self, source_id: str, ordinal: int) -> ConceptInfo:
        if source_id not in self._cache:
            t = self._concepts(source_id)
            self._cache[source_id] = {
                int(o): (f, tuple(k), d)
                for o, f, k, d in zip(
                    t["concept_ordinal"].to_pylist(),
                    t["folder"].to_pylist(),
                    t["keywords"].to_pylist(),
                    t["description"].to_pylist(),
                    strict=True,
                )
            }
        folder, keywords, description = self._cache[source_id][ordinal]
        sib = self._siblings(source_id, ordinal) if self._siblings is not None else ()
        return ConceptInfo(folder, ConceptText(keywords, description, sib))

    def read_image(self, source_id: str, relative_path: str) -> bytes:
        from curation.decode.run import resolve_root

        if source_id not in self._views:
            self._views[source_id] = self.store.input_view(
                resolve_root(self.store, self.settings.root_of(source_id))
            )
        data: bytes = self._views[source_id].read(relative_path)
        return data


@dataclass(frozen=True, slots=True)
class QueueItem:
    call_id: str
    cluster_id: str
    content_id: str
    source_id: str
    relative_path: str
    kind: str
    concept_source_id: str
    concept_ordinal: int
    keyword_index: int | None
    priority: float | None
    prompt_id: str
    role: str


def call_id_of(
    cluster_id: str, kind: str, source: str, ordinal: int, keyword: int | None, prompt_id: str
) -> str:
    return digest_parts(
        "vlm_call.v1",
        cluster_id,
        kind,
        source,
        str(ordinal),
        "-" if keyword is None else str(keyword),
        prompt_id,
    )[:39]


def build_queue(settings: StageSettings, tables: list[pa.Table]) -> list[QueueItem]:
    """The requests in the order they are asked: clusters by priority (highest first, ties by cluster id), inside a cluster
    the own concept or the keywords not present by score, then the candidates by probability; cut at
    `vlm.max_calls_per_cluster`. Pure: the same routing and settings give the same queue."""
    scorer_prompt = settings.vlm.roles[SCORER].prompt_id
    keyword_prompt_id = settings.vlm.roles[KEYWORD_SCORER].prompt_id
    rows: list[dict[str, Any]] = []
    for t in tables:
        rows.extend(t.to_pylist())
    rows = [r for r in rows if r["band"] != BAND_GENERAL and not r["folder_review"]]
    rows.sort(key=lambda r: (-(r["priority"] if r["priority"] is not None else 1.0), r["cluster_id"]))
    out: list[QueueItem] = []
    for r in rows:
        items: list[
            tuple[str, str, int, int | None, str, str]
        ] = []  # kind, source, ordinal, keyword, prompt, role
        own = r["concept_ordinal"]
        if own is not None and r["band"] == BAND_UNCERTAIN:
            items.append((KIND_OWN, r["source_id"], own, None, scorer_prompt, SCORER))
        if own is not None and r["band"] == BAND_PARTIAL:
            todo = [k for k in r["keyword_p"] if not k["present_by_score"]]
            todo.sort(key=lambda k: (k["p_present"] is None, -(k["p_present"] or 0.0), k["keyword_index"]))
            for k in todo:
                items.append(
                    (KIND_KEYWORD, r["source_id"], own, k["keyword_index"], keyword_prompt_id, KEYWORD_SCORER)
                )
        for c in r["candidates"]:
            items.append((KIND_CANDIDATE, c["source_id"], c["concept_ordinal"], None, scorer_prompt, SCORER))
        for kind, src, ordinal, kw, prompt_id, role in items[: settings.max_calls_per_cluster]:
            out.append(
                QueueItem(
                    call_id=call_id_of(r["cluster_id"], kind, src, ordinal, kw, prompt_id),
                    cluster_id=r["cluster_id"],
                    content_id=r["content_id"],
                    source_id=r["source_id"],
                    relative_path=r["relative_path"],
                    kind=kind,
                    concept_source_id=src,
                    concept_ordinal=ordinal,
                    keyword_index=kw,
                    priority=r["priority"],
                    prompt_id=prompt_id,
                    role=role,
                )
            )
    return out


def _plain(value: Any) -> Any:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def stage_hash(settings: StageSettings, calibration: Calibration) -> str:
    """Everything that changes what a chunk holds: the stage values, the image preparation and its source (decision 89),
    the two roles and their backends' model identity, and the calibration file. Not in it: endpoints, concurrency,
    timeouts, retries and the call budget (how fast or how much, never what an answer means)."""
    v = settings.vlm
    backends = {
        b.name: {
            "provider": b.provider,
            "model_id": b.model_id,
            "revision": b.model_revision,
            "dialect": b.dialect,
            "extra_body": b.extra_body,
            "thinking_off_wire": b.thinking_off_wire,
        }
        for b in v.backends.values()
    }
    body = {
        "stage": STAGE,
        "code_version": CODE_VERSION,
        "chunk_requests": settings.chunk_requests,
        "max_calls_per_cluster": settings.max_calls_per_cluster,
        "keyword_form": settings.keyword_form,
        "keyword_p_min": settings.keyword_p_min,
        "image_max_side": v.image_max_side,
        "image_resample": v.image_resample,
        "image_source": IMAGE_SOURCE_ORIGINAL,
        "roles": _plain(dict(v.roles)),
        "backends": _plain(backends),
        "calibration": calibration.sha256,
    }
    return "sha256:" + hashlib.sha256(canonical(body)).hexdigest()


@dataclass(frozen=True, slots=True)
class Verdict:
    """How one outcome ends: the row's status and reason, whether a resume asks again, and whether it stops the stage."""

    status: str
    reason: str
    retryable: bool
    stop: str | None = None  # the stage stops after this chunk: the reason a later chunk would meet again


def classify(err: Exception) -> Verdict:
    """Decision 138.2 and 138.3: contention and a spent budget are retryable and leave the request unadjudicated; a
    provider stop (401, 402, 403, a final 429) stops the stage; a deterministic per-request rejection is that request's
    recorded failure and stops nothing."""
    if isinstance(err, LedgerError):
        return Verdict(ST_UNADJUDICATED, LEDGER_CONTENTION, True)
    if isinstance(err, BudgetExhausted):
        return Verdict(ST_UNADJUDICATED, BUDGET_EXHAUSTED, True, BUDGET_EXHAUSTED)
    if isinstance(err, BudgetNotSet):  # refused at load, so this is a profile changed under a running stage
        return Verdict(ST_UNADJUDICATED, BUDGET_NOT_SET, True, BUDGET_NOT_SET)
    if isinstance(err, QuotaExhausted):
        return Verdict(ST_UNADJUDICATED, QUOTA_EXHAUSTED, True, QUOTA_EXHAUSTED)
    if isinstance(err, ProviderRejected):
        if err.status in BACKEND_STOP_STATUSES:
            return Verdict(ST_UNADJUDICATED, PROVIDER_STOPPED, True, PROVIDER_STOPPED)
        return Verdict(ST_FAILED, REQUEST_REJECTED, False)
    if isinstance(err, ProviderUnavailable | TransportError):
        return Verdict(ST_UNADJUDICATED, PROVIDER_UNAVAILABLE, True)
    if isinstance(err, ImageError):
        return Verdict(ST_FAILED, IMAGE_UNREADABLE, False)
    if isinstance(err, VlmError):
        return Verdict(ST_FAILED, type(err).__name__.upper(), False)
    return Verdict(ST_FAILED, UNEXPECTED_FAILURE, False)


def _codes(warnings: Any) -> list[str]:
    seen: list[str] = []
    for w in warnings:
        if w.code not in seen:
            seen.append(w.code)
    return seen


def row_from_outcome(
    item: QueueItem,
    folder: str,
    outcome: Outcome,
    settings: StageSettings,
    calibration: Calibration,
) -> tuple[CallRow, Verdict | None]:
    """The `vlm_calls` row of one outcome and, for an error, its verdict (the chunk reads the stop from it)."""
    row = CallRow(
        call_id=item.call_id,
        cluster_id=item.cluster_id,
        content_id=item.content_id,
        source_id=item.source_id,
        relative_path=item.relative_path,
        request_kind=item.kind,
        concept_source_id=item.concept_source_id,
        concept_ordinal=item.concept_ordinal,
        concept_folder=folder,
        keyword_index=item.keyword_index,
        priority=item.priority,
        prompt_id=item.prompt_id,
        status=ST_OK,
        retryable=False,
        attempts_sent=outcome.attempts_sent,
    )
    if outcome.error is not None or outcome.result is None:
        verdict = classify(outcome.error or VlmError("no result and no error"))
        row.status, row.reason, row.retryable = verdict.status, verdict.reason, verdict.retryable
        if verdict.reason is not None:
            row.warnings = [verdict.reason]  # every error row names its reason in the stage warnings too
        return row, verdict
    res = outcome.result
    row.provider, row.model_id, row.scoring_mode = res.provider, res.model_id, res.scoring_mode
    row.request_hash, row.latency_ms = res.request_hash, res.latency_ms
    row.warnings = _codes(res.warnings)
    if res.status == REFUSED:
        row.status, row.reason = ST_REFUSED, PROVIDER_REFUSED
        if PROVIDER_REFUSED not in row.warnings:
            row.warnings.append(PROVIDER_REFUSED)
        return row, None
    if res.status in (SCHEMA_INVALID, NON_LETTER_FIRST_TOKEN):
        row.status = ST_SCHEMA_INVALID if res.status == SCHEMA_INVALID else ST_NON_LETTER
        row.reason = res.status.upper()
        return row, None
    if res.scoring_mode == MODE_FIRST_TOKEN and res.first_token is not None:
        row.incomplete_letters = list(res.first_token.incomplete_letters)
        if res.first_token.p is None:  # a letter missing from the returned logprobs: no exact normaliser
            return _unusable(row, INCOMPLETE_LETTERS), None
        letters = res.first_token.p
        raw = letters["C"] + letters["D"]
    elif res.scoring_mode == MODE_STRUCTURED and res.structured is not None:
        # verbal confidences: stored as given, P_present is their normalised C + D share (never a token probability)
        letters = {x: res.structured.verbal_confidence.get(x, 0.0) for x in LETTERS}
        total = sum(letters.values())
        row.p_a, row.p_b, row.p_c, row.p_d = (letters[x] for x in LETTERS)
        if total <= 0:
            return _unusable(row, NO_CONFIDENCE), None
        raw = (letters["C"] + letters["D"]) / total
    else:
        row.status, row.reason = ST_FAILED, UNEXPECTED_FAILURE
        return row, None
    row.p_a, row.p_b, row.p_c, row.p_d = (letters[x] for x in LETTERS)
    row.raw_p_present = raw
    key = (
        res.scoring_mode,
        res.provider,
        res.model_id,
        item.prompt_id,
        settings.vlm.image_max_side,
        IMAGE_SOURCE_ORIGINAL,
    )
    calibrated = calibration.calibrate(key, raw)
    if calibrated is None:
        row.warnings.append(CALIBRATION_MISSING)
        return _unusable(row, CALIBRATION_MISSING), None
    row.p_present = calibrated
    if item.kind == KIND_KEYWORD:
        row.verified = calibrated >= settings.keyword_p_min
    return row, None


def _unusable(row: CallRow, reason: str) -> CallRow:
    """An answer that cannot be turned into a calibrated probability: unadjudicated, never guessed, not asked again (the
    same answer would come back)."""
    row.status, row.reason, row.retryable = ST_UNADJUDICATED, reason, False
    return row


@dataclass(frozen=True, slots=True)
class ChunkResult:
    shard: str
    status: str  # `done` (written now), `resumed` (committed earlier, nothing to ask again) or `retried`
    n_requests: int
    counts: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class StageSummary:
    stage_hash: str
    chunks: list[ChunkResult]
    n_queued: int
    stopped: str | None  # why the stage stopped before the last chunk, else None
    chunks_not_run: int
    warnings: dict[str, int]  # stage warning code -> number of requests

    def status_counts(self) -> dict[str, int]:
        out: dict[str, int] = defaultdict(int)
        for c in self.chunks:
            for k, v in c.counts.items():
                out[k] += v
        return dict(out)


def _read_rows(store: Storage, state: ShardState) -> list[dict[str, Any]]:
    key = next(f.key for f in state.files if f.key.rpartition("/")[2] == CALLS_FILE)
    return list(store.read_table(state, key).to_pylist())


def run_adjudication(
    store: Storage,
    settings: StageSettings,
    inputs: StageInputs,
    *,
    client: VlmClient | None = None,
) -> StageSummary:
    """Ask the queue, chunk by chunk, and commit each chunk. Returns a summary; a stop (spent budget, refused key, backend
    down) ends the run cleanly after recording the requests of the current chunk as unadjudicated, and the chunks after it
    are not run (a resume runs them)."""
    calibration = load_calibration(store, settings.calibration_artifact)
    for role in (SCORER, KEYWORD_SCORER):
        r = settings.vlm.roles[role]
        backend = settings.vlm.backends[r.backend]
        key = (
            r.mode,
            backend.provider,
            backend.model_id,
            r.prompt_id,
            settings.vlm.image_max_side,
            IMAGE_SOURCE_ORIGINAL,
        )
        if not calibration.has(key):
            raise CalibrationError(
                f"vlm calibration: no entry for role {role!r} {key!r}; a calibration never transfers between modes, "
                "models, prompts or image sizes (run the fit mode for this configuration)"
            )
    shash = stage_hash(settings, calibration)
    tables, routing_digest = inputs.routing()
    queue = build_queue(settings, tables)
    chunks = [queue[i : i + settings.chunk_requests] for i in range(0, len(queue), settings.chunk_requests)]
    own_client = client is None
    active = client if client is not None else VlmClient(settings.vlm, store)
    results: list[ChunkResult] = []
    warnings: dict[str, int] = defaultdict(int)
    stopped: str | None = None
    try:
        for index, items in enumerate(chunks):
            shard = shard_id_for("vlm", str(index))
            digest = digest_parts(routing_digest, str(index), *(i.call_id for i in items))
            verdict = store.resume_check(STAGE, shard, shash, digest)
            carried: dict[str, CallRow] = {}
            status = "done"
            todo = items
            if verdict.done and verdict.state is not None:
                kept = [row_of(r) for r in _read_rows(store, verdict.state)]
                if not any(r.retryable for r in kept):
                    results.append(ChunkResult(shard, "resumed", len(items), _count(kept)))
                    continue
                carried = {r.call_id: r for r in kept if not r.retryable}
                todo = [i for i in items if i.call_id not in carried]
                status = "retried"
            rows, stop = _ask(store, settings, inputs, active, todo, calibration, warnings)
            by_id = {**carried, **{r.call_id: r for r in rows}}
            final = [by_id[i.call_id] for i in items]
            with store.shard_writer(STAGE, shard, shash, digest) as writer:
                writer.write_parquet(CALLS_FILE, calls_table(final, shash))
            results.append(ChunkResult(shard, status, len(items), _count(final)))
            if stop is not None:
                stopped = stop
                break
    finally:
        if own_client:
            active.close()
    return StageSummary(shash, results, len(queue), stopped, len(chunks) - len(results), dict(warnings))


def _count(rows: list[CallRow]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for r in rows:
        out[r.status] += 1
    return dict(out)


def _ask(
    store: Storage,
    settings: StageSettings,
    inputs: StageInputs,
    client: VlmClient,
    items: list[QueueItem],
    calibration: Calibration,
    warnings: dict[str, int],
) -> tuple[list[CallRow], str | None]:
    """Build the requests of `items` (original images read through the storage layer, concepts verbatim), run them
    concurrently and map every outcome to a row. The stop reason is the first one met, or `BACKEND_DOWN` when nothing
    reached the backend successfully and everything that was sent failed on the connection."""
    from .types import VlmRequest

    words: dict[tuple[str, int], ConceptInfo] = {}
    for i in items:
        if (i.concept_source_id, i.concept_ordinal) not in words:
            words[(i.concept_source_id, i.concept_ordinal)] = inputs.concept(
                i.concept_source_id, i.concept_ordinal
            )
    paths = sorted({(i.source_id, i.relative_path) for i in items})

    def fetch(p: tuple[str, str]) -> tuple[bytes | None, str | None]:
        try:
            return inputs.read_image(*p), None
        except (
            Exception
        ) as exc:  # an unreadable original is that request's recorded failure, never a stage stop
            return None, type(exc).__name__

    images = dict(zip(paths, store.map_reads(fetch, paths), strict=True))
    rows: dict[str, CallRow] = {}
    requests: list[VlmRequest] = []
    sendable: list[QueueItem] = []
    for i in items:
        data, problem = images[(i.source_id, i.relative_path)]
        info = words[(i.concept_source_id, i.concept_ordinal)]
        if data is None:
            row = _failed_row(i, info.folder, IMAGE_UNREADABLE)
            row.warnings = [IMAGE_UNREADABLE]
            rows[i.call_id] = row
            warnings[IMAGE_UNREADABLE] += 1
            continue
        role = settings.vlm.roles[i.role]
        structured = role.mode == MODE_STRUCTURED
        if i.kind == KIND_KEYWORD:
            assert i.keyword_index is not None
            kw = info.text.keywords[i.keyword_index]
            prompt = keyword_prompt(info.text, kw, structured=structured)
            fallback = None if structured else keyword_prompt(info.text, kw, structured=True)
        else:
            prompt = concept_prompt(info.text, structured=structured)
            fallback = None if structured else concept_prompt(info.text, structured=True)
        requests.append(
            VlmRequest(
                request_id=i.call_id,
                role=i.role,
                prompt_text=prompt,
                image=data,
                answer_letters=LETTERS,
                fallback_prompt_text=fallback,
            )
        )
        sendable.append(i)
    outcomes = client.run(requests) if requests else []
    stop: str | None = None
    sent = answered = connection_failures = 0
    for i, out in zip(sendable, outcomes, strict=True):
        row, verdict = row_from_outcome(
            i, words[(i.concept_source_id, i.concept_ordinal)].folder, out, settings, calibration
        )
        rows[i.call_id] = row
        for w in row.warnings:
            warnings[w] += 1  # every warning of a row is counted in the stage report
        if verdict is not None and verdict.stop is not None and stop is None:
            stop = verdict.stop
        if out.sent:
            sent += 1
            if out.result is not None:
                answered += 1
            elif isinstance(out.error, ProviderUnavailable | TransportError) and not isinstance(
                out.error, QuotaExhausted
            ):
                connection_failures += 1
    if stop is None and sent > 0 and answered == 0 and connection_failures == sent:
        stop = BACKEND_DOWN
    return [rows[i.call_id] for i in items], stop


def _failed_row(item: QueueItem, folder: str, reason: str) -> CallRow:
    return CallRow(
        call_id=item.call_id,
        cluster_id=item.cluster_id,
        content_id=item.content_id,
        source_id=item.source_id,
        relative_path=item.relative_path,
        request_kind=item.kind,
        concept_source_id=item.concept_source_id,
        concept_ordinal=item.concept_ordinal,
        concept_folder=folder,
        keyword_index=item.keyword_index,
        priority=item.priority,
        prompt_id=item.prompt_id,
        status=ST_FAILED,
        retryable=False,
        attempts_sent=0,
        reason=reason,
    )
