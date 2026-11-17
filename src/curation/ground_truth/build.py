"""The builder: gold set in, scenario crawls and answer-key tables out, resumable per scenario instance.

Per instance (decision 92: one writer per scenario; all state on the shared store):
1. `resume_check` on the stage `ground_truth`, shard `shard_id_for(scenario_id)`; a done shard whose crawl is
   still intact is skipped.
2. The plan is computed (pure), every destination key is validated, then the crawl files are written through
   `store.open_writer` under `<output.root>/<scenario_id>/crawl-<attempt>/` (copies mode only), then the key tables
   and the file list through `shard_writer`, whose state file is written last. Until that state file exists the
   scenario is unfinished: readers find it only through the state, and `ground_truth_scenarios.root` names the one
   finished crawl. A killed build leaves an unnamed crawl directory that the next run sweeps by age.
3. The gold listing is compared with the one taken before reading; a change aborts before the commit.
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from collections import Counter
from collections.abc import Callable, Mapping
from concurrent.futures import wait
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from curation.fspath import is_nested, is_under, resolve
from curation.storage import Storage, shard_id_for
from curation.storage.errors import StorageError
from curation.storage.keys import OWNED_ROOTS, check_case_collisions, is_owned_key, validate_key
from curation.storage.state import ShardState, state_key

from .config import BASELINE, REFERENCE_IMAGES, GroundTruthSettings, ScenarioSettings
from .errors import BuildError, GoldChangedError, GroundTruthConfigError
from .gold import GoldSet, listing_signature, read_verified, scan_gold
from .gold_labels import ImageLabels, check_against_gold, merge_tags, read_gold_labels
from .pins import read_pins
from .plan import GOLD_SOURCE_ID, KEEP, TASK_CONCEPT, Ctx, Plan
from .rng import Stream, derive_seed, digest_hex
from .scenarios import SCENARIO_FUNCS, units_of, with_references
from .split import PinError, assign_split
from .tables import DEFECT_SCHEMA, FILES_SCHEMA, LABELS_SCHEMA, SCENARIOS_SCHEMA, make_table
from .transforms import validate_format, validate_resample, validate_watermark_font

STAGE = "ground_truth"  # protocol-bound: the stage name in storage keys and state files
CRAWL_PREFIX = "crawl-"  # protocol-bound: crawl directory name before the attempt id
SCENARIOS_FILE, LABELS_FILE, FILES_FILE, REPORT_FILE = (
    "ground_truth_scenarios.parquet",
    "labels_gt.parquet",
    "crawl_files.parquet",
    "report.json",
)
DEFECT_FILE = "labels_defect.parquet"  # protocol-bound: written only by `defect_positives` (T-SYNTH)
LABEL_SOURCE_SYNTHETIC = "synthetic"  # protocol-bound: `labels_defect.label_source`


@dataclass(frozen=True)
class ScenarioResult:
    scenario_id: str
    kind: str
    instance_index: int
    status: str  # built | resumed | skipped
    n_rows: int
    root: str | None
    skipped_reason: str | None


# ---- preflight: nothing is written before these pass ----------------------------------------------------------
def resolve_gold_root(settings: GroundTruthSettings, project_root: Path) -> Path:
    raw = Path(settings.gold_root)
    gold = resolve(raw if raw.is_absolute() else project_root / raw)
    if not is_under(gold, resolve(project_root)):
        raise GroundTruthConfigError(
            f"ground_truth.gold_source.root {settings.gold_root!r} lies outside the project"
        )
    if not gold.is_dir():
        raise GroundTruthConfigError(
            f"ground_truth.gold_source.root {settings.gold_root!r} is not a directory"
        )
    return gold


def check_output_root(settings: GroundTruthSettings, store: Storage, gold_root: Path) -> str:
    """The output root as a storage key prefix; refuses a path that leaves `data_root`, uses the storage layer's own
    names, or is, contains or lies inside the gold root (links resolved)."""
    rel = settings.output_root
    parts = rel.split("/")
    if "\\" in rel or rel.startswith("/") or ":" in rel or any(p in ("", ".", "..") for p in parts):
        raise GroundTruthConfigError(
            f"ground_truth.output.root {rel!r} must be a relative path below data_root"
        )
    if is_owned_key(rel):  # any case spelling: the data root's file system may fold case
        raise GroundTruthConfigError(f"ground_truth.output.root {rel!r} uses a name the storage layer owns")
    try:
        validate_key(rel)
    except StorageError as exc:
        raise GroundTruthConfigError(f"ground_truth.output.root {rel!r}: {exc}") from None
    root = store.local_root()
    if root is not None:  # a local data_root; an object store has no local path to compare
        out, data = resolve(root / rel), resolve(root)
        if not is_under(out, data) or out == data:
            raise GroundTruthConfigError(f"ground_truth.output.root {rel!r} resolves outside data_root")
        owned_dirs = [resolve(root / name) for name in sorted(OWNED_ROOTS)]  # a link may point into one
        if any(is_under(out, owned) for owned in owned_dirs):
            raise GroundTruthConfigError(
                f"ground_truth.output.root {rel!r} resolves into a folder the storage layer owns"
            )
        if is_nested(out, gold_root) or is_nested(data, gold_root):
            raise GroundTruthConfigError("the output root must not be, contain or lie inside the gold root")
    return rel


def preflight(settings: GroundTruthSettings, store: Storage, project_root: Path) -> tuple[Path, str]:
    gold_root = resolve_gold_root(settings, project_root)
    prefix = check_output_root(settings, store, gold_root)
    for name in ("near_duplicates", "composed_crawl"):  # the profile holds the format as free text
        scenario = settings.scenarios[name]
        if scenario.enabled and (name == "near_duplicates" or "near_duplicates" in scenario.params["steps"]):
            for t in scenario.params["transforms"]:
                if t.op == "reencode":
                    validate_format(t.params["format"])
                elif t.op == "resize":
                    validate_resample(t.params["resample"])
    defect = settings.scenarios.get("defect_positives")
    if defect is not None and defect.enabled:
        for d in defect.params["defects"]:
            if d.op == "reencode":
                validate_format(d.params["format"])
            elif d.op == "watermark":
                validate_watermark_font()
    if settings.scenarios["csv_mapping"].enabled and not settings.folder_mode.csv_name_column_enabled:
        raise BuildError("csv_mapping needs input.folder_mode.concept_csv.name_column_enabled to be true")
    return gold_root, prefix


# ---- identifiers ------------------------------------------------------------------------------------------------
def scenario_id_for(settings: GroundTruthSettings, kind: str, index: int, fingerprint: str) -> str:
    """Opaque: 16 hex digits of a hash of seed, kind, instance and gold fingerprint (the kind is not readable)."""
    return "sc-" + digest_hex(str(settings.seed), kind, str(index), fingerprint)[:16]


def jobs_of(settings: GroundTruthSettings) -> list[tuple[ScenarioSettings, int]]:
    """gold_baseline first (always built, one instance), then every enabled scenario instance."""
    out: list[tuple[ScenarioSettings, int]] = [(ScenarioSettings(BASELINE, True, 1, {}), 0)]
    for s in settings.scenarios.values():
        if s.enabled:
            out.extend((s, i) for i in range(s.instances))
    return out


# ---- the shard's files -----------------------------------------------------------------------------------------
def listed_key(state: ShardState, name: str) -> str:
    for entry in state.files:
        if entry.key.rsplit("/", 1)[-1] == name:
            return entry.key
    raise BuildError(f"state of shard {state.shard} lists no file {name}")


def read_rows(store: Storage, state: ShardState, name: str) -> list[dict[str, Any]]:
    """The rows of one Parquet file the state lists (size and checksum verified by the storage layer)."""
    with store.open_parquet(state, listed_key(state, name)) as parquet:
        rows: list[dict[str, Any]] = parquet.read().to_pylist()
    return rows


def crawl_intact(store: Storage, state: ShardState) -> bool:
    """True when the crawl a finished state names is still there with the recorded sizes."""
    root = read_rows(store, state, SCENARIOS_FILE)[0]["root"]
    if root is None:
        return True
    files = read_rows(store, state, FILES_FILE)
    wanted = [(f"{root}/{f['relative_path']}", f["size"]) for f in files]

    def present(item: tuple[str, int]) -> bool:
        info = store.stat(item[0])
        return info is not None and info.size == item[1]

    return all(store.map_reads(present, wanted))


def sweep_crawls(store: Storage, prefix: str, scenario_id: str, keep_root: str | None) -> int:
    """Delete crawl directories of this scenario that the state does not name and that are older than
    `storage.write.orphan_min_age_s` (a writer still progressing is left alone). Returns the number of files."""
    base = f"{prefix}/{scenario_id}"
    min_age = store.settings.write.orphan_min_age_s
    now = store.store_time()
    by_attempt: dict[str, list[Any]] = {}
    for page in store.list_pages(base):
        for info in page.items:
            head = info.key[len(base) + 1 :].split("/", 1)[0]
            if head.startswith(CRAWL_PREFIX) and f"{base}/{head}" != keep_root:
                by_attempt.setdefault(head, []).append(info)
    deleted = 0
    for infos in by_attempt.values():
        if now - max(i.modified for i in infos) < min_age:
            continue
        _delete_keys(store, base, [i.key for i in infos])
        deleted += len(infos)
    return deleted


def _delete_keys(store: Storage, base: str, keys: list[str]) -> None:
    """Delete files, then the directories they leave empty (a posix backend has them; an object store does not)."""
    emptied: set[str] = set()
    for key in keys:
        store.delete(key)
        parts = key[len(base) + 1 :].split("/")
        emptied.update("/".join([base, *parts[:depth]]) for depth in range(1, len(parts)))
    for directory in sorted(emptied, key=lambda d: d.count("/"), reverse=True):  # deepest first
        store.remove_empty_dir(directory)  # a no-op on an object store


def _delete_prefix(store: Storage, prefix: str) -> None:
    keys = [info.key for page in store.list_pages(prefix) for info in page.items]
    _delete_keys(store, prefix.rsplit("/", 1)[0], keys)


# ---- one scenario instance --------------------------------------------------------------------------------------
def _realise(store: Storage, plan: Plan, crawl: str | None) -> list[tuple[str, int]]:
    """Read (or take) the bytes of every entry, hash them and, in copies mode, write them. Parallel on the write
    pool; a gold file that changed since the listing raises `GoldChangedError`. On a failure the other writers are
    told to stop and awaited, so that the caller's cleanup never races a file that is still being written."""
    stop = threading.Event()

    def work(index: int) -> tuple[str, int]:
        if stop.is_set():
            raise _Stopped
        try:
            entry = plan.entries[index]
            data = entry.data if entry.data is not None else read_verified(_source(entry))
            if crawl is not None:
                with store.open_writer(f"{crawl}/{entry.dest}") as writer:
                    writer.write(data)
                    writer.commit()
            return hashlib.sha256(data).hexdigest(), len(data)
        except BaseException:
            stop.set()
            raise

    futures = [store.write_pool.submit(work, i) for i in range(len(plan.entries))]
    wait(futures)
    for future in futures:  # the first real failure, not the stop signal it caused
        if not future.cancelled() and not isinstance(future.exception(), (_Stopped, type(None))):
            raise future.exception()  # type: ignore[misc]
    return [f.result() for f in futures]


