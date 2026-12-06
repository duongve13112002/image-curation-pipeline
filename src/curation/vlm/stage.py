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
import logging
from collections import defaultdict, deque
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Protocol

import pyarrow as pa

from curation import cancel
from curation.router.artifact import canonical
from curation.router.inputs import digest_parts
from curation.storage import ShardState, Storage
from curation.storage.completion import Completion, StopClock

from .answer_modes import expected_modes_of
from .chunk_sets import (
    ROUTING_PART,
    chunk_extent_digest,
    chunk_extent_shard,
    chunk_marker_shard,
    chunk_shard_id,
)
from .client import BACKEND_STOP_STATUSES, Dispatch, VlmClient, check_requests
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
    RequestTooLarge,
    TransportError,
    UnexpectedFailure,
    VlmConfigError,
    VlmError,
)
from .stage_answers import LAYOUT as ANSWER_LAYOUT
from .stage_answers import Answer, AnswerStore
from .stage_calibration import (
    IMAGE_SOURCE_ORIGINAL,
    PART_CALIBRATION,
    PART_REQUEST,
    PART_USE,
    USE_ADJUDICATE,
    VLM_DIGEST_KEY,
    Calibration,
    CalibrationError,
    Key,
    at_or_above,
    check_binding,
    load_calibration,
    use_digest,
)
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
    CALIBRATION_COLLECT,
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

_log = logging.getLogger(__name__)

# bump when a table layout or a rule changes: it enters every stage hash (v5: `vlm_calls.ask_key`; v6: T-KWFIX, the
# keyword `verified` rule counts a value one rounding error below `p_min` at the cut, `cuts.at_or_above`)
CODE_VERSION = "vlm_stage.v6"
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
        """The current `routing` tables and a digest of the attempts they come from (`curation.router.RoutingReader`: it refuses an index built for other
        sources than the profile's and pins the attempt it checked)."""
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
    if settings.kinds_filtered:
        # T-KWHOLD (decision 563): a collection that sends only the listed kinds keeps the requests the full queue holds
        # of them (after the per-cluster cut), so a keyword-only run asks exactly the keyword questions a full run asks
        out = [i for i in out if i.kind in settings.request_kinds]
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
        "accepted_image_formats": (
            sorted(b.accepted_image_formats) if b.accepted_image_formats is not None else None
        ),  # decides which bytes the image is sent as
        "extra_body": b.extra_body,
        "thinking_off_wire": b.thinking_off_wire,
        # `sampling_fields` is left out on purpose (T-VLMKEY): it only lists which role sampling keys the loader accepts;
        # the values a request sends are the role's `sampling`, which the role part of every key already holds
        "capability_probe": b.capability_probe,
        "logprobs": b.logprobs,  # T-LOGPROBFB: decides the scoring mode, so an answer of one value is not another's
        "structured_max_tokens": b.structured_max_tokens,  # the limit of every structured request
    }


def request_identity(v: Any) -> str:
    """Fix round 1 (F2): the digest of what an answer was asked under (`VlmSettings`: the roles with their prompts and
    modes, each backend's identity with the model revision, the image preparation and its source). S7 records it on every
    chunk (hash part `request`); the fit refuses rows of another identity, since its keys take these values from the
    profile."""
    body = {
        "image_max_side": v.image_max_side,
        "image_resample": v.image_resample,
        "max_image_pixels": v.max_image_pixels,
        "image_source": IMAGE_SOURCE_ORIGINAL,
        "roles": _plain(dict(v.roles)),
        "backends": _plain({b.name: backend_identity(b) for b in v.backends.values()}),
    }
    return "sha256:" + hashlib.sha256(canonical({"vlm.request_identity": body})).hexdigest()


def expected_stage_hash(settings: StageSettings) -> str:
    """Fix round 1 (F1/G1): the stage hash S7 commits its chunks under for this profile, from the profile alone: under
    `adjudicate` S7 reads only the file whose `sha256` member is the bound digest (`check_binding`), so the digest stands for
    the file. S8 compares every chunk with it."""
    if settings.binding.sha256 is None:
        raise CalibrationError(
            f"{VLM_DIGEST_KEY}: no digest under {settings.binding.use!r}, so no S7 chunk can be bound for a decision"
        )
    return _stage_hash(settings, settings.binding.sha256)


