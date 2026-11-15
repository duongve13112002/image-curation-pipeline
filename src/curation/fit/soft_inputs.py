"""What the silver-label fits read: the committed silver tables of one run joined to the committed S0/S1 (`files`,
`features`) and S2 (`scores`) tables of the scenarios the teacher labelled (R-007, R-031).

`join_soft_data` is a pure function of plain rows, tested without stores; `load_soft_inputs` reads the stores through the
S5 input reader (`StorageFlagInputs`, read only) and refuses, naming the stage, a missing or stale table. A scorer is never
measured on silver labels of its own family: `silver_for_scorer` raises before any fit runs.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from curation.ground_truth.silver import SilverTables, silver_for_scorer
from curation.ground_truth.silver_agent_labels import AgentLabels, agent_for_scorer

from .errors import FitInputError
from .soft import STRENGTH_SUFFIX, SoftData, SoftImage
from .soft_settings import SoftSettings

Row = Mapping[str, Any]
# protocol-bound: the S2 signals the soft fits read (contracts/README.md `scores`) and the S1 `features` columns
SCORE_SIGNALS = ("iqa", "watermark_p", "nsfw_level", "nudenet_suggestive", "nudenet_explicit")
STATUS_OK = "ok"  # protocol-bound: `files.status` value


def _finite(value: Any) -> float | None:
    if value is None:
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def argmax_label(extra: str | None, content_id: str) -> tuple[tuple[str, ...], str]:
    """(labels, the label of the largest probability, the first on a tie) of an `nsfw_level` row: the rule of S5's `_nsfw`."""
    labels, probs = label_probabilities(extra, content_id)
    return labels, labels[max(range(len(probs)), key=lambda i: (probs[i], -i))]


def label_probabilities(extra: str | None, content_id: str) -> tuple[tuple[str, ...], tuple[float, ...]]:
    """(labels, probabilities) of an `nsfw_level` row, in the model's label order."""
    try:
        body: Any = json.loads(extra) if extra is not None else None
        labels = tuple(body["labels"])
        probs = [float(p) for p in body["p"]]
    except (TypeError, KeyError, ValueError) as exc:
        raise FitInputError(
            f"the `nsfw_level` row of {content_id} has no labels and probabilities: {exc!r}"
        ) from exc
    if not labels or len(labels) != len(probs) or not all(isinstance(x, str) for x in labels):
        raise FitInputError(
            f"the `nsfw_level` row of {content_id} has {len(labels)} labels for {len(probs)} values"
        )
    return labels, tuple(probs)


def join_soft_data(
    silver_labels: Sequence[Row],
    review_items: Sequence[Row],
    files: Sequence[Row],
    features: Mapping[str, Row],
    scores: Mapping[str, Mapping[str, tuple[float, str | None]]],
    agent_labels: Sequence[Row] = (),
) -> SoftData:
    """The asked gold images with their scores and silver values. An image is asked when it has a silver label or a review
    item; one with neither (invalid or refused answers) is not here and the caller counts it from the run record.
    `agent_labels` (T-022c, only when the caller asks for them) give a value to a field the teacher's two orders
    disagreed on: each must be a review item of the run and never replace a teacher label."""
    by_occ = {(f["source_id"], f["relative_path"]): f for f in files}
    labels: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    split_of: dict[tuple[str, str], str] = {}
    for r in silver_labels:
        key = (r["source_id"], r["relative_path"])
        labels[key][r["field"]] = r["value"]
        split_of[key] = r["split"]
    for r in review_items:
        key = (r["source_id"], r["relative_path"])
        labels.setdefault(key, {})
        split_of[key] = r["split"]
    # read only when agent labels are joined, so a run without them touches nothing new (the default, decision 177)
    disputed = (
        {(r["source_id"], r["relative_path"], r["field"]) for r in review_items} if agent_labels else set()
    )
    for r in agent_labels:
        key = (r["source_id"], r["relative_path"])
        if (*key, r["field"]) not in disputed:
            raise FitInputError(
                f"agent label for {key} field {r['field']!r} is not a disagreement of the silver run: the judgments "
                "belong to another run; import them again"
            )
        if r["field"] in labels[key]:
            raise FitInputError(f"{key} field {r['field']!r} has a teacher label and an agent label")
        labels[key][r["field"]] = r["value"]
    counts: dict[str, int] = {
        "occurrences": len(split_of),
        "not_decoded": 0,
        "duplicate_content": 0,
        "conflicting_labels": 0,
        "agent_labels": len(agent_labels),
    }
    seen: dict[str, tuple[str, str]] = {}
    merged: dict[str, dict[str, str | None]] = {}
    for key in sorted(split_of):
        f = by_occ.get(key)
        if f is None:
            raise FitInputError(
                f"S0 `files` has no row for {key}: the decode pass did not list this scenario crawl; run the score mode on it"
            )
        content = f.get("content_id")
        if f["status"] != STATUS_OK or content is None:
            counts["not_decoded"] += 1
            continue
        if content in seen:
            counts["duplicate_content"] += 1
            if split_of[seen[content]] != split_of[key]:
                raise FitInputError(
                    f"content {content} is asked on both split sides ({seen[content]} and {key})"
                )
            mine = merged[content]
            for name, value in labels[key].items():
                if name in mine and mine[name] != value:
                    mine[name] = None  # two copies of one image disagree: no label, never a negative
                    counts["conflicting_labels"] += 1
                elif name not in mine:
                    mine[name] = value
            continue
        seen[content] = key
        merged[content] = dict(labels[key])
    nsfw_labels: tuple[str, ...] | None = None
    images: list[SoftImage] = []
    without_features = 0
    for content in sorted(merged):
        values: dict[str, float] = {}
        feat = features.get(content)
        if feat is None:
            without_features += 1
        else:
            for signal, column in (("lap_fixed", "blur_lap"), ("bytes_per_pixel", "bytes_per_pixel")):
                v = _finite(feat.get(column))
                if v is not None:
                    values[signal] = v
        label: str | None = None
        nsfw_p: tuple[float, ...] | None = None
        for signal in SCORE_SIGNALS:
            row = scores.get(signal, {}).get(content)
            if row is None:
                continue
            if signal == "nsfw_level":
                got, nsfw_p = label_probabilities(row[1], content)
                label = got[max(range(len(nsfw_p)), key=lambda i: (nsfw_p[i], -i))]
                if nsfw_labels is None:
                    nsfw_labels = got
                elif got != nsfw_labels:
                    raise FitInputError(f"the NSFW labels of {content} differ from the others; run S2 again")
            else:
                v = _finite(row[0])
                if v is not None:
                    values[signal] = v
        images.append(
            SoftImage(
                split_of[seen[content]],
                content,
                values,
                label,
                {k: v for k, v in merged[content].items() if v is not None},
                nsfw_p,
            )
        )
    counts["without_features"] = without_features
    return SoftData(tuple(images), nsfw_labels, counts)