class _Stopped(Exception):
    """Internal: a writer that had not started when another one failed."""


def _source(entry: Any) -> Any:
    if entry.source is None:
        raise BuildError(f"entry {entry.dest} has neither bytes nor a gold source")
    return entry.source


def _class_report(rows: list[dict[str, Any]], min_items: int | str) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    for r in rows:
        counts[f"{r['split']}/{r['expected_outcome'] or 'unspecified'}"] += 1
    below = sorted(k for k, v in counts.items() if isinstance(min_items, int) and v < min_items)
    return {
        "class_sizes": dict(sorted(counts.items())),
        "classes_below_min_items": below,
        "min_items_per_class": min_items,
    }


def _label_rows(
    settings: GroundTruthSettings,
    scenario_id: str,
    seed: int,
    plan: Plan,
    realised: list[tuple[str, int]],
    extra: Mapping[str, ImageLabels] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Answer-key rows and the file list. `dup_group` comes from the final bytes of the images of this crawl. `extra` is the
    gold-label sidecar (T-CANDEXT): its present tags join `known_present_tags`, its unknown tags `unknown_tags`."""
    by_sha: Counter[str] = Counter(
        sha for e, (sha, _) in zip(plan.entries, realised, strict=True) if e.role == "image"
    )
    labels: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    for entry, (sha, size) in zip(plan.entries, realised, strict=True):
        source_rel = entry.row.source_rel if entry.row else (entry.source.rel if entry.source else None)
        files.append(
            {
                "relative_path": entry.dest,
                "role": entry.role,
                "size": size,
                "sha256": sha,
                "source_relative_path": source_rel,
            }
        )
        row = entry.row
        if row is None:
            continue
        dup = f"dg-{sha[:16]}" if entry.role == "image" and by_sha[sha] > 1 else None
        outcome = None if dup and row.expected_outcome == KEEP else row.expected_outcome
        known, unknown = merge_tags(
            row.known, row.unknown, extra.get(row.source_rel) if extra is not None else None
        )
        labels.append(
            {
                "occurrence_id": {"source_id": scenario_id, "relative_path": entry.dest},
                "scenario_id": scenario_id,
                "task": TASK_CONCEPT,
                "expected_outcome": outcome,
                "forbidden_outcomes": list(row.forbidden),
                "expected_tags": list(row.expected),
                "known_present_tags": list(known),
                "unknown_tags": list(unknown),
                "label_certainty": row.certainty,
                "source_occurrence_id": {"source_id": GOLD_SOURCE_ID, "relative_path": row.source_rel},
                "dup_group": dup,
                "near_dup_group": row.near_dup_group,
                "mixed_folder": row.mixed_folder,
                "label": None,
                "tier": "gold",
                "annotator": row.annotator,
                "seed": seed,
                "split": row.side,
                "split_group": row.split_group,
                "split_strategy": settings.split_strategy,
            }
        )
    labels.sort(key=lambda r: r["occurrence_id"]["relative_path"])
    files.sort(key=lambda r: r["relative_path"])
    return labels, files


def _defect_rows(scenario_id: str, seed: int, plan: Plan) -> list[dict[str, Any]]:
    """`labels_defect` rows: one per (file, field), from the provenance the plan carries."""
    rows: list[dict[str, Any]] = []
    for entry in plan.entries:
        for d in entry.defects:
            rows.append(
                {
                    "occurrence_id": {"source_id": scenario_id, "relative_path": entry.dest},
                    "scenario_id": scenario_id,
                    "field": d.field,
                    "level": d.level,
                    "label_source": LABEL_SOURCE_SYNTHETIC,
                    "strength": d.strength,
                    "provenance": json.dumps(
                        {**d.provenance, "seed": seed}, ensure_ascii=False, sort_keys=True
                    ),
                    "source_occurrence_id": {"source_id": GOLD_SOURCE_ID, "relative_path": d.source_rel},
                    "split": d.side,
                    "split_group": d.split_group,
                    "seed": seed,
                }
            )
    rows.sort(key=lambda r: (r["occurrence_id"]["relative_path"], r["field"]))
    return rows


def _defect_report(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts: Counter[str] = Counter(f"{r['split']}/{r['field']}/{r['level']}" for r in rows)
    return dict(sorted(counts.items()))


def build_instance(
    settings: GroundTruthSettings,
    store: Storage,
    ctx: Ctx,
    prefix: str,
    scenario: ScenarioSettings,
    index: int,
    signature: list[tuple[str, int, int]],
) -> ScenarioResult:
    kind = scenario.kind
    gold = ctx.gold
    scenario_id = scenario_id_for(settings, kind, index, gold.fingerprint)
    shard = shard_id_for(scenario_id)
    stage_hash = settings.stage_hash(kind, ctx.split.pin_digest, ctx.labels_digest)
    verdict = store.resume_check(STAGE, shard, stage_hash, gold.fingerprint)
    if verdict.done and verdict.state is not None and crawl_intact(store, verdict.state):
        row = read_rows(store, verdict.state, SCENARIOS_FILE)[0]
        status = "skipped" if row["skipped_reason"] else "resumed"
        return ScenarioResult(
            scenario_id, kind, index, status, row["n_rows"], row["root"], row["skipped_reason"]
        )

    seed = derive_seed(settings.seed, kind, str(index))
    plan = SCENARIO_FUNCS[kind](ctx, scenario, Stream(seed, "plan"))
    n_refs = scenario.params.get(REFERENCE_IMAGES)
    if n_refs is not None:  # T-REFINFO B5: after every row stream is planned, so the ban covers all of them
        plan = with_references(ctx, plan, n_refs, Stream(seed, "plan"))
    copies = settings.materialise == "copies" and plan.skipped_reason is None
    crawl = f"{prefix}/{scenario_id}/{CRAWL_PREFIX}{uuid.uuid4().hex[:16]}" if copies else None
    if crawl is not None:  # refuse a bad destination before the first file is written
        keys = [validate_key(f"{crawl}/{e.dest}") for e in plan.entries]
        check_case_collisions(keys)
    try:
        realised = _realise(store, plan, crawl)
        if listing_signature(gold) != signature:
            raise GoldChangedError(
                "the gold folders changed while the build was running; nothing is committed"
            )
        labels, files = _label_rows(settings, scenario_id, seed, plan, realised, ctx.labels)
        defect_rows = _defect_rows(scenario_id, seed, plan)
        report = {
            "kind": kind,
            "instance_index": index,
            "seed": seed,
            "skipped_reason": plan.skipped_reason,
            "plan": plan.report,
            "side_files_omitted": sum(1 for o in plan.ops if o["op"] == "omit_side_file"),
            "split": {
                "strategy": ctx.split.strategy,
                "image_share": ctx.split.image_share(units_of(ctx.folders)),
                "components": {g: len(m) for g, m in sorted(ctx.split.components.items())},
                "pinned_sha256": ctx.split.pin_digest,  # T-020b: the pin file kept, None without one
            },
            **_class_report(labels, settings.min_items_per_class),
        }
        if defect_rows:
            report["defect_class_sizes"] = _defect_report(defect_rows)
        scenarios_row = {
            "scenario_id": scenario_id,
            "kind": kind,
            "instance_index": index,
            "seed": seed,
            "config_hash": settings.config_hash(),
            "gold_fingerprint": gold.fingerprint,
            "steps": json.dumps(plan.ops, ensure_ascii=False, sort_keys=True),
            "materialise": settings.materialise,
            "root": crawl,
            "n_rows": len(labels)
            + len(defect_rows),  # `labels_gt` rows, or `labels_defect` rows for defect_positives
            "skipped_reason": plan.skipped_reason,
        }
        with store.shard_writer(STAGE, shard, stage_hash, gold.fingerprint) as writer:
            writer.write_parquet(LABELS_FILE, make_table(labels, LABELS_SCHEMA))
            writer.write_parquet(FILES_FILE, make_table(files, FILES_SCHEMA))
            writer.write_parquet(SCENARIOS_FILE, make_table([scenarios_row], SCENARIOS_SCHEMA))
            if defect_rows:
                writer.write_parquet(DEFECT_FILE, make_table(defect_rows, DEFECT_SCHEMA))
            writer.write_bytes(
                REPORT_FILE, json.dumps(report, ensure_ascii=False, sort_keys=True, indent=1).encode("utf-8")
            )
    except Exception:  # a kill (BaseException) cleans nothing by design; the next run sweeps by age
        if crawl is not None:
            _delete_prefix(store, crawl)
        raise
    sweep_crawls(store, prefix, scenario_id, crawl)
    status = "skipped" if plan.skipped_reason else "built"
    return ScenarioResult(
        scenario_id, kind, index, status, len(labels) + len(defect_rows), crawl, plan.skipped_reason
    )


def build_context(settings: GroundTruthSettings, gold: GoldSet, project_root: Path | None = None) -> Ctx:
    """The split of the gold folders; with `ground_truth.split.pinned` the listed folders keep their side (T-020b),
    which needs the project root to find the pin file."""
    pins: dict[str, str] | None = None
    digest: str | None = None
    if settings.split_pinned is not None:
        if project_root is None:
            raise GroundTruthConfigError("ground_truth.split.pinned is set but no project root was given")
        pins, digest = read_pins(project_root, settings.split_pinned)
    try:
        split = assign_split(
            units_of(gold.folders),
            settings.split_strategy,
            settings.dev_fraction,
            Stream(settings.seed, "split"),
            pins,
        )
    except PinError as exc:
        raise GroundTruthConfigError(f"ground_truth.split.pinned ({settings.split_pinned}): {exc}") from exc
    labels: dict[str, ImageLabels] = {}
    labels_digest: str | None = None
    if (
        settings.gold_labels_file is not None
    ):  # T-CANDEXT: the per-image sidecar of extra present and unknown tags
        if project_root is None:
            raise GroundTruthConfigError("ground_truth.gold_labels.file is set but no project root was given")
        labels, labels_digest = read_gold_labels(project_root, settings.gold_labels_file)
        check_against_gold(labels, gold, f"ground_truth.gold_labels.file ({settings.gold_labels_file})")
    return Ctx(settings, gold, replace(split, pin_digest=digest), labels, labels_digest)


def build_all(
    settings: GroundTruthSettings,
    store: Storage,
    project_root: Path,
    *,
    log: Callable[[str], None] | None = None,
) -> list[ScenarioResult]:
    """Build (or resume) every enabled scenario instance; returns one result per instance, baseline first."""
    gold_root, prefix = preflight(settings, store, project_root)
    gold = scan_gold(gold_root, settings.exclude, settings.folder_mode)
    signature = listing_signature(gold)
    ctx = build_context(settings, gold, project_root)
    results: list[ScenarioResult] = []
    for scenario, index in jobs_of(settings):
        result = build_instance(settings, store, ctx, prefix, scenario, index, signature)
        if log:
            log(f"{result.kind}[{index}] {result.scenario_id}: {result.status}, {result.n_rows} rows")
        results.append(result)
    return results


def state_exists(store: Storage, scenario_id: str) -> bool:
    return store.stat(state_key(STAGE, shard_id_for(scenario_id))) is not None
