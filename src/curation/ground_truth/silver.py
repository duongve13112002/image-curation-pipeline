"""The silver-label step of G step 3 (docs/stages/G-ground-truth.md): a teacher VLM labels gold images through the S7 client,
twice with the answer options in opposite orders; a teacher counts only after it passed its gold check.

Flow (R-007, R-006, R-031):
1. Candidates are the gold images of the scenarios named (`gold_exact` rows of the answer key), in a seeded hash order,
   at most `ground_truth.silver.max_images` of them. Every candidate is a gold image of a folder with keywords, so the
   gold check costs no extra call: the `concept` answer of the same request is the check. Calls = 2 x images.
2. The images go out in chunks (`ground_truth.silver.chunk_images` images per chunk, one resumable shard each, state written
   last); the client sends a chunk concurrently. A chunk with a failed request (budget, provider, transport) commits
   nothing, so a rerun redoes it; a schema-invalid or refused answer is a final outcome and is committed and counted.
3. Per field, equal answers of the two orders are a silver label; different answers are a review item, never a label.
4. Gold check (pure function of the committed answers): among the images whose two `concept` answers agree, the share
   that says `yes` meets `decision.recall_target` by the `fit.confirm` rule (a gold image the teacher cannot see is a
   correct image it would lose, R-001), with at least `ground_truth.min_items_per_class` such images; and the share of
   valid pairs whose `concept` answers differ is at most `fit.false_flag_budget.silver` (a concept disagreement only
   counts against the teacher's acceptance, it makes no review item; decision 313). Either failing raises `TeacherRejected`: the check is written, no
   silver label is.
5. A fit never scores a scorer on silver labels of its own family (`silver_for_scorer`).

Gold labels only the concept, so the other five fields rest on the trust the concept check earns; the check report
says so. Nothing here names a model, or reads or writes a word list (R-032)."""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import pyarrow as pa

from curation.profile.families import warn_unmapped
from curation.storage import Storage, shard_id_for
from curation.vlm.errors import VlmConfigError
from curation.vlm.types import OK, REFUSED, Outcome, VlmRequest

from .build import listed_key, read_rows
from .errors import GroundTruthConfigError, SameFamilyError, SilverError, TeacherRejected
from .hooks import concept_reference_rows
from .silver_prompt import (
    CONCEPT,
    ORDER_FORWARD,
    ORDER_REVERSE,
    ORDERS,
    SCHEMA_ID,
    SILVER_FIELDS,
    TEACHER_PROMPT,
    answer_values,
    prompt_hash,
    render_prompt,
)
from .silver_tables import (
    ANSWER_INVALID,
    ANSWER_OK,
    ANSWER_REFUSED,
    ANSWERS_FILE,
    ANSWERS_SCHEMA,
    CHECK_FILE,
    CHECK_SCHEMA,
    LABELS_FILE,
    LABELS_SCHEMA,
    REASON_DISAGREE,
    REVIEW_FILE,
    REVIEW_ITEMS_SCHEMA,
    RUN_FILE,
    TIER_SILVER,
)

STAGE = "silver"  # protocol-bound: the stage name in storage keys and state files
# artifact-bound: changes when a stored layout or a rule of this step changes (silver-2: the `request_fingerprint` column of
# the label and check tables; the fingerprint also sits in the teacher identity, so a run of silver-1 never resumes;
# silver-3, decision 313: the check's budget is `fit.false_flag_budget.silver`, column `false_flag_budget`, so a chunk of
# silver-2 is asked again; a finished silver-2 run stays readable, `read_silver` never looks at the version)
FORMAT_VERSION = "silver-3"
SPLITS = ("dev", "test")  # protocol-bound: `labels_gt.split` values
CONFIRM_RULES = ("point_estimate", "ci_lower")  # protocol-bound: the two rules `fit.confirm` names
METHODS = ("wilson", "normal")  # protocol-bound: `ground_truth.intervals.method`
YES = "yes"  # protocol-bound: the teacher's concept answer that matches a gold image


# ---- settings ----------------------------------------------------------------------------------------------------
def _bad(path: str, message: str) -> GroundTruthConfigError:
    return GroundTruthConfigError(f"{path}: {message}")