def scorer_models(settings: SoftSettings, models: Mapping[str, str]) -> list[str]:
    """The model ids of the S2 heads whose scores the enabled fits read (the scorers to keep apart from the teacher)."""
    used: list[str] = []
    if settings.enabled["blur"] and "iqa" in settings.blur_signals and "iqa" in models:
        used.append(models["iqa"])
    if settings.enabled["watermark"] and "watermark_p" in models:
        used.append(models["watermark_p"])
    if settings.enabled["nsfw"]:
        used += [models[s] for s in ("nsfw_level", "nudenet_suggestive", "nudenet_explicit") if s in models]
    return sorted(set(used))


def silver_info(tables: SilverTables, data: SoftData, agent: AgentLabels | None = None) -> dict[str, Any]:
    rec = tables.record
    info: dict[str, Any] = {
        "run_id": tables.run_id,
        "teacher": rec["teacher"],
        "prompt_id": rec["prompt_id"],
        "prompt_hash": rec["prompt_hash"],
        "schema_id": rec["schema_id"],
        "gold_check": list(rec["parts"]),
        "candidates": rec["candidates"],
        "labels": len(tables.labels),
        "review_items": len(tables.review_items),
        "join": dict(data.counts),
    }
    if agent is not None:
        info["agent_labels"] = {
            "judges": agent.record["judges"],
            "labels": len(agent.labels),
            "excluded": dict(agent.record["excluded"]),
            "not_exported": agent.record["not_exported"],
            "input_digest": agent.record["input_digest"],
        }
    return info


def read_stage_tables(
    store: Any, config: Any, scenario_ids: Sequence[str]
) -> tuple[list[Row], dict[str, Row], dict[str, dict[str, tuple[float, str | None]]], dict[str, str]]:
    """The S0 `files`, S1 `features` and S2 `scores` of the sources, through the S5 input reader (read only). Returns
    (files, features by content id, scores by signal and content id, the model id of each signal)."""
    from curation.flags.errors import FlagsError
    from curation.flags.inputs import StorageFlagInputs
    from curation.flags.settings import FlagsSettings

    class _Reader(StorageFlagInputs):
        def soft_tables(self, source: str) -> tuple[list[Any], list[Any], list[Any]]:
            return (
                self._decode_tables(source, "files"),
                self._decode_tables(source, "features"),
                self._score_tables(source),
            )

    try:
        flags = replace(FlagsSettings.from_config(config), source_ids=tuple(scenario_ids))
        reader = _Reader(store, flags)
        files: list[Row] = []
        features: dict[str, Row] = {}
        scores: dict[str, dict[str, tuple[float, str | None]]] = defaultdict(dict)
        models: dict[str, str] = {}
        for source in scenario_ids:
            file_tables, feature_tables, score_tables = reader.soft_tables(source)
            for table in file_tables:
                files.extend(table.to_pylist())
            for table in feature_tables:
                for row in table.select(["content_id", "blur_lap", "bytes_per_pixel"]).to_pylist():
                    features.setdefault(row["content_id"], row)
            for table in score_tables:
                for row in table.to_pylist():
                    signal = row["signal"]
                    if signal not in SCORE_SIGNALS:
                        continue
                    if models.setdefault(signal, row["model_id"]) != row["model_id"]:
                        raise FitInputError(
                            f"signal {signal!r} was written by two models ({models[signal]}, {row['model_id']}); run S2 again"
                        )
                    scores[signal].setdefault(row["content_id"], (float(row["value"]), row["extra"]))
    except FlagsError as exc:
        raise FitInputError(f"stage S0/S1/S2 (decode and GPU pass tables): {exc}") from exc
    return files, features, scores, models


