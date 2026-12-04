"""Stage `concept_context` (T-CTXGEN, decisions 326, 327, 330; R-011, R-013, R-006, R-031): the concept text of a
folder-mode concept folder that has neither a concept text file nor a mapping-CSV row, written by the VLM role
`context_writer` when `input.folder_mode.create_context.enabled` is true. It runs after the decode pass and S2 and
before S3; S3 refuses while a target has no committed row (`generated_texts`).

Targets come from `discover` itself (a concept whose keywords would come from its folder name, with no CSV row, no
text-file problem and no description), so the rule "the CSV wins over generation" has one implementation. The VLM sees
the first `reference_images` decodable references of the concept (its reference folder, the info tree's first), else
the first `folder_images` decodable stills of the folder in natural name order, and the folder name (which may be
junk). One multi-image `generate` request per folder; the answer is checked by the schema, then structurally (a
keyword holding the separator or a line break, no keyword left after the `keyword_compare` fold); a failure is
re-asked up to `failed_reasks` times, then recorded with its status (S3 then keeps the folder name, problem
`generated:<status>`). No content rule: the language and the words are the model's.

Resume: per source, blocks of `block_folders` targets in concept order, one shard per block (state per stage, shard,
stage hash, block digest). A row is reused, in any block, when its per-folder key (folder, leaf name, image origin,
ordered content ids of the chosen images) and the stage hash (the role values, the prompt template and schema bytes,
the backend's model id and revision, the image settings, the separator and the keyword fold) match, so adding a
folder never pays again for the others. A stage-wide error (budget, `max_calls`, outage, key) stops the stage and
reports `stopped`; the block is committed when it already holds a paid answer (its unsettled rows wait for the next
run, `settled`), else nothing is written.

`export_concept_context` is the separate idempotent step that writes the stored texts out: `export` (default) a
mirrored tree under `<data_root>/<export_dir>` plus `context_export.json`; `in_place` into the info tree (or the
dataset folder), never overwriting a file and never through a link or junction."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import unicodedata
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa

from curation import cancel
from curation.decode import STAGE as DECODE_STAGE
from curation.naturalorder import natural_key
from curation.profile.enums import CONTEXT_OUTPUTS, CONTEXT_PROMPT_ID, CONTEXT_SCHEMA_ID
from curation.profile.reads import DEFAULT_ROLE_BACKEND
from curation.profile.sentinels import Sentinel
from curation.storage import ShardState, Storage
from curation.storage.keys import shard_id_for
from curation.vlm import ImageError, MalformedResponse, Outcome, ProviderRejected, VlmClient, VlmRequest
from curation.vlm.client import BACKEND_STOP_STATUSES
from curation.vlm.errors import RequestTooLarge
from curation.vlm.settings import RoleSettings, VlmSettings
from curation.vlm.types import OK as VLM_OK

from .compute import commit_shard
from .discover import OK, Concept, Discovery, SourceInput, discover
from .errors import ConceptsConfigError, ConceptsInputError
from .inputs import ShardRef, file_key, folder_counts, plan_s2, read_listed_table
from .settings import ConceptsSettings

# protocol-bound: stage, file and column names (contracts/README.md, registry/state/<stage>/<shard>.json)
STAGE_CONTEXT = "concept_context"
FILE_CONTEXT = "concept_context.parquet"
EXPORT_INDEX = "context_export.json"
CODE_VERSION = (
    "concept_context.v1"  # artifact-bound: bump when the stage computes other rows from the same inputs
)
ROLE = "context_writer"  # protocol-bound: the role name of the profile schema (`vlm.roles.context_writer`)
SOURCE_GENERATED = (
    "generated"  # protocol-bound: `keywords_source` of a generated concept text (contracts/README.md)
)
ORIGIN_REFERENCE = "reference"  # protocol-bound: `image_origin` values of a row
ORIGIN_FOLDER = "folder"
LABEL = "Image {n}:"  # protocol-bound: the image label of the prompt contract (prompts/README.md)
PLACEHOLDER = "{folder_json}"  # protocol-bound: the one placeholder of prompts/concept_context_v0.md
PROMPTS_DIR = "prompts"  # artifact-bound: where the repository keeps its runtime prompts
SCHEMAS_DIR = ("contracts", "schemas")
# Statuses of a row (protocol-bound). `ok` has a text; every other one is a per-folder failure S3 reports.
STATUS_OK = "ok"
STATUS_SCHEMA_INVALID = "schema_invalid"
STATUS_REFUSED = "refused"
STATUS_REJECTED = "provider_rejected"
STATUS_UNSERIALIZABLE = "unserializable"
STATUS_NO_KEYWORD = "no_keyword"
STATUS_NO_IMAGE = "no_usable_image"
# Fix round 1 (F2): refused by the client before any request (the folder's own images): never paid, so every stage run
# checks them again (a raised `max_request_image_bytes` then gets an answer); S3 reads them as failed for good.
STATUS_TOO_LARGE = "request_too_large"
STATUS_IMAGE_ERROR = "image_error"
CLIENT_SIDE = frozenset({STATUS_TOO_LARGE, STATUS_IMAGE_ERROR})
# A folder of a block committed after a stage-wide stop (budget, outage) that never got its answer: S3 waits for it.
STATUS_NOT_ASKED = "not_asked"


def settled(row: Mapping[str, Any], failed_reasks: int) -> bool:
    """A committed row a stage run keeps as it is: an answer, a folder with no image, or a paid failure whose re-asks
    are spent under the current `failed_reasks` (so raising it asks those folders again). A client-side refusal and a
    folder that was never asked are not settled: the next stage run asks them (only the unsettled rows of a block)."""
    status = row["status"]
    if status in (STATUS_OK, STATUS_NO_IMAGE):
        return True
    if status in CLIENT_SIDE or status == STATUS_NOT_ASKED:
        return False
    return bool(row["reasks"] >= failed_reasks)


def waits(row: Mapping[str, Any] | None, failed_reasks: int) -> bool:
    """Whether S3 must wait for the stage: no row, or an unsettled row other than a client-side refusal."""
    return row is None or (row["status"] not in CLIENT_SIDE and not settled(row, failed_reasks))


S = pa.string()
CONTEXT_SCHEMA = pa.schema(
    [
        pa.field("folder", S, nullable=False),
        pa.field("folder_key", S, nullable=False),
        pa.field("stage_hash", S, nullable=False),
        pa.field("status", S, nullable=False),
        pa.field("keywords", pa.list_(pa.field("item", S, nullable=False)), nullable=False),
        pa.field("description", S),
        pa.field("language", S),  # the model's own statement, evidence for the report only
        pa.field("text", S),  # the serialized concept text file (null unless `ok`)
        pa.field("text_sha256", S),
        pa.field("images", pa.list_(pa.field("item", S, nullable=False)), nullable=False),
        pa.field("image_origin", S, nullable=False),
        pa.field("model_id", S),
        pa.field("prompt_id", S, nullable=False),
        pa.field("request_hash", S),
        pa.field("attempts", pa.int32(), nullable=False),
        pa.field("reasks", pa.int32(), nullable=False),
        pa.field("error", S),
    ]
)


# ---- settings ------------------------------------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class ContextSettings:
    """`input.folder_mode.create_context` and the stage-hash view of everything the answer depends on."""

    enabled: bool
    reference_images: int
    folder_images: int
    output: str
    export_dir: str
    block_folders: int
    max_calls: int | None  # None: the profile holds the `ask_user` sentinel, refused before the first call
    failed_reasks: int
    hash_view: Mapping[str, Any] = field(default_factory=dict)  # empty while disabled

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> ContextSettings | None:
        """None when the mapping has no `create_context` block (the profile schema refuses that at load: only a
        library caller's own mapping lacks it, and it means disabled); every present value is validated."""
        where = "input.folder_mode.create_context"
        fm = values.get("input", {}).get("folder_mode", {})
        block = fm.get("create_context") if isinstance(fm, Mapping) else None
        if block is None:
            return None
        if not isinstance(block, Mapping):
            raise ConceptsConfigError(f"{where} must be a mapping")

        def need(key: str) -> Any:
            if key not in block:
                raise ConceptsConfigError(f"{where}.{key} is missing")
            return block[key]

        def integer(key: str, low: int) -> int:
            v = need(key)
            if isinstance(v, bool) or not isinstance(v, int) or v < low:
                raise ConceptsConfigError(f"{where}.{key} must be an integer >= {low}, got {v!r}")
            return v

        enabled = need("enabled")
        if not isinstance(enabled, bool):
            raise ConceptsConfigError(f"{where}.enabled must be true or false, got {enabled!r}")
        output = need("output")
        if output not in CONTEXT_OUTPUTS:
            raise ConceptsConfigError(
                f"{where}.output must be one of {list(CONTEXT_OUTPUTS)}, got {output!r}"
            )
        export_dir = need("export_dir")
        if (
            not isinstance(export_dir, str)
            or not export_dir
            or export_dir in (".", "..")
            or any(c in export_dir for c in "/\\:")
        ):
            raise ConceptsConfigError(f"{where}.export_dir must be one folder name, got {export_dir!r}")
        raw_max = need("max_calls")
        max_calls: int | None
        if isinstance(raw_max, Sentinel):
            max_calls = None
        else:
            max_calls = integer("max_calls", 0)
        settings = cls(
            enabled,
            integer("reference_images", 1),
            integer("folder_images", 1),
            str(output),
            export_dir,
            integer("block_folders", 1),
            max_calls,
            integer("failed_reasks", 0),
        )
        if not enabled:
            return settings
        return cls(**{**_fields(settings), "hash_view": _hash_view(values, settings)})


def _fields(s: ContextSettings) -> dict[str, Any]:
    return {f: getattr(s, f) for f in s.__slots__}


def _hash_view(values: Mapping[str, Any], s: ContextSettings) -> dict[str, Any]:
    """The profile values the answer depends on, read from the raw mapping so S3 (which builds no client) computes the
    same stage hash as the stage: the role block without its backend name, the bound backend's model id and revision
    (never a base URL), the image settings, the separator and the keyword fold."""
    vlm = values.get("vlm")
    if not isinstance(vlm, Mapping):
        raise ConceptsConfigError("input.folder_mode.create_context.enabled needs the vlm block")
    roles, backends = vlm.get("roles"), vlm.get("backends")
    role = roles.get(ROLE) if isinstance(roles, Mapping) else None
    if not isinstance(role, Mapping):
        raise ConceptsConfigError(f"input.folder_mode.create_context.enabled needs vlm.roles.{ROLE}")
    name = role.get("backend") or DEFAULT_ROLE_BACKEND  # decision 327: absent or null binds `main`
    backend = backends.get(name) if isinstance(backends, Mapping) else None
    if not isinstance(backend, Mapping):
        raise ConceptsConfigError(
            f"vlm.roles.{ROLE}.backend binds {name!r}, which vlm.backends does not hold"
            + (" (decision 327: no backend key means vlm.backends.main)" if not role.get("backend") else "")
        )
    fm = values["input"]["folder_mode"]
    return {
        "code": CODE_VERSION,
        "role": {k: _plain(v) for k, v in role.items() if k != "backend"},
        "model": [_plain(backend.get("model_id")), _plain(backend.get("model_revision"))],
        "image": [_plain(vlm.get("image_max_side")), _plain(vlm.get("image_resample"))],
        # k and m are not here: the per-folder key holds the chosen images, so a changed k or m recomputes exactly the
        # folders whose images change (R-031)
        "separator": _plain(fm.get("keyword_separator")),
        "compare": _plain(fm.get("keyword_compare")),
    }


def _plain(v: Any) -> Any:
    if isinstance(v, Sentinel):
        return f"<sentinel {v.name}>"
    if isinstance(v, Mapping):
        return {str(k): _plain(x) for k, x in sorted(v.items(), key=lambda kv: str(kv[0]))}
    if isinstance(v, list | tuple):
        return [_plain(x) for x in v]
    return v


def check_role(role: RoleSettings) -> None:
    """What the step needs of its role: the prompt and schema it implements, images, thinking off, a validated JSON
    answer. Bindings to artifacts of this repository, not deployment choices."""
    problems: list[str] = []
    if role.prompt_id != CONTEXT_PROMPT_ID:
        problems.append(f"prompt_id is {role.prompt_id!r}, the step implements {CONTEXT_PROMPT_ID!r}")
    if role.mode != "generate":
        problems.append(f"mode is {role.mode!r}, the step needs 'generate'")
    if role.image is None:
        problems.append("image must not be null: the step sends images")
    if role.reasoning.get("mode") != "off":
        problems.append("reasoning.mode must be off (decision 326: thinking off)")
    if role.output.get("format") != "json_schema" or role.output.get("schema_id") != CONTEXT_SCHEMA_ID:
        problems.append(f"output must be json_schema {CONTEXT_SCHEMA_ID!r}")
    if role.output.get("validate_response") is not True:
        problems.append("output.validate_response must be true")
    if problems:
        raise ConceptsConfigError(f"vlm.roles.{role.name}: " + "; ".join(problems))


def digest_of(*parts: str) -> str:
    h = hashlib.sha256()
    for part in parts:
        raw = part.encode("utf-8", errors="surrogatepass")
        h.update(len(raw).to_bytes(8, "big") + raw)
    return "sha256:" + h.hexdigest()


def template_bytes(project_root: Path) -> bytes:
    path = project_root / PROMPTS_DIR / f"{CONTEXT_PROMPT_ID}.md"
    try:
        return path.read_bytes()
    except OSError as exc:
        raise ConceptsConfigError(f"the prompt {CONTEXT_PROMPT_ID!r} is missing ({path}): {exc}") from None


def stage_hash(project_root: Path, ctx: ContextSettings) -> str:
    schema = project_root.joinpath(*SCHEMAS_DIR, f"{CONTEXT_SCHEMA_ID}.schema.json")
    try:
        schema_raw = schema.read_bytes()
    except OSError as exc:
        raise ConceptsConfigError(f"the schema {CONTEXT_SCHEMA_ID!r} is missing ({schema}): {exc}") from None
    return digest_of(
        STAGE_CONTEXT,
        json.dumps(ctx.hash_view, sort_keys=True, ensure_ascii=False),
        hashlib.sha256(template_bytes(project_root)).hexdigest(),
        hashlib.sha256(schema_raw).hexdigest(),
    )


# ---- targets and images --------------------------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class Chosen:
    origin: str  # `reference` or `folder`
    files: tuple[tuple[str, str, str], ...]  # (root kind `dataset`|`info_tree`, relative path, content id)

    def key(self, folder: str, leaf: str) -> str:
        return digest_of("context.key.v1", folder, leaf, self.origin, *(c for _, _, c in self.files))


@dataclass(frozen=True, slots=True)
class SourcePlan:
    source: SourceInput
    discovery: Discovery
    targets: tuple[Concept, ...]
    chosen: Mapping[str, Chosen]  # every concept folder -> the images its text would be written from


def is_target(c: Concept) -> bool:
    """A folder the stage writes a text for: discovery gave it its folder name, it has no description (no CSV row
    supplied one), and no text-file or CSV problem says a file or row exists for it."""
    return (
        c.keywords_source == "folder_name"
        and not c.description
        and not any(p.startswith(("text_file:", "csv:")) for p in c.keyword_problems)
    )


def _files_rows(store: Storage, refs: Sequence[ShardRef]) -> dict[str, list[tuple[str, str]]]:
    """folder -> [(relative path, content id)] of the decodable stills (`status ok`) of the source."""
    out: dict[str, list[tuple[str, str]]] = {}

    def read(ref: ShardRef) -> pa.Table:
        state = store.read_state(DECODE_STAGE, ref.job.shard_id)
        if state is None or state.attempt_id != ref.job.decode_attempt_id:
            raise ConceptsInputError(f"decode shard {ref.job.shard_id} changed; run the decode pass again")
        return read_listed_table(
            store, state, "files.parquet", ["relative_path", "content_id", "folder", "status"]
        )

    for table in store.map_reads(read, list(refs)):
        for rp, cid, folder, status in zip(*(table[c].to_pylist() for c in table.column_names), strict=True):
            if status == OK and cid is not None:
                out.setdefault(folder, []).append((rp, cid))
    return out


def _discover(
    store: Storage,
    settings: ConceptsSettings,
    source: SourceInput,
    refs: Sequence[ShardRef],
    generated: Mapping[str, GeneratedText] | None = None,
) -> Discovery:
    """S3's own discovery of one source (the one implementation of `precedence`), with or without generated texts."""
    from .run import reference_files  # the S3 module imports this one

    counts = folder_counts(store, refs)
    view = store.input_view(source.root, what=f"input.sources[{source.id}].root")
    info_view = None
    if source.info_root is not None:
        info_view = store.input_view(source.info_root, what=f"input.sources[{source.id}].info_root")
    return discover(
        view, source, settings.rules, counts, reference_files(store, settings, source), info_view, generated
    )


def plan_source(
    store: Storage, settings: ConceptsSettings, ctx: ContextSettings, source: SourceInput
) -> SourcePlan:
    """Discovery without generated texts, its targets and the images every concept folder would be written from."""
    refs = plan_s2(store, settings, source.id)
    disc = _discover(store, settings, source, refs)
    stills = _files_rows(store, refs)
    by_ref = {r.folder: r for r in disc.references}
    chosen: dict[str, Chosen] = {}
    for c in disc.concepts:
        ref = by_ref.get(c.folder)
        if ref is not None and ref.images:
            files = tuple(
                (ref.origin, f.relative_path, str(f.content_id)) for f in ref.images[: ctx.reference_images]
            )
            chosen[c.folder] = Chosen(ORIGIN_REFERENCE, files)
        else:
            own = sorted(stills.get(c.folder, []), key=lambda x: natural_key(x[0].rpartition("/")[2]))
            chosen[c.folder] = Chosen(
                ORIGIN_FOLDER, tuple(("dataset", rp, cid) for rp, cid in own[: ctx.folder_images])
            )
    targets = tuple(c for c in disc.concepts if is_target(c))
    return SourcePlan(source, disc, targets, chosen)


def blocks_of(n: int, size: int) -> list[tuple[int, int]]:
    return [(lo, min(lo + size, n)) for lo in range(0, n, size)]


def block_shard_id(source_id: str, index: int) -> str:
    return shard_id_for(source_id, "concept-context", str(index))


def _row_progress(row: Mapping[str, Any]) -> tuple[bool, bool, bool, int, int]:
    status = row["status"]
    return (
        status == STATUS_OK,
        status == STATUS_NO_IMAGE,
        status != STATUS_NOT_ASKED and status not in CLIENT_SIDE,
        int(row["reasks"]),
        int(row["attempts"]),
    )


def committed_rows(store: Storage, source_id: str, hash_: str) -> dict[str, dict[str, Any]]:
    """Every committed row of the source's blocks under `hash_`, by folder key. Blocks commit in order and are never
    deleted, so the existing block indices form a prefix: reading stops at the first index with no state."""
    out: dict[str, dict[str, Any]] = {}
    index = 0
    while True:
        state = store.read_state(STAGE_CONTEXT, block_shard_id(source_id, index))
        if state is None:
            return out
        if state.stage_hash == hash_:
            for row in read_listed_table(store, state, FILE_CONTEXT).to_pylist():
                if row["stage_hash"] == hash_:
                    previous = out.get(row["folder_key"])
                    if previous is None or _row_progress(row) > _row_progress(previous):
                        out[row["folder_key"]] = row
        index += 1


# ---- what S3 reads -------------------------------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class GeneratedText:
    status: str
    keywords: tuple[str, ...]
    description: str
    raw: bytes | None  # the stored text file bytes (`ok` only), compared with a real file (decision 330 Q4)


def generated_texts(
    store: Storage, settings: ConceptsSettings, ctx: ContextSettings, source: SourceInput
) -> dict[str, GeneratedText]:
    """folder -> the committed text of every concept folder with a row matching its current key and the stage hash.
    Refused (`ConceptsInputError`) while a target has none: S3 never falls back to the folder name silently."""
    plan = plan_source(store, settings, ctx, source)
    rows = committed_rows(store, source.id, stage_hash(store.project_root, ctx))
    out: dict[str, GeneratedText] = {}
    pending = 0
    targets = {c.folder for c in plan.targets}
    enc = settings.rules.folder_mode.text_encoding
    for c in plan.discovery.concepts:
        row = rows.get(plan.chosen[c.folder].key(c.folder, c.folder_name))
        if c.folder in targets and waits(row, ctx.failed_reasks):
            pending += 1
            continue
        if row is None:
            continue
        try:
            raw = None if row["text"] is None else row["text"].encode(enc)
        except UnicodeEncodeError as exc:
            raise ConceptsInputError(
                f"source {source.id!r}, folder {c.folder!r}: cached concept text is not encodable as {enc}"
            ) from exc
        out[c.folder] = GeneratedText(row["status"], tuple(row["keywords"]), row["description"] or "", raw)
    if pending:
        raise ConceptsInputError(
            f"source {source.id!r}: {pending} concept folder(s) wait for a generated concept text "
            "(input.folder_mode.create_context.enabled is true); run concept_context first"
        )
    return out


# ---- the stage -----------------------------------------------------------------------------------------------------
@dataclass
class ContextSourceReport:
    source_id: str
    n_targets: int = 0
    n_blocks: int = 0
    blocks_done_before: int = 0
    blocks_ran: int = 0
    n_reused: int = 0  # rows taken from committed blocks
    n_generated: int = 0  # `ok` rows of the targets (reused or new)
    n_failed: int = 0
    n_waiting: int = (
        0  # committed rows a later stage run asks again (`settled` false), counted apart from n_failed
    )
    calls_sent: int = 0
    stopped: str | None = None
    generated: list[dict[str, Any]] = field(default_factory=list)  # per `ok` target: the concept report line
    notes: list[str] = field(default_factory=list)


@dataclass
class ContextReport:
    sources: dict[str, ContextSourceReport] = field(default_factory=dict)
    role_backends: list[dict[str, Any]] = field(
        default_factory=list
    )  # decision 327, every role of the client

    @property
    def stopped(self) -> bool:
        return any(r.stopped for r in self.sources.values())

    def lines(self) -> list[str]:
        out = [VlmSettings.role_backend_line(r) for r in self.role_backends]
        for rep in self.sources.values():
            out.append(
                f"source {rep.source_id}: {rep.n_targets} target(s), {rep.n_generated} generated, {rep.n_failed} "
                f"failed, {rep.n_reused} reused, {rep.calls_sent} call(s)"
                + (f", {rep.n_waiting} waiting for the next run" if rep.n_waiting else "")
                + (f", stopped: {rep.stopped}" if rep.stopped else "")
            )
            for g in rep.generated:
                out.append(
                    f"  {g['folder']}: generated from {len(g['images'])} {g['image_origin']} image(s), language "
                    f"{g['language']!r}, model {g['model_id']}, prompt {g['prompt_id']}"
                )
        return out


class _Stop(Exception):
    pass


def run_concept_context(
    store: Storage,
    settings: ConceptsSettings,
    ctx: ContextSettings,
    vlm: VlmSettings,
    client: VlmClient,
    *,
    run_id: str,
) -> ContextReport:
    """Write the missing concept texts of every folder-mode source. Refusals (disabled, a role the step cannot use,
    `max_calls` still `ask_user` with something to ask) come before any request."""
    if not ctx.enabled:
        raise ConceptsConfigError(
            "input.folder_mode.create_context.enabled is false: concept_context does not run"
        )
    role = vlm.roles.get(ROLE)
    if role is None:
        raise ConceptsConfigError(f"the VLM client was built without the role {ROLE!r}")
    check_role(role)
    report = ContextReport(role_backends=vlm.role_backends())
    hash_ = stage_hash(store.project_root, ctx)
    template = template_bytes(store.project_root).decode("utf-8")
    budget = _Budget(ctx.max_calls)
    for source in settings.sources:
        rep = report.sources[source.id] = ContextSourceReport(source.id)
        if report.stopped:
            rep.notes.append("not started: an earlier source stopped the stage")
            continue
        # safe point: a recorded stop admits no further source, before any of its planning reads (a stop recorded
        # during the previous source's last block never ends as this source's planning failure)
        cancel.check(f"{STAGE_CONTEXT} {source.id}")
        plan = plan_source(store, settings, ctx, source)
        _run_source(store, settings, ctx, role, client, plan, hash_, template, budget, rep)
    _ = run_id  # the run id names no artifact of this stage (rows are per folder key)
    # safe point on every return path (no target, every block resumed, a budget stop, a stop that withheld a later
    # wave after its block committed): a recorded stop is the shared interruption, never a successful step
    cancel.check(f"{STAGE_CONTEXT} report")
    return report


@dataclass
class _Budget:
    cap: int | None
    sent: int = 0

    def room(self) -> int:
        if self.cap is None:
            raise ConceptsConfigError(
                "input.folder_mode.create_context.max_calls is ask_user: set the call cap of this step"
            )
        return max(self.cap - self.sent, 0)


def _run_source(
    store: Storage,
    settings: ConceptsSettings,
    ctx: ContextSettings,
    role: RoleSettings,
    client: VlmClient,
    plan: SourcePlan,
    hash_: str,
    template: str,
    budget: _Budget,
    rep: ContextSourceReport,
) -> None:
    rep.n_targets = len(plan.targets)
    pool = committed_rows(store, plan.source.id, hash_)
    blocks = blocks_of(len(plan.targets), ctx.block_folders)
    rep.n_blocks = len(blocks)
    for index, (lo, hi) in enumerate(blocks):
        shard = block_shard_id(plan.source.id, index)
        # safe point (`curation.cancel`, decision 466): a recorded stop admits no further block; the blocks committed
        # stay, the client is closed by its owner (`run_context_stage`) and the step reports the shared interruption
        cancel.check(f"{STAGE_CONTEXT} {shard}")
        block = plan.targets[lo:hi]
        keys = [plan.chosen[c.folder].key(c.folder, c.folder_name) for c in block]
        digest = digest_of("context.block.v1", *keys)
        verdict = store.resume_check(STAGE_CONTEXT, shard, hash_, digest)
        if verdict.done and verdict.state is not None:
            done = _read_rows(store, verdict.state)
            if all(settled(r, ctx.failed_reasks) for r in done):
                rep.blocks_done_before += 1
                _count(rep, done, ctx, reused=True)
                continue
            # a committed block with unsettled rows (a stop after paid answers, a client-side refusal, a raised
            # failed_reasks): run it again; its settled rows come from `pool` and are never asked again
        try:
            rows, stopped = _block_rows(
                store, settings, ctx, role, client, plan, block, keys, pool, hash_, template, budget, rep
            )
        except _Stop as stop:  # nothing was paid in this block: there is nothing to keep
            rep.stopped = str(stop)
            return
        commit_shard(
            store,
            STAGE_CONTEXT,
            shard,
            hash_,
            digest,
            {FILE_CONTEXT: pa.Table.from_pylist(rows, schema=CONTEXT_SCHEMA)},
        )
        rep.blocks_ran += 1
        if (
            stopped is not None
        ):  # the paid answers are committed above; the unsettled rows wait for the next run
            rep.stopped = stopped
            return


def _read_rows(store: Storage, state: ShardState) -> list[dict[str, Any]]:
    with store.open_parquet(state, file_key(state, FILE_CONTEXT)) as pf:
        rows: list[dict[str, Any]] = pf.read().to_pylist()
    return rows


def _count(
    rep: ContextSourceReport, rows: Sequence[dict[str, Any]], ctx: ContextSettings, *, reused: bool
) -> None:
    for row in rows:
        rep.n_reused += reused
        if row["status"] == STATUS_OK:
            rep.n_generated += 1
            rep.generated.append(row)
        elif waits(row, ctx.failed_reasks):
            rep.n_waiting += 1
        else:
            rep.n_failed += 1


def _block_rows(
    store: Storage,
    settings: ConceptsSettings,
    ctx: ContextSettings,
    role: RoleSettings,
    client: VlmClient,
    plan: SourcePlan,
    block: Sequence[Concept],
    keys: Sequence[str],
    pool: Mapping[str, dict[str, Any]],
    hash_: str,
    template: str,
    budget: _Budget,
    rep: ContextSourceReport,
) -> tuple[list[dict[str, Any]], str | None]:
    """The rows of one block and the stop that ended it early (None when every row is final for this run). Raises
    `_Stop` only while nothing was paid in the block; after a paid answer a stop returns the rows to commit, so a paid
    answer is never thrown away (fix round 1, F2), and the unsettled rows wait for the next run."""
    fm = settings.rules.folder_mode
    rows: dict[int, dict[str, Any]] = {}
    ask: dict[int, VlmRequest] = {}
    reasks: dict[int, int] = {}
    for i, (c, key) in enumerate(zip(block, keys, strict=True)):
        prev = pool.get(key)
        if prev is not None and settled(prev, ctx.failed_reasks):
            rows[i] = {**prev, "folder": c.folder}
            rep.n_reused += 1
            continue
        chosen = plan.chosen[c.folder]
        base = {**_row(c.folder, key, hash_, chosen, role), "status": STATUS_NOT_ASKED}
        if not chosen.files:
            rows[i] = {**base, "status": STATUS_NO_IMAGE, "error": "the folder has no decodable still image"}
            continue
        ask[i] = _request(store, plan.source, c, chosen, fm.separator, template)
        reasks[i] = -1
        if prev is not None and prev["status"] not in CLIENT_SIDE and prev["status"] != STATUS_NOT_ASKED:
            # a paid failure with re-asks left: carry its answer, re-ask count and attempts on
            base, reasks[i] = {**prev, "folder": c.folder}, int(prev["reasks"])
        rows[i] = base
    paid = False
    stopped: str | None = None
    while ask:
        # safe point immediately before a wave is admitted (the first one too: its images were read above, after the
        # block's own safe point; then the requests past `room` and the re-asks): a recorded stop admits none. After
        # a paid wave the rows go back to be committed and the next safe point leaves through `Cancelled`; with
        # nothing paid there is nothing to keep
        try:
            cancel.check(f"{STAGE_CONTEXT} wave")
        except cancel.Cancelled:
            if not paid:
                raise
            break
        room = budget.room()
        if room == 0:
            stopped = f"input.folder_mode.create_context.max_calls {budget.cap} reached"
            break
        # at most `room` requests per wave: a client-side refusal reaches no provider and costs no call, so it leaves
        # its slot to the next wave (fix round 2, RR2); a block that fits sends in one wave, as before
        order = sorted(ask)
        waiting = {i: ask[i] for i in order[room:]}
        order = order[:room]
        got = client.run([ask[i] for i in order])
        sent = sum(1 for o in got if o.attempts_sent >= 1)
        budget.sent += sent  # `max_calls` counts requests that reached the provider, not transport attempts
        paid = paid or sent > 0
        rep.calls_sent += sum(o.attempts_sent for o in got)
        again: dict[int, VlmRequest] = {}
        for i, outcome in zip(order, got, strict=True):
            try:
                status, filled = _classify(outcome, fm)
            except (
                _Stop
            ) as stop:  # stage-wide: this folder keeps its last state (never asked, or its paid failure)
                stopped = stopped or str(stop)
                continue
            reasks[i] += 1
            rows[i] = {
                **rows[i],
                **filled,
                "status": status,
                "reasks": reasks[i],
                "attempts": rows[i]["attempts"] + outcome.attempts_sent,
            }
            if status != STATUS_OK and status not in CLIENT_SIDE and reasks[i] < ctx.failed_reasks:
                again[i] = ask[i]
        ask = {} if stopped else {**waiting, **again}
    if stopped is not None and not paid:
        raise _Stop(stopped)
    out = [rows[i] for i in range(len(block))]
    _count(rep, out, ctx, reused=False)  # the reused rows were counted as reused in the loop above
    return out, stopped


def _row(folder: str, key: str, hash_: str, chosen: Chosen, role: RoleSettings) -> dict[str, Any]:
    return {
        "folder": folder,
        "folder_key": key,
        "stage_hash": hash_,
        "status": STATUS_OK,
        "keywords": [],
        "description": None,
        "language": None,
        "text": None,
        "text_sha256": None,
        "images": [rp for _, rp, _ in chosen.files],
        "image_origin": chosen.origin,
        "model_id": None,
        "prompt_id": role.prompt_id,
        "request_hash": None,
        "attempts": 0,
        "reasks": 0,
        "error": None,
    }


def _request(
    store: Storage, source: SourceInput, c: Concept, chosen: Chosen, separator: str, template: str
) -> VlmRequest:
    views: dict[str, Any] = {}

    def view_of(kind: str) -> Any:
        if kind not in views:
            root = source.info_root if kind == "info_tree" else source.root
            views[kind] = store.input_view(str(root), what=f"input.sources[{source.id}]")
        return views[kind]

    images = tuple(view_of(kind).read(rp) for kind, rp, _ in chosen.files)
    data = json.dumps({"folder_name": c.folder_name, "separator": separator}, ensure_ascii=False)
    return VlmRequest(
        request_id=f"context:{source.id}:{c.folder}",
        role=ROLE,
        prompt_text=template.replace(PLACEHOLDER, data),  # never str.format: a folder name may hold braces
        images=images,
        image_paths=tuple(None for _ in images),
        image_labels=tuple(LABEL.format(n=n) for n in range(1, len(images) + 1)),
    )


def _classify(outcome: Outcome, fm: Any) -> tuple[str, dict[str, Any]]:
    """(status, row fields) of one answer. A stage-wide error raises `_Stop` (the folder waits for the next run)."""
    error = outcome.error
    if error is not None:
        # this folder's own images, refused by the client before any request (fix round 1, F2b)
        if isinstance(error, RequestTooLarge | ImageError):
            status = STATUS_TOO_LARGE if isinstance(error, RequestTooLarge) else STATUS_IMAGE_ERROR
            return status, {"error": f"{type(error).__name__}: {error}"}
        if isinstance(error, MalformedResponse) and outcome.attempts_sent >= 1:
            return STATUS_SCHEMA_INVALID, {"error": f"{type(error).__name__}: {error}"}
        if (
            isinstance(error, ProviderRejected)
            and outcome.attempts_sent >= 1
            and 400 <= error.status < 500
            and error.status not in BACKEND_STOP_STATUSES
        ):
            return STATUS_REJECTED, {"error": f"{type(error).__name__}: {error}"}
        raise _Stop(f"{type(error).__name__}: {error}")
    result = outcome.result
    assert result is not None  # exactly one of result and error is set
    filled: dict[str, Any] = {"model_id": result.model_id, "request_hash": result.request_hash, "error": None}
    if result.status != VLM_OK or not isinstance(result.parsed, Mapping):
        status = result.status if result.status != VLM_OK else STATUS_SCHEMA_INVALID
        return status, {**filled, "error": f"answer status {result.status}"}
    parsed = result.parsed
    words: list[str] = []
    seen: set[str] = set()
    for raw in parsed.get("keywords", []):
        text = unicodedata.normalize("NFC", str(raw)).strip()
        if fm.separator in text or "\n" in text or "\r" in text:
            return STATUS_UNSERIALIZABLE, {
                **filled,
                "error": f"keyword {text!r} holds the separator or a line break",
            }
        folded = fm.compare.fold(text)
        if text and folded not in seen:
            seen.add(folded)
            words.append(text)
    if not words:
        return STATUS_NO_KEYWORD, {**filled, "error": "no keyword left after trim and keyword_compare"}
    description = str(parsed.get("description", "")).strip()
    text = fm.separator.join(words) + "\n" + description + "\n"
    try:
        sha = hashlib.sha256(text.encode(fm.text_encoding)).hexdigest()
    except UnicodeEncodeError as exc:
        return STATUS_UNSERIALIZABLE, {**filled, "error": f"not encodable as {fm.text_encoding}: {exc}"}
    return STATUS_OK, {
        **filled,
        "keywords": words,
        "description": description,
        "language": str(parsed.get("language", "")),
        "text": text,
        "text_sha256": sha,
    }


# ---- export and in-place write -------------------------------------------------------------------------------------
@dataclass
class ExportReport:
    output: str
    written: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # in place: a concept text file already exists
    # a stored text S3 no longer reads as `generated`: a user's text file or a mapping-CSV row gives the concept now
    superseded: list[str] = field(default_factory=list)
    refused: list[str] = field(
        default_factory=list
    )  # in place: a link or junction on the path, or no hard links
    reasons: dict[str, str] = field(default_factory=dict)  # refused target -> why
    removed: list[str] = field(
        default_factory=list
    )  # export: a mirror file an earlier run wrote, now superseded


def export_concept_context(
    store: Storage, settings: ConceptsSettings, ctx: ContextSettings, *, output: str | None = None
) -> ExportReport:
    """Write every stored `ok` text out (idempotent). `output` defaults to `create_context.output`."""
    mode = output or ctx.output
    if mode not in CONTEXT_OUTPUTS:
        raise ConceptsConfigError(f"output must be one of {list(CONTEXT_OUTPUTS)}, got {mode!r}")
    name = settings.rules.folder_mode.text_names[0]
    rep = ExportReport(mode)
    index: list[dict[str, str]] = []
    for source in settings.sources:
        texts = generated_texts(store, settings, ctx, source)
        # fix round 1 (F1): only what S3 reads as `generated` (the current targets and byte-equal files, decision 330
        # Q4), decided by S3's own discovery, so a CSV row or a user's file that came later always wins
        disc = _discover(store, settings, source, plan_s2(store, settings, source.id), texts)
        read_as_generated = {c.folder for c in disc.concepts if c.keywords_source == SOURCE_GENERATED}
        for folder in sorted(texts, key=lambda f: f.encode("utf-8", errors="surrogatepass")):
            g = texts[folder]
            if g.status != STATUS_OK or g.raw is None:
                continue  # export: the index drops it, and `_sweep_mirror` below removes its mirror file
            where = f"{source.id}/{folder}/{name}"
            if folder not in read_as_generated:
                rep.superseded.append(where)  # never written nor indexed
                if mode == "export":
                    _remove_stale_mirror(store, f"{ctx.export_dir}/{source.id}/{folder}/{name}", rep, where)
                continue
            if mode == "export":
                key = f"{ctx.export_dir}/{source.id}/{folder}/{name}"
                local = store.local_root()
                current = store.stat(key)
                if current is not None and local is not None and (local / key).read_bytes() == g.raw:
                    rep.unchanged.append(where)
                else:
                    writer = store.open_writer(key)
                    try:
                        writer.write(g.raw)
                        writer.commit()
                    except BaseException:
                        writer.abort()
                        raise
                    rep.written.append(where)
                index.append(
                    {
                        "source_id": source.id,
                        "folder": folder,
                        "file": key,
                        "sha256": hashlib.sha256(g.raw).hexdigest(),
                    }
                )
            else:
                _write_in_place(store, settings, source, folder, g.raw, rep, where)
        if mode == "export":
            _sweep_mirror(store, ctx, source.id, {e["file"] for e in index}, rep)
    if mode == "export":
        _sweep_removed_sources(store, ctx, {source.id for source in settings.sources}, rep)
        body = json.dumps({"files": index}, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8")
        writer = store.open_writer(f"{ctx.export_dir}/{EXPORT_INDEX}")
        try:
            writer.write(body)
            writer.commit()
        except BaseException:
            writer.abort()
            raise
    return rep


def _remove_stale_mirror(store: Storage, key: str, rep: ExportReport, where: str) -> None:
    """Remove the mirror file an earlier export wrote for a folder that is superseded now, so a user who copies the tree
    in never brings the superseded text back (fix round 2, RR1). The mirror tree is pipeline-owned under the data root
    (never an input root). On a filesystem root the resolved path must be exactly the expected one: a link or junction
    on the way, or a link as the file, is refused and reported, never followed."""
    local = store.local_root()
    if local is not None:
        path = local.joinpath(*key.split("/"))
        if not os.path.lexists(path):
            return
        expected = Path(os.path.realpath(local)).joinpath(*key.split("/"))
        if os.path.normcase(os.path.realpath(path)) != os.path.normcase(str(expected)) or path.is_symlink():
            rep.refused.append(where)
            rep.reasons[where] = "a link or junction on the path of the superseded mirror file; not removed"
            return
    elif store.stat(key) is None:
        return
    store.delete(key)
    rep.removed.append(where)


def _sweep_mirror(
    store: Storage, ctx: ContextSettings, source_id: str, kept: set[str], rep: ExportReport
) -> None:
    """Remove every listed mirror file of this source that the new index does not hold: a folder with no current stored
    text (its images changed, or it left the dataset). The listing never follows or lists links, and each removal goes
    through `_remove_stale_mirror`, so the same containment rules apply."""
    top = f"{ctx.export_dir}/"
    stale = [
        item.key
        for page in store.list_pages(f"{top}{source_id}/")
        for item in page.items
        if item.key.startswith(f"{top}{source_id}/") and item.key not in kept
    ]
    for key in sorted(stale, key=lambda k: k.encode("utf-8", errors="surrogatepass")):
        _remove_stale_mirror(store, key, rep, key[len(top) :])


def _sweep_removed_sources(
    store: Storage, ctx: ContextSettings, sources: set[str], rep: ExportReport
) -> None:
    """Remove files under source subtrees no longer present in the configuration."""
    top = f"{ctx.export_dir}/"
    stale = []
    for page in store.list_pages(ctx.export_dir):
        for item in page.items:
            if item.key.startswith(top):
                relative = item.key[len(top) :]
                parts = relative.split("/")
                if len(parts) >= 3 and parts[0] not in sources:
                    stale.append(item.key)
    for key in sorted(stale, key=lambda k: k.encode("utf-8", errors="surrogatepass")):
        _remove_stale_mirror(store, key, rep, key[len(top) :])


def _local_root(store: Storage, location: str, what: str) -> Path:
    if "://" in location:
        raise ConceptsConfigError(
            f"{what} {location!r} is an object store: input.folder_mode.create_context.output in_place needs a "
            "filesystem root (no exclusive create on an object store)"
        )
    path = Path(location)
    return path if path.is_absolute() else store.project_root / path


def _write_in_place(
    store: Storage,
    settings: ConceptsSettings,
    source: SourceInput,
    folder: str,
    raw: bytes,
    rep: ExportReport,
    where: str,
) -> None:
    """Into the info tree's folder when `info_root` is set, else the dataset folder. The folder's resolved path must be
    exactly the expected one (any link or junction on the way is refused); any concept text file name already present
    is a skip; the bytes go to a temporary file in the same folder, hard-linked to the final name (the link fails when
    the name exists, so a file that appears meanwhile is never overwritten), then the temporary file is removed."""
    fm = settings.rules.folder_mode
    location = source.info_root if source.info_root is not None else source.root
    what = f"input.sources[{source.id}]." + ("info_root" if source.info_root is not None else "root")
    root = _local_root(store, location, what)
    expected = Path(os.path.realpath(root)).joinpath(*folder.split("/"))
    target_dir = root.joinpath(*folder.split("/"))
    if os.path.normcase(os.path.realpath(target_dir)) != os.path.normcase(str(expected)) or any(
        p.is_symlink() for p in [target_dir, *target_dir.parents][: len(folder.split("/"))]
    ):
        rep.refused.append(where)
        return
    if source.info_root is not None and not target_dir.is_dir():
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:  # a read-only info root or share: nothing was created
            _refuse(rep, where, "the info folder cannot be created", exc)
            return
    if any(os.path.lexists(target_dir / n) for n in fm.text_names):
        rep.skipped.append(where)
        return
    final = target_dir / fm.text_names[0]
    # pid and a random token: a stale temporary file of an earlier run never collides (fix round 1, F4)
    temp = target_dir / f".{fm.text_names[0]}.{os.getpid()}.{uuid.uuid4().hex}.ctxgen.tmp"
    try:
        fh = open(temp, "xb")
    except OSError as exc:  # a read-only folder or share: nothing was created
        _refuse(rep, where, "the temporary file cannot be created", exc)
        return
    try:  # from here the file is ours to remove, whatever happens
        with fh:
            fh.write(raw)
        try:
            os.link(temp, final)
        except FileExistsError:
            rep.skipped.append(where)
            return
        except (
            OSError
        ) as exc:  # no hard links here (exFAT, FAT, some SMB shares), or no right to link: nothing written
            _refuse(rep, where, "hard link refused, so no write that cannot overwrite", exc)
            return
        rep.written.append(where)
    finally:
        temp.unlink(missing_ok=True)


def _refuse(rep: ExportReport, where: str, what: str, exc: OSError) -> None:
    """Report a refused target with the real reason: the errno name and the system's message (fix round 2, RR3)."""
    code = errno.errorcode.get(exc.errno, "no errno") if exc.errno is not None else "no errno"
    rep.refused.append(where)
    rep.reasons[where] = f"{what}: {code}, {exc.strerror or exc} ({type(exc).__name__})"
