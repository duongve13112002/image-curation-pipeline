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

from .answer_modes import expected_modes_of
from .chunk_sets import chunk_marker_shard, chunk_shard_id
from .client import BACKEND_STOP_STATUSES, VlmClient
from .errors import (
    BudgetExhausted,
    BudgetNotSet,
    CapabilityMismatch,
    CredentialError,
    ImageError,
    ImageTransportUnsupported,
    LedgerError,
    MalformedResponse,
    ProviderRejected,
    ProviderUnavailable,
    QuotaExhausted,
    TransportError,
    UnexpectedFailure,
    VlmConfigError,
    VlmError,
)
from .stage_answers import LAYOUT as ANSWER_LAYOUT
from .stage_answers import Answer, AnswerStore
from .stage_calibration import IMAGE_SOURCE_ORIGINAL, Calibration, CalibrationError, Key, load_calibration
from .stage_prompts import LETTERS, ConceptText, concept_prompt, keyword_prompt
from .stage_settings import (
    KEYWORD_SCORER,
    REQUEST_KINDS,
    ROLE_OF_KIND,
    SCORER,
    TOP_CANDIDATE,
    StageSettings,
)
from .stage_tables import (
    BUDGET_EXHAUSTED,
    CALIBRATION_MISSING,
    CALLS_FILE,
    CAPABILITY_MISMATCH,
    CLIENT_CONFIG,
    CLIENT_ERROR,
    IMAGE_READ_FAILED,
    IMAGE_UNDECODABLE,
    INCOMPLETE_LETTERS,
    KIND_CANDIDATE,
    KIND_KEYWORD,
    KIND_OWN,
    LEDGER_CONTENTION,
    MALFORMED_RESPONSE,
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
from .types import (
    MODE_FIRST_TOKEN,
    MODE_STRUCTURED,
    NON_LETTER_FIRST_TOKEN,
    REFUSED,
    SCHEMA_INVALID,
    Outcome,
    VlmRequest,
)

CODE_VERSION = "vlm_stage.v5"  # bump when a table layout or a rule changes: it enters every stage hash (v5: `vlm_calls.ask_key`)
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
        if source_id not in self._views:
            self._views[source_id] = self.store.input_view(
                self.settings.root_of(source_id), what=f"input.sources[{source_id}].root"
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


PROBE_DOMAIN = (
    "vlm_probe.v1"  # protocol-bound: the domain of the seeded probe draws (a new rule is a new domain)
)
PROBE_OTHER, PROBE_OTHER_CONCEPT, PROBE_OTHER_KEYWORD, PROBE_OWN, PROBE_OWN_KEYWORD = (
    "other",
    "other_concept",
    "other_keyword",
    "own",
    "own_keyword",
)  # protocol-bound: the tags that keep the draws of one cluster independent of each other


def _unit(seed: int, tag: str, cluster_id: str) -> float:
    """A seeded draw in [0, 1) of (seed, tag, cluster): pure (no shared random state), so the queue does not depend on the
    order clusters are visited or on a resume."""
    digest = hashlib.sha256(f"{PROBE_DOMAIN}|{seed}|{tag}|{cluster_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def _pick(seed: int, tag: str, cluster_id: str, n: int) -> int:
    return min(n - 1, int(_unit(seed, tag, cluster_id) * n))


def _concepts_by_source(rows: list[dict[str, Any]]) -> dict[str, list[int]]:
    """The concept ordinals the routing mentions per source (own concepts and candidates): the structural pool of a seeded
    draw, sorted so that the draw is stable."""
    found: dict[str, set[int]] = defaultdict(set)
    for r in rows:
        if r["concept_ordinal"] is not None:
            found[r["source_id"]].add(r["concept_ordinal"])
        for c in r["candidates"]:
            found[c["source_id"]].add(c["concept_ordinal"])
    return {s: sorted(v) for s, v in found.items()}


def _other_concept(
    settings: StageSettings, r: dict[str, Any], pool: dict[str, list[int]]
) -> tuple[str, int] | None:
    """The concept a calibration probe asks about instead of the own one: the cluster's top-ranked candidate other than the
    own concept (`top_candidate`, S6's ranking), or, with `seeded_concept` or when it has no candidate, a seeded draw among
    the concepts of its source other than the own one. None when there is none."""
    p = settings.probes
    own = (r["source_id"], r["concept_ordinal"]) if r["concept_ordinal"] is not None else None
    if p.other_keyword_source == TOP_CANDIDATE:
        for c in r["candidates"]:
            if (c["source_id"], c["concept_ordinal"]) != own:
                return c["source_id"], c["concept_ordinal"]
    others = [o for o in pool.get(r["source_id"], []) if (r["source_id"], o) != own]
    if not others:
        return None
    return r["source_id"], others[_pick(p.seed, PROBE_OTHER_CONCEPT, r["cluster_id"], len(others))]


def _probe_items(
    settings: StageSettings,
    rows: list[dict[str, Any]],
    keywords_of: Callable[[str, int], int],
    taken: set[str],
) -> list[QueueItem]:
    """The extra keyword requests of a calibration collection (decision 260): per cluster a seeded share asks one keyword of
    ANOTHER concept (a construction negative for the keyword kind) and a seeded share one keyword of its OWN concept (a
    gold-present positive). Extra to `vlm.max_calls_per_cluster`; a request the routed queue already holds is not repeated."""
    p = settings.probes
    keyword_prompt_id = settings.vlm.roles[KEYWORD_SCORER].prompt_id
    pool = _concepts_by_source(rows)
    out: list[QueueItem] = []

    def add(r: dict[str, Any], source: str, ordinal: int, keyword: int) -> None:
        call_id = call_id_of(r["cluster_id"], KIND_KEYWORD, source, ordinal, keyword, keyword_prompt_id)
        if call_id in taken:
            return
        taken.add(call_id)
        out.append(
            QueueItem(
                call_id=call_id,
                cluster_id=r["cluster_id"],
                content_id=r["content_id"],
                source_id=r["source_id"],
                relative_path=r["relative_path"],
                kind=KIND_KEYWORD,
                concept_source_id=source,
                concept_ordinal=ordinal,
                keyword_index=keyword,
                priority=r["priority"],
                prompt_id=keyword_prompt_id,
                role=KEYWORD_SCORER,
            )
        )

    for r in rows:
        cid = r["cluster_id"]
        if p.other_keyword_fraction > 0 and _unit(p.seed, PROBE_OTHER, cid) < p.other_keyword_fraction:
            target = _other_concept(settings, r, pool)
            n = keywords_of(*target) if target is not None else 0
            if target is not None and n > 0:
                add(r, target[0], target[1], _pick(p.seed, PROBE_OTHER_KEYWORD, cid, n))
        if p.own_keyword_fraction > 0 and _unit(p.seed, PROBE_OWN, cid) < p.own_keyword_fraction:
            n_own = r["n_keywords"] or 0
            if r["concept_ordinal"] is not None and n_own > 0:
                add(r, r["source_id"], r["concept_ordinal"], _pick(p.seed, PROBE_OWN_KEYWORD, cid, n_own))
    return out


def build_queue(
    settings: StageSettings,
    tables: list[pa.Table],
    keywords_of: Callable[[str, int], int] | None = None,
) -> list[QueueItem]:
    """The requests in the order they are asked: clusters by priority (highest first, ties by cluster id), inside a cluster
    the own concept or the keywords (all of them unless `router.keyword_auto_accept` keeps the ones present by score), then the candidates by probability; cut at
    `vlm.max_calls_per_cluster`. Pure: the same routing and settings give the same queue.

    With `vlm.stage.calibration_probes` on (a calibration collection only), the probe requests of `_probe_items` follow the
    routed ones, in the same cluster order: the routed queue stays an exact prefix, so S8 rebuilds it without probes, and a
    collection with probes resumes the chunks of one without. `keywords_of(source, ordinal)` gives a concept's keyword count
    and is required then (a probe asks about a concept the routing holds no keyword count for)."""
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
            # switch off (decision 210): score alone never keeps a keyword, so every keyword is asked
            todo = [k for k in r["keyword_p"] if not (settings.keyword_auto_accept and k["present_by_score"])]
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
    if settings.probes.enabled:
        if keywords_of is None:
            raise ValueError(
                "build_queue: calibration probes are on, so keywords_of(source, ordinal) is required"
            )
        out += _probe_items(settings, rows, keywords_of, {i.call_id for i in out})
    return out


def _plain(value: Any) -> Any:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def backend_identity(b: Any) -> dict[str, Any]:
    """What a backend contributes to what an answer means: never its endpoints, concurrency, timeouts, retries or budget
    (how fast or how much, not what an answer means)."""
    return {
        "provider": b.provider,
        "model_id": b.model_id,
        "revision": b.model_revision,
        "dialect": b.dialect,
        "accepted_image_formats": sorted(
            b.accepted_image_formats
        ),  # decides which bytes the image is sent as
        "extra_body": b.extra_body,
        "thinking_off_wire": b.thinking_off_wire,
        "capability_probe": b.capability_probe,
        "logprobs": b.logprobs,  # T-LOGPROBFB: decides the scoring mode, so an answer of one value is not another's
        "structured_max_tokens": b.structured_max_tokens,  # the limit of every structured request
    }


def stage_hash(settings: StageSettings, calibration: Calibration) -> str:
    """Everything that changes what the `vlm_calls` view holds: the stage values, the image preparation and its source
    (decision 89), the two roles and their backends' identity, and the calibration file. It decides only whether a chunk
    of the view is rebuilt; an answer is never asked again because of it (the answer store has its own key)."""
    v = settings.vlm
    body = {
        "stage": STAGE,
        "code_version": CODE_VERSION,
        "chunk_requests": settings.chunk_requests,
        "max_calls_per_cluster": settings.max_calls_per_cluster,
        "keyword_form": settings.keyword_form,
        "keyword_p_min": settings.keyword_p_min,
        "keyword_auto_accept": settings.keyword_auto_accept,
        "image_max_side": v.image_max_side,
        "image_resample": v.image_resample,
        "max_image_pixels": v.max_image_pixels,  # decides which images are refused, so which rows exist
        "image_source": IMAGE_SOURCE_ORIGINAL,
        "roles": _plain(dict(v.roles)),
        "backends": _plain({b.name: backend_identity(b) for b in v.backends.values()}),
        "calibration": calibration.sha256,
        "calibration_kinds": dict(settings.calibration_kinds),  # which entry each request kind reads
    }
    if (
        settings.probes.enabled
    ):  # only while on: a production run keeps the stage hash it had before the probes existed
        p = settings.probes
        body["calibration_probes"] = {
            "seed": p.seed,
            "other_keyword_fraction": p.other_keyword_fraction,
            "own_keyword_fraction": p.own_keyword_fraction,
            "other_keyword_source": p.other_keyword_source,
            "domain": PROBE_DOMAIN,
        }
    return "sha256:" + hashlib.sha256(canonical(body)).hexdigest()


def calibration_key(
    settings: StageSettings, kind: str, scoring_mode: str, provider: str, model_id: str
) -> Key:
    """The exact key of a calibration entry (never a neighbour's): mode, provider, model id and revision, prompt id,
    `vlm.image_max_side`, the image source and the calibration group of the request kind (`vlm.stage.calibration_kinds`);
    the role, so the prompt, is the kind's (`ROLE_OF_KIND`)."""
    role = settings.vlm.roles[ROLE_OF_KIND[kind]]
    return (
        scoring_mode,
        provider,
        model_id,
        settings.vlm.backends[role.backend].model_revision,
        role.prompt_id,
        settings.vlm.image_max_side,
        IMAGE_SOURCE_ORIGINAL,
        settings.group_of(kind),
    )


def prompts_of(settings: StageSettings, item: QueueItem, info: ConceptInfo) -> tuple[str, str | None]:
    """The prompt of a request and, for a first-token role, the structured-form prompt of the client's fallback."""
    structured = settings.vlm.roles[item.role].mode == MODE_STRUCTURED
    if item.kind == KIND_KEYWORD:
        assert item.keyword_index is not None
        kw = info.text.keywords[item.keyword_index]
        return keyword_prompt(info.text, kw, structured=structured), (
            None if structured else keyword_prompt(info.text, kw, structured=True)
        )
    return concept_prompt(info.text, structured=structured), (
        None if structured else concept_prompt(info.text, structured=True)
    )


def _text_hash(text: str | None) -> str | None:
    return None if text is None else hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()


def ask_key_of(settings: StageSettings, item: QueueItem, info: ConceptInfo) -> str:
    """The key of an answer: exactly what the request asks (prompt text, image identity and preparation, role and backend
    identity). Interpretation (calibration, limits) and position in the queue are not part of it."""
    role = settings.vlm.roles[item.role]
    prompt, fallback = prompts_of(settings, item, info)
    body = {
        "layout": ANSWER_LAYOUT,
        "role": _plain(role),
        "backend": backend_identity(settings.vlm.backends[role.backend]),
        "prompt": _text_hash(prompt),
        "fallback_prompt": _text_hash(fallback),
        "letters": list(LETTERS),
        "content_id": item.content_id,
        "image": {
            "max_side": settings.vlm.image_max_side,
            "resample": settings.vlm.image_resample,
            "source": IMAGE_SOURCE_ORIGINAL,
        },
    }
    return "sha256:" + hashlib.sha256(canonical(body)).hexdigest()


@dataclass(frozen=True, slots=True)
class Verdict:
    """How one outcome ends: the row's status and reason, whether a resume asks again, and whether it stops the stage."""

    status: str
    reason: str
    retryable: bool
    stop: str | None = None  # the stage stops after this wave: the reason a later one would meet again


def classify(err: Exception) -> Verdict:
    """Decision 138.2 and 138.3 and the fix round 1 table: contention and a spent budget are retryable and leave the request
    unadjudicated; a provider stop (401, 402, 403, a final 429) stops the stage; a deterministic per-request rejection is
    that request's recorded failure and stops nothing; an error that comes from the profile or the credential is retryable
    and stops the stage (every request would meet it)."""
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
    if isinstance(err, CapabilityMismatch):
        return Verdict(ST_UNADJUDICATED, CAPABILITY_MISMATCH, True, CAPABILITY_MISMATCH)
    if isinstance(err, ImageTransportUnsupported | CredentialError | VlmConfigError):
        return Verdict(ST_UNADJUDICATED, CLIENT_CONFIG, True, CLIENT_CONFIG)
    if isinstance(err, ImageError):
        return Verdict(ST_FAILED, IMAGE_UNDECODABLE, False)
    if isinstance(err, MalformedResponse):
        return Verdict(ST_FAILED, MALFORMED_RESPONSE, False)
    if isinstance(err, UnexpectedFailure):
        return Verdict(ST_FAILED, UNEXPECTED_FAILURE, False)
    if isinstance(err, VlmError):
        return Verdict(ST_FAILED, CLIENT_ERROR, False)
    return Verdict(ST_FAILED, UNEXPECTED_FAILURE, False)


def _codes(warnings: Any) -> list[str]:
    seen: list[str] = []
    for w in warnings:
        if w.code not in seen:
            seen.append(w.code)
    return seen


@dataclass(frozen=True, slots=True)
class Result:
    """What one request came to in a wave: a final answer (stored), or a retryable verdict (never stored)."""

    answer: Answer | None
    verdict: Verdict | None
    attempts_sent: int


def result_of(ask_key: str, outcome: Outcome) -> Result:
    """The raw, calibration-free record of one outcome."""
    if outcome.error is not None or outcome.result is None:
        verdict = classify(outcome.error or VlmError("no result and no error"))
        if verdict.retryable:
            return Result(None, verdict, outcome.attempts_sent)
        detail = outcome.error.detail if isinstance(outcome.error, ProviderRejected) else None
        answer = Answer(
            ask_key, ST_FAILED, outcome.attempts_sent, reason=verdict.reason, reason_detail=detail
        )
        return Result(answer, verdict, outcome.attempts_sent)
    res = outcome.result
    common: dict[str, Any] = {
        "attempts_sent": outcome.attempts_sent,
        "provider": res.provider,
        "model_id": res.model_id,
        "scoring_mode": res.scoring_mode,
        "request_hash": res.request_hash,
        "latency_ms": res.latency_ms,
        "warnings": tuple(_codes(res.warnings)),
        "usage_input_tokens": res.tokens.input,
        "usage_output_tokens": res.tokens.output,
        "usage_thinking_tokens": res.tokens.thinking,
    }
    if res.status == REFUSED:
        return Result(Answer(ask_key, ST_REFUSED, **common), None, outcome.attempts_sent)
    if res.status in (SCHEMA_INVALID, NON_LETTER_FIRST_TOKEN):
        status = ST_SCHEMA_INVALID if res.status == SCHEMA_INVALID else ST_NON_LETTER
        return Result(
            Answer(ask_key, status, reason=res.status.upper(), **common), None, outcome.attempts_sent
        )
    letters: dict[str, float | None]
    incomplete: tuple[str, ...] = ()
    if res.scoring_mode == MODE_FIRST_TOKEN and res.first_token is not None:
        incomplete = tuple(res.first_token.incomplete_letters)
        p = res.first_token.p  # None: a letter is missing from the returned logprobs, no exact normaliser
        letters = {x: (None if p is None else p[x]) for x in LETTERS}
    elif res.scoring_mode == MODE_STRUCTURED and res.structured is not None:
        # verbal confidences, stored as given; they are not token probabilities
        letters = {x: res.structured.verbal_confidence.get(x, 0.0) for x in LETTERS}
    else:
        return Result(
            Answer(ask_key, ST_FAILED, reason=UNEXPECTED_FAILURE, **common), None, outcome.attempts_sent
        )
    answer = Answer(
        ask_key,
        ST_OK,
        p_a=letters["A"],
        p_b=letters["B"],
        p_c=letters["C"],
        p_d=letters["D"],
        incomplete_letters=incomplete,
        **common,
    )
    return Result(answer, None, outcome.attempts_sent)


def _row(item: QueueItem, folder: str, status: str, attempts_sent: int) -> CallRow:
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
        status=status,
        retryable=False,
        attempts_sent=attempts_sent,
    )


def row_from_error(item: QueueItem, folder: str, verdict: Verdict, attempts_sent: int) -> CallRow:
    """A retryable outcome: no answer exists, the reason is the row's and its warning."""
    row = _row(item, folder, verdict.status, attempts_sent)
    row.reason, row.retryable, row.warnings = verdict.reason, verdict.retryable, [verdict.reason]
    return row


def row_from_answer(
    item: QueueItem, folder: str, a: Answer, settings: StageSettings, calibration: Calibration
) -> CallRow:
    """The `vlm_calls` row of a stored answer. The calibration and the keyword limit are applied here, at read time."""
    row = _row(item, folder, a.status, a.attempts_sent)
    row.provider, row.model_id, row.scoring_mode = a.provider, a.model_id, a.scoring_mode
    row.request_hash, row.latency_ms = a.request_hash, a.latency_ms
    row.warnings = list(a.warnings)
    if a.status == ST_FAILED:
        row.reason, row.reason_detail = a.reason, a.reason_detail
        if a.reason is not None:
            row.warnings = [a.reason]
        return row
    if a.status == ST_REFUSED:
        row.reason = PROVIDER_REFUSED
        if PROVIDER_REFUSED not in row.warnings:
            row.warnings.append(PROVIDER_REFUSED)
        return row
    if a.status in (ST_SCHEMA_INVALID, ST_NON_LETTER):
        row.reason = a.reason
        return row
    row.incomplete_letters = list(a.incomplete_letters)
    row.p_a, row.p_b, row.p_c, row.p_d = a.p_a, a.p_b, a.p_c, a.p_d
    letters = [a.p_a, a.p_b, a.p_c, a.p_d]
    if a.scoring_mode == MODE_FIRST_TOKEN:
        if any(p is None for p in letters):  # a letter missing from the logprobs: no exact normaliser
            return _unusable(row, INCOMPLETE_LETTERS)
        assert a.p_c is not None and a.p_d is not None
        raw = a.p_c + a.p_d
    elif a.scoring_mode == MODE_STRUCTURED and None not in letters:
        total = sum(p for p in letters if p is not None)
        if total <= 0:
            return _unusable(row, NO_CONFIDENCE)
        assert a.p_c is not None and a.p_d is not None
        raw = (a.p_c + a.p_d) / total  # the normalised C + D share of the verbal confidences
    else:
        row.status, row.reason = ST_FAILED, UNEXPECTED_FAILURE
        return row
    row.raw_p_present = raw
    assert a.scoring_mode is not None and a.provider is not None and a.model_id is not None
    calibrated = calibration.calibrate(
        calibration_key(settings, item.kind, a.scoring_mode, a.provider, a.model_id), raw
    )
    if calibrated is None:
        row.warnings.append(CALIBRATION_MISSING)
        return _unusable(row, CALIBRATION_MISSING)
    row.p_present = calibrated
    if item.kind == KIND_KEYWORD:
        row.verified = calibrated >= settings.keyword_p_min
    return row


def _unusable(row: CallRow, reason: str) -> CallRow:
    """An answer that cannot be turned into a calibrated probability: unadjudicated, never guessed, not asked again (the
    same answer would come back; the stored raw answer is read again when a calibration for its mode exists)."""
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
    warnings: dict[str, int]  # stage warning code -> number of rows of the chunks written in this run
    n_asked: int = 0  # requests handed to the client in this run (answers found in the store are not asked)
    n_sent: int = 0  # attempts that left the client (a retry counts, a request the ledger refused does not)
    n_unreadable: int = 0  # rows written in this run because the original could not be read (retryable)
    unreadable_sources: tuple[str, ...] = ()  # the source ids of those rows, sorted, never a path
    n_rejected: int = (
        0  # rows written in this run that a provider rejected for good (`vlm_calls.reason_detail`)
    )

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
    """Ask the queue, chunk by chunk, and commit each chunk as a view of the answer store. Every wave of requests is
    stored as soon as it returns; a request whose answer is stored is never asked again, whatever changed in S6, the
    calibration or the limits. A stop (spent budget, refused key, backend down, a configuration error) ends the run
    cleanly after storing what the current wave answered and recording the rest of the chunk as unadjudicated; the chunks
    after it are not run (a resume runs them)."""
    calibration = load_calibration(store, settings.calibration_artifact)
    for kind in (
        REQUEST_KINDS
    ):  # every configured kind needs its own entry, whether or not the queue asks it (T-VLMKINDS)
        r = settings.vlm.roles[ROLE_OF_KIND[kind]]
        backend = settings.vlm.backends[r.backend]
        modes = expected_modes_of(r, backend)  # the mode(s) the answers will carry, not the configured one
        entry_keys = [calibration_key(settings, kind, m, backend.provider, backend.model_id) for m in modes]
        if not any(calibration.has(k) for k in entry_keys):
            raise CalibrationError(
                f"vlm calibration: no entry for the {kind!r} requests (group "
                f"{settings.group_of(kind)!r}, role {ROLE_OF_KIND[kind]!r}) {entry_keys[0]!r} (answer mode(s) expected: "
                f"{', '.join(modes)}); a calibration never transfers "
                "between modes, models, prompts, image sizes or request kinds (run the fit mode for this configuration, "
                "or name the same group for kinds that may share a map in vlm.stage.calibration_kinds)"
            )
    shash = stage_hash(settings, calibration)
    tables, routing_digest = inputs.routing()
    queue = build_queue(
        settings, tables, lambda source, ordinal: len(inputs.concept(source, ordinal).text.keywords)
    )
    chunks = [queue[i : i + settings.chunk_requests] for i in range(0, len(queue), settings.chunk_requests)]
    answers = AnswerStore(store)
    wave_size = max(
        1, sum(b.max_concurrency for b in settings.vlm.backends.values())
    )  # the client's pool width
    own_client = client is None
    active = client if client is not None else VlmClient(settings.vlm, store)
    results: list[ChunkResult] = []
    warnings: dict[str, int] = defaultdict(int)
    infos: dict[tuple[str, int], ConceptInfo] = {}
    stopped: str | None = None
    n_asked = n_sent = n_rejected = 0
    unreadable: dict[str, int] = defaultdict(int)
    try:
        if settings.chunk_set is not None:
            # T-VLMFITP3: the marker is committed before chunk 0, so a budget stop at chunk 0 still leaves a readable set
            marker_digest = digest_parts("vlm.chunk_set.marker", settings.chunk_set)
            marker_shard = chunk_marker_shard(settings.chunk_set)
            if not store.resume_check(STAGE, marker_shard, shash, marker_digest).done:
                with store.shard_writer(STAGE, marker_shard, shash, marker_digest):
                    pass  # a state without files: its existence is the whole content
        for index, items in enumerate(chunks):
            shard = chunk_shard_id(settings.chunk_set, index)
            for i in items:
                if (i.concept_source_id, i.concept_ordinal) not in infos:
                    infos[(i.concept_source_id, i.concept_ordinal)] = inputs.concept(
                        i.concept_source_id, i.concept_ordinal
                    )
            keys = {
                i.call_id: ask_key_of(settings, i, infos[(i.concept_source_id, i.concept_ordinal)])
                for i in items
            }
            digest = digest_parts(
                routing_digest,
                str(index),
                *(
                    f"{i.call_id}|{keys[i.call_id]}|{infos[(i.concept_source_id, i.concept_ordinal)].folder}"
                    for i in items
                ),
            )
            verdict = store.resume_check(STAGE, shard, shash, digest)
            status = "done"
            if verdict.done and verdict.state is not None:
                kept = [row_of(r) for r in _read_rows(store, verdict.state)]
                if not any(r.retryable for r in kept):
                    results.append(ChunkResult(shard, "resumed", len(items), _count(kept)))
                    continue
                status = "retried"
            answers.load()
            rows: dict[str, CallRow] = {}
            todo: list[QueueItem] = []
            for i in items:
                stored = answers.get(keys[i.call_id])
                if stored is None:
                    todo.append(i)
                else:
                    rows[i.call_id] = row_from_answer(
                        i,
                        infos[(i.concept_source_id, i.concept_ordinal)].folder,
                        stored,
                        settings,
                        calibration,
                    )
            asked, stop, n, sent = _ask_in_waves(
                store, settings, inputs, active, answers, todo, keys, infos, wave_size
            )
            n_asked += n
            n_sent += sent
            for i in todo:
                row = asked[i.call_id]
                rows[i.call_id] = (
                    row_from_answer(
                        i, infos[(i.concept_source_id, i.concept_ordinal)].folder, row, settings, calibration
                    )
                    if isinstance(row, Answer)
                    else row
                )
            final = [rows[i.call_id] for i in items]
            for i, final_row in zip(items, final, strict=True):
                # the key the answer store was keyed with (`ask_key_of`), never a copy of that function
                final_row.ask_key = keys[i.call_id]
            for final_row in final:
                for w in final_row.warnings:
                    warnings[w] += 1  # every warning of a row is counted in the stage report
                if final_row.reason == IMAGE_READ_FAILED:
                    unreadable[final_row.source_id] += 1
                if final_row.reason == REQUEST_REJECTED and final_row.reason_detail is not None:
                    n_rejected += 1
            with store.shard_writer(STAGE, shard, shash, digest) as writer:
                writer.write_parquet(CALLS_FILE, calls_table(final, shash))
            results.append(ChunkResult(shard, status, len(items), _count(final)))
            if stop is not None:
                stopped = stop
                break
    finally:
        if own_client:
            active.close()
    return StageSummary(
        shash,
        results,
        len(queue),
        stopped,
        len(chunks) - len(results),
        dict(warnings),
        n_asked,
        n_sent,
        sum(unreadable.values()),
        tuple(sorted(unreadable)),
        n_rejected,
    )


def _count(rows: list[CallRow]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for r in rows:
        out[r.status] += 1
    return dict(out)


def _ask_in_waves(
    store: Storage,
    settings: StageSettings,
    inputs: StageInputs,
    client: VlmClient,
    answers: AnswerStore,
    todo: list[QueueItem],
    keys: dict[str, str],
    infos: dict[tuple[str, int], ConceptInfo],
    wave_size: int,
) -> tuple[dict[str, Any], str | None, int, int]:
    """Ask `todo` in waves of the client's pool width, storing each wave's final answers before the next wave starts.
    Returns, per call id, either the stored `Answer` or a retryable row; the stop reason; the number of requests
    handed to the client; the number of attempts that left it. A request whose ask key repeats inside `todo` is
    asked once."""
    leaders: dict[str, QueueItem] = {}
    for i in todo:
        leaders.setdefault(keys[i.call_id], i)
    order = list(leaders.items())
    by_key: dict[str, Result] = {}
    stop: str | None = None
    n_asked = n_sent = 0
    for start in range(0, len(order), wave_size):
        if stop is not None:
            break
        wave = order[start : start + wave_size]
        wave_results, stop, handed, sent = _run_wave(store, settings, inputs, client, wave, infos)
        n_asked += handed
        n_sent += sent
        answers.put([r.answer for r in wave_results.values() if r.answer is not None])
        by_key.update(wave_results)
    out: dict[str, Any] = {}
    reason = None if stop is None else (PROVIDER_UNAVAILABLE if stop == BACKEND_DOWN else stop)
    for i in todo:
        folder = infos[(i.concept_source_id, i.concept_ordinal)].folder
        res = by_key.get(keys[i.call_id])
        if (
            res is None
        ):  # not asked: the stage stopped before this wave (or a duplicate of a request that was not asked)
            assert reason is not None
            out[i.call_id] = row_from_error(i, folder, Verdict(ST_UNADJUDICATED, reason, True), 0)
        elif res.answer is not None:
            stored = answers.get(keys[i.call_id])
            out[i.call_id] = stored if stored is not None else res.answer
        else:
            assert res.verdict is not None
            out[i.call_id] = row_from_error(i, folder, res.verdict, res.attempts_sent)
    return out, stop, n_asked, n_sent


def _run_wave(
    store: Storage,
    settings: StageSettings,
    inputs: StageInputs,
    client: VlmClient,
    wave: list[tuple[str, QueueItem]],
    infos: dict[tuple[str, int], ConceptInfo],
) -> tuple[dict[str, Result], str | None, int, int]:
    """Build the requests of one wave (the originals are read through the storage layer, read only, and only for this
    wave), run them concurrently and map every outcome. The stop reason is the first one met, or `BACKEND_DOWN` when
    nothing reached the backend successfully and everything sent failed on the connection. The counts are the requests
    handed to the client and the attempts that left it (the ledger refuses some handed requests, so they differ)."""
    paths = sorted({(i.source_id, i.relative_path) for _, i in wave})

    def fetch(p: tuple[str, str]) -> tuple[bytes | None, str | None]:
        try:
            return inputs.read_image(*p), None
        except Exception as exc:  # a failed read is that request's retryable failure, never a stage stop
            return None, type(exc).__name__

    images = dict(zip(paths, store.map_reads(fetch, paths), strict=True))
    out: dict[str, Result] = {}
    requests: list[VlmRequest] = []
    sendable: list[tuple[str, QueueItem]] = []
    for key, i in wave:
        data, _problem = images[(i.source_id, i.relative_path)]
        if data is None:
            out[key] = Result(None, Verdict(ST_UNADJUDICATED, IMAGE_READ_FAILED, True), 0)
            continue
        prompt, fallback = prompts_of(settings, i, infos[(i.concept_source_id, i.concept_ordinal)])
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
        sendable.append((key, i))
    outcomes = client.run(requests) if requests else []
    stop: str | None = None
    sent = answered = connection_failures = attempts = 0
    for (key, _i), out_i in zip(sendable, outcomes, strict=True):
        result = result_of(key, out_i)
        out[key] = result
        if result.verdict is not None and result.verdict.stop is not None and stop is None:
            stop = result.verdict.stop
        attempts += out_i.attempts_sent
        if out_i.sent:
            sent += 1
            if out_i.result is not None:
                answered += 1
            elif isinstance(out_i.error, ProviderUnavailable | TransportError) and not isinstance(
                out_i.error, QuotaExhausted
            ):
                connection_failures += 1
    if stop is None and sent > 0 and answered == 0 and connection_failures == sent:
        stop = BACKEND_DOWN
    return out, stop, len(requests), attempts