def stage_hash(settings: StageSettings, calibration: Calibration) -> str:
    """Everything that changes what the `vlm_calls` view holds: the stage values, the image preparation and its source
    (decision 89), the two roles and their backends' identity, and the calibration file. It decides only whether a chunk
    of the view is rebuilt; an answer is never asked again because of it (the answer store has its own key)."""
    return _stage_hash(settings, calibration.sha256)


def _stage_hash(settings: StageSettings, calibration_sha256: str) -> str:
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
        "calibration": calibration_sha256,
        "calibration_use": settings.binding.use,  # T-VLMCAL F2: a change of use rebuilds the chunks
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
    if (
        settings.kinds_filtered
    ):  # only for a subset: a run of every kind keeps the stage hash it had before (T-KWHOLD)
        body["request_kinds"] = list(settings.request_kinds)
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
        request_identity(settings.vlm),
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
    if isinstance(err, RequestTooLarge):
        # T-CTXGEN fix round 1: refused before any call by `max_request_image_bytes`, a profile value in no S7 hash; a
        # stored failure would never be asked again after the cap is raised, so it stays retryable (free while refused)
        # and stops nothing (only this image is too large)
        return Verdict(ST_UNADJUDICATED, CLIENT_CONFIG, True)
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
    if calibration.collect:  # T-VLMCAL: a collection run keeps the raw answer by design, never "missing"
        return _unusable(row, CALIBRATION_COLLECT)
    calibrated = calibration.calibrate(
        calibration_key(settings, item.kind, a.scoring_mode, a.provider, a.model_id), raw
    )
    if calibrated is None:
        row.warnings.append(CALIBRATION_MISSING)
        return _unusable(row, CALIBRATION_MISSING)
    row.p_present = calibrated
    if item.kind == KIND_KEYWORD:
        # T-KWFIX: the fit's tie at the cut holds
        row.verified = at_or_above(calibrated, settings.keyword_p_min)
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
    # the in-flight log of decision 296: most requests in flight at once per backend, and dispatcher waits with a free
    # slot while requests were still to come (`Dispatch.peak`, `Dispatch.idle_waits`)
    peak_in_flight: dict[str, int] = field(default_factory=dict)
    idle_waits: int = 0
    # decision 327: the backend each role of this run used, and whether it was the `vlm.backends.main` default
    role_backends: list[dict[str, Any]] = field(default_factory=list)

    def status_counts(self) -> dict[str, int]:
        out: dict[str, int] = defaultdict(int)
        for c in self.chunks:
            for k, v in c.counts.items():
                out[k] += v
        return dict(out)


def _calls_key(state: ShardState) -> str:
    return next(f.key for f in state.files if f.key.rpartition("/")[2] == CALLS_FILE)


def _read_rows(store: Storage, state: ShardState) -> list[dict[str, Any]]:
    return list(store.read_table(state, _calls_key(state)).to_pylist())


def chunk_parts(settings: StageSettings, calibration: Calibration) -> dict[str, str]:
    """The hash parts every chunk of this run carries and a resumed chunk must equal (fix round 2): the calibration file
    and use S8 binds (T-VLMCAL F4) and the request identity the fit binds (fix round 1, F2)."""
    return {
        PART_CALIBRATION: calibration.sha256,
        PART_USE: use_digest(settings.binding.use),
        PART_REQUEST: request_identity(settings.vlm),
    }


