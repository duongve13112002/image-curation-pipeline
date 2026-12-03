"""The stage that buys the answers of the `vlm` source (T-AESSCORE phase B2, decision 379): `aesthetic_vlm`.

Why a stage of its own and not a call inside S9: S9 is a pure function of committed tables (R-002) with whole-export resume,
and a paid answer must never be lost or bought twice (R-031). This stage sends one rating request per distinct image through
the S7 client (`VlmClient.dispatch`: concurrent per backend `max_concurrency`, every attempt counted by the call ledger
before it is sent, the budget a hard limit), keeps every final answer as it arrives in the `aesthetic_vlm` store, and a rerun
asks only what has no stored answer. S9 then reads the store (`vlm.read_scores`), so an export never touches the network.

When the budget (or the quota, a refused key, a down backend) stops the run, the rest stays unasked: those images keep a null
`aesthetic_score` and the summary names the reason; no score is ever guessed. The images are the content ids of the committed
S8 `decisions` (the rows S9 exports), each read once from its first occurrence in the input root (read only)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pyarrow.compute as pc

from curation import cancel
from curation.decision.tables import DECISIONS_FILE
from curation.storage import ObjectNotFound, ShardState, Storage
from curation.vlm.stage import BACKEND_DOWN, _DownWatch, connection_failure, result_of
from curation.vlm.stage_settings import COMMIT_ANSWERS_KEY, PREFETCH_REQUESTS_KEY
from curation.vlm.types import MODE_STRUCTURED, VlmRequest

from .settings import AestheticConfigError, VlmRef
from .vlm import NO_ANSWER, STAGE, VlmAssets, answer_states, ask_key, put_answers, read_answers

# protocol-bound: the reasons the stage reports besides the client's own stop reasons
IMAGE_UNREADABLE = "image_unreadable"


@dataclass(frozen=True, slots=True)
class Item:
    content_id: str
    source_id: str
    relative_path: str


@dataclass(slots=True)
class StageSummary:
    n_images: int = 0  # distinct content ids of the decisions
    n_stored: int = 0  # already answered before this run (resumed)
    n_asked: int = 0  # requests handed to the client
    n_sent: int = 0  # attempts that reached the transport (the ledger objects this run added)
    n_answered: int = 0  # final answers stored by this run
    n_unreadable: int = 0
    # images without a stored answer after this run (set by the run; -1: not yet known)
    n_unanswered: int = -1
    stop: str | None = None  # why the run ended before the last request: the stop's reason code
    reasons: dict[str, int] = field(default_factory=dict)  # null-score images by reason, after this run
    # this run's retryable no-answers by verdict reason
    retryable: dict[str, int] = field(default_factory=dict)
    peak_in_flight: dict[str, int] = field(default_factory=dict)

    @property
    def n_unscored(self) -> int:
        return sum(self.reasons.values())

    @property
    def done(self) -> bool:
        """True when the run was not stopped and every image has a stored final answer: a final failure is stored, so
        what stays unanswered (a retryable no-answer, an unreadable image, an unasked rest) keeps the step not done."""
        return self.stop is None and self.n_unanswered == 0

    def lines(self) -> tuple[str, ...]:
        out = [
            f"images {self.n_images}, answered before {self.n_stored}, asked {self.n_asked}, "
            f"attempts sent {self.n_sent}, answers stored {self.n_answered}"
        ]
        if self.stop:
            out.append(f"stopped: {self.stop}")
        if self.retryable:
            out.append(
                "retryable no-answers (asked again by the next run): "
                + ", ".join(f"{k} {v}" for k, v in sorted(self.retryable.items()))
            )
        if self.reasons:
            out.append(
                "null score by reason: " + ", ".join(f"{k} {v}" for k, v in sorted(self.reasons.items()))
            )
        return tuple(out)


def decision_items(store: Storage, shards: Sequence[tuple[Any, ShardState]]) -> list[Item]:
    """One item per distinct content id of the committed decisions, in content-id order; the occurrence read is the first in
    (source id, relative path) order, so the choice does not depend on shard order."""
    best: dict[str, tuple[str, str]] = {}
    for _ref, st in shards:
        key = next(f.key for f in st.files if f.key.rpartition("/")[2] == DECISIONS_FILE)
        table = store.read_table(st, key)
        ids = table["content_id"].combine_chunks()
        occ = table["occurrence_id"].combine_chunks()
        src = pc.struct_field(occ, "source_id").to_pylist()
        rel = pc.struct_field(occ, "relative_path").to_pylist()
        for cid, s, r in zip(ids.to_pylist(), src, rel, strict=True):
            if cid is not None and (cid not in best or (s, r) < best[cid]):
                best[cid] = (s, r)
    return [Item(cid, s, r) for cid, (s, r) in sorted(best.items())]


def _requests(
    items: Sequence[Item],
    ref: VlmRef,
    assets: VlmAssets,
    read_image: Callable[[str, str], bytes],
    mode: str,
    unreadable: list[str],
) -> Iterator[VlmRequest]:
    structured = mode == MODE_STRUCTURED
    for item in items:
        try:
            image = read_image(item.source_id, item.relative_path)
        except (OSError, ObjectNotFound):  # not stored, asked again by the next run
            unreadable.append(item.content_id)
            continue
        if "sha256:" + hashlib.sha256(image).hexdigest() != item.content_id:
            raise AestheticConfigError(
                f"original content changed for {item.source_id!r}: {item.relative_path!r}"
            )
        # safe point (`curation.cancel`, decision 471, as S7's feeder): a recorded stop admits no further request into
        # the dispatcher; the loop's `finally` stores what is in flight and `Cancelled` leaves the stage
        cancel.check(f"{STAGE} request")
        yield VlmRequest(
            request_id=ask_key(ref, item.content_id),
            role=ref.role,
            prompt_text=assets.prompt.structured if structured else assets.prompt.first_token,
            image=image,
            image_path=getattr(read_image, "image_path", lambda _s, _r: None)(
                item.source_id, item.relative_path
            ),
            answer_letters=assets.prompt.letters,
            fallback_prompt_text=None if structured else assets.prompt.structured,
        )


def run_aesthetic_vlm(
    store: Storage,
    ref: VlmRef,
    assets: VlmAssets,
    items: Sequence[Item],
    client: Any,
    *,
    role_mode: str,
    read_image: Callable[[str, str], bytes],
    prefetch: int,
    commit: int,
) -> StageSummary:
    """Ask every item without a stored final answer, store each final answer, report. `client` is a `VlmClient` (or a
    labelled double with the same `dispatch` and `settings`); the caller owns and closes it. `prefetch` bounds the requests
    read ahead of those in flight, `commit` the final answers per stored shard (the profile keys `PREFETCH_REQUESTS_KEY`
    and `COMMIT_ANSWERS_KEY`: one pair of knobs for every VLM request stream of the profile).

    Every outcome of the loop: a final answer is stored; a retryable one with a stop reason (spent budget or quota,
    refused key, profile or capability error) stops the run; a window of connection failures stops it as `BACKEND_DOWN`
    (the S7 watch); a retryable one without a stop (ledger contention, an over-large image) is counted by reason and left
    unanswered; the step is `done` only when no image is left without a stored answer."""
    if prefetch < 1 or commit < 1:
        raise AestheticConfigError("the prefetch and commit sizes must be at least 1")
    states = answer_states(store)
    stored = read_answers(store, states)
    summary = StageSummary(n_images=len(items))
    pending = [it for it in items if ask_key(ref, it.content_id) not in stored]
    summary.n_stored = len(items) - len(pending)
    number = len(states)
    wave: list[Any] = []
    unreadable: list[str] = []
    ledger_stop: str | None = None
    # the S7 watch over the sent outcomes: a window of connection failures stops the stage (`BACKEND_DOWN`), so a down
    # backend is not asked image after image (every attempt is a counted ledger object)
    width = max(1, sum(b.max_concurrency for b in client.settings.backends.values()))
    recent = _DownWatch(width)

    def flush() -> None:
        nonlocal number
        if wave:
            put_answers(store, number, wave)
            number += 1
            summary.n_answered += len(wave)
            wave.clear()

    def take(out: Any) -> Any:
        """Count one outcome and keep its answer; a retryable no-answer is counted by its reason (nothing is stored)."""
        nonlocal ledger_stop
        summary.n_asked += 1
        summary.n_sent += int(out.attempts_sent)
        res = result_of(out.request_id, out)
        if res.answer is not None:
            wave.append(res.answer)
        elif res.verdict is not None:
            summary.retryable[res.verdict.reason] = summary.retryable.get(res.verdict.reason, 0) + 1
            if res.verdict.stop is not None and ledger_stop is None:
                ledger_stop = res.verdict.stop
        return res

    with client.dispatch(
        _requests(pending, ref, assets, read_image, role_mode, unreadable), buffer=prefetch
    ) as d:
        try:
            for _pos, out in d:
                stopped = ledger_stop is not None
                res = take(out)
                if out.sent:
                    recent.sent(connection_failure(out))
                if res.answer is not None and len(wave) >= commit:
                    flush()
                if ledger_stop is None and recent.down(d.in_flight):
                    ledger_stop = BACKEND_DOWN
                if ledger_stop is not None and not stopped:
                    d.stop()  # nothing more is pulled; the requests in flight are still collected by the loop
                # safe point: the outcome is counted and its answer is in the wave (stored by the `finally`); the next
                # pull would first send the buffered requests to the free slots
                cancel.check(f"{STAGE} dispatch")
        finally:
            for _pos, out in d.drain():  # every paid answer is stored on any exit path, an interrupt included
                take(out)
            flush()
    summary.stop = ledger_stop
    summary.n_unreadable = len(unreadable)
    summary.peak_in_flight = dict(getattr(d, "peak", {}))
    summary.reasons = _unscored(store, ref, assets, items, unreadable)
    summary.n_unanswered = summary.reasons.get(NO_ANSWER, 0) + summary.reasons.get(IMAGE_UNREADABLE, 0)
    return summary


def _unscored(
    store: Storage, ref: VlmRef, assets: VlmAssets, items: Sequence[Item], unreadable: Sequence[str]
) -> dict[str, int]:
    """Null-score images by reason after this run: the same words the export's reader gives (`vlm.read_scores`), with the
    unreadable ones named."""
    from .vlm import read_scores

    _scored, why = read_scores(store, ref, assets, [it.content_id for it in items])
    counts: dict[str, int] = {}
    skipped = set(unreadable)
    for cid, reason in why.items():
        key = IMAGE_UNREADABLE if cid in skipped else reason
        counts[key] = counts.get(key, 0) + 1
    return counts


def storage_reader(store: Storage, config: Mapping[str, Any] | Any) -> Callable[[str, str], bytes]:
    """The read-only original reader of the profile's `input.sources` (the same views S7 reads through)."""
    roots: dict[str, str] = {}
    sources = config.get("input.sources")
    if not isinstance(sources, list | tuple):
        raise AestheticConfigError("input.sources: expected a list")
    for i, item in enumerate(sources):
        if (
            not isinstance(item, Mapping)
            or not isinstance(item.get("id"), str)
            or not isinstance(item.get("root"), str)
        ):
            raise AestheticConfigError(f"input.sources[{i}]: expected a mapping with text id and root")
        roots[item["id"]] = item["root"]
    views: dict[str, Any] = {}

    def read(source_id: str, relative_path: str) -> bytes:
        if source_id not in roots:
            raise AestheticConfigError(f"source {source_id!r} is not in input.sources")
        if source_id not in views:
            views[source_id] = store.input_view(roots[source_id], what=f"input.sources[{source_id}].root")
        data: bytes = views[source_id].read(relative_path)
        return data

    def image_path(source_id: str, relative_path: str) -> str | None:
        if store.settings.backend != "posix":
            return None
        root = (store.project_root / roots[source_id]).resolve()
        path = (root / relative_path).resolve()
        if not path.is_relative_to(root):
            raise AestheticConfigError("original image path escapes its input root")
        return str(path)

    setattr(read, "image_path", image_path)  # noqa: B010 -- callable's optional transport capability
    return read


