"""The evidence report of a fit run (decision 71): data, metric, interval, chosen value, written below the project root.

Two directories, both below the project root (R-004: the evidence is committed with the value):
- `<fit.evidence_root>/<run_id>/` (tracked, small): `fit_evidence.md` (for the PM) and `fit_result.json` (every result,
  machine readable, with the `origin` and the adopted `values`: the profile loader compares them with the overlay, so a
  hand-edited value or a relabelled origin is refused, rules.py `fitted_origin`);
- `<fit.report_root>/<run_id>/` (Git-ignored, bulky): one Parquet per experiment with its candidate curve
  (`curve_<name>.parquet`) and per exported table (`<table>.parquet`, for example the unlabelled pairs of the
  near-duplicate fits).
All writes go to a temporary name and are renamed, so a killed run leaves no half-written report. The record of a rerun is
never deleted before the new one exists: the two evidence files are completed beside the old ones and then replaced, so a
failure or a reader at any moment sees a whole record (T-FLAKE-FIT round 2). Leftover `*.part` files go before a write; a
`*.parquet` of an earlier run of the id that this run no longer lists goes after the new tables are in place, so no stale
table stays beside a report that does not list it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from curation.profile.enums import DEDUP_FITTED_PREFIXES, EMBEDDING_FITTED_PREFIXES
from curation.profile.paths import run_id_problem
from curation.storage.errors import StorageKeyError
from curation.storage.keys import local_path, validate_component

from .errors import FitConfigError
from .overlay import ORIGIN
from .result import FitResult
from .settings import FitSettings

REPORT_MD = "fit_evidence.md"  # protocol-bound: file names of the report directory
REPORT_JSON = "fit_result.json"


def report_dir(project_root: Path, report_root: str, run_id: str) -> Path:
    """`<project root>/<report_root>/<run_id>` (for the evidence root and the bulky root alike), links resolved,
    refused when it leaves the project root."""
    if problem := run_id_problem(run_id):
        raise FitConfigError(problem.replace("run_id", "run id", 1))
    root = project_root.resolve()
    try:
        target = local_path(root / report_root, run_id).resolve()
    except StorageKeyError as exc:
        raise FitConfigError(str(exc)) from exc
    if root != target and root not in target.parents:
        raise FitConfigError(f"fit root {report_root!r} resolves outside the project root")
    return target


OWNED_SUFFIXES = (".parquet", ".part")  # protocol-bound: what a run writes into the bulky directory


def clear_owned(
    directory: Path,
    names: Sequence[str] = (),
    suffixes: Sequence[str] = OWNED_SUFFIXES,
    keep: Sequence[str] = (),
) -> list[str]:
    """Remove from `directory` (not recursively) the plain files a fit run owns: the given names and the given
    suffixes, except the names in `keep`. A link, a directory or any other file stays; nothing is followed."""
    removed: list[str] = []
    if not directory.is_dir():
        return removed
    for entry in sorted(directory.iterdir()):
        if entry.is_symlink() or not entry.is_file() or entry.name in keep:
            continue
        if entry.name in names or entry.name.endswith(tuple(suffixes)):
            entry.unlink()
            removed.append(entry.name)
    return removed


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def restore_files(entries: Sequence[tuple[Path, bytes | None]], primary: BaseException) -> None:
    """Best-effort restore of every file independently; attaches restore failures as notes without masking `primary`."""
    for path, old in entries:
        try:
            path.with_name(path.name + ".part").unlink(missing_ok=True)
            if old is not None:
                write_atomic(path, old)
            else:
                path.unlink(missing_ok=True)
        except BaseException as rb_exc:
            primary.add_note(f"rollback failed for {path.name}: {type(rb_exc).__name__}: {rb_exc}")


_COPY_CHUNK_BYTES = 1 << 20
_BACKUP_PREFIX = ".bulk_snapshot_"


@dataclass(frozen=True, slots=True)
class _CapturedFile:
    size: int
    mtime_ns: int
    linked: bool
    digest: str | None


def _stream_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_COPY_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _stream_copy_with_sha256(src: Path, dst: Path) -> str:
    digest = hashlib.sha256()
    with src.open("rb") as reader, dst.open("wb") as writer:
        while chunk := reader.read(_COPY_CHUNK_BYTES):
            digest.update(chunk)
            writer.write(chunk)
    shutil.copystat(src, dst)
    return digest.hexdigest()


def _file_unchanged(target: Path, backup: Path, cap: _CapturedFile) -> bool:
    try:
        target_stat = target.lstat()
        backup_stat = backup.lstat()
    except OSError:
        return False
    if not stat.S_ISREG(target_stat.st_mode):
        return False
    if cap.linked:
        return (
            os.path.samestat(target_stat, backup_stat)
            and target_stat.st_size == cap.size
            and target_stat.st_mtime_ns == cap.mtime_ns
        )
    return (
        target_stat.st_size == cap.size
        and target_stat.st_mtime_ns == cap.mtime_ns
        and _stream_sha256(target) == cap.digest
    )


class BulkSnapshot:
    """Disk-backed snapshot of a bulk Parquet directory for full transactional rollback without buffering tables in RAM."""

    def __init__(
        self,
        directory: Path,
        existed: bool,
        backup_dir: Path | None,
        files: dict[str, _CapturedFile],
    ) -> None:
        self.directory = directory
        self.existed = existed
        self.backup_dir = backup_dir
        self.files = files

    @classmethod
    def capture(cls, directory: Path) -> BulkSnapshot:
        if not directory.is_dir():
            return cls(directory, False, None, {})
        entries = [
            entry for entry in sorted(directory.iterdir()) if entry.is_file() and not entry.is_symlink()
        ]
        if not entries:
            return cls(directory, True, None, {})
        backup_dir = Path(tempfile.mkdtemp(prefix=_BACKUP_PREFIX, dir=directory))
        captured: dict[str, _CapturedFile] = {}
        try:
            for entry in entries:
                st = entry.stat()
                bak = backup_dir / entry.name
                try:
                    os.link(entry, bak)
                    captured[entry.name] = _CapturedFile(st.st_size, st.st_mtime_ns, True, None)
                except OSError:
                    # Cross-link/permission fallback streams chunks without loading whole tables into RAM.
                    digest = _stream_copy_with_sha256(entry, bak)
                    captured[entry.name] = _CapturedFile(st.st_size, st.st_mtime_ns, False, digest)
        except BaseException:
            shutil.rmtree(backup_dir, ignore_errors=True)
            raise
        return cls(directory, True, backup_dir, captured)

    def restore(self, primary: BaseException) -> None:
        if self.directory.is_dir():
            for entry in sorted(self.directory.iterdir()):
                if entry.is_symlink() or not entry.is_file() or entry.name in self.files:
                    continue
                try:
                    entry.unlink(missing_ok=True)
                except BaseException as rb_exc:
                    primary.add_note(
                        f"rollback failed removing {entry.name}: {type(rb_exc).__name__}: {rb_exc}"
                    )
        if self.backup_dir is not None:
            for name, cap in sorted(self.files.items()):
                target = self.directory / name
                bak = self.backup_dir / name
                try:
                    target.with_name(target.name + ".part").unlink(missing_ok=True)
                    if _file_unchanged(target, bak, cap):
                        bak.unlink(missing_ok=True)
                    else:
                        self.directory.mkdir(parents=True, exist_ok=True)
                        os.replace(bak, target)
                except BaseException as rb_exc:
                    primary.add_note(f"rollback failed restoring {name}: {type(rb_exc).__name__}: {rb_exc}")
            try:
                shutil.rmtree(self.backup_dir, ignore_errors=True)
            except BaseException as rb_exc:
                primary.add_note(f"rollback failed cleaning backup dir: {type(rb_exc).__name__}: {rb_exc}")
            self.backup_dir = None
        if not self.existed and self.directory.is_dir():
            try:
                if not any(self.directory.iterdir()):
                    self.directory.rmdir()
            except OSError:
                pass

    def discard(self) -> None:
        if self.backup_dir is not None:
            shutil.rmtree(self.backup_dir, ignore_errors=True)
            self.backup_dir = None


def _parquet(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    tmp = path.with_name(path.name + ".part")
    try:
        pq.write_table(pa.Table.from_pylist([dict(r) for r in rows]), tmp)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _fmt(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.4f}"


def _fold_table(folds: Mapping[str, Any], settings: FitSettings) -> list[str]:
    """The per-fold outcomes of a router result (T-FITCV): held-out counts at the fold's own cut, and the pooled counts."""
    pooled = folds.get("pooled") or {}
    out = [
        f"- Folds: {folds.get('folds')} (assignment `{folds.get('assignment_digest')}`, groups per fold "
        f"{folds.get('groups_per_fold')}); {folds.get('confirming_folds')} confirm, {folds.get('min_confirming_folds')} needed; "
        f"pooled out-of-fold: {json.dumps(pooled, sort_keys=True)}",
        "",
        f"| Fold | Outcome | Held-out k / n | Rate | {settings.interval_method} interval | ECE concept / keyword | Why |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in folds.get("table", []):
        k, n = row.get("k"), row.get("n")
        count = "" if k is None or n is None else f"{k} / {n}"
        interval_text = (
            "" if row.get("lower") is None else f"[{_fmt(row.get('lower'))}, {_fmt(row.get('upper'))}]"
        )
        ece = (
            ""
            if row.get("ece_concept") is None
            else f"{_fmt(row.get('ece_concept'))} / {_fmt(row.get('ece_keyword'))}"
        )
        why = str(row.get("reason", "")).replace("|", "/")
        out.append(
            f"| {row.get('fold')} | {row.get('status')} | {count} | {_fmt(row.get('rate'))} | {interval_text} | {ece} | {why} |"
        )
    return out


def render_markdown(
    results: Sequence[FitResult],
    *,
    run_id: str,
    config_hash: str,
    settings: FitSettings,
    info: Mapping[str, Any],
    overlay: str,
    bulk: str,
    production_profile_hash: str | None = None,
    production_overlay_hash: str | None = None,
) -> str:
    silver = info.get("silver")
    labelled = info.get("label_sources")  # T-SYNTH: present only when the profile has `fit.label_sources`
    out: list[str] = [
        f"# Fit evidence, run {run_id}",
        "",
        (
            "Gold fits and silver-label fits (no model call in this run); fitted on `dev`, confirmed on `test`; origin "
            "`dev`: values serve dev runs only (decisions 55, 61, 71)."
            if isinstance(silver, Mapping)
            else "Gold fits and fits on labels from provenance (no teacher, no model call); fitted on `dev`, confirmed on "
            "`test`; origin `dev`: values serve dev runs only (decisions 55, 61, 71, 221)."
            if isinstance(labelled, Mapping)
            else "Fits on gold only (no silver labels, no model call); fitted on `dev`, confirmed on `test`; origin `dev`: "
            "values serve dev runs only (decisions 55, 61, 71)."
        ),
        "",
        f"- Profile hash: `{config_hash}`; overlay target: `{overlay}`; bulky tables: `{bulk}/` (Git-ignored)",
        f"- Interval: {settings.interval_method}, confidence {settings.confidence}; confirmation rule `{settings.confirm}`; "
        f"recall target {settings.recall_target}; false-flag budgets (fit.false_flag_budget): possible_dup_band "
        f"{settings.band_false_flag_budget}, folder_health {settings.health_false_flag_budget}; S8/S9 doubt-rate "
        f"budget (decision.review_budget_fraction) {settings.review_budget_fraction}",
        f"- Gold fingerprint(s): {', '.join(f'`{f}`' for f in info.get('gold_fingerprints', [])) or 'none'}; "
        f"split strategy: {', '.join(info.get('split_strategies', [])) or 'none'}",
        "- Scenarios: " + (", ".join(f"`{s}` ({k})" for s, k in info.get("scenarios", {}).items()) or "none"),
    ]
    if info.get("production_provenance_digests"):
        out[2] = (
            "Fits on attested production-origin labels; fitted on `dev`, confirmed on `test`; origin `production`."
        )
        out.append("- Production provenance digests: " + ", ".join(info["production_provenance_digests"]))
        if production_profile_hash is not None:
            out.append("- Production profile input hash: " + production_profile_hash)
        if production_overlay_hash is not None:
            out.append("- Production overlay input hash: " + production_overlay_hash)
    if isinstance(
        silver, Mapping
    ):  # T-022a piece 2: who wrote the labels, and why that teacher counts (R-007)
        teacher = silver.get("teacher", {})
        out += [
            f"- Silver labels: run `{silver.get('run_id')}`, annotator `{teacher.get('annotator')}`, model "
            f"`{teacher.get('model_id')}` (revision {teacher.get('model_revision')}), prompt `{silver.get('prompt_id')}` "
            f"(hash `{silver.get('prompt_hash')}`), schema `{silver.get('schema_id')}`; "
            f"{silver.get('labels')} accepted labels, {silver.get('review_items')} order disagreements held out "
            f"(sent to agent review, never labels); join counts: {json.dumps(silver.get('join', {}), sort_keys=True)}",
            "- Teacher gold check (passed; the profile keys that bound each part):",
            *(f"  - {line}" for line in silver.get("gold_check", [])),
            f"- Scored S2 models: {json.dumps(silver.get('score_models', {}), sort_keys=True)}; a scorer is never measured "
            "on silver labels of its own family (`ground_truth.silver.families`, R-007)",
        ]
        agent = silver.get("agent_labels")
        if isinstance(agent, Mapping):  # T-022c: the explicit join of the judges' labels (decision 177)
            out.append(
                f"- Agent labels joined (R-007): {agent.get('labels')} judged fields became labels, excluded "
                f"{json.dumps(agent.get('excluded', {}), sort_keys=True)}; judges "
                f"{json.dumps(agent.get('judges', []), sort_keys=True, ensure_ascii=False)}"
            )
    if isinstance(labelled, Mapping):  # T-SYNTH (decision 221): label classes are never mixed
        out.append(
            "- Labelled sources (labels come from provenance: a builder transform or a benchmark's own classes; a "
            "separate class from gold and silver, R-007):"
        )
        for name in sorted(k for k, v in labelled.items() if isinstance(v, Mapping) and "rows" in v):
            body = labelled[name]
            out.append(
                f"  - `{name}`: {body.get('rows')} label rows of sources {body.get('sources')}, levels "
                f"{json.dumps(body.get('levels', {}), sort_keys=True)}, join counts "
                f"{json.dumps(body.get('join', {}), sort_keys=True)}, label digest `{body.get('label_digest')}`"
            )
        out.append(
            "  - Caveats: a constructed label set has a positive rate set by its construction (F3), so precision and "
            "shares are also re-weighted to `fit.label_sources.assumed_prevalence`; synthetic positives may not match "
            "the crawl distribution; benchmark images differ from the crawl; per-source counts and test-split precision "
            "are in each fit's `label_sources` counts"
        )
    kw = info.get("keyword_labels")
    if isinstance(
        kw, Mapping
    ):  # T-022d: the explicit join of the agent keyword-visibility labels (decision 182)
        out.append(
            f"- Agent keyword labels joined (R-007) from keyword run `{kw.get('run_id')}`: {kw.get('labels')} labels "
            f"{json.dumps(kw.get('labels_by_value', {}), sort_keys=True)}, excluded "
            f"{json.dumps(kw.get('excluded', {}), sort_keys=True)}; at least {kw.get('min_judges')} judge(s) agreed on each; "
            f"judges {json.dumps(kw.get('judges', []), sort_keys=True, ensure_ascii=False)}; import digest "
            f"`{kw.get('input_digest')}`; keyword rows of other concepts: `{kw.get('cross_concept_rows')}`. On the "
            "own-folder rows the agents labelled, the test ECE measures agreement with the agents, not with ground truth"
        )
    concept = info.get("concept_labels")
    if isinstance(concept, Mapping):
        out.append(
            f"- Agent concept labels joined (R-007): {json.dumps(concept, sort_keys=True, ensure_ascii=False)}"
        )
    verdicts = info.get("user_verdicts")
    if isinstance(
        verdicts, Mapping
    ):  # T-LABELFIX (decisions 270-272, 277): the user's sight verdicts override the labels
        out.append(
            f"- User verdicts applied (R-007, gold by sight; user over gold over construction) from table "
            f"`{verdicts.get('file')}` (digest `{verdicts.get('digest')}`): {verdicts.get('rows')} rows "
            f"{json.dumps(verdicts.get('by_verdict', {}), sort_keys=True)}, {verdicts.get('used')} used; unused "
            f"{json.dumps(verdicts.get('unused', []), sort_keys=True, ensure_ascii=False)}; contradicting gold "
            f"{json.dumps(verdicts.get('over_gold', []), sort_keys=True, ensure_ascii=False)}. A row a verdict relabelled "
            "is `label_source` `user_verdict` (router pairs) or population `user_verdict` (VLM rows) and no longer rests "
            "on the construction or pessimistic assumption; the other negatives are still unchecked"
        )
    exclusions = info.get("vlm_label_exclusions")
    if isinstance(
        exclusions, Mapping
    ):  # T-KWREFIT (decisions 552, 561): keyword rows whose gold label is wrong
        out.append(
            f"- VLM label exclusions (R-007; agent judgements, never user verdicts) from table `{exclusions.get('file')}` "
            f"(digest `{exclusions.get('digest')}`): {exclusions.get('rows')} rows, {exclusions.get('used')} keyword rows "
            "left out of the VLM fit (counted `excluded_ground_truth_error` in the VLM row counts); unused "
            f"{json.dumps(exclusions.get('unused', []), sort_keys=True, ensure_ascii=False)}. Test-split rows are never "
            "left out; a user verdict on the same pair wins"
        )
    scope = info.get("confirm_scope")
    if isinstance(
        scope, Mapping
    ):  # T-FITCV: the router results are confirmed by folds, not by the test split
        out.append(
            f"- Router confirmation scope `{scope.get('scope')}` (T-FITCV): the `router.*` results are NOT fitted on `dev` and "
            f"confirmed on `test`. The pooled `dev` and `test` rows are cut into {scope.get('folds')} folds of whole split "
            f"groups (seed `ground_truth.seed` {scope.get('seed')}); each fold is refit on the others and scored at its own "
            f"cut, and a value needs {scope.get('min_confirming_folds')} confirming folds and the pooled out-of-fold counts. "
            "The shipped head and cuts are refit on all pooled rows, so **no untouched split remains**: the confirmation "
            "covers the procedure that made the values, not a split the values never saw"
        )
    restricted = info.get("calibration_only")
    if isinstance(
        restricted, Mapping
    ):  # a restricted run says which fits it did not run (their values are untouched)
        out.append(
            f"- Calibration-only run: only the {', '.join(f'`{f}`' for f in restricted.get('fits', []))} calibration "
            f"fit(s) ran; the {', '.join(f'`{f}`' for f in restricted.get('not_run', []))} fits did not run and their "
            "inputs were not built or checked, so this record says nothing about them and the overlay keeps their values"
        )
    emb = info.get("embedding_model")
    if isinstance(emb, Mapping):  # T-020b: the model the S3 scores (and the values fitted on them) belong to
        out.append(
            f"- Embedding model of the S3 scores: `{emb.get('model')}` ({emb.get('repository')}@{emb.get('revision')})"
        )
    for key, label in (
        ("ignored_scenarios", "Ignored (kind not used by these fits)"),
        ("skipped_scenarios", "Skipped (no structure)"),
    ):
        if info.get(key):
            out.append(f"- {label}: {', '.join(f'`{s}`' for s in info[key])}")
    out += ["", "| Experiment | Status | Values |", "|---|---|---|"]
    for r in results:
        values = ", ".join(f"`{k}` = {json.dumps(v)}" for k, v in r.values.items()) or "sentinel stays"
        out.append(f"| `{r.name}` | {r.status} | {values} |")
    for r in results:
        out += ["", f"## `{r.name}`", "", f"- Status: **{r.status}**", f"- Reason: {r.reason}"]
        if r.values:
            out.append("- Chosen: " + ", ".join(f"`{k}` = {json.dumps(v)}" for k, v in r.values.items()))
        if r.target:
            out.append("- Targets (from the profile): " + json.dumps(dict(r.target), sort_keys=True))
        folds = r.counts.get("folds")
        if r.counts:
            shown = (
                {k: v for k, v in r.counts.items() if k != "folds"}
                if isinstance(folds, Mapping)
                else r.counts
            )
            out.append("- Counts: " + json.dumps(dict(shown), sort_keys=True))
        if isinstance(folds, Mapping):
            out += _fold_table(folds, settings)
        if r.metrics:
            out += [
                "",
                f"| Metric | Split | k / n | Rate | {settings.interval_method} {round(settings.confidence * 100, 2):g}% interval |",
                "|---|---|---|---|---|",
            ]
            for m in r.metrics:
                out.append(
                    f"| {m.name} | {m.split} | {m.k} / {m.n} | {_fmt(m.rate)} | [{_fmt(m.lower)}, {_fmt(m.upper)}] |"
                )
        for note in r.notes:
            out.append(f"- Note: {note}")
        if r.curve:
            out.append(f"- Candidate curve: `curve_{r.name}.parquet` ({len(r.curve)} rows)")
        for table, rows in r.tables.items():
            out.append(f"- Table `{table}.parquet` ({len(rows)} rows)")
    out += [
        "",
        "## Limits",
        "",
        "- Gold holds clean, hand-sorted images only: technical cuts are bounded, not proven right; "
        "`start_retained` means not contradicted by gold.",
        "- Unlabelled audit pairs count as false merges (conservative); pairs across split sides or with a content "
        "the key does not name are excluded and counted.",
        "- Class sizes are small: read each interval before trusting a value outside the dev machine.",
        "- `dedup.max_cluster_size` and `dedup.medoid_cosine_min` come from legitimate construction groups only. The cap "
        "is a lower bound (the largest group on dev): the tightest guard the data allows, safe under R-001 only because "
        "a dissolved component keeps all its images as singletons. The cut is the smallest cosine between two members of "
        "one legitimate group: it keeps every member while the medoid of a suspect component is a member of its group; "
        "a component chained to strangers can have its medoid outside the group, and gold cannot bound that case.",
    ]
    if isinstance(silver, Mapping):
        out += [
            "- Silver labels are a model's answers: gold checks only the teacher's `concept` answer, so the watermark, "
            "NSFW, blur and compression labels rest on the trust that check earns; precision against them is precision "
            "against the teacher, not against the truth (R-007).",
            "- Every asked image is a hand-sorted gold image, so a fit sample holds few positives; a precision measured "
            "here moves with the prevalence of the crawl it is applied to.",
            "- A `blur` or `compression` value is a share of the run's own scores (S5 `lowest_fraction`), not a score cut.",
        ]
    if info.get("construction_negatives"):  # T-022b: what the S6 and S7 fits can and cannot say
        out += [
            "- S6 and S7 fits (T-022b): present labels are gold; absent labels are construction negatives, an ASSUMPTION "
            "(a concept or keyword of another gold folder that the answer key neither supports nor cannot judge for the "
            "image): gold never says 'absent', so a visible-but-unlabelled sibling topic counts as a negative and that "
            "share is unmeasured. No teacher or silver label is used (R-007); the VLM fit reads the raw answers of the "
            "dev backend only, per answer mode, and the limits hold for that backend, prompt and image size alone.",
            "- Calibrators are checked on the test split by reliability bins and an expected calibration error with a seeded "
            "bootstrap interval against the design bound `fit.calibration.ece_max` (a design value, not a measurement).",
        ]
    out.append("")
    return "\n".join(out)


def write_report(
    directory: Path,
    bulk_directory: Path,
    results: Sequence[FitResult],
    *,
    run_id: str,
    config_hash: str,
    settings: FitSettings,
    info: Mapping[str, Any],
    overlay: str,
    bulk: str,
    origin: str = ORIGIN,
    production_profile_hash: str | None = None,
    production_overlay_hash: str | None = None,
) -> list[Path]:
    """Write the evidence files into `directory` and the bulky tables into `bulk_directory`; returns the paths
    written (the markdown report first). `overlay` and `bulk` are the project-relative texts the report prints."""
    if origin == "production":
        digests = info.get("production_provenance_digests")
        hashes = (production_profile_hash, production_overlay_hash)
        if not all(
            isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value) for value in hashes
        ):
            raise FitConfigError("production fit evidence requires profile and overlay input hashes")
        if not (
            isinstance(digests, list)
            and digests
            and all(
                isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value) for value in digests
            )
            and digests == sorted(set(digests))
        ):
            raise FitConfigError(
                "production fit evidence requires sorted unique production provenance digests"
            )
    written: list[Path] = []
    # only the leftovers of a crashed write go before the new files exist; the record of a rerun is never deleted, it is
    # replaced (T-FLAKE-FIT round 2: a reader, a copy or a crash between a delete and the write saw no record)
    clear_owned(directory, suffixes=(".part",))
    clear_owned(bulk_directory, suffixes=(".part",))
    directory.mkdir(parents=True, exist_ok=True)
    bulk_directory.mkdir(parents=True, exist_ok=True)
    md = directory / REPORT_MD
    md_bytes = render_markdown(
        results,
        run_id=run_id,
        config_hash=config_hash,
        settings=settings,
        info=info,
        overlay=overlay,
        bulk=bulk,
        production_profile_hash=production_profile_hash,
        production_overlay_hash=production_overlay_hash,
    ).encode("utf-8")
    adopted: dict[str, Any] = {}
    for r in results:
        if r.adopted:
            adopted.update(r.values)
    # T-020b: values fitted on the main embedding's scores name that model; the loader refuses them under another one
    dependent = sorted(k for k in adopted if k.startswith(EMBEDDING_FITTED_PREFIXES))
    embedding_model = info.get("embedding_model") if dependent else None
    if dependent and not isinstance(embedding_model, Mapping):
        raise FitConfigError(
            f"the fit adopted {dependent}, fitted on embedding scores, but the inputs name no embedding model"
        )
    # T-RESID (P5): the same for values fitted on the copy descriptor's (SSCD) scores
    dedup_dependent = sorted(k for k in adopted if k.startswith(DEDUP_FITTED_PREFIXES))
    # `fit.inputs` names the descriptor whenever it reads the dedup audit; a caller that gives no `dedup_model` (a test
    # double) writes none, and the loader does not check a record without it
    named_model = info.get("dedup_model") if dedup_dependent else None
    dedup_model = named_model if isinstance(named_model, Mapping) else None
    summary: dict[str, Any] = {
        "run_id": run_id,
        "config_hash": config_hash,
        "origin": origin,
        "values": adopted,
        "embedding_model": None if embedding_model is None else dict(embedding_model),
        "info": dict(info),
        "results": [r.to_json() for r in results],
    }
    if origin == "production":
        summary["production_profile_hash"] = production_profile_hash
        summary["production_overlay_hash"] = production_overlay_hash
        summary["report_sha256"] = "sha256:" + hashlib.sha256(md_bytes).hexdigest()
    if (
        dedup_model is not None
    ):  # absent for a record with no dedup value: an older record's bytes stay the same shape
        summary["dedup_model"] = dict(dedup_model)
    js = directory / REPORT_JSON
    js_bytes = json.dumps(summary, ensure_ascii=False, sort_keys=True, indent=1).encode("utf-8")
    # both files are complete beside the old ones before either is replaced: a failure while rendering or writing leaves the
    # old record whole; the record the loader reads (the JSON) is replaced last
    parts = [(md, md_bytes), (js, js_bytes)]
    try:
        for target, data in parts:
            target.with_name(target.name + ".part").write_bytes(data)
        for target, _ in parts:
            os.replace(target.with_name(target.name + ".part"), target)
    except BaseException:
        for target, _ in parts:
            target.with_name(target.name + ".part").unlink(missing_ok=True)
        raise
    written.extend([md, js])
    for r in results:
        if r.curve:
            validate_component(r.name, what="fit result name")
            p = local_path(bulk_directory, f"curve_{r.name}.parquet")
            _parquet(p, r.curve)
            written.append(p)
    exported: dict[str, list[Mapping[str, Any]]] = {}
    for r in results:
        for table, rows in r.tables.items():
            exported.setdefault(table, []).extend(rows)
    for table, table_rows in exported.items():
        validate_component(table, what="fit table name")
        p = local_path(bulk_directory, f"{table}.parquet")
        _parquet(p, table_rows)
        written.append(p)
    # a table of an earlier run of this id that this one no longer lists is stale: removed after the new ones are in place
    clear_owned(bulk_directory, keep=[p.name for p in written])
    return written