def _recommit(
    store: Storage, state: ShardState, shard: str, shash: str, digest: str, parts: Mapping[str, str]
) -> None:
    """A committed chunk's own calls table, committed again under `parts` (same stage hash and digest)."""
    table = store.read_table(state, _calls_key(state))
    with store.shard_writer(STAGE, shard, shash, digest, parts) as writer:
        writer.write_parquet(CALLS_FILE, table)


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
    after it are not run (a resume runs them). A cooperative stop (`curation.cancel`) is read before every request is
    admitted and after every outcome: the requests in flight finish and their answers are stored, no further one is
    sent, the owned client is closed and `Cancelled` leaves the stage (decision 466)."""
    calibration = load_calibration(store, settings.calibration_artifact)
    adjudicate = settings.binding.use == USE_ADJUDICATE
    for kind in (
        REQUEST_KINDS
    ):  # every configured kind needs its own entry, whether or not the queue asks it (T-VLMKINDS)
        r = settings.vlm.roles[ROLE_OF_KIND[kind]]
        backend = settings.vlm.backends[r.backend]
        modes = expected_modes_of(r, backend)  # the mode(s) the answers will carry, not the configured one
        entry_keys = [calibration_key(settings, kind, m, backend.provider, backend.model_id) for m in modes]
        # T-VLMCAL F5: an adjudicating run needs an exact entry for EVERY mode its answers may carry (a `probe` backend
        # may answer in either); a collection run consumes nothing, so one is enough there
        missing = [k for k in entry_keys if not calibration.has(k)]
        if missing if adjudicate else len(missing) == len(entry_keys):
            raise CalibrationError(
                f"vlm calibration: no entry for the {kind!r} requests (group "
                f"{settings.group_of(kind)!r}, role {ROLE_OF_KIND[kind]!r}) {missing[0]!r} (answer mode(s) expected: "
                f"{', '.join(modes)}{'; each needs its entry under adjudicate' if adjudicate else ''}); a calibration never transfers "
                "between modes, models, prompts, image sizes or request kinds (run the fit mode for this configuration, "
                "or name the same group for kinds that may share a map in vlm.stage.calibration_kinds)"
            )
    check_binding(calibration, settings.binding, settings.calibration_artifact)  # T-VLMCAL F2/F3
    shash = stage_hash(settings, calibration)
    tables, routing_digest = inputs.routing()
    queue = build_queue(
        settings, tables, lambda source, ordinal: len(inputs.concept(source, ordinal).text.keywords)
    )
    chunks = [queue[i : i + settings.chunk_requests] for i in range(0, len(queue), settings.chunk_requests)]
    answers = AnswerStore(store)
    if client is None:
        # the pure request checks still refuse a wire setting before any chunk is read
        check_requests(settings.vlm)
    owned: list[VlmClient] = []

    def active() -> VlmClient:
        # fix round 2 (P3-3): the client (which reads every key file) is built only when a request must be sent, so a
        # rerun whose answers are all stored needs no key file and no backend
        if client is not None:
            return client
        if not owned:
            owned.append(VlmClient(settings.vlm, store))
        return owned[0]

    parts = {**chunk_parts(settings, calibration), ROUTING_PART: digest_parts(routing_digest)}
    infos: dict[tuple[str, int], ConceptInfo] = {}
    run = _Run(store, settings, calibration, inputs, answers, infos, shash, parts)
    try:
        if settings.chunk_set is not None:
            # T-VLMFITP3: the marker is committed before chunk 0, so a budget stop at chunk 0 still leaves a readable set
            marker_digest = digest_parts("vlm.chunk_set.marker", settings.chunk_set)
            marker_shard = chunk_marker_shard(settings.chunk_set)
            if not store.resume_check(STAGE, marker_shard, shash, marker_digest).done:
                with store.shard_writer(STAGE, marker_shard, shash, marker_digest):
                    pass  # a state without files: its existence is the whole content
        # fix round 1 (F6): the extent of THIS run's queue, committed before chunk 0 under this stage hash, so S8 reads
        # exactly chunks 0..n-1 of the set and never a chunk an earlier, longer run left behind (a budget stop leaves the
        # later chunks of the extent absent or of another identity, which S8 then reports)
        extent_shard, extent_digest = chunk_extent_shard(settings.chunk_set), chunk_extent_digest(len(chunks))
        extent_verdict = store.resume_check(STAGE, extent_shard, shash, extent_digest)
        if (
            not extent_verdict.done
            or extent_verdict.state is None
            or (extent_verdict.state.parts() or {}).get(ROUTING_PART) != parts[ROUTING_PART]
        ):
            with store.shard_writer(
                STAGE, extent_shard, shash, extent_digest, {ROUTING_PART: parts[ROUTING_PART]}
            ):
                pass  # a state without files: stage hash, extent digest and routing part bind the run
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
                    if verdict.state.parts() == parts:
                        run.results[index] = ChunkResult(shard, "resumed", len(items), _count(kept))
                        continue
                    # fix round 2 (P2-1): written by older code without (or with other) identity parts S8 and the fit
                    # require. The stage hash binds the calibration file, its use and every request-identity field, the
                    # digest every row's call id, ask key and folder, so the stored rows are the rows this run would
                    # write: re-commit them under the current parts (nothing is asked, a non-answer row stays as it was)
                    _recommit(store, verdict.state, shard, shash, digest, parts)
                    run.results[index] = ChunkResult(shard, "done", len(items), _count(kept))
                    continue
                status = "retried"
            answers.load()
            run.plan(_Chunk(index, shard, items, keys, digest, status))
        run.ask(active)
    finally:
        if owned:
            owned[0].close()
    results = [run.results[k] for k in sorted(run.results)]
    _log.info(
        "S7 dispatch: %d request(s) asked, %d attempt(s) sent, peak in flight %s, idle waits %d",
        run.n_asked,
        run.n_sent,
        run.peak,
        run.idle_waits,
    )
    # safe point on every return path, after the owned client closed (an empty queue, every chunk resumed, a dispatch
    # with no outcome, a stop recorded after the last outcome): a recorded stop is the shared interruption, never `done`
    cancel.check(f"{STAGE} summary")
    return StageSummary(
        shash,
        results,
        len(queue),
        run.stop,
        len(chunks) - len(results),
        dict(run.warnings),
        run.n_asked,
        run.n_sent,
        sum(run.unreadable.values()),
        tuple(sorted(run.unreadable)),
        run.n_rejected,
        dict(run.peak),
        run.idle_waits,
        settings.vlm.role_backends(),
    )


def _count(rows: list[CallRow]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for r in rows:
        out[r.status] += 1
    return dict(out)


@dataclass(slots=True)
class _Chunk:
    """One chunk that is asked in this run (not resumed): its calls table is written once every row is final."""

    index: int
    shard: str
    items: list[QueueItem]
    keys: dict[str, str]  # call id -> ask key
    digest: str
    status: str  # "done" or "retried"
    waiting: set[str] = field(default_factory=set)  # ask keys of this chunk with no final result yet
    touched: bool = False  # some ask key of this chunk got a result in this run


@dataclass(slots=True)
class _Read:
    completion: Completion[tuple[bytes | None, str | None]]
    refs: int


def connection_failure(out: Outcome) -> bool:
    """A sent request that ended on the connection (the input of `_DownWatch`; a spent quota is not a down backend)."""
    return (
        out.result is None
        and isinstance(out.error, ProviderUnavailable | TransportError)
        and not isinstance(out.error, QuotaExhausted)
    )


@dataclass(slots=True)
class _DownWatch:
    """`BACKEND_DOWN` over the SENT outcomes in completion order (fix round 1, F3): a count since an event, not a
    rolling window, so an answer before the failures can never hide them once nothing is in flight."""

    width: int  # sum of `max_concurrency` (the old wave width)
    streak: int = 0  # connection failures in a row since the last sent outcome that was not one

    def sent(self, connection_failure: bool) -> None:
        self.streak = self.streak + 1 if connection_failure else 0

    def down(self, in_flight: int) -> bool:
        """The last `width` sent requests all failed on the connection, or every one sent since the last other
        outcome did and nothing that could still answer is in flight (width 1: the first connection failure)."""
        return self.streak >= self.width or (self.streak > 0 and in_flight == 0)


class _Feeder:
    """The lazy request iterable of one stage run: the leaders in queue order, their originals read ahead on the
    storage read pool. The read window and the dispatcher's buffer together hold at most `vlm.stage.prefetch_requests`
    requests (at least one read is always allowed, so the stream can move), and a path that several leaders share
    inside the window is read once. A failed read is that request's retryable result (`failed`), never a stop."""

    def __init__(
        self,
        store: Storage,
        settings: StageSettings,
        inputs: StageInputs,
        infos: dict[tuple[str, int], ConceptInfo],
        leaders: list[tuple[str, QueueItem]],
    ) -> None:
        self._store, self._settings, self._inputs, self._infos = store, settings, inputs, infos
        self._clock = StopClock(store.settings.teardown_timeout_s)
        self._leaders = leaders
        self._next = 0
        self._window: deque[tuple[int, tuple[str, str]]] = deque()
        self._reads: dict[tuple[str, str], _Read] = {}
        self.buffered: Callable[[], int] = lambda: 0  # the dispatcher's buffered count, bound by `_Run.ask`
        self.yielded: list[int] = []  # dispatch position -> leader index
        self.failed: deque[tuple[int, Result]] = deque()

    def _fetch(self, path: tuple[str, str]) -> tuple[bytes | None, str | None]:
        try:
            return self._inputs.read_image(*path), None
        except Exception as exc:  # a failed read is that request's retryable failure, never a stage stop
            return None, type(exc).__name__

    def _top_up(self) -> None:
        target = max(1, self._settings.prefetch_requests - self.buffered())
        while len(self._window) < target and self._next < len(self._leaders):
            item = self._leaders[self._next][1]
            path = (item.source_id, item.relative_path)
            read = self._reads.get(path)
            if read is None:
                self._reads[path] = _Read(
                    self._store.read_ahead("VLM image read", partial(self._fetch, path), self._clock), 1
                )
            else:
                read.refs += 1
            self._window.append((self._next, path))
            self._next += 1

    def __iter__(self) -> Iterator[VlmRequest]:
        while True:
            self._top_up()
            if not self._window:
                return
            index, path = self._window.popleft()
            read = self._reads[path]
            data, _problem = read.completion.value()
            read.refs -= 1
            if read.refs == 0:
                del self._reads[path]
            item = self._leaders[index][1]
            if data is None:
                self.failed.append(
                    (index, Result(None, Verdict(ST_UNADJUDICATED, IMAGE_READ_FAILED, True), 0))
                )
                continue
            prompt, fallback = prompts_of(
                self._settings, item, self._infos[(item.concept_source_id, item.concept_ordinal)]
            )
            # safe point (`curation.cancel`, decision 466): a recorded stop admits no further request into the
            # dispatcher; `_Run.ask` stores what is in flight (`_salvage`) and `Cancelled` leaves the stage
            cancel.check(f"{STAGE} request")
            self.yielded.append(index)
            yield VlmRequest(
                request_id=item.call_id,
                role=item.role,
                prompt_text=prompt,
                image=data,
                answer_letters=LETTERS,
                fallback_prompt_text=fallback,
            )

    def close(self) -> None:
        """Cancel the reads not started and wait for the running ones: nothing of this run is left on the pool."""
        self._clock.stop()
        records = [r.completion for r in self._reads.values()]
        self._reads.clear()
        self._window.clear()
        for record in records:
            record.discard()
        for record in records:
            record.wait_release()