def _get(block: Any, path: str, key: str) -> Any:
    if not isinstance(block, Mapping) or key not in block:
        raise _bad(f"{path}.{key}" if path else key, "missing")
    value = block[key]
    if type(value).__name__ == "Sentinel":
        raise _bad(
            f"{path}.{key}", f"is still the sentinel {getattr(value, 'name', '?')!r}; set it in the profile"
        )
    return value


def _is_number(value: Any) -> bool:
    # an int is always finite; `math.isfinite` converts to float and raises OverflowError on one beyond float range, so
    # an extreme integer reaches the keyed range check of its caller instead
    if isinstance(value, bool):
        return False
    return isinstance(value, int) or (isinstance(value, float) and math.isfinite(value))


@dataclass(frozen=True)
class SilverSettings:
    """Every value of the silver step; each comes from the profile and a missing or sentinel value is refused."""

    recall_target: float
    # `fit.false_flag_budget.silver`, never the doubt rate `decision.review_budget_fraction`
    false_flag_budget: float
    interval_method: str
    confidence: float
    confirm: str
    min_items_per_class: int
    max_images: int | None
    families: Mapping[str, str]
    chunk_images: int
    seed: int

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> SilverSettings:
        decision = _get(values, "", "decision")
        truth = _get(values, "", "ground_truth")
        fit = _get(values, "", "fit")
        if (
            fit.get("confirm_scope", "test_split") != "test_split"
        ):  # T-FITCV: only the router fit has a fold builder
            raise _bad(
                "fit.confirm_scope",
                f"{fit.get('confirm_scope')!r} is supported by the router fit only; the teacher's gold check confirms "
                "by `fit.confirm` on one set, so set it to 'test_split'",
            )
        silver = _get(truth, "ground_truth", "silver")
        intervals = _get(truth, "ground_truth", "intervals")
        recall = _get(decision, "decision", "recall_target")
        budget = _get(_get(fit, "fit", "false_flag_budget"), "fit.false_flag_budget", "silver")
        if not _is_number(recall) or not 0 < recall <= 1:
            raise _bad("decision.recall_target", f"must be a number in (0, 1], got {recall!r}")
        if not _is_number(budget) or not 0 <= budget <= 1:
            raise _bad("fit.false_flag_budget.silver", f"must be a number in [0, 1], got {budget!r}")
        method = _get(intervals, "ground_truth.intervals", "method")
        if method not in METHODS:
            raise _bad("ground_truth.intervals.method", f"must be one of {list(METHODS)}, got {method!r}")
        confidence = _get(intervals, "ground_truth.intervals", "confidence")
        if not _is_number(confidence) or not 0 < confidence < 1:
            raise _bad("ground_truth.intervals.confidence", f"must be a number in (0, 1), got {confidence!r}")
        confirm = _get(fit, "fit", "confirm")
        if confirm not in CONFIRM_RULES:
            raise _bad("fit.confirm", f"must be one of {list(CONFIRM_RULES)}, got {confirm!r}")
        minimum = _get(truth, "ground_truth", "min_items_per_class")
        if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
            raise _bad("ground_truth.min_items_per_class", f"must be an integer >= 1, got {minimum!r}")
        cap = _get(silver, "ground_truth.silver", "max_images")
        if cap is not None and (isinstance(cap, bool) or not isinstance(cap, int) or cap < 1):
            raise _bad("ground_truth.silver.max_images", f"must be null or an integer >= 1, got {cap!r}")
        families = _get(silver, "ground_truth.silver", "families")
        if not isinstance(families, Mapping) or not all(
            isinstance(k, str) and isinstance(v, str) and v for k, v in families.items()
        ):
            raise _bad("ground_truth.silver.families", "must map model ids to non-empty family names")
        chunk = _get(silver, "ground_truth.silver", "chunk_images")
        if isinstance(chunk, bool) or not isinstance(chunk, int) or chunk < 1:
            raise _bad("ground_truth.silver.chunk_images", f"must be an integer >= 1, got {chunk!r}")
        seed = _get(truth, "ground_truth", "seed")
        if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
            raise _bad("ground_truth.seed", f"must be an integer >= 0, got {seed!r}")
        return cls(
            float(recall),
            float(budget),
            str(method),
            float(confidence),
            str(confirm),
            minimum,
            cap,
            dict(families),
            chunk,
            seed,
        )

    @classmethod
    def from_config(cls, config: Any) -> SilverSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))

    def view(self) -> dict[str, Any]:
        """Every value that changes the labels or the check (hashed into the stage hash of the final shard)."""
        return {
            "recall_target": self.recall_target,
            "false_flag_budget": self.false_flag_budget,
            "interval": [self.interval_method, self.confidence],
            "confirm": self.confirm,
            "min_items_per_class": self.min_items_per_class,
        }