def _positive(config: Any, path: str) -> int:
    value = config.get(path)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise AestheticConfigError(f"{path}: expected an integer >= 1, got {value!r}")
    return int(value)


def client_settings(config: Any, settings: Any, project_root: Any) -> Any:
    """The `VlmSettings` of the stage's client after every check that needs no storage, transport or credential: the
    reference, the call budget (never a sentinel, decision 88) and the client's own request checks (`check_requests`).
    Pure: `decide` calls it at composition, so a refused profile exits 1 before `Storage.open` (decision 471), and the
    stage calls it again on the same profile."""
    from curation.vlm.client import check_requests
    from curation.vlm.settings import VlmSettings

    aesthetic = settings.aesthetic
    if aesthetic is None or aesthetic.vlm is None:
        raise AestheticConfigError("aesthetic.enabled with source 'vlm' is required to run this stage")
    ref = aesthetic.vlm
    vlm = VlmSettings.from_config(config, project_root, [ref.role])
    backend = vlm.backends[vlm.roles[ref.role].backend]
    if backend.budget is None:  # the stage never sends a request it cannot count (decision 88)
        raise AestheticConfigError(
            f"vlm.budget_calls.{backend.name} holds the sentinel {backend.budget_sentinel!r}; the aesthetic stage "
            "needs the call budget before it sends anything"
        )
    check_requests(vlm)
    return vlm