class _Run:
    """The state of one stage run (T-RESOPT-VLM, decision 296): ONE stream over every chunk that is not resumed, with
    no chunk or wave barrier. The leaders (the first item of each ask key not in the answer store, in queue order) go
    to `VlmClient.dispatch`; every `vlm.stage.commit_answers` final answers (completion order, rows sorted by leader
    position) become one answer shard; a chunk's calls table is written once all its rows are final and their answers
    committed, so a calls table never names an answer that is not in the answer store. Every exit path first waits for
    the requests in flight (they are paid) and commits their answers."""

    def __init__(
        self,
        store: Storage,
        settings: StageSettings,
        calibration: Calibration,
        inputs: StageInputs,
        answers: AnswerStore,
        infos: dict[tuple[str, int], ConceptInfo],
        shash: str,
        parts: dict[str, str],
    ) -> None:
        self._store, self._settings, self._calibration, self._inputs = store, settings, calibration, inputs
        self._answers, self._infos, self._shash = answers, infos, shash
        self._parts = parts
        self.results: dict[int, ChunkResult] = {}
        self.warnings: dict[str, int] = defaultdict(int)
        self.unreadable: dict[str, int] = defaultdict(int)
        self.n_asked = self.n_sent = self.n_rejected = 0
        self.stop: str | None = None
        self.peak: dict[str, int] = {}
        self.idle_waits = 0
        self._chunks: list[_Chunk] = []
        self._leaders: list[tuple[str, QueueItem]] = []
        self._lead: set[str] = set()
        self._needers: dict[str, list[_Chunk]] = defaultdict(list)
        self._by_key: dict[str, Result] = {}
        self._pending: list[tuple[int, Answer]] = []
        self._uncommitted: set[str] = set()
        self._ready: list[_Chunk] = []

    def plan(self, chunk: _Chunk) -> None:
        for i in chunk.items:
            key = chunk.keys[i.call_id]
            if self._answers.get(key) is not None or key in chunk.waiting:
                continue
            chunk.waiting.add(key)
            self._needers[key].append(chunk)
            if (
                key not in self._lead
            ):  # a key asked by an earlier chunk (or earlier in this one) is asked once
                self._lead.add(key)
                self._leaders.append((key, i))
        self._chunks.append(chunk)
        if not chunk.waiting:
            self._ready.append(chunk)

    def ask(self, client_of: Callable[[], VlmClient]) -> None:
        self._write_ready()  # chunks whose every answer is already stored
        if not self._leaders:
            return
        client = client_of()  # built only now: something must be sent
        feeder = _Feeder(self._store, self._settings, self._inputs, self._infos, self._leaders)
        width = max(1, sum(b.max_concurrency for b in self._settings.vlm.backends.values()))
        recent = _DownWatch(width)
        try:
            with client.dispatch(feeder, buffer=self._settings.prefetch_requests) as d:
                feeder.buffered = lambda: d.buffered
                try:
                    for pos, out in d:
                        self._failed_reads(feeder)
                        self._outcome(feeder.yielded[pos], out, recent, d)
                        # safe point: the next pull would first send the buffered requests to the free slots
                        cancel.check(f"{STAGE} dispatch")
                    self._failed_reads(feeder)
                except BaseException as exc:
                    self._salvage(feeder, d, exc)
                    raise
                finally:
                    self.peak, self.idle_waits = dict(d.peak), d.idle_waits
        finally:
            feeder.close()
        self._commit()
        self._write_ready()
        reason = (
            None if self.stop is None else (PROVIDER_UNAVAILABLE if self.stop == BACKEND_DOWN else self.stop)
        )
        for chunk in self._chunks:
            if chunk.index in self.results:
                continue
            if reason is None:
                raise AssertionError(
                    f"chunk {chunk.index} has rows with no result and the stage did not stop"
                )
            # Replace an earlier routing, but leave never-reached empty shards absent.
            if chunk.touched or self._store.read_state(STAGE, chunk.shard) is not None:
                self._write(chunk, reason)

    def _outcome(self, index: int, out: Outcome, recent: _DownWatch, d: Dispatch) -> None:
        if self.stop is not None and out.attempts_sent == 0:
            # after the stop, a request that sent nothing (withheld by the breaker, or ended by a failed probe) was
            # not asked: its row is the stop's retryable `unadjudicated` row, and a chunk it alone touches stays
            # "not reached", whatever the timing (the stop is the first one in completion order)
            return
        key = self._leaders[index][0]
        result = result_of(key, out)
        self.n_asked += 1
        self.n_sent += out.attempts_sent
        trigger = out.attempts_sent == 0 and result.verdict is not None and result.verdict.stop is not None
        if not trigger:
            # an unsent request that stops the stage (no budget left, a provider already stopped) is not recorded
            # either: several of them may race to be first, and which one wins must not decide which chunk is
            # written (its row is the same retryable row of the stop reason)
            self._result(index, key, result)
        if out.sent:
            recent.sent(connection_failure(out))
        if self.stop is None and result.verdict is not None and result.verdict.stop is not None:
            self.stop = result.verdict.stop
        if self.stop is None and recent.down(d.in_flight):
            self.stop = BACKEND_DOWN
        if self.stop is not None:
            d.stop()  # nothing more is pulled or sent; the ones in flight still come back and are stored
        if len(self._pending) >= self._settings.commit_answers:
            self._commit()
        self._write_ready()

    def _failed_reads(self, feeder: _Feeder) -> None:
        while feeder.failed:
            index, result = feeder.failed.popleft()
            self._result(index, self._leaders[index][0], result)

    def _result(self, index: int, key: str, result: Result) -> None:
        self._by_key[key] = result
        if result.answer is not None:
            self._pending.append((index, result.answer))
            self._uncommitted.add(key)
        for chunk in self._needers[key]:
            chunk.touched = True
            chunk.waiting.discard(key)
            if not chunk.waiting:
                self._ready.append(chunk)

    def _commit(self) -> None:
        if not self._pending:
            return
        batch = [a for _, a in sorted(self._pending, key=lambda p: p[0])]
        self._answers.put(batch)
        self._pending.clear()
        self._uncommitted.difference_update(a.ask_key for a in batch)

    def _write_ready(self) -> None:
        still: list[_Chunk] = []
        for chunk in self._ready:
            if any(k in self._uncommitted for k in chunk.keys.values()):
                still.append(chunk)
            else:
                self._write(chunk, None)
        self._ready = still

    def _salvage(self, feeder: _Feeder, d: Dispatch, exc: BaseException) -> None:
        """A fatal error or an interrupt: wait for the paid requests in flight and store every final answer."""
        try:
            for pos, out in d.drain():
                index = feeder.yielded[pos]
                key = self._leaders[index][0]
                self.n_asked += 1
                self.n_sent += out.attempts_sent
                self._result(index, key, result_of(key, out))
            self._commit()
        except Exception as again:  # the first error is the one raised; this one is named on it
            exc.add_note(f"S7: storing the answers in flight failed too: {type(again).__name__}: {again}")

    def _write(self, chunk: _Chunk, reason: str | None) -> None:
        rows: list[CallRow] = []
        for i in chunk.items:
            key = chunk.keys[i.call_id]
            folder = self._infos[(i.concept_source_id, i.concept_ordinal)].folder
            stored = self._answers.get(key)
            res = self._by_key.get(key)
            if stored is not None:
                row = row_from_answer(i, folder, stored, self._settings, self._calibration)
            elif res is not None:
                assert res.verdict is not None  # an answer is committed before its chunk is written
                row = row_from_error(i, folder, res.verdict, res.attempts_sent)
            else:  # not asked: the stage stopped first
                assert reason is not None
                row = row_from_error(i, folder, Verdict(ST_UNADJUDICATED, reason, True), 0)
            row.ask_key = key  # the key the answer store was keyed with (`ask_key_of`), never a copy of it
            rows.append(row)
            for w in row.warnings:
                self.warnings[w] += 1  # every warning of a row is counted in the stage report
            if row.reason == IMAGE_READ_FAILED:
                self.unreadable[row.source_id] += 1
            if row.reason == REQUEST_REJECTED and row.reason_detail is not None:
                self.n_rejected += 1
        # T-VLMCAL F4: the chunk names the calibration file and use it was read with, so S8 can refuse another binding's rows
        # fix round 1 (F2): and the request identity the answers were asked under, so the fit never relabels them
        with self._store.shard_writer(STAGE, chunk.shard, self._shash, chunk.digest, self._parts) as writer:
            writer.write_parquet(CALLS_FILE, calls_table(rows, self._shash))
        self.results[chunk.index] = ChunkResult(chunk.shard, chunk.status, len(chunk.items), _count(rows))