# ---- who the teacher is ------------------------------------------------------------------------------------------
def _plain(value: Any) -> Any:
    """Mappings and sequences of validated settings as plain JSON values (key order does not matter)."""
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


@dataclass(frozen=True)
class Teacher:
    """The identity a silver label records (provenance, R-007): who wrote it, with which model, prompt and mode."""

    role: str
    backend: str
    provider: str
    model_id: str
    model_revision: str | None
    scoring_mode: str
    # canonical hash of every non-secret setting that changes what the model answers (sampling, token cap, image
    # preparation, reasoning, output schema, backend dialect, request body); a changed one never resumes old answers
    request_fingerprint: str

    @property
    def annotator(self) -> str:
        """The `annotator` text of a silver row: it names the provider and the model, never a person."""
        return f"vlm:{self.provider}:{self.model_id}"

    @classmethod
    def from_vlm(cls, settings: Any, role: str) -> Teacher:
        """Read the role from validated `VlmSettings` and refuse one the step cannot use: another prompt id, another
        schema, a mode that is not `generate`, or thinking left on (R-006)."""
        spec = settings.roles[role]
        where = f"vlm.roles.{role}"
        if spec.prompt_id != TEACHER_PROMPT:
            raise SilverError(
                f"{where}.prompt_id: the silver step has the template of {TEACHER_PROMPT!r} only, got {spec.prompt_id!r}"
            )
        if spec.mode != "generate":
            raise SilverError(f"{where}.mode must be generate, got {spec.mode!r}")
        if spec.output.get("schema_id") != SCHEMA_ID or spec.output.get("format") != "json_schema":
            raise SilverError(f"{where}.output must be a json_schema of {SCHEMA_ID}")
        if spec.reasoning.get("mode") != "off":
            raise SilverError(f"{where}.reasoning.mode must be off for the teacher (R-006)")
        backend = settings.backends[spec.backend]
        if backend.accepted_image_formats is None:
            raise VlmConfigError(
                f"{where} uses backend {spec.backend!r} without "
                f"vlm.backends.{spec.backend}.accepted_image_formats: silver judging sends images, "
                "so configure an image-capable teacher backend"
            )
        # the fields the S7 client hashes into a request (`vlm/client.py` `_hash_doc`) plus the image limits and the
        # thinking-off wire form it applies; endpoints, timeouts, retries and concurrency do not change an answer
        fingerprint = _digest(
            {
                "role": role,
                "prompt_id": spec.prompt_id,
                "mode": spec.mode,
                "max_tokens": spec.max_tokens,
                "image": None
                if spec.image is None
                else {
                    "max_side": settings.image_max_side,
                    "resample": settings.image_resample,
                    "max_image_pixels": settings.max_image_pixels,
                    "format": spec.image.format,
                    "jpeg_quality": spec.image.jpeg_quality,
                    "transport": spec.image.transport,
                },
                "sampling": _plain(spec.sampling),
                "logprobs": _plain(spec.logprobs),
                "reasoning": _plain(spec.reasoning),
                "output": _plain(spec.output),
                "backend": {
                    "provider": backend.provider,
                    "dialect": backend.dialect,
                    "model_id": backend.model_id,
                    "revision": backend.model_revision,
                    "accepted_image_formats": sorted(backend.accepted_image_formats),
                    "thinking_off_wire": _plain(backend.thinking_off_wire),
                },
                "extra_body": _plain(backend.extra_body),
                "extra_header_names": sorted(backend.extra_headers),
            }
        )
        return cls(
            role,
            backend.name,
            backend.provider,
            backend.model_id,
            backend.model_revision,
            spec.mode,
            fingerprint,
        )

    def as_json(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "backend": self.backend,
            "provider": self.provider,
            "model_id": self.model_id,
            "model_revision": self.model_revision,
            "scoring_mode": self.scoring_mode,
            "request_fingerprint": self.request_fingerprint,
            "annotator": self.annotator,
        }