def run_from_profile(
    store: Storage, config: Any, settings: Any, shards: Sequence[tuple[Any, ShardState]], project_root: Any
) -> StageSummary:
    """The stage for a profile whose `aesthetic.source` is `vlm`: verify the files, build the client (owned here, closed
    after any outcome), ask what is missing. `settings` is the `ExportSettings` (its `aesthetic.vlm` is the reference)."""
    from curation.vlm import VlmClient

    from .column import load_source

    vlm = client_settings(config, settings, project_root)
    aesthetic = settings.aesthetic
    ref = aesthetic.vlm
    assets = load_source(project_root, aesthetic)
    if not isinstance(assets, VlmAssets):
        raise AestheticConfigError("the vlm source needs its prompt and letter scores")
    items = decision_items(store, shards)
    client = VlmClient(vlm, store)
    try:
        return run_aesthetic_vlm(
            store,
            ref,
            assets,
            items,
            client,
            role_mode=vlm.roles[ref.role].mode,
            read_image=storage_reader(store, config),
            prefetch=_positive(config, PREFETCH_REQUESTS_KEY),
            commit=_positive(config, COMMIT_ANSWERS_KEY),
        )
    finally:
        client.close()


__all__ = [
    "STAGE",
    "Item",
    "StageSummary",
    "client_settings",
    "decision_items",
    "run_aesthetic_vlm",
    "run_from_profile",
    "storage_reader",
]