def load_defect_inputs(
    store: Any, config: Any, rows_by_source: Mapping[str, Sequence[Row]], sources: Sequence[str]
) -> tuple[dict[str, SoftData], dict[str, Any]]:
    """The `labels_defect` rows of each label class (`synthetic`, `benchmark`) joined to the stage tables of the sources
    that carry them (T-SYNTH). The labels come from provenance, so there is no teacher and no family check (R-007).
    Each class is joined on its own: they are never pooled. Returns the data by class and the evidence `info`."""
    all_sources = sorted({r["occurrence_id"]["source_id"] for rows in rows_by_source.values() for r in rows})
    files, features, scores, models = read_stage_tables(store, config, all_sources)
    data: dict[str, SoftData] = {}
    info: dict[str, Any] = {}
    for label_source, rows in sorted(rows_by_source.items()):
        joined = join_defect_data(rows, files, features, scores)
        data[label_source] = joined
        info[label_source] = {
            "sources": sorted({r["occurrence_id"]["source_id"] for r in rows}),
            "rows": len(rows),
            "label_digest": defect_digest(rows),
            "join": dict(joined.counts),
            "levels": _level_counts(rows),
        }
    info["score_models"] = dict(sorted(models.items()))
    info["listed"] = list(sources)
    return data, info


def join_defect_data(
    rows: Sequence[Row],
    files: Sequence[Row],
    features: Mapping[str, Row],
    scores: Mapping[str, Mapping[str, tuple[float, str | None]]],
) -> SoftData:
    """`labels_defect` rows as the images of one label class with their scores: the level of every field is a label,
    and the strength of a positive travels as the label `<field>.strength` (the op and its parameters, or the benchmark
    class). Pure; the join and its drops are those of `join_soft_data`."""
    labels: list[Row] = []
    for r in rows:
        occ = r["occurrence_id"]
        base = {"source_id": occ["source_id"], "relative_path": occ["relative_path"], "split": r["split"]}
        labels.append({**base, "field": r["field"], "value": r["level"]})
        if r["strength"] is not None:
            labels.append({**base, "field": r["field"] + STRENGTH_SUFFIX, "value": r["strength"]})
    return join_soft_data(labels, [], files, features, scores)


def defect_digest(rows: Sequence[Row]) -> str:
    """SHA-256 over the rows' keys and labels, so that the stage resumes only on the same label table."""
    import hashlib

    keys = sorted(
        (
            r["occurrence_id"]["source_id"],
            r["occurrence_id"]["relative_path"],
            r["field"],
            r["level"],
            r["split"],
        )
        for r in rows
    )
    return "sha256:" + hashlib.sha256(json.dumps(keys, ensure_ascii=False).encode("utf-8")).hexdigest()


def _level_counts(rows: Sequence[Row]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for r in rows:
        out[f"{r['split']}/{r['field']}/{r['level']}"] += 1
    return dict(sorted(out.items()))


def load_soft_inputs(
    store: Any,
    config: Any,
    scenario_ids: Sequence[str],
    tables: SilverTables,
    settings: SoftSettings,
    agent: AgentLabels | None = None,
) -> tuple[SoftData, dict[str, Any]]:
    """Read the stage tables of the scenarios, check the families, join. Returns the data and the evidence `info`."""
    files, features, scores, models = read_stage_tables(store, config, scenario_ids)
    # raises SameFamilyError (R-007) when the teacher is of a scorer's family; the run is refused, nothing is filtered
    silver_for_scorer(tables, scorer_models(settings, models), settings.families)
    scorer_ids = scorer_models(settings, models)
    agent_rows = agent_for_scorer(agent, scorer_ids, settings.families) if agent is not None else ()
    data = join_soft_data(tables.labels, tables.review_items, files, features, scores, agent_rows)
    info = silver_info(tables, data, agent)
    info["score_models"] = dict(sorted(models.items()))
    return data, info