class TeacherClient(Protocol):
    """What the step needs from the S7 client: concurrent requests in, one outcome per request out."""

    def run(self, requests: Sequence[VlmRequest]) -> list[Outcome]: ...


# ---- candidates --------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Candidate:
    source_id: str
    relative_path: str
    split: str
    keywords: tuple[str, ...]


def select_candidates(
    labels: Sequence[Mapping[str, Any]], settings: SilverSettings
) -> tuple[list[Candidate], dict[str, int]]:
    """The gold images (user labels, `gold_exact`) of the answer-key rows given, in a seeded hash order, the first
    `max_images` of them. An image with no keyword has no concept to ask about and is counted, not asked."""
    seen: set[tuple[str, str]] = set()
    pool: list[Candidate] = []
    no_keywords = 0
    for row in concept_reference_rows([dict(r) for r in labels]):
        occ = row["occurrence_id"]
        key = (occ["source_id"], occ["relative_path"])
        if key in seen:
            continue
        seen.add(key)
        split = row["split"]
        if split not in SPLITS:
            raise SilverError(f"labels_gt row {key} has split {split!r}, expected one of {list(SPLITS)}")
        keywords = tuple(str(k) for k in row["expected_tags"])
        if not keywords:
            no_keywords += 1
            continue
        pool.append(Candidate(key[0], key[1], str(split), keywords))

    def rank(c: Candidate) -> str:
        return hashlib.sha256(f"{settings.seed}|{c.source_id}|{c.relative_path}".encode()).hexdigest()

    pool.sort(key=lambda c: (rank(c), c.source_id, c.relative_path))
    kept = pool if settings.max_images is None else pool[: settings.max_images]
    return kept, {
        "gold_images": len(pool) + no_keywords,
        "no_keywords": no_keywords,
        "not_asked_cap": len(pool) - len(kept),
        "asked": len(kept),
    }


def planned_calls(images: int) -> int:
    """Requests the step sends for `images` images: one per answer order."""
    return len(ORDERS) * images


# ---- asking ------------------------------------------------------------------------------------------------------
def _digest(*parts: Any) -> str:
    blob = json.dumps(parts, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()


def _request_id(run_id: str, c: Candidate, order: str) -> str:
    return f"silver|{run_id}|{c.source_id}|{c.relative_path}|{order}"


def answer_rows(
    teacher: Teacher, run_id: str, chunk: Sequence[Candidate], images: Sequence[bytes], client: TeacherClient
) -> list[dict[str, Any]]:
    """Send one chunk (both orders of every image, concurrently inside the client) and return its `teacher_answers`
    rows. A request that failed to produce an outcome (budget, provider, transport) raises `SilverError` and the chunk
    commits nothing; a schema-invalid or refused answer is a row."""
    requests: list[VlmRequest] = []
    for c, image in zip(chunk, images, strict=True):
        for order in ORDERS:
            requests.append(
                VlmRequest(
                    request_id=_request_id(run_id, c, order),
                    role=teacher.role,
                    prompt_text=render_prompt(c.keywords, order),
                    image=image,
                )
            )
    outcomes = {o.request_id: o for o in client.run(requests)}
    failed = [o for o in outcomes.values() if o.error is not None or o.result is None]
    if len(outcomes) != len(requests) or failed:
        first = failed[0].error if failed else None
        raise SilverError(
            f"{len(failed)} of {len(requests)} request(s) of the chunk produced no outcome"
            + (f" (first: {type(first).__name__}: {first})" if first is not None else "")
            + "; nothing of the chunk is committed, a rerun asks it again (calls already counted by the ledger stay counted)"
        )
    rows: list[dict[str, Any]] = []
    for c in chunk:
        for order in ORDERS:
            result = outcomes[_request_id(run_id, c, order)].result
            assert result is not None
            values = answer_values(result.parsed) if result.status == OK else None
            if result.status == REFUSED:
                status = ANSWER_REFUSED
            elif values is None:
                status = ANSWER_INVALID
            else:
                status = ANSWER_OK
            rows.append(
                {
                    "source_id": c.source_id,
                    "relative_path": c.relative_path,
                    "split": c.split,
                    "keywords": list(c.keywords),
                    "order": order,
                    "status": status,
                    "answer": json.dumps(values, sort_keys=True) if values is not None else None,
                    "request_hash": result.request_hash,
                }
            )
    return rows


# ---- combining the two orders -------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Pair:
    source_id: str
    relative_path: str
    split: str
    keywords: tuple[str, ...]
    forward: Mapping[str, Any]
    reverse: Mapping[str, Any]

    @property
    def valid(self) -> bool:
        return bool(self.forward["status"] == ANSWER_OK and self.reverse["status"] == ANSWER_OK)

    def values(self, order: str) -> dict[str, str]:
        row = self.forward if order == ORDER_FORWARD else self.reverse
        got: dict[str, str] = json.loads(row["answer"])
        return got


def pairs_of(rows: Sequence[Mapping[str, Any]]) -> list[Pair]:
    """The `teacher_answers` rows grouped per image; an image with one order missing is a defect of the stored rows."""
    grouped: dict[tuple[str, str], dict[str, Mapping[str, Any]]] = defaultdict(dict)
    for r in rows:
        grouped[(r["source_id"], r["relative_path"])][r["order"]] = r
    out: list[Pair] = []
    for key in sorted(grouped):
        got = grouped[key]
        if set(got) != set(ORDERS):
            raise SilverError(
                f"teacher_answers of {key} has the orders {sorted(got)}, expected {list(ORDERS)}"
            )
        first = got[ORDER_FORWARD]
        out.append(
            Pair(
                key[0],
                key[1],
                first["split"],
                tuple(first["keywords"]),
                got[ORDER_FORWARD],
                got[ORDER_REVERSE],
            )
        )
    return out


@dataclass(frozen=True)
class CheckResult:
    accepted: bool
    reason: str
    images: int
    pairs_valid: int
    pairs_invalid: int
    pairs_refused: int
    concept_agreed: int
    concept_yes: int
    concept_disagree: int
    recall_lower: float | None
    recall_upper: float | None
    parts: tuple[str, ...]  # one line per part: the value, its bound and the profile key that sets the bound


def gold_check(pairs: Sequence[Pair], settings: SilverSettings) -> CheckResult:
    """The gold check (module docstring, step 4). Pure: counts in, verdict out."""
    from curation.fit.intervals import interval  # imported late: `curation.fit` imports this package
    from curation.fit.result import meets

    valid = [p for p in pairs if p.valid]
    refused = sum(1 for p in pairs if ANSWER_REFUSED in (p.forward["status"], p.reverse["status"]))
    invalid = len(pairs) - len(valid) - refused
    agreed = [p for p in valid if p.values(ORDER_FORWARD)[CONCEPT] == p.values(ORDER_REVERSE)[CONCEPT]]
    yes = sum(1 for p in agreed if p.values(ORDER_FORWARD)[CONCEPT] == YES)
    disagree = len(valid) - len(agreed)
    m, c = settings.interval_method, settings.confidence
    lo, hi = interval(yes, len(agreed), m, c) if agreed else (None, None)
    problems: list[str] = []
    parts = [
        f"concept recall on gold: {yes} of {len(agreed)} images whose two orders agree answer yes "
        f"(target {settings.recall_target} from decision.recall_target, rule {settings.confirm}: losing a correct "
        "gold image is the worse error, R-001)",
        f"order disagreement on gold: {disagree} of {len(valid)} valid pairs differ on the concept "
        f"(at most {settings.false_flag_budget} from fit.false_flag_budget.silver: a concept "
        "disagreement only counts against the teacher's acceptance, it makes no review item)",
        f"rows needed: at least {settings.min_items_per_class} agreed images (ground_truth.min_items_per_class), "
        f"have {len(agreed)}",
    ]
    if len(agreed) < settings.min_items_per_class:
        problems.append(
            f"too few agreed gold images: {len(agreed)} < ground_truth.min_items_per_class {settings.min_items_per_class}"
        )
    elif not meets(yes, len(agreed), settings.recall_target, settings.confirm, m, c):
        problems.append(
            f"concept recall {yes}/{len(agreed)} does not meet decision.recall_target {settings.recall_target} "
            f"by the {settings.confirm} rule"
        )
    if not valid or not meets(
        len(valid) - disagree, len(valid), 1 - settings.false_flag_budget, settings.confirm, m, c
    ):
        problems.append(
            f"order disagreement {disagree}/{len(valid)} exceeds fit.false_flag_budget.silver "
            f"{settings.false_flag_budget} by the {settings.confirm} rule"
        )
    return CheckResult(
        not problems,
        "; ".join(problems) if problems else "passed",
        len(pairs),
        len(valid),
        invalid,
        refused,
        len(agreed),
        yes,
        disagree,
        lo,
        hi,
        tuple(parts),
    )


def build_labels(
    pairs: Sequence[Pair], teacher: Teacher, run_id: str, hash_of_prompt: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(silver labels, review items): per image and field, equal answers are a label, different ones a review item.
    `concept` makes neither: gold already labels it. An image with an invalid or refused answer makes nothing."""
    labels: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    for p in pairs:
        if not p.valid:
            continue
        a, b = p.values(ORDER_FORWARD), p.values(ORDER_REVERSE)
        for name in SILVER_FIELDS:
            if a[name] == b[name]:
                labels.append(
                    {
                        "source_id": p.source_id,
                        "relative_path": p.relative_path,
                        "split": p.split,
                        "field": name,
                        "value": a[name],
                        "tier": TIER_SILVER,
                        "annotator": teacher.annotator,
                        "backend": teacher.backend,
                        "provider": teacher.provider,
                        "model_id": teacher.model_id,
                        "model_revision": teacher.model_revision,
                        "prompt_id": TEACHER_PROMPT,
                        "prompt_hash": hash_of_prompt,
                        "schema_id": SCHEMA_ID,
                        "scoring_mode": teacher.scoring_mode,
                        "request_fingerprint": teacher.request_fingerprint,
                        "silver_run_id": run_id,
                        "request_hash_forward": p.forward["request_hash"],
                        "request_hash_reverse": p.reverse["request_hash"],
                    }
                )
            else:
                items.append(
                    {
                        "source_id": p.source_id,
                        "relative_path": p.relative_path,
                        "split": p.split,
                        "keywords": list(p.keywords),
                        "field": name,
                        "answer_forward": a[name],
                        "answer_reverse": b[name],
                        "reason": REASON_DISAGREE,
                        "annotator": teacher.annotator,
                        "silver_run_id": run_id,
                    }
                )
    return labels, items


# ---- the run -----------------------------------------------------------------------------------------------------
@dataclass
class SilverReport:
    run_id: str
    accepted: bool
    check: CheckResult
    chunks: int
    resumed_chunks: int
    calls_planned: int
    labels: int
    review_items: int
    review_files: list[str] = field(default_factory=list)
    candidates: dict[str, int] = field(default_factory=dict)


def _check_run_id(run_id: str) -> None:
    if not run_id or not all(c.isalnum() or c in "-_." for c in run_id) or run_id.startswith("."):
        raise SilverError(f"run id {run_id!r} must be letters, digits, '-', '_' or '.'")


def _table(rows: Sequence[Mapping[str, Any]], schema: pa.Schema) -> pa.Table:
    return pa.Table.from_pylist([dict(r) for r in rows], schema=schema)


def _chunk_shard(run_id: str, n: int) -> str:
    return shard_id_for("answers", run_id, str(n))


def _final_shard(run_id: str) -> str:
    return shard_id_for("final", run_id)


def _check_row(
    check: CheckResult, teacher: Teacher, settings: SilverSettings, run_id: str, hash_of_prompt: str
) -> dict[str, Any]:
    recall = check.concept_yes / check.concept_agreed if check.concept_agreed else None
    share = check.concept_disagree / check.pairs_valid if check.pairs_valid else None
    return {
        "silver_run_id": run_id,
        "accepted": check.accepted,
        "reason": check.reason,
        "annotator": teacher.annotator,
        "model_id": teacher.model_id,
        "model_revision": teacher.model_revision,
        "request_fingerprint": teacher.request_fingerprint,
        "prompt_hash": hash_of_prompt,
        "images": check.images,
        "pairs_valid": check.pairs_valid,
        "pairs_invalid": check.pairs_invalid,
        "pairs_refused": check.pairs_refused,
        "concept_agreed": check.concept_agreed,
        "concept_yes": check.concept_yes,
        "concept_recall": recall,
        "concept_recall_lower": check.recall_lower,
        "concept_recall_upper": check.recall_upper,
        "concept_disagree": check.concept_disagree,
        "concept_disagree_share": share,
        "recall_target": settings.recall_target,
        "false_flag_budget": settings.false_flag_budget,
        "min_items_per_class": settings.min_items_per_class,
        "confirm": settings.confirm,
        "interval": f"{settings.interval_method} {settings.confidence}",
    }


def run_silver(
    store: Storage,
    client: TeacherClient,
    teacher: Teacher,
    settings: SilverSettings,
    candidates: Sequence[Candidate],
    read_image: Callable[[Candidate], bytes],
    run_id: str,
    export_review: Callable[[str, Sequence[Mapping[str, Any]]], list[str]] | None = None,
    *,
    images_id: str,
) -> SilverReport:
    """Ask, combine, check, write (module docstring). `export_review(run_id, items)` writes the review batches of the
    disagreements (`silver_review.export_silver_review`) and returns the keys written; it runs only for an accepted
    teacher, after the final shard is committed, and is idempotent. Raises `TeacherRejected` after the check is
    committed when the teacher failed it.

    Resume identity (R-031): a chunk resumes only when the teacher (identity and `request_fingerprint`), the prompt, the
    schema, the candidates and `images_id` (names the bytes `read_image` returns, for example the crawl copy of each
    scenario) all match; any change asks that chunk again."""
    _check_run_id(run_id)
    if not candidates:
        raise SilverError("no candidate image: the scenarios named hold no gold image with a keyword")
    hash_of_prompt = prompt_hash()
    base = _digest(FORMAT_VERSION, teacher.as_json(), hash_of_prompt, SCHEMA_ID, images_id)
    per_chunk = settings.chunk_images
    answers: list[dict[str, Any]] = []
    chunk_digests: list[str] = []
    resumed = 0
    chunks = [candidates[i : i + per_chunk] for i in range(0, len(candidates), per_chunk)]
    for n, chunk in enumerate(chunks):
        shard = _chunk_shard(run_id, n)
        input_digest = _digest(base, [(c.source_id, c.relative_path, c.split, c.keywords) for c in chunk])
        verdict = store.resume_check(STAGE, shard, base, input_digest)
        if verdict.done and verdict.state is not None:
            rows = read_rows(store, verdict.state, ANSWERS_FILE)
            resumed += 1
        else:
            images = store.map_reads(read_image, list(chunk))
            rows = answer_rows(teacher, run_id, chunk, images, client)
            with store.shard_writer(STAGE, shard, base, input_digest) as writer:
                writer.write_parquet(ANSWERS_FILE, _table(rows, ANSWERS_SCHEMA))
        answers.extend(rows)
        chunk_digests.append(input_digest)
    pairs = pairs_of(answers)
    check = gold_check(pairs, settings)
    stage_hash = _digest(base, settings.view())
    final_digest = _digest(
        chunk_digests, hashlib.sha256(json.dumps(answers, sort_keys=True).encode()).hexdigest()
    )
    shard = _final_shard(run_id)
    verdict = store.resume_check(STAGE, shard, stage_hash, final_digest)
    labels, items = build_labels(pairs, teacher, run_id, hash_of_prompt) if check.accepted else ([], [])
    if not (verdict.done and verdict.state is not None):
        record = {
            "run_id": run_id,
            "accepted": check.accepted,
            "reason": check.reason,
            "teacher": teacher.as_json(),
            "prompt_id": TEACHER_PROMPT,
            "prompt_hash": hash_of_prompt,
            "schema_id": SCHEMA_ID,
            "parts": list(check.parts),
            "candidates": len(candidates),
            "labels": len(labels),
            "review_items": len(items),
        }
        with store.shard_writer(STAGE, shard, stage_hash, final_digest) as writer:
            writer.write_parquet(
                CHECK_FILE,
                _table([_check_row(check, teacher, settings, run_id, hash_of_prompt)], CHECK_SCHEMA),
            )
            if check.accepted:
                writer.write_parquet(LABELS_FILE, _table(labels, LABELS_SCHEMA))
                writer.write_parquet(REVIEW_FILE, _table(items, REVIEW_ITEMS_SCHEMA))
            writer.write_bytes(
                RUN_FILE, json.dumps(record, sort_keys=True, ensure_ascii=False).encode("utf-8")
            )
    if not check.accepted:
        raise TeacherRejected(
            f"the teacher {teacher.annotator} failed its gold check (run {run_id}): {check.reason}. "
            "No silver label is accepted; the check is in teacher_gold_check.parquet. Bind vlm.roles.teacher to "
            "another backend (a cloud teacher needs the PM's call authorization and ground_truth.silver.max_images "
            "inside its budget) and run again."
        )
    review_files = export_review(run_id, items) if export_review is not None and items else []
    return SilverReport(
        run_id,
        True,
        check,
        len(chunks),
        resumed,
        planned_calls(len(candidates)),
        len(labels),
        len(items),
        review_files,
    )


# ---- reading -----------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class SilverTables:
    run_id: str
    labels: list[dict[str, Any]]
    review_items: list[dict[str, Any]]
    record: dict[str, Any]  # `silver_run.json`: teacher, prompt hash, the check lines, counts


def read_silver(store: Storage, run_id: str) -> SilverTables:
    """The committed silver tables of a run. A run that is not finished, or whose teacher failed its gold check, is
    refused (R-007: a teacher counts only after its labels are measured against gold)."""
    _check_run_id(run_id)
    state = store.read_state(STAGE, _final_shard(run_id))
    if state is None:
        raise SilverError(
            f"silver run {run_id!r} is not finished (no committed final shard): run the silver step"
        )
    record = json.loads(store.read_listed(state, listed_key(state, RUN_FILE)))
    if not record["accepted"]:
        raise TeacherRejected(f"silver run {run_id!r} failed its gold check: {record['reason']}")
    return SilverTables(
        run_id,
        read_rows(store, state, LABELS_FILE),
        read_rows(store, state, REVIEW_FILE),
        record,
    )


def family_of(model_id: str, families: Mapping[str, str]) -> str:
    """The family of a model id: the admin's name for it (`ground_truth.silver.families`, decision 235). An id with no entry is
    its own family and the run continues; the one consequence is a warning naming the id, once per id per process
    (`profile.families.warn_unmapped`, the logger `curation.profile.families`)."""
    family = families.get(model_id)
    if not isinstance(family, str) or not family:
        warn_unmapped(model_id, "a label or scorer comparison")
        return model_id
    return family


def recorded_family(stored: object, model_id: str, families: Mapping[str, str], where: str) -> str:
    """The family of a recorded judge, recomputed from its model id through the current map: the guards compare THIS value, never
    the stored column. A stored family that is neither the recomputed family nor the model id itself is a provenance conflict
    (a missing or foreign value, or a name from a map that has since changed) and is refused naming both. The model id itself
    is what a judge stored while its model had no entry, so labels written under an empty map stay usable once the map names
    their model: the stored column is then ignored, which is safe because the model id (the evidence of who judged) is
    recorded verbatim next to it and the comparison always uses the current map."""
    family = family_of(model_id, families)
    if stored not in (family, model_id):
        raise SilverError(
            f"{where}: judge {model_id!r} is recorded with family {stored!r}, but ground_truth.silver.families gives "
            f"{family!r} (and the model id itself is the only other value accepted): import the judgments again under the "
            "current map"
        )
    return family


def silver_for_scorer(
    tables: SilverTables, scorer_model_ids: Sequence[str], families: Mapping[str, str]
) -> list[dict[str, Any]]:
    """The silver labels a scorer may be measured on. Refuses, never filters, when the teacher is of the scorer's own
    family (R-007: a model never scores labels it produced): a silent filter would leave an empty or biased sample."""
    scorers = {family_of(m, families): m for m in scorer_model_ids}
    clash = sorted(
        {
            f"{r['model_id']} (family {family_of(r['model_id'], families)})"
            for r in tables.labels
            if family_of(r["model_id"], families) in scorers
        }
    )
    if clash:
        raise SameFamilyError(
            f"silver run {tables.run_id!r} was labelled by {clash}, the family of the scorer "
            f"{sorted(scorers.values())}: a scorer is never measured on its own family's labels (R-007)"
        )
    return tables.labels
